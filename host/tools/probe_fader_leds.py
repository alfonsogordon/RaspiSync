#!/usr/bin/env python3
"""Read-only MIDI feedback probe (does not edit SMC configuration)."""
import mido
import time
mido.set_backend('mido.backends.rtmidi/LINUX_ALSA')
port = next(p for p in mido.get_output_names() if 'SMC-Mixer-Master' in p)
print('SMC fader indicator test; your current preset is 2.', flush=True)
print('Firmware generally only responds to fader Pitch Bend indicators in preset 1.', flush=True)
with mido.open_output(port) as out:
    for ch in range(8):
        out.send(mido.Message('pitchwheel', channel=ch, pitch=-8192))
    time.sleep(4)
    for ch in range(8):
        out.send(mido.Message('pitchwheel', channel=ch, pitch=8191))
    time.sleep(4)
print('Probe finished. No saved configuration was changed.')
