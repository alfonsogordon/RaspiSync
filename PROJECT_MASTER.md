# RaspiSync — master specification
Updated 2026-11-29. Formerly HostPi. This is the shared reference for all development chats. Update after each verified change; distinguish tested, planned and unknown.

## Goal
Standalone Raspberry Pi MIDI host, router, controller mapper and clock/sync hub. Standards-first, plug-and-play USB MIDI, no computer or internet required during performance. Device-specific extensions only where needed. Small enclosure with display, clickable encoder and two 3.5 mm sync sockets. Offline Wi-Fi AP configuration web app. Preserve existing working functionality.

## Hardware inventory
- Raspberry Pi 3: current target; Pi Zero W also available.
- Raspberry Pi Pico: proposed dedicated analogue clock timing.
- Existing FM-1 running Skiff (USB name Felucca), SMC-Mixer, NI Komplete Kontrol M32.
- Incoming second FM-1 and believed SMK-37 Pro Elite; exact model, firmware and delivery status to confirm.
- Display: 1.28-inch round GC9A01 IPS, 240x240 SPI; actual board pinout to confirm.
- Short-shaft EC11 encoder, two 3.5 mm sockets (stereo wired mono if suitable), resistor assortment and breadboard were discussed for purchase; exact order contents not verified.
- Custom enclosure to be printed. Check powered USB hub requirements for five devices.
- External gear includes LM Drum (existing master clock), Crave, Wirehead Basilisk and Freq FM.
- Validate voltage, polarity, grounding and input/output protection before connecting analogue sync; do not assume resistor-only circuit is safe for every device.

## Part 1 — Host
Existing deployment /opt/hostpi, hostpi.service, historical v0.9 baseline; recovered v2.1 patch is in host/legacy/hostpi_v21_onepaste.py, but installed revision is unverified. Actual installed revision and source files need export from Pi. Do not replace with reconstructed code.
Last observed ALSA ports: Felucca 24:0, M32 28:0, SMC Private 32:0, Master 32:1; dynamic numbers must not be hardcoded. M32 HID encoder tilt/press observed on hidraw0.
Skiff tracks channels 1–6; remote channel 15; keyboard auto channel 16.
SMC mappings:
- Faders 1–6 CC40–45 track levels; fader 7 CC46 reserved master DJ filter; fader 8 CC47 master.
- Mute CC20–25; solo CC70–75; select CC76–81.
- FX knobs CC30–35; play CC52; pause CC53; record CC54.
Faders worked after mixer mode change. Keyboard per-track routing previously worked after Auto Channel configuration. Verify current state, FX, select, transport, mute/solo and LEDs. LED latching and solo unresolved in prior testing. SMC provisioning v10 SysEx 0x22/0x23 timed out waiting for 0x23 acknowledgement; no confirmed backup in smc_backups. Do not blindly write presets.
Desired LED feedback: selected track, mute/solo latch, activity where supported. Master fader 7: LPF normally, HPF with Shift, superseding earlier bipolar master proposal; track knobs use bipolar filters with Shift, subject to firmware support.
Future: two independently identified FM-1s, mixer banks/splits/custom routing, soft takeover, independent or selected keyboard destinations, SMK-37 support. USB hotplug, stable identity (serial or physical port fallback), MIDI learn, CC/note/channel remapping, filtering, merging, scaling, inversion, toggle/momentary, relative encoders, splits/layers, transpose, panic, MIDI monitor, feedback, macros. Standard MIDI first; HID/SysEx only as necessary. Bluetooth/network MIDI optional later.

## Verified observations and outstanding diagnostics
- Skiff SysEx command 27 volume snapshot readback previously returned track levels 122, 66, 83, 107, 127, 70.
- SMC Preset 1 responds to Pitch Bend and custom LED commands in manual tests; automatic mismatch LED feedback is not working/verified.
- Recovered v2.1 patch depends on v1.9/v2.0 router and smc_protocol_base.py; recover actual installed files before applying anything.
- Start with one read-only diagnostic, then consolidated changes with backups and rollback. Test feedback and soft takeover in both directions, including FM-1-side volume and pattern changes.
- SMC arrows: left previous pattern, right next pattern; up/down unassigned pending decision. All four individually assignable in web app.
- Hardware expansion remains unwired; Pico UART proposed, EC11 and stereo sync sockets planned.
- Display menu includes clock source/settings, sync I/O, MIDI routing, glow colour/intensity, brightness, timeout and Wi-Fi AP; settings shared with web app.

