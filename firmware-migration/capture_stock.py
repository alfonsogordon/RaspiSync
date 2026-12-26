#!/usr/bin/env python3
"""Read stock SMC configuration, save private backups, export mapping only."""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host' / 'tools'))
import smc_protocol_base as proto


def decode_preset(config, slot):
    if len(config) != proto.BLOCK_SIZE or slot not in (0, 1):
        raise ValueError('Unexpected preset layout')
    raw = config[slot * proto.PRESET_SIZE:(slot + 1) * proto.PRESET_SIZE]
    buttons = []
    for i in range(43):
        r = raw[i*71:(i+1)*71]
        mode, channel, data, off, on, sysex_len = r[:6]
        record = dict(index=i, mode=mode, channel=channel+1, led_note=r[70])
        if mode in (0,1,2,3,5):
            record.update(data=data, off=off, on=on)
        elif mode in (4,6):
            record['sysex_length'] = sysex_len  # never publish payload
        buttons.append(record)
    knobs = []
    for i in range(8):
        mode, curve, channel, cc, lo, hi = raw[3053+i*6:3053+(i+1)*6]
        knobs.append(dict(index=i+1,mode=mode,curve=curve,channel=channel+1,
                          data=cc,minimum=lo,maximum=hi))
    faders = []
    for i in range(8):
        mode, channel, cc, lo, hi = raw[3101+i*5:3101+(i+1)*5]
        faders.append(dict(index=i+1,mode=mode,channel=channel+1,
                            data=cc,minimum=lo,maximum=hi))
    return dict(buttons=buttons,knobs=knobs,faders=faders)


def read_pair(device):
    globals_data = proto.read_large(device,4,128)
    config = proto.read_large(device,5,proto.BLOCK_SIZE)
    if len(globals_data) != 128 or globals_data[0] not in (0,1) or len(config) != proto.BLOCK_SIZE:
        raise RuntimeError('Unexpected stock configuration size or active slot')
    return globals_data, config


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report', type=Path, required=True)
    args=p.parse_args()
    os.umask(0o077)
    proto.mido.set_backend('mido.backends.rtmidi/LINUX_ALSA')
    device=proto.Device()
    try:
        reply=device.transact(0x11,b'')
        version=reply.split(b'\0',1)[0].decode('ascii')
        if not re.fullmatch(r'SMC-Mixer_[0-9]+',version):
            raise RuntimeError('Unrecognized stock mixer name/version; nothing written')
        first=read_pair(device)
        for attempt in range(4):
            second=read_pair(device)
            # The globals block also contains runtime data. Only the active
            # preset selector is required to agree; verify every preset byte.
            if first[0][0] == second[0][0] and first[1] == second[1]:
                break
            print('Read retry',attempt+1,'active slots:',first[0][0]+1,second[0][0]+1,
                  'changed preset offsets:',[i for i,(a,b) in enumerate(zip(first[1],second[1])) if a!=b][:40],
                  flush=True)
            first=second
        else:
            raise RuntimeError('Preset data still differs; leave all controls untouched and retry.')
    finally:
        device.close()
    globals_data, config=second
    root=Path.home()/'.local/share/raspisync/mixer-backups'
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup=root/stamp
    backup.mkdir(mode=0o700)
    (backup/'globals.bin').write_bytes(globals_data)
    (backup/'presets.bin').write_bytes(config)
    report=dict(firmware=version,active_preset=globals_data[0]+1,
                verified_double_read=True,verified_scope='active slot and all preset bytes',**decode_preset(config,globals_data[0]))
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print('Read-only capture complete. Stock configuration backup:',backup)
    print('Mapping-only report:',args.report)
    print('No preset, firmware, service or network settings changed.')


if __name__ == '__main__':
    main()
