# Circular encoder menu and native mixer feedback cleanup

Based on the hardware-confirmed custom mixer host at 30d9da9153453a55797a3d499b9ced109ce692c2. No mixer flash or preset change. No change to theme settings, hotspot, MIDI clock or keyboard routing.

- Rotate through connected destinations, Off, Themes/FX and Back. Auto is not in the physical encoder menu; an existing Auto route opens the menu at its current destination without changing it. The web/API Auto option remains compatible.
- Both menus use a circular arc with quarter-detent easing, bounded frame caches and existing theme colors. Theme setting edits and hold-to-go-back work as before.
- Native mixer feedback continues to be deduplicated per fader and delivered immediately on physical movement. A delayed or recently requested Skiff snapshot cannot supersede a local move during its settling interval. A later authoritative snapshot can re-arm pickup. Initial cached fader history is not sent as an authoritative native mixer target before the first live snapshot.
- Firmware itself still blinks on position mismatch. Brief movement flicker from USB round-trip delay or ADC/7-bit quantization may remain; eliminating that would require revisiting the firmware, which is deliberately untouched.

Install (from ~/RaspiSync):
```bash
git fetch origin development/ui-cleanup && git show FETCH_HEAD:control/smk37-ui/install-ui-cleanup.sh | bash -s -- FETCH_HEAD
```
Rollback:
```bash
git fetch origin development/ui-cleanup && git show FETCH_HEAD:control/smk37-ui/install-ui-cleanup.sh | bash -s -- rollback
```
The installer verifies both installed blobs and themes module before changing anything, preserves previous backups and configuration, checks syntax and restarts only the two affected services. Test when playback is stopped. If it refuses an unknown display version, capture its blob instead of forcing replacement.

Validation: 21 host tests, 5 UI tests (including clock, actual mixer port recognition, stale readback, wraparound/easing and rendering), Python syntax, shell syntax; real theme module render visually inspected. Hardware FPS and residual fader flicker still require Pi testing.
