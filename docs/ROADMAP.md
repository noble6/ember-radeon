# Roadmap

Ideas and open questions, not promises.

## Closed: the RX 6600's switched-off compute units cannot be unlocked

The RX 6600 uses the Navi 23 chip with 32 compute units, of which 28 are on (System page, "Compute
units"). amdgpu combines two registers per shader array to work out what is off, in
`gfx_v10_0_get_wgp_active_bitmap_per_sh()`:

- `CC_GC_SHADER_ARRAY_CONFIG`, which the driver calls `efuse_setting`: decided in the chip at the factory
- `GC_USER_SHADER_ARRAY_CONFIG`, which it calls `vbios_setting`: set by firmware

Read on the maintainer's card (device 0x73ff, revision 0xc7) on 2026-12-29 with `tools/cu-switches.py`.
Units come in pairs; the upper 16 bits have one bit per pair, and bits 4 and up are pairs this chip does not have.

| Engine | Array | Chip | Firmware | Pairs off |
|---|---|---|---|---|
| 1 | 1 | `0xfff10001` | `0x00000000` | first |
| 1 | 2 | `0xfff00001` | `0x00000000` | - |
| 2 | 1 | `0xfff00001` | `0x00000000` | - |
| 2 | 2 | `0xfff80001` | `0x00000000` | last |

**Result:** both missing pairs are switched off in the chip's own register, and firmware switches off
nothing. There is no known way to turn them on from software, and a different VBIOS would not help:
do not flash an RX 6600 XT VBIOS for this. It was measured on one card, but no other outcome is
expected on others. `sudo python3 tools/cu-switches.py` gives the answer for any RDNA 2 card; it only reads.

The performance that is reachable on this card is in the power limit, memory clock and undervolt.

## Planned

- Custom resolutions (kscreen-doctor `addCustomMode`)
- Display controls on GNOME and wlroots compositors
- Split `ember/app/backend.py` (telemetry, daemon, games, recorder, updates) into separate modules
