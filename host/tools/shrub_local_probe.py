#!/usr/bin/env python3
"""LOCAL discovery and explicitly requested single-setting test on SMK37.
No firmware or preset writes.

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


def local_write_args(on):
    # Hardware capture confirmed this setting is a four-byte LE value,
    # 0 for OFF and 100 for ON; 492 uses the extended record header.
    # One record only; SET_PARAMS flags zero (no reset, no hold).
    return (0, 5, 127, 5, 109, 100 if on else 0, 0, 0, 0)


class Probe:
    def __init__(self, midi, inp, out, allow_local_write=False):
        self.midi, self.inp, self.out = midi, inp, out
        self.seq = 80
        self.changed = []
        self.allow_local_write = allow_local_write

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
            if not (opcode == 0x23 and self.allow_local_write and
                    tuple(args) in (local_write_args(False), local_write_args(True))):
                raise ValueError("diagnostic: opcode or payload refused")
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

    def write_sample(self, on):
        self.changed.clear()
        state = "ON" if on else "OFF"
        result = {"requested": state}
        try:
            reply = self.request(0x23, local_write_args(on))
            result["ack"] = True
            result["generation"] = u14(reply)
        except (ValueError, RuntimeError, TimeoutError) as exc:
            result["ack"] = False
            result["error"] = str(exc)
        self.drain()
        result["changed"] = self.changed[:]
        answer = input(f"LOCAL should now be {state}. Is the setting actually {state} on the screen? [y/n]: ")
        result["screen_confirmed"] = answer.strip().lower() in ("y", "yes")
        return result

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
    parser.add_argument("--write-test", action="store_true", help="test only verified LOCAL values")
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
            probe = Probe(mido, inp, out, allow_local_write=args.write_test)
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
                if args.write_test:
                    if report["protocol"] != 8 or b"V2.74" not in bytes(hello):
                        raise RuntimeError("Different firmware/protocol from the captured V2.74; no writes")
                    input("Open GLOBAL > KEYS > LOCAL, set it ON manually, and press Enter for the test: ")
                    try:
                        result = probe.write_sample(False)
                        report["samples"].append(result)
                    finally:
                        # Even if OFF times out or the prompt is interrupted,
                        # attempt ON restore. Operator checks it after the test.
                        try:
                            result = probe.write_sample(True)
                            report["samples"].append(result)
                        except (Exception, KeyboardInterrupt) as exc:
                            report["restore_error"] = str(exc) or type(exc).__name__
                else:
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
