#!/usr/bin/env python3
"""Backed-up SMC-Mixer preset 2 -> preset 1 copy and non-destructive LED test.
Use --preview first. --apply changes only preset 1; --restore FILE restores full block.
Does not edit active preset selector or HostPi files. Requires mido and python-rtmidi.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import sys
import time

from smc_protocol_base import Device, read_large, PRESET_SIZE, BLOCK_SIZE

BACKUPS = Path.home() / 'hostpi_smc_backups'


def read_block(dev):
    result = read_large(dev, 5, BLOCK_SIZE)
    if len(result) != BLOCK_SIZE:
        raise RuntimeError('Invalid SMC user block length')
    return result


def save_backup(data, glob):
    BACKUPS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    f = BACKUPS / ('smc_before_preset1_copy_' + stamp + '.bin')
    with f.open('xb') as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    (BACKUPS / ('smc_globals_' + stamp + '.bin')).write_bytes(glob)
    print('Full original 6282-byte backup:', f, flush=True)
    return f


def write_changed(dev, before, target):
    if len(target) != BLOCK_SIZE or len(before) != BLOCK_SIZE:
        raise RuntimeError('Incorrect block size; refusing write')
    # Use only writes within preset 1, never cross boundary.
    for offset in range(0, PRESET_SIZE, 128):
        n = min(128, PRESET_SIZE - offset)
        if before[offset:offset+n] != target[offset:offset+n]:
            dev.write(5, offset, target[offset:offset+n])
            actual = dev.read(5, offset, n)
            if actual != target[offset:offset+n]:
                raise RuntimeError('Verification failed at preset1 offset %s. Restore from backup.' % offset)
    got = read_block(dev)
    if got != target:
        raise RuntimeError('Full readback differs. Configuration NOT committed; see backup.')
    print('RAM readback verified. Committing to SMC flash...',flush=True)
    dev.write(5, 0, b'')
    got = read_block(dev)
    if got != target:
        raise RuntimeError('Post-commit verification failed; keep backup.')
    print('Flash commit succeeded and full readback matched.', flush=True)


def main():
    ap = argparse.ArgumentParser(description='SMC Preset 1 soft-takeover LED trial')
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--preview', action='store_true', help='read only; save current backup and report expected changes')
    mode.add_argument('--apply', action='store_true', help='copy live preset 2 to preset 1, then verify and commit')
    mode.add_argument('--restore', metavar='BACKUP_BIN', help='restore original preset 1 from a full 6282-byte saved backup')
    mode.add_argument('--test-led', action='store_true', help='test pitch bend feedback on Master MIDI; no config write')
    args = ap.parse_args()
    import mido
    mido.set_backend('mido.backends.rtmidi/LINUX_ALSA')
    if args.test_led:
        outputs = [x for x in mido.get_output_names() if 'SMC-Mixer-Master' in x]
        if len(outputs) != 1:
            raise RuntimeError('SMC Master MIDI port expected once; found '+repr(outputs))
        print('LED diagnostic: send pitch-bend values to Master port (does not write configuration).')
        with mido.open_output(outputs[0]) as port:
            # Device's preset 2 fader channel often 0; try channel 0 first.
            for channel in range(8):
                print('Channel %d: low pitch bend for 2 seconds; inspect all 8 indicators' % (channel+1),flush=True)
                port.send(mido.Message('pitchwheel',channel=channel,pitch=-8192))
                time.sleep(2)
                port.send(mido.Message('pitchwheel',channel=channel,pitch=8191))
                print('Channel %d: high pitch bend for 2 seconds' % (channel+1),flush=True)
                time.sleep(2)
        print('LED test complete; no SMC config was altered.')
        return
    d = Device()
    try:
        globals_data = read_large(d, 4, 128)
        if len(globals_data) != 128 or globals_data[0] not in (0,1):
            raise RuntimeError('Unable to validate active preset. Refusing to modify device.')
        print('SMC currently active preset:', globals_data[0]+1,flush=True)
        original=read_block(d)
        backup=save_backup(original,globals_data)
        if args.restore:
            old=Path(args.restore).expanduser().read_bytes()
            if len(old) != BLOCK_SIZE:
                raise RuntimeError('Backup must be exactly 6282 bytes')
            # Restore only Preset 1; leave current Preset 2 unchanged.
            target=old[:PRESET_SIZE]+original[PRESET_SIZE:]
            print('Restore Preset 1 only; Preset 2 stays unchanged.',flush=True)
            write_changed(d,original,target)
            return
        target=original[PRESET_SIZE:]+original[PRESET_SIZE:]
        changed=sum(a != b for a,b in zip(original[:PRESET_SIZE], target[:PRESET_SIZE]))
        print('Preview: copy all 3141 bytes of live Preset 2 into Preset 1; differing bytes:',changed,flush=True)
        print('Preset 2 and global active-preset setting are NEVER written by this test.',flush=True)
        if args.preview:
            print('READ-ONLY finished. To apply: sudo systemctl stop hostpi; python3 smc_preset1_led_trial.py --apply',flush=True)
        else:
            if globals_data[0] != 1:
                raise RuntimeError('Safety: first activate preset 2 on SMC, then run --apply to copy it. Nothing changed.')
            if changed:
                write_changed(d, original, target)
            else:
                print('Preset 1 already matches Preset 2; no write required.')
            print('Now manually switch SMC to PRESET 1, then run --test-led; check if all existing MIDI controls still work.',flush=True)
            print('To undo, run --restore with:',backup,flush=True)
    finally:
        d.close()

if __name__=='__main__':
    try: main()
    except Exception as e:
        print('STOPPED: '+str(e),file=sys.stderr)
        sys.exit(1)
