#!/usr/bin/env python3
"""Read-only LOCAL discovery on SMK37. No firmware or preset writes.

Wire IDs are interoperability metadata observed in Shrub's public editor:
params.js identifies LOCAL (492), shrub-link.js defines HELLO, GET_PATCH,
WATCH and CHANGED. Only LOCAL records are logged; patch data is discarded.
"""
import argparse
import json
import time
from pathlib import Path

PREFIX = (0x22, 0x24, 0x35)
LOCAL = 492


def u14(data):
    if len(data) < 2:
        raise ValueError("short 14-bit field")
    return data[0] | (data[1] << 7)


def unpack(data):
    result = bytearray()
    for pos in range(0, len(data), 8):
        group = data[pos:pos+8]
        if len(group) < 2:
            raise ValueError("invalid packed fragment")
        result.extend(v | (((group[0] >> i) & 1) << 7)
                      for i, v in enumerate(group[1:]))
    return bytes(result)


def local_values(raw):
    """Extract only records with the known LOCAL ID, never log preset bytes."""
    result = []
    pos = 0
    while pos < len(raw):
        if len(raw) - pos < 2:
            raise ValueError("truncated record header")
        param, size = raw[pos:pos+2]
        pos += 2
        if pos + size > len(raw):
            raise ValueError("truncated record")
        value = raw[pos:pos+size]
        pos += size
        if param == 255:
            if not value:
                continue
            param, value = 255 + value[0], value[1:]
        if param == LOCAL:
            result.append(value.hex())
    return result


class Probe:
    def __init__(self, midi, inp, out):
        self.midi, self.inp, self.out = midi, inp, out
        self.seq = 80
        self.changed = []

    def receive(self, message):
        if message.type != "sysex":
            return None
        data = tuple(message.data)
        if data[:3] != PREFIX or len(data) < 4:
            return None
        if data[3] == 0x40:
            try:
                self.changed.extend(local_values(unpack(data[6:])))
            except ValueError:
                pass
        return data

    def drain(self, seconds=.35):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            for msg in self.inp.iter_pending():
                self.receive(msg)
            time.sleep(.01)

    def request(self, opcode, args=()):
        if opcode not in (0x20, 0x22, 0x27):
            raise ValueError("read-only diagnostic: opcode refused")
        self.seq = (self.seq + 1) & 127
        self.out.send(self.midi.Message("sysex", data=PREFIX + (opcode, self.seq) + tuple(args)))
        until = time.monotonic() + 2.5
        while time.monotonic() < until:
            for msg in self.inp.iter_pending():
                data = self.receive(msg)
                if data and data[3:5] == (opcode + 0x10, self.seq):
                    if len(data) < 6 or data[5] != 0:
                        raise RuntimeError(f"request {opcode:02x} rejected")
                    return data[6:]
            time.sleep(.005)
        raise TimeoutError(f"request {opcode:02x} timed out")

    def patch_local(self):
        for _ in range(3):
            raw = bytearray()
            generation = None
            total = None
            while total is None or len(raw) < total:
                offset = len(raw)
                reply = self.request(0x22, (offset & 127, offset >> 7))
                if len(reply) < 6:
                    raise ValueError("short patch reply")
                expected_total, gen = u14(reply[2:4]), u14(reply[4:6])
                if generation is not None and (generation != gen or total != expected_total):
                    break
                total, generation = expected_total, gen
                chunk = unpack(reply[6:]) if reply[6:] else b""
                if len(raw) + len(chunk) > total or not chunk and len(raw) < total:
                    raise ValueError("invalid patch chunk")
                raw.extend(chunk)
            if total is not None and len(raw) == total:
                return local_values(raw)
        raise RuntimeError("patch changed during every read")

    def sample(self, state):
        self.changed.clear()
        input(f"Set GLOBAL > KEYS > LOCAL = {state} on SMK37, then press Enter: ")
        self.drain()
        record = {"manual": state, "changed": self.changed[:]}
        try:
            record["patch"] = self.patch_local()
        except (ValueError, RuntimeError, TimeoutError) as exc:
            record["read_error"] = str(exc)
        return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    report = {"parameter": LOCAL, "samples": []}
    try:
        import mido
        mido.set_backend("mido.backends.rtmidi/LINUX_ALSA")
        def match(n):
            return "smk37" in n.lower().replace("-", "").replace(" ", "")
        ins = [n for n in mido.get_input_names() if match(n)]
        outs = [n for n in mido.get_output_names() if match(n)]
        if len(ins) != 1 or len(outs) != 1:
            raise RuntimeError(f"Expected exactly one SMK37 input and output; found {ins!r}, {outs!r}")
        report["ports"] = {"in": ins[0], "out": outs[0]}
        with mido.open_input(ins[0]) as inp, mido.open_output(outs[0]) as out:
            probe = Probe(mido, inp, out)
            hello = probe.request(0x20)
            report["protocol"] = u14(hello)
            report["hello"] = bytes(hello).hex()
            watch = False
            try:
                try:
                    probe.request(0x27, (1,))
                    watch = True
                except (ValueError, RuntimeError, TimeoutError) as exc:
                    report["watch_error"] = str(exc)
                report["samples"].append(probe.sample("ON"))
                report["samples"].append(probe.sample("OFF"))
                report["samples"].append(probe.sample("ON"))
            finally:
                if watch:
                    try:
                        probe.request(0x27, (0,))
                    except (RuntimeError, TimeoutError) as exc:
                        report["watch_stop_error"] = str(exc)
    except (Exception, KeyboardInterrupt) as exc:
        report["error"] = str(exc) or type(exc).__name__
    finally:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        args.log.write_text(json.dumps(report, indent=2) + "\n")
        print("Capture saved. Ensure LOCAL is ON before playing Shrub again.")


if __name__ == "__main__":
    main()
