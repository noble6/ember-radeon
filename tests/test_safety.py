"""The promises in the README's Safety section, tested at the moments they matter:
hard hangs, service restarts, swapped cards, and drivers that refuse a write."""
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_core import load

KEY = "0000:03:00.0"
DEV = "sys/devices/pci0000:00/0000:00:01.1/0000:03:00.0"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.dev = self.tmp / DEV

    def start(self, **kw):
        self.G, self.T, self.D, self.log = load(self.tmp, **kw)
        return self.D.Daemon()

    def set_boot_id(self, value):
        f = self.tmp / "proc/sys/kernel/random/boot_id"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(value + "\n")

    def save(self, d, name, settings, activate=True):
        return d.handle({"cmd": "save_profile", "gpu": KEY, "name": name, "activate": activate,
                         "settings": settings}, uid=0)

    def od_writes(self):
        return [v for n, v in self.log if n == "pp_od_clk_voltage"]


class BootGuard(Base):
    def overclocked_at_boot(self):
        """A machine set up to apply an overclock at boot; the first boot is over."""
        d = self.start()
        self.set_boot_id("one")
        d.boot()
        self.save(d, "OC", {"od": {"sclk_max": 2900}})
        d.handle({"cmd": "set_boot", "gpu": KEY, "apply_on_boot": True}, uid=0)
        d.shutdown()
        self.log.clear()

    def after_a_hang(self):
        self.overclocked_at_boot()
        (self.tmp / "state/applying").write_text("1")
        self.set_boot_id("two")
        d = self.D.Daemon()
        d.boot()
        self.assertNotIn("s 1 2900", self.od_writes())
        return d

    def test_marker_is_on_disk_before_the_clocks_are_touched(self):
        # A hard hang loses everything still in the page cache, the marker included.
        self.overclocked_at_boot()
        self.set_boot_id("two")
        events, real_fsync, real_write = [], os.fsync, self.D.write

        def fsync(fd):
            events.append(("sync", os.path.basename(os.readlink(f"/proc/self/fd/{fd}"))))
            real_fsync(fd)

        def write(path, value):
            events.append(("write", path.name))
            real_write(path, value)
        self.D.write = write
        with mock.patch.object(os, "fsync", fsync):
            self.D.Daemon().boot()
        before = events[:events.index(("write", "pp_od_clk_voltage"))]
        self.assertIn(("sync", "applying.tmp"), before)
        self.assertIn(("sync", "state"), before)          # and the directory entry that names it

    def test_resume_does_not_bring_back_the_clocks_that_hung(self):
        d = self.after_a_hang()
        (self.dev / "power_dpm_force_performance_level").write_text("low\n")   # the driver reset it
        d._tick()
        self.assertEqual((self.dev / "power_dpm_force_performance_level").read_text().strip(), "auto")
        self.assertNotIn("s 1 2900", self.od_writes())

    def test_service_restart_does_not_bring_back_the_clocks_that_hung(self):
        self.after_a_hang()
        d = self.D.Daemon()
        d.boot()
        self.assertNotIn("s 1 2900", self.od_writes())
        self.assertTrue(d.boot_skipped)

    def test_choosing_the_profile_again_applies_its_clocks(self):
        d = self.after_a_hang()
        d.handle({"cmd": "activate", "gpu": KEY, "name": "OC"}, uid=0)
        self.assertIn("s 1 2900", self.od_writes())
        self.assertFalse(d.boot_skipped)

    def test_restart_inside_the_grace_period_still_ends_it(self):
        self.overclocked_at_boot()
        self.set_boot_id("two")
        self.D.Daemon().boot()
        self.D.BOOT_GRACE_S = 0.05
        self.D.Daemon().boot()                            # an update restarts the service
        import time
        time.sleep(0.3)
        self.assertFalse((self.tmp / "state/applying").exists())

    def test_a_voltage_under_test_is_never_applied_at_boot(self):
        # The undervolt search looks for the point where the card fails. If it hangs the
        # machine, the next boot must come up on the profile from before the search.
        self.overclocked_at_boot()
        self.set_boot_id("two")
        d = self.D.Daemon()
        d.boot()
        for mv in (-25, -50):
            self.save(d, self.T.TRIAL_PROFILE, {"od": {"vddgfx_offset": mv}})
        self.log.clear()
        self.set_boot_id("three")
        d = self.D.Daemon()
        d.boot()
        self.assertEqual(d.runtime[KEY]["applied"], "OC")
        self.assertNotIn(self.T.TRIAL_PROFILE, d.state["gpus"][KEY]["profiles"])
        self.assertNotIn("vo -50", self.od_writes())


