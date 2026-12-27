# Skiff v2.7: stopped transport / arpeggiator
 
Verified against upstream:
- [seq.c:1995](https://github.com/illuminus5/skiff/blob/v2.7/firmware/src/seq.c#L1995-L2012): external-clock sample advancement returns zero while stopped.
- [seq.c:2128](https://github.com/illuminus5/skiff/blob/v2.7/firmware/src/seq.c#L2127-L2132): arpeggiator and beat phase both consume that advancement.
- [seq.c:1345](https://github.com/illuminus5/skiff/blob/v2.7/firmware/src/seq.c#L1345-L1348): external Stop also ends the sounding arp note.
- [seq.c:2020](https://github.com/illuminus5/skiff/blob/v2.7/firmware/src/seq.c#L2017-L2025): changing clock source stops transport and clears the external clock state.
- [EDITOR_PROTOCOL.md](https://github.com/illuminus5/skiff/blob/v2.7/web/EDITOR_PROTOCOL.md#menu-settings-72-73-104): editor can change menu values; the MIDI clock section explicitly documents that changing clock source stops transport.
 
HostPi already sends MIDI clock continually including during stopped transport. Additional F8 ticks cannot make Skiff's stopped external arp advance. Sending Start/Continue would start the sequencer, contrary to the requirement. A host-synthesized arp could only replace external-keyboard notes, does not fix the native physical keys, and may double-trigger the native arp; not implemented. Automatic switching INT/USB is not safe with current local Play and global transport architecture: Skiff stops on switching and local Play may already have run on INT before Pi learns of it. We deliberately do not modify clock or transport or send automatic mode writes.
 
Manual no-flash isolation trial (not a synchronized fix):
1. Stop both sequencers with the usual Pi/mixer transport.
2. On Skiff, set MENU > CLOCK from USB to INT and manually match the Pi BPM. Test arp with Skiff keys and SMK37. This is free-running, not phase-locked.
3. Restore CLOCK USB before pressing Play on either unit. Confirm normal clock/transport again.
 
For native live arp while stopped, continuously locked to the Pi, recommend upstream Skiff support to advance arp independently of song.playing without advancing sequencer. No firmware or host changes made for this investigation.
