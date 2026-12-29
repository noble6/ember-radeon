"""What the System page says about the card itself: PCIe link and compute units."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ember.core import gpu as G  # noqa: E402


def dev_info(bitmap, engines=2, arrays=2, per_array=8):
    """drm_amdgpu_info_device with the fields Ember reads. bitmap: {(row, column): bits}"""
    b = bytearray(448)
    struct.pack_into("<II", b, 20, engines, arrays)
    struct.pack_into("<I", b, 48, sum(bin(v).count("1") for v in bitmap.values()))
    for (r, c), v in bitmap.items():
        struct.pack_into("<I", b, 56 + 16 * r + 4 * c, v)
    struct.pack_into("<I", b, 248, per_array)
    return bytes(b)


class ComputeUnits(unittest.TestCase):
    def test_rx_6600(self):
        m = G.parse_compute_units(dev_info({(0, 0): 0xFC, (0, 1): 0xFF, (1, 0): 0xFF, (1, 1): 0x3F}))
        self.assertEqual((m["active"], m["total"]), (28, 32))
        self.assertEqual([(a["engine"], a["array"]) for a in m["arrays"]], [(0, 0), (0, 1), (1, 0), (1, 1)])
        self.assertEqual(m["arrays"][0]["units"], [False, False] + [True] * 6)
        self.assertEqual(m["arrays"][3]["units"], [True] * 6 + [False, False])

    def test_engines_past_the_fourth_use_the_spare_columns(self):
        # amdgpu stores engine n >= 4 at bitmap[n % 4][array + 2]
        bits = {(r, c): 0xFF for r in range(4) for c in range(2)}
        bits.update({(0, 2): 0x3F, (0, 3): 0xFF, (1, 2): 0xFF, (1, 3): 0xFF})
        m = G.parse_compute_units(dev_info(bits, engines=6))
        self.assertEqual((m["active"], m["total"], len(m["arrays"])), (94, 96, 12))
        self.assertEqual(m["arrays"][8]["units"], [True] * 6 + [False, False])

    def test_a_short_or_empty_reply_gives_no_map(self):
        self.assertIsNone(G.parse_compute_units(b""))
        self.assertIsNone(G.parse_compute_units(bytes(448)))


class PcieLink(unittest.TestCase):
    def tree(self, *chain):
        """Nested PCI devices, root port first: (vendor, class, speed, width, max speed, max width)"""
        p = Path(tempfile.mkdtemp())
        for i, (vendor, cls, speed, width, mspeed, mwidth) in enumerate(chain):
            p = p / f"0000:0{i}:00.0"
            p.mkdir()
            for f, v in (("vendor", vendor), ("class", cls), ("current_link_speed", speed),
                         ("current_link_width", width), ("max_link_speed", mspeed), ("max_link_width", mwidth)):
                (p / f).write_text(f"{v}\n")
        return G.Gpu(card="card0", dev=p, hwmon=None, pci_slot=p.name)

    G4, G3 = "16.0 GT/s PCIe", "8.0 GT/s PCIe"

    def test_the_slot_link_is_reported_not_the_one_inside_the_card(self):
        g = self.tree(("0x8086", "0x060400", self.G3, 8, self.G3, 16),
                      ("0x1002", "0x060400", self.G3, 8, self.G4, 8),
                      ("0x1002", "0x060400", self.G4, 16, self.G4, 16),
                      ("0x1002", "0x030000", self.G4, 16, self.G4, 16))
        self.assertEqual(g.pcie_link(), "8.0 GT/s PCIe x8")
        self.assertEqual(g.pcie_link("max"), "16.0 GT/s PCIe x8")

    def test_a_card_without_its_own_switch(self):
        g = self.tree(("0x1022", "0x060400", self.G3, 16, self.G4, 16), ("0x1002", "0x030000", self.G3, 16, self.G3, 16))
        self.assertEqual(g.pcie_link(), "8.0 GT/s PCIe x16")


class CuSwitches(unittest.TestCase):
    """tools/cu-switches.py: which register switches a pair of compute units (a WGP) off."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("cu_switches", ROOT / "tools/cu-switches.py")
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)

    def test_each_pair_is_traced_to_its_register(self):
        units = [False, False, True, True, False, False, True, True]
        self.assertEqual(self.tool.explain(0b0001 << 16, 0b0100 << 16, units), ["chip", "on", "firmware", "on"])
        self.assertEqual(self.tool.explain(0b0101 << 16, 0b0100 << 16, units), ["chip", "on", "both", "on"])

    def test_an_answer_that_contradicts_the_driver_is_refused(self):
        with self.assertRaises(ValueError):
            self.tool.explain(0, 0, [False, False] + [True] * 6)
        with self.assertRaises(ValueError):                  # what a sleeping or blocked GPU returns
            self.tool.explain(0xFFFFFFFF, 0xFFFFFFFF, [True] * 8)

    def test_register_address_selects_one_shader_array(self):
        self.assertEqual(self.tool.position(0x226F, 1, 1), 1 << 62 | 0x3FF << 44 | 1 << 34 | 1 << 24 | 0x226F * 4)


if __name__ == "__main__":
    unittest.main()