class SwappedCard(Base):
    def swap(self, device="0x73bf"):
        (self.dev / "device").write_text(device + "\n")

    def test_voltage_ceiling_comes_from_the_card_that_is_installed(self):
        self.start(gen="polaris").boot()                   # remembers 1150 mV as stock
        od = self.dev / "pp_od_clk_voltage"
        od.write_text(od.read_text().replace("1150mV", "1050mV"))
        self.swap("0x67ef")
        d = self.D.Daemon()
        self.save(d, "V", {"od": {"voltage_max_mv": 1150}}, activate=False)
        self.assertEqual(d.state["gpus"][KEY]["profiles"]["V"]["od"]["voltage_max_mv"], 1050)

    def test_old_cards_tuning_is_kept_for_its_return_but_not_applied(self):
        d = self.start()
        self.save(d, "Mine", {"od": {"vddgfx_offset": -70}})
        d.handle({"cmd": "set_boot", "gpu": KEY, "apply_on_boot": True}, uid=0)
        self.log.clear()
        old = (self.dev / "device").read_text().strip()
        self.swap()
        d = self.D.Daemon()
        d.boot()
        self.assertNotIn("Mine", d.state["gpus"][KEY]["profiles"])
        self.assertEqual(self.log, [])
        self.swap(old)
        self.assertIn("Mine", self.D.Daemon().state["gpus"][KEY]["profiles"])

    def test_state_from_before_cards_were_identified_is_adopted(self):
        d = self.start()
        self.save(d, "Mine", {})
        f = self.tmp / "state/state.json"
        st = json.loads(f.read_text())
        st["gpus"][KEY].pop("card_id", None)
        f.write_text(json.dumps(st))
        self.assertIn("Mine", self.D.Daemon().state["gpus"][KEY]["profiles"])


class Reapply(Base):
    def test_undervolt_lost_in_resume_is_noticed(self):
        d = self.start()
        self.save(d, "UV", {"od": {"vddgfx_offset": -50}})
        self.assertFalse(d.ctl[KEY].drifted())
        od = self.dev / "pp_od_clk_voltage"
        od.write_text(od.read_text().replace("1: 2750Mhz", "1: 2700Mhz"))
        self.assertTrue(d.ctl[KEY].drifted())

    def test_a_refused_setting_is_not_retried_forever(self):
        d = self.start()
        real = self.D.write

        def write(path, value):
            if path.name == "power_dpm_force_performance_level":
                raise self.D.ApplyError("refused")
            real(path, value)
        self.D.write = write
        self.save(d, "High", {"perf_level": "high"})
        self.log.clear()
        for _ in range(3):
            d._last_drift = 0.0
            d._tick()
        self.assertEqual(self.log, [])

    def test_clocks_that_failed_are_written_again_next_time(self):
        d = self.start()
        real = self.D.write

        def write(path, value):
            if value.startswith("s 1"):
                raise self.D.ApplyError("refused")
            real(path, value)
        self.D.write = write
        self.save(d, "OC", {"od": {"sclk_max": 2800}})
        self.D.write = real
        d.handle({"cmd": "activate", "gpu": KEY, "name": "OC"}, uid=0)
        self.assertIn("s 1 2800", self.od_writes())

    def powerplay(self):
        """Polaris and Vega: pp_set_power_profile_mode() returns -EINVAL outside manual mode."""
        d = self.start(gen="polaris")
        real, level = self.D.write, self.dev / "power_dpm_force_performance_level"

        def write(path, value):
            if path.name == "pp_power_profile_mode" and level.read_text().strip() != "manual":
                raise self.D.ApplyError("Invalid argument")
            real(path, value)
        self.D.write = write
        return d, level

    def test_polaris_default_workload_keeps_automatic_clocks(self):
        d, level = self.powerplay()
        r = d.handle({"cmd": "activate", "gpu": KEY, "name": "Balanced"}, uid=0)
        self.assertIsNone(r["runtime"]["error"])
        self.assertEqual(level.read_text().strip(), "auto")

    def test_polaris_other_workload_is_not_rewritten_every_five_seconds(self):
        d, level = self.powerplay()
        self.save(d, "Compute", {"power_profile": 5})
        self.assertEqual(level.read_text().strip(), "manual")
        self.assertFalse(d.ctl[KEY].drifted())


