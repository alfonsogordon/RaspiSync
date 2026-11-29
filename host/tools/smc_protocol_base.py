#!/usr/bin/env python3
"""One-time SMC-Mixer LED provisioning using documented MidiSuite protocol.
Default is READ ONLY. --apply writes only button LED settings in the active preset,
after making full binary backups, and verifies by reading back. Does not switch slots.
Hardware untested; a protocol error aborts without attempting a blind write.
"""
import argparse, datetime, json, os, sys, time
from pathlib import Path
import mido

HEADER = b'\x00\x59'
N_BUTTONS = 43
PRESET_SIZE = 3141
BLOCK_SIZE = 6282



def pack128(raw):
    out = bytearray()
    acc = 0
    bits = 0
    for byte in raw:
        acc |= byte << bits
        bits += 8
        while bits >= 7:
            out.append(acc & 0x7f)
            acc >>= 7
            bits -= 7
    out.append(acc & 0x7f)
    return bytes(out)


def unpack128(raw):
    out = bytearray()
    acc = 0
    bits = 0
    for byte in raw:
        acc |= byte << bits
        bits += 7
        while bits >= 8:
            out.append(acc & 0xff)
            acc >>= 8
            bits -= 8
    return bytes(out)


def pkt(op, payload):
    raw = bytearray(HEADER + bytes([op]) + len(payload).to_bytes(3, 'little') + payload)
    raw.append((~sum(payload)) & 255)
    return pack128(raw)


def decoded(data):
    raw = unpack128(bytes(data))
    if len(raw) < 7 or raw[:2] != HEADER:
        raise RuntimeError('Unexpected SMC reply signature')
    n = int.from_bytes(raw[3:6], 'little')
    if len(raw) < 7+n or raw[6+n] != ((~sum(raw[6:6+n])) & 255):
        raise RuntimeError('SMC reply checksum or length invalid')
    return raw[2], raw[6:6+n]


class Device:
    def __init__(self):
        inputs = [x for x in mido.get_input_names() if 'SINCO SMC-Mixer-Private' in x]
        outputs = [x for x in mido.get_output_names() if 'SINCO SMC-Mixer-Private' in x]
        if len(inputs) != 1 or len(outputs) != 1:
            raise RuntimeError('Expected one SMC-Mixer-Private input and output; found %s / %s' % (inputs, outputs))
        self.i = mido.open_input(inputs[0]); self.o = mido.open_output(outputs[0])

    def close(self):
        self.o.close(); self.i.close()

    def transact(self, op, payload, timeout=2):
        for _ in self.i.iter_pending(): pass
        self.o.send(mido.Message('sysex', data=pkt(op,payload)))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for msg in self.i.iter_pending():
                if msg.type != 'sysex': continue
                k, data = decoded(msg.data)
                if k == 0x00 and op == 0x22: return data
                if k == op: return data
            time.sleep(.006)
        raise TimeoutError('SMC-Mixer did not acknowledge request 0x%02x' % op)

    def read(self, block, offset, length):
        data = self.transact(0x23, bytes([block])+offset.to_bytes(4,'little')+length.to_bytes(3,'little'))
        if len(data) != length+8 or data[:8] != bytes([block])+offset.to_bytes(4,'little')+length.to_bytes(3,'little'):
            raise RuntimeError('Unexpected block read response at offset %d' % offset)
        return data[8:]

    def write(self, block, offset, data):
        self.transact(0x22, bytes([block])+offset.to_bytes(4,'little')+len(data).to_bytes(3,'little')+data)


def read_large(d, block, length):
    return b''.join(d.read(block, i, min(256,length-i)) for i in range(0,length,256))


def get_cc_record(rec):
    # CC momentary / toggle / single; note and SysEx types are not remapped.
    return rec[2] if rec[0] in (0,1,2) else None


def plan_patch(config, slot):
    start = slot * PRESET_SIZE
    patched = bytearray(config)
    notes = {}
    controls = {}
    # The first 32 records are channel strips; last 11 transport/navigation.
    # Identify meaningful controls by actual stored CC values, NEVER solely by
    # record position. Unknown button names are kept as generic indices.
    for n in range(N_BUTTONS):
        off = start + 71*n
        rec = config[off:off+71]
        cc = get_cc_record(rec)
        key = 'button_%02d' % n
        if cc is not None and 20 <= cc <= 27:
            key = 'mute%d' % (cc-19)
        elif cc == 52: key = 'play'
        elif cc == 53: key = 'pause'
        # Unique note for every button, independent of its CC assignment.
        note = 48+n
        patched[off+70] = note
        notes[key] = note
        # Expose unknown original CC assignments as raw metadata, not
        # unverified solo/record/selection actions.
        if cc is not None:
            controls[str(cc)] = key
    return bytes(patched), notes, controls


def main():
    a=argparse.ArgumentParser()
    a.add_argument('--apply', action='store_true', help='write active slot after backup and verification')
    a.add_argument('--out', default=str(Path.home()/'hostpi_smc_backups'))
    args=a.parse_args()
    mido.set_backend('mido.backends.rtmidi/LINUX_ALSA')
    out=Path(args.out); out.mkdir(exist_ok=True, parents=True)
    d=Device()
    try:
        globals_data = read_large(d,4,128)
        slot=globals_data[0]
        if slot not in (0,1): raise RuntimeError('Unknown active preset: %d (no changes made)' % slot)
        original=read_large(d,5,BLOCK_SIZE)
        stamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        backup=out/('smc_original_'+stamp+'.bin')
        backup.write_bytes(original)
        (out/('smc_globals_'+stamp+'.bin')).write_bytes(globals_data)
        modified, notes, controls = plan_patch(original,slot)
        (out/('smc_led_candidate_'+stamp+'.bin')).write_bytes(modified)
        (out/'led_profile.json').write_text(json.dumps({'notes':notes},indent=2)+'\n')
        (out/'control_map.json').write_text(json.dumps({'controls':controls},indent=2)+'\n')
        changes=sum(x!=y for x,y in zip(original,modified))
        print('Active slot:',slot+1,'| backed up:',backup,'| LED bytes to change:',changes, flush=True)
        print('Knobs, faders, outgoing button CCs and the other preset are unchanged.')
        if not args.apply:
            print('READ-ONLY preview completed. Use --apply for backed-up write to active slot.')
            return
        if changes == 0:
            print('LED assignments already match.')
            return
        # Contiguous writes over the active preset's tiny LED fields only.
        for n in range(N_BUTTONS):
            off=slot*PRESET_SIZE+n*71+70
            if original[off] != modified[off]:
                d.write(5, off, modified[off:off+1])
                if d.read(5,off,1) != modified[off:off+1]:
                    raise RuntimeError('LED byte verification failed at %d; backup retained' % off)
        # Commit config to flash only after every byte matches.
        d.write(5,0,b'')
        check=read_large(d,5,BLOCK_SIZE)
        if check != modified:
            raise RuntimeError('Final full-block verification failed. Backup retained: '+str(backup))
        print('ALL 43 LED feedback assignments written and verified. Backup:',backup)
        print('HostPi LED profile:', out/'led_profile.json')
    finally:
        d.close()

if __name__=='__main__':
    try: main()
    except Exception as exc:
        print('STOPPED:', exc, file=sys.stderr)
        sys.exit(1)
