# RaspiSync dedicated mixer firmware — source candidate, NOT a flash image

Base: [better-smc-mixer v0.1.3](https://github.com/doctorsolberg/better-smc-mixer/tree/900317486146683e0e75f813813b66872169d532) (MIT). Apply the accompanying unified diff to that exact source revision. Ordinary core builds retain their stock upstream behavior. The device application must be built with `RASPISYNC_COMPAT=1` in its make invocation, and the accompanying preset must be loaded with the upstream editor after installing the custom build. The preset is generated from the verified stock MIDI map; it does not contain the user's private stock flash dump or exported settings. Do not install the preset alone on stock firmware or unpatched Better SMC.

## Changes

* Dedicated Shift emits channel 1 CC58 127/0; former bankRight assignment is disabled. Hold mode, identical normal and Shift knob assignments. Pi still performs FX vs synth cutoff selection and pickup. Global brightness must be 10 for full held light.
* Local Shift breathing uses an independent gamma-shaped, nonzero-minimum brightness envelope (approximately 2.88 s); held Shift uses the regular lit level. No MIDI brightness traffic. Uses the upstream scan pulse scheduler with an extra brightness channel, not a new timer.
* USB channel 1 notes 48–90 drive button LEDs independently of the CC map; note 86 is ignored (old Shift). USB channel 1–8 pitch bend supplies fader reference positions, mismatch >128 raw units blinks the corresponding encoder indicator. This threshold and blink cadence are a candidate approximation of stock behavior, not hardware verified.
* The Pi recognizes the candidate performance port only if `HOSTPI_CUSTOM_MIXER=1` is explicitly set; default stock detection remains, and the candidate config port is excluded. ALSA name matching is provisional until the physical USB device enumeration is captured. Pi suppresses its own Shift light messages for the candidate only.
* No changes to display/theme code, MIDI clock, transport implementation, hotspot configuration, or keyboard mapping.

## Validation completed on host

Upstream input tests with 25 and 50 us scan steps, including new simulated Shift brightness, held light and neighboring LED checks; upstream core tests with compatibility disabled; dedicated compatibility core test with `RASPISYNC_COMPAT=1`; upstream configuration codec load and encode; Pi unit tests. The custom firmware has NOT been device-compiled, profiled on the target, flashed, or hardware tested. No binary is supplied. Need full pinned source, matching supported JieLi toolchain and upstream device build procedure before flashing. Check upstream build/size/RAM path and ISR timing requirements in full; host tests do not establish device safety.

## Next (only after a validated build is available)

1. Retain the private verified 512 KiB stock backup and config export locally. Do not publish either. Verify restore procedure for this hardware/revision.
2. Prepare a reproducible custom image using the exact upstream revision and supported build environment. Verify artifact size, layout, device target, build flags and checksums; review the upstream installation and recovery guidance.
3. First hardware test with mixer isolated from Pi/synths: boot, editor access, all controls, Shift press/release and breathing, USB enumeration. Configure the generated preset only for this specific custom build.
4. Test Pi with explicit opt-in and the confirmed performance MIDI port. Observe FX, cutoff and pickup, each feedback LED, clock and transport. Pi upgrade should back up the installed files and service overrides and restore them on rollback. Restore the private stock backup via validated upstream method if hardware tests fail. No installation is authorized by this document.