class Switching(Base):
    def test_removing_the_last_rule_mid_game_lets_go_of_its_profile(self):
        d = self.start(procs={42: b"/usr/bin/mygame\x00"})
        d.handle({"cmd": "activate", "gpu": KEY, "name": "Quiet"}, uid=0)
        d.handle({"cmd": "set_rules", "gpu": KEY,
                  "rules": [{"match": "exe:mygame", "label": "G", "profile": "Performance"}]}, uid=0)
        d._last_scan = -10.0
        d._tick()
        self.assertEqual(d.runtime[KEY]["applied"], "Performance")
        d.handle({"cmd": "set_rules", "gpu": KEY, "rules": []}, uid=0)
        d._last_scan = -10.0
        d._tick()
        self.assertEqual(d.runtime[KEY]["applied"], "Quiet")
        d.shutdown()

    def test_firmware_fan_options_do_not_leak_into_the_next_profile(self):
        d = self.start(gen="rdna3")
        self.save(d, "Silent", {"fan": {"fw": {"acoustic_limit": 1200, "zero_rpm": 1}}})
        self.log.clear()
        self.save(d, "Other", {"fan": {"fw": {"zero_rpm": 0}}})
        self.assertIn(("acoustic_limit_rpm_threshold", "r"), self.log)
        self.assertNotIn(("fan_zero_rpm_enable", "r"), self.log)


class Metrics(unittest.TestCase):
    def blob(self, content, size=120):
        b = bytearray(b"\0" * size)
        struct.pack_into("<HBB", b, 0, size, 1, content)
        return b

    def test_throttle_reasons_use_the_chip_independent_field(self):
        from ember.core import gpu as G
        b = self.blob(3)
        struct.pack_into("<I", b, 68, 1 << 13)            # RX 6000: THROTTLER_PPT0_BIT
        struct.pack_into("<Q", b, 112, 1 << 0 | 1 << 36)  # SMU_THROTTLER_PPT0, TEMP_HOTSPOT
        self.assertEqual(G.throttle_reasons(G.decode_gpu_metrics(bytes(b))["throttle_status"]),
                         ["Power limit", "Hotspot temperature"])

    def test_chip_specific_bits_are_not_guessed_at(self):
        from ember.core import gpu as G
        b = self.blob(1, 80)
        struct.pack_into("<I", b, 68, 1 << 13)
        self.assertIsNone(G.decode_gpu_metrics(bytes(b))["throttle_status"])

    def test_radeon_vii_layout(self):
        from ember.core import gpu as G
        b = self.blob(0, 80)
        struct.pack_into("<Q", b, 8, 0x1234567812345678)
        struct.pack_into("<HHHH", b, 16, 50, 61, 55, 58)
        struct.pack_into("<HH", b, 28, 97, 40)
        m = G.decode_gpu_metrics(bytes(b))
        self.assertEqual((m["temp_edge"], m["temp_hotspot"], m["temp_vrgfx"], m["umc_activity"]), (50, 61, 58, 40))

    def test_datacenter_layouts_are_left_alone(self):
        from ember.core import gpu as G
        self.assertEqual(G.decode_gpu_metrics(bytes(self.blob(4))), {"format": "1.4"})


if __name__ == "__main__":
    unittest.main()
