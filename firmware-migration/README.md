# SMC firmware migration — stage 1, read-only

Goal: isolated native Shift LED breathing with the existing RaspiSync mixer
behaviour intact. Do not install alternative firmware yet.

Upstream candidate: doctorsolberg/better-smc-mixer. Its 0.1.2+ scan code has
a hardware-confirmed 10-level brightness driver; its firmware has two light
channels (lit and unlit), not independent programmable LED brightness.
A custom build must isolate the chosen Shift LED in the scan scheduler,
retain the existing timing/debt accounting and blank phases, preserve
low-battery indication and leave other LEDs unaffected. Host simulation,
device build and hardware validation are separate requirements.

Existing RaspiSync uses the SMC master port, CC58 as momentary logical
Shift, CC30–35 FX/engine cutoff, CC40–47 faders, note feedback and pitch
bend pickup feedback. Stock native Shift is separate from the 43 programmable
button records. Capture the actual logical Shift record and feedback note;
do not assume it is the dedicated physical Shift switch. The new firmware
uses different ports and internal Shift semantics; test all eight faders,
knobs, playback, mute/solo/select/navigation, feedback, reconnect and
keyboard routing with a compatibility preset before replacing stock.

Capture only configurable control mappings, not a raw stock flash image or
pairing data, to GitHub. The capture script reads the stock config twice
using the measured MidiSuite protocol (name/version, block 4, block 5).
Binary configuration backups are local in ~/.local/share/raspisync/mixer-backups.
The report identifies both the firmware version and active mapping.
It accesses only the private MIDI port while the regular service runs.

A full stock memory backup is a separate stage. The upstream browser editor
supports a read-only 512 KB backup before installation. Keep it private.
The install/return path was tested on stock V012/V013; other versions are
not assumed compatible. See:
https://github.com/doctorsolberg/better-smc-mixer/blob/main/docs/user/install.md
https://github.com/doctorsolberg/better-smc-mixer/blob/main/docs/recovery.md
https://github.com/doctorsolberg/better-smc-mixer/blob/main/docs/hwtest.md
https://github.com/Davilka/midisuite-linux/blob/main/docs/protocol.md

No firmware is flashed or built in this stage. The Pi's MIDI clock,
transport, web UI, configuration and hotspot are unchanged.
