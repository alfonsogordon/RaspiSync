#!/usr/bin/env python3
"""Read-only SMC/Skiff MIDI monitor plus opt-in Skiff remote Play test.
Run while hostpi.service is stopped. No mixer configuration writes.
"""
import argparse
import time
import sys
import mido


def choose(names, fragment):
    matching = [name for name in names if fragment.lower() in name.lower()]
    if len(matching) != 1:
        raise RuntimeError('Expected one %s MIDI port; found %r' % (fragment, matching))
    return matching[0]


def format_msg(msg):
    if msg.type == 'control_change':
        return 'CC %d value %d channel %d' % (msg.control, msg.value, msg.channel + 1)
    if msg.type in ('start', 'stop', 'continue', 'clock', 'songpos'):
        return str(msg)
    if msg.type in ('note_on', 'note_off'):
        return '%s note %d velocity %d channel %d' % (msg.type, msg.note, msg.velocity, msg.channel + 1)
    return str(msg)


def listen(seconds, smc_port, fm_port):
    print('MONITOR ONLY: Press SMC Play, Pause, Stop (if present), then FM-1 Play/Stop.')
    print('Capturing %d seconds; this program sends no MIDI.' % seconds, flush=True)
    with mido.open_input(smc_port) as smc, mido.open_input(fm_port) as fm:
        until = time.monotonic() + seconds
        last_clock = 0.0
        clock_count = 0
        while time.monotonic() < until:
            for label, source in [('SMC', smc), ('FM1', fm)]:
                for msg in source.iter_pending():
                    if msg.type == 'clock':
                        clock_count += 1
                        if time.monotonic() - last_clock > 5:
                            print('%s MIDI clock received (sample)' % label, flush=True)
                            last_clock = time.monotonic()
                        continue
                    if label == 'FM1' and msg.type in ('note_on', 'note_off', 'control_change'):
                        continue  # Ignore ordinary notes to keep transport output readable.
                    print('%-3s %s' % (label, format_msg(msg)), flush=True)
            time.sleep(.003)
        print('Monitoring finished; MIDI clock messages observed:', clock_count)


def pulse(remote_channel, fm_port, fm_in_port):
    print('TEST: Send one Skiff remote PLAY toggle (CC112).')
    print('The FM-1 may start or stop playback. Lower your audio volume first.')
    print('3 second countdown; Ctrl+C cancels.', flush=True)
    time.sleep(3)
    with mido.open_output(fm_port) as out, mido.open_input(fm_in_port) as inp:
        for val in (127, 0):
            out.send(mido.Message('control_change', channel=remote_channel - 1, control=112, value=val))
            time.sleep(.04)
        print('Sent CC112 values 127 then 0 on MIDI channel %d.' % remote_channel, flush=True)
        print('Watch FM-1 screen/playback. Listening for 5 seconds...', flush=True)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            for msg in inp.iter_pending():
                if msg.type in ('start', 'stop', 'continue'):
                    print('FM1:', format_msg(msg), flush=True)
            time.sleep(.005)
    print('Finished. No further transport messages sent.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--listen', action='store_true', help='Read incoming SMC and FM-1 MIDI only (default)')
    p.add_argument('--pulse', action='store_true', help='Send one Skiff remote CC112 Play toggle')
    p.add_argument('--seconds', type=int, default=30)
    p.add_argument('--channel', type=int, default=15, help='Skiff remote MIDI channel (1-16); default 15')
    args = p.parse_args()
    if not 1 <= args.channel <= 16 or not 1 <= args.seconds <= 300:
        p.error('Channel must be 1-16 and duration 1-300 seconds')
    if args.pulse and args.listen:
        p.error('Choose --pulse or --listen, not both')
    mido.set_backend('mido.backends.rtmidi/LINUX_ALSA')
    if args.pulse:
        fm_out = choose(mido.get_output_names(), 'Felucca MIDI')
        fm_in = choose(mido.get_input_names(), 'Felucca MIDI')
        pulse(args.channel, fm_out, fm_in)
    else:
        smc_in = choose(mido.get_input_names(), 'SINCO SMC-Mixer-Master')
        fm_in = choose(mido.get_input_names(), 'Felucca MIDI')
        listen(args.seconds, smc_in, fm_in)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nCancelled; no further commands sent.')
    except Exception as error:
        print('ERROR:', error, file=sys.stderr)
        raise SystemExit(1)