## Part 2 — Sync
Independent operation without instruments or UI. Internal master clock, external follower, repeater, jitter regeneration, MIDI/analogue conversion both ways, divider/multiplier, transport start/stop/continue, tap tempo, clock monitoring. MIDI clock 24 PPQN; configurable analogue PPQN, pulse width/polarity; per-destination enable and timing offset, optional continuous clock, source loss/fallback and auto-switch policies, loop prevention, Song Position Pointer where supported. Pico handles precise analogue timing; Pi handles USB MIDI. Pi-Pico link (UART proposed) and electrical design not final. LM Drum can remain master or RaspiSync can take over.

## Part 3 — Control
Offline password-protected Wi-Fi AP (proposed SSID RaspiSync, IP 192.168.4.1), mobile-friendly web app for device discovery/nicknames, routing, MIDI learn, mappings, tempo, transport, clock source/destinations, monitor, profiles, backup/restore and diagnostics. Physical main screen: large BPM only on black, beat-synchronised inward edge glow while running; configurable glow colour/intensity. Rotate adjusts internal BPM, press enters menu/selects, hold returns home. Web emulator shares navigation and display logic. Persistent settings; operation continues without phone. JSON profile import/export; local configuration separate from software updates. Final enclosure and reliability testing.

## Development and release workflow
One repository, three modules host/, sync/, control/; hardware/, docs/, scripts/, tests/. Main stable; dev and short-lived feature branches proposed. Host and Sync can progress independently; define shared interfaces early. Control integrates both. GitHub Actions tests and Pico build planned. Use issues/milestones for three parts. Keep master file updated.
First export actual Pi source and service configuration, inspect for credentials/private data before committing (repository currently public). Preserve /opt/hostpi and service until tested migration. Pi can clone/pull public repo when online; offline performance remains unaffected. Future explicit update script should fetch a selected tested release, stage and validate, back up code/config, restart service only after validation, and roll back on failure. Never auto-update during performance. No live Pi access from this chat.
## Next steps
1. Export and review current Pi files; commit baseline.
2. Verify current MIDI behavior and resolve outstanding mixer/keyboard issues.
3. Build universal mapping/device engine; test second FM-1 and SMK-37.
4. After mixer and keyboard are working, build AP web app and circular display emulator.
5. Develop independent sync engine, verify physical hardware, integrate and test complete system.
## Next session — master checklist
- [ ] Export Pi files, verify installed version, commit baseline, establish backup/rollback updates.
- [ ] SMC: fader mismatch LEDs, live volume feedback, soft takeover, mute/solo/select LEDs, transport and pattern switching via arrows.
- [ ] SMC knobs 1–6: track FX normally, Shift layer per-track bipolar DJ filters. Fader 7: master LPF normally, HPF with Shift; fader 8 master volume. Independent soft takeover across layers.
- [ ] M32: verify keyboard routing and transport. Encoder tilt up/down navigates FM-1 menu items, left/right changes pages, rotation edits selected value, centre press selects/confirms (proposed).
- [ ] M32 eight knobs follow selected FM-1 synth track. Proposed defaults: cutoff, resonance, attack, decay, sustain, release, LFO rate, LFO depth. Avoid parameter jumps; optional additional banks.
- [ ] Verify Skiff remote navigation/filter/synth commands and controller Shift/HID events before implementation.
- [ ] Only after mixer and keyboard work: offline AP web app, device list, MIDI monitor/learn, configurable assignments including Shift layers, persistent profiles.
- [ ] Circular display emulator with virtual encoder, minimal BPM screen and configurable beat glow; physical wiring and Pico sync later.

## Historical context
Earlier FM-1 firmware experiments included Sloop/BT (crash), Optimist/SMC (flash failure), RemoteFM1 v0.3.6 (BT MIDI), ChoralRootFM1 (drums only); Skiff used for recovery/current integration. GrooveScape firmware ideas (ambient pad, lead arp/latch, bass, drums) are separate from RaspiSync host scope.
