# SMK37 test branch

Base: development/shrub-support, f9be726f5878e63d973e0b99c87e655e4658d137.
The captured Pi commit was 150036115d5647a2696da9205fd4082d4f9bff5f; its router blob matches the base.
Captured Pi diagnostics are on diagnostics/smk37. The SMK37 appeared as
M-VAVE SMK-37 MIDI 1 (USB 4d4a:4156); 1,034 MIDI events showed channel-1
keys, velocity, pitch bend, modulation CC1, pads on channel 10 and other CCs.
No separate arrow or SysEx messages were captured. The official Shrub guide
(https://shrub.audio/guide/?device=smk37#smk37) documents holding both arrows
for 0.5 seconds but not a host-visible command to enter DAW mode. No speculative
SysEx, USB control transfers, firmware changes, or automatic mode switching.

- Auto-detect SMK37 or M32; prefer SMK37 if both are present when discovering
  a keyboard, retaining the active device until unplugged. M32 HID only opens
  for an active M32. No fixed ALSA client numbers.
- Keep existing keyboard destination selection (Black/Skiff, White/Shrub,
  Auto) and Skiff track selection. SMK37 performance messages (notes, pitch,
  mod, sustain, pressure) work in either mode; other CCs and transport from
  SMK37 are intentionally unassigned until mapped. Pads that emit notes
  are passed through as notes with the existing selected-destination routing.
- The mixer remains assigned to Black/Skiff, as before. CC58 is momentary
  Shift. CC30–35 control existing reverb/delay sends normally; Shift uses
  Skiff's existing per-engine cutoff readback and CC74 on tracks 1–6.
  Unsupported engine or unavailable live target means no cutoff write.
  Shrub is a single shared-filter synth plus bass/drums, not six independently
  addressable synths; its existing M32 mapping to CC74 is unchanged.
- FX, M32 cutoff and mixer cutoff have separate pickup states. FX has no
  authoritative readback, so initial touch follows existing behavior; after
  a known mixer FX write, re-entering the FX layer requires matching/crossing
  the last commanded value. Cutoff follows live Skiff readback.
- Shift LED defaults to the existing note 86 (profile overrides honored).
  Pulse = binary on/off every 0.65s; solid while held. Brightness is not
  verified. No additional timing thread, no waits for LED or cutoff.

## Install on Pi, while stopped

```bash
cd ~/RaspiSync && git fetch origin development/smk37-support && git show FETCH_HEAD:host/install-smk37.sh | bash -s -- FETCH_HEAD
```

This stages and compiles the candidate, requires the installed file to match
the branch's original hostpi.py blob, backs it up, and restarts only hostpi.
If the installed file differs, it refuses to overwrite. No display, hotspot,
service configuration, local Git branch or profiles are changed.

Rollback:

```bash
cd ~/RaspiSync && git fetch origin development/smk37-support && git show FETCH_HEAD:host/install-smk37.sh | bash -s -- rollback
```

## Validation

Run `python3 -m unittest discover -s host/tests -p test_smk37_support.py -v`.
Hardware-free regression tests cover discovery, note routing/release, expression,
M32 mapping, shifted cutoff, unsupported engine, independent pickup, LED.
Tests use a minimal stand-in when mido is unavailable. Actual USB hardware and
LED brightness require Pi testing. LiveControl, its web page and clock/transport
methods are unchanged.
