#!/usr/bin/python3
"""Which switch turns off the unused compute units of an RDNA 2 card? (docs/ROADMAP.md)

    sudo python3 tools/cu-switches.py

amdgpu combines two registers per shader array: CC_GC_SHADER_ARRAY_CONFIG, set in the chip
at the factory, and GC_USER_SHADER_ARRAY_CONFIG, set by firmware. This prints both. It reads
them through the driver's debugfs file, opened read-only: there is no code here that writes a
GPU register. While reading it asks the driver to keep the graphics core awake (GFXOFF), as
the driver does for its own register reads, and gives that back at the end.
"""
import os
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True                  # run with sudo: leave no root-owned files behind
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ember.core import gpu as G  # noqa: E402

CHIP, FIRMWARE = 0x100F, 0x1010      # mmCC_GC_... and mmGC_USER_SHADER_ARRAY_CONFIG, gc_10_3_0_offset.h
DEBUGFS = Path("/sys/kernel/debug/dri")


def position(reg: int, engine: int, array: int) -> int:
    """File offset that reads dword register `reg` of one shader array (amdgpu_debugfs_process_reg_op)."""
    return 1 << 62 | 0x3FF << 44 | array << 34 | engine << 24 | reg * 4


def explain(chip: int, firmware: int, units: list) -> list:
    """Per pair of units: 'on', or who switched it off. ValueError if the registers and the
    driver's own map disagree, because then the reading can't be trusted."""
    out = []
    for w in range(len(units) // 2):
        c, f = chip >> (16 + w) & 1, firmware >> (16 + w) & 1
        if units[2 * w] == bool(c or f):
            raise ValueError(f"registers {chip:#010x} / {firmware:#010x} contradict the driver's map")
        out.append("both" if c and f else "chip" if c else "firmware" if f else "on")
    return out


def main() -> int:
    if os.geteuid() != 0:
        sys.exit("needs root: sudo python3 tools/cu-switches.py")
    gpu = next((g for g in G.find_gpus() if G.architecture(g.dev, []) == "RDNA 2"), None)
    if gpu is None:
        sys.exit("no RDNA 2 card found: the register addresses are only known for that generation")
    cus = gpu.compute_units()
    base = G.read(gpu.dev / "ip_discovery/die/0/GC/0/base_addr")
    if not cus or not base:
        sys.exit("the driver does not report the compute unit map or the register base")
    base = int(base.split()[0], 16)
    folder = next((d for d in sorted(DEBUGFS.glob("*")) if gpu.pci_slot in (G.read(d / "name") or "")
                   and (d / "amdgpu_regs").exists()), None)
    if folder is None:
        sys.exit(f"no amdgpu_regs file for {gpu.pci_slot} under {DEBUGFS}")

    seen = set()
    regs = os.open(folder / "amdgpu_regs", os.O_RDONLY)
    try:
        awake = os.open(folder / "amdgpu_gfxoff", os.O_WRONLY)
        try:
            os.write(awake, struct.pack("<I", 0))
            try:
                print(f"{gpu.describe()['name']}: {cus['active']} of {cus['total']} compute units on")
                for a in cus["arrays"]:
                    chip, fw = (struct.unpack("<I", os.pread(regs, 4, position(base + r, a["engine"], a["array"])))[0]
                                for r in (CHIP, FIRMWARE))
                    pairs = explain(chip, fw, a["units"])
                    seen.update(pairs)
                    print(f"  engine {a['engine'] + 1} array {a['array'] + 1}: chip={chip:#010x} firmware={fw:#010x}  "
                          + " ".join(pairs))
            finally:
                os.pwrite(awake, struct.pack("<I", 1), 0)
        finally:
            os.close(awake)
    except ValueError as e:
        sys.exit(f"stopped: {e}")
    finally:
        os.close(regs)
    if "firmware" in seen:
        print("Result: at least one pair is switched off by firmware only. Worth a closer look.")
    elif seen & {"chip", "both"}:
        print("Result: every pair that is off is switched off in the chip itself. No known way to turn it on.")
    else:
        print("Result: every compute unit of this chip is already on.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
