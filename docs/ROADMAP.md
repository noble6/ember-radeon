# Roadmap

Ideas and open questions, not promises.

## Research: are the RX 6600's switched-off compute units reachable?

**What is known.** The RX 6600 uses the Navi 23 chip with 32 compute units, of which 28 are on. On the
maintainer's card the driver reports (System page, "Compute units"):

| Shader engine | Array | Units (1 = on) | Off |
|---|---|---|---|
| 1 | 1 | `00111111` | 0, 1 |
| 1 | 2 | `11111111` | - |
| 2 | 1 | `11111111` | - |
| 2 | 2 | `11111100` | 6, 7 |

Units come in pairs (a WGP), so two WGPs are off. In `gfx_v10_0_get_wgp_active_bitmap_per_sh()` amdgpu
combines two registers to work out what is off:

- `CC_GC_SHADER_ARRAY_CONFIG`, which the driver calls `efuse_setting`: decided in the chip at the factory
- `GC_USER_SHADER_ARRAY_CONFIG`, which it calls `vbios_setting`: set by firmware (and by `amdgpu.disable_cu`)

**The question to answer first** is which of the two hides these WGPs.

- *In the efuse register:* software has no known way to turn them on. Expected outcome.
- *Only in the user register:* firmware does it, and there would be something to investigate.

**Expectations.** Low. Unlocks were real on some Fiji and Polaris cards (R9 Fury, RX 460) through a modified
VBIOS. No confirmed unlock on RDNA 2 turned up. A stock RX 6600 XT VBIOS is not an answer either: it is
meant for another board. Units may also be off because they failed testing, and a bad one shows
up as crashes or as silently wrong results.

**Steps**

1. Done in 1.8.0: show the map in Ember, using the driver's read-only query.
2. Read both registers per shader array with AMD's `umr` tool, as root, while no game runs. This selects a
   shader array through `GRBM_GFX_INDEX`, so it is done by hand and not from Ember.
3. If both WGPs are in the efuse register: write the result down here and close the topic.
4. Otherwise: study it on a spare card with a second GPU for display and an external flash programmer.

**Limits.** Ember will not write these registers, will not flash a VBIOS and will not offer an "unlock"
button on the strength of a guess.

**In the meantime** the performance that is reachable on this card is in the power limit, memory clock and undervolt.

## Planned

- Custom resolutions (kscreen-doctor `addCustomMode`)
- Display controls on GNOME and wlroots compositors
- Split `ember/app/backend.py` (telemetry, daemon, games, recorder, updates) into separate modules
- Anti-Lag: warn on the Gaming page when the Mesa layer is missing (Arch's Mesa packages do not ship it)
