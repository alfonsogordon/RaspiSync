# Mixer engine cutoff / calibrated Shift LED

Base: development/connected-destinations, router blob b4946cec5a42513a96184fe6ea52d9df43d7bd38.

- On Skiff, Shift+CC30–35 writes the engine's own brightness/cutoff
  parameter (not the channel INSERT) with the documented TRACK_PARAM (31)
  editor protocol. Unlike CC74, this cannot be redirected by MIDI Learn.
  Same engine-slot mapping and live pickup as before; ANALOG, SAMPLE, TRIO,
  NOISE and SLICE have actual cutoff parameters; PHASE, LOFI, GRAIN, PHYS
  and FM6 expose engine-specific brightness/tone/modulation instead.
  No new mapping for engines without a supported target or for drums.
  The FM6 bipolar range is translated to -64..63.
- Direct writes require live INFO verification of engine names, six tracks
  and the 140..147 engine-param layout, as in Skiff 2.7/2.8. Without it
  Shift cutoff sends nothing; no speculative common parameter writes.
  M32 retains CC74 behaviour, SMK37 knobs remain untouched.
- The mixer continues to control black/Skiff, independently of keyboard
  destination. Shrub has a single shared synth filter (factory CC74), not
  six independent track synths; do not fan six knobs out to it.
- The measured SMC LED protocol confirms binary Note feedback only.
  Calibrate actual hardware before enabling intermediate velocities.
  A positive visual confirmation saves only the tested note, channel and
  velocity levels to /opt/hostpi/shift_led_brightness.json. Then a 2.8 s
  breathing envelope drives the confirmed levels, rate-limited and deduped;
  solid while held. If all nonzero velocities are equally bright, keep
  binary flash; no firmware, private SysEx, or PWM experiments.
- Calibration briefly stops/restarts only hostpi; stop playback first.
  It uses the active service's configured note/channel and writes no SMC
  preset or clock/network configuration. Install also restarts only hostpi.

Sources:
- https://github.com/illuminus5/skiff/blob/v2.7/firmware/src/midi_control.c (MIDI_CC_ENG)
- https://github.com/illuminus5/skiff/blob/v2.7/firmware/src/core.h (P_E0)
- https://github.com/illuminus5/skiff/blob/v2.7/firmware/src/editor.c (ED_INFO, ED_TRACK_PARAM)
- https://github.com/illuminus5/skiff/blob/v2.7/web/EDITOR_PROTOCOL.md
- https://github.com/Davilka/midisuite-linux/blob/main/docs/protocol.md (Button LEDs)
- https://shrub.audio/guide/ (FILTER; MIDI CC table)

Validation: python3 -m unittest discover -s host/tests -v;
python3 -m unittest discover -s control/smk37-ui -v.
Actual USB firmware layout reply, audible cutoff behaviour and brightness
are pending hardware validation.
