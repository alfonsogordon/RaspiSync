#!/usr/bin/env python3
"""Opt-in hardware probe; no RaspiSync services or configuration changed."""
import argparse
import signal
import sys
import time

def run(mido, channel, restore_only=False, ask=input):
    mido.set_backend("mido.backends.rtmidi/LINUX_ALSA")
    matches = [name for name in mido.get_output_names()
               if "smk37" in name.lower().replace("-", "").replace(" ", "")]
    if len(matches) != 1:
        raise RuntimeError("Expected exactly one SMK37 MIDI output; found %d. No MIDI sent." % len(matches))
    print("Target:", matches[0], "| MIDI channel:", channel, flush=True)
    if not restore_only:
        ask("Stop playback, release all keys/pads, disable sustain and enter normal SHRUB mode. "
            "Select Skiff as the keyboard destination. Press Enter to test Local Control Off: ")
    with mido.open_output(matches[0]) as port:
        def send(value):
            port.send(mido.Message("control_change", channel=channel-1, control=122, value=value))
        if restore_only:
            send(127)
            time.sleep(0.1)
            print("Local Control On sent. No firmware support assumed.")
            return
        try:
            send(0)
            ask("CC122=0 sent. Play and release a few notes. Does Skiff play without SHRUB? "
                "Press Enter when finished to send Local Control On: ")
        finally:
            send(127)
            time.sleep(0.1)
            print("CC122=127 sent. Check that normal SHRUB key sound is restored.")
    print("No RaspiSync files, settings or services changed.")

def main():
    import mido
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", type=int, choices=range(1, 17), default=1,
                        help="SMK37 MIDI IN channel (default: 1; stock OMNI accepts channel 1)")
    parser.add_argument("--restore", action="store_true", help="Only send Local Control On")
    args = parser.parse_args()
    if not args.restore and not sys.stdin.isatty():
        parser.error("Run interactively in a terminal.")
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        run(mido, args.channel, args.restore)
    except KeyboardInterrupt:
        print("\nTest interrupted. If sound was not restored, run again with --restore.", file=sys.stderr)
        return 130
    except (RuntimeError, OSError, EOFError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
