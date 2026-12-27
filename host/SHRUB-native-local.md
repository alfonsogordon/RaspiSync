# Native Shrub LOCAL switching (SMK37 V2.74)

Based on development/restore-themed-display. No clock, transport, hotspot, display, theme, mixer, or SMK37 knob changes.

Hardware captures: diagnostics/shrub-local492 (manual toggles reported parameter 492 four-byte LE 0/100) and diagnostics/shrub-local-write (both writes acknowledged and visually confirmed). The generic editor SET_PARAMS operation uses a single record and no reset/hold flags. This branch issues only HELLO and the verified LOCAL writes, and only after protocol 8 / V2.74 identification. No presets, sequence contents, or user-provided editor source are written to the repo or hardware.

- SMK37/Shrub: LOCAL ON, no keyboard MIDI loopback. Native arp.
- Skiff or another connected external synth: LOCAL OFF, forward expression only once the OFF response arrives.
- Off or unavailable target: LOCAL OFF, no routed keys.
- Unknown SMK37 firmware, timeout or rejection: no external note routing until OFF is confirmed. There is no unverified fallback or continuous retry. Reconnect or change route to retry. M32 remains unaffected.
- Leave the keyboard in Shrub normal mode, MIDI NOTES OUT KEYS, MIDI NOTES IN ON. Do not change LOCAL manually while the Pi owns it. Release held keys before changing destinations. If you need independent use outside Pi, manually set LOCAL ON.
- The existing clock output stays active regardless of keyboard destination. The already verified standalone command is not a proof that the integrated routing works on hardware; test native arp, independent Skiff playing while Shrub sequences, Off, and repeated destination changes. If rollback restores the previous loopback implementation, set Shrub LOCAL OFF manually (or choose Off and LOCAL ON for native arp).

Host unit tests and shell syntax check passed; no hardware integration test as yet.
