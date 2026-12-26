#!/usr/bin/env python3
"""Observe known Note On feedback velocities on the actual Shift LED.

Run as root while playback is stopped. Temporarily pauses only HostPi,
uses the active feedback note/channel, and restores the service even on error.
No mixer preset, firmware, clock configuration or other LED is edited.
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def systemctl(*args):
    return subprocess.check_output(['systemctl', *args], text=True).strip()


def main():
    if os.geteuid() != 0:
        raise SystemExit('Run with sudo.')
    pid = int(systemctl('show', '-p', 'MainPID', '--value', 'hostpi.service'))
    if not pid or systemctl('is-active', 'hostpi.service') != 'active':
        raise SystemExit('HostPi must be running before calibration.')
    # Respect the running service settings, including EnvironmentFile overrides.
    for item in Path('/proc/%d/environ' % pid).read_bytes().split(b'\0'):
        key, sep, value = item.partition(b'=')
        if sep and key.startswith(b'HOSTPI_'):
            os.environ[key.decode()] = value.decode()
    spec = importlib.util.spec_from_file_location('installed_hostpi', '/opt/hostpi/hostpi.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    if not host.LED_ENABLED:
        raise SystemExit('HostPi LED feedback is disabled.')
    profile = host.Bridge.load_led_profile(None)
    note = profile.get('shift', 86 if 86 not in profile.values() else None)
    if note is None:
        raise SystemExit('No unique Shift LED mapping.')
    channel = host.LED_CHANNEL
    host.mido.set_backend('mido.backends.rtmidi/LINUX_ALSA')
    ports = [n for n in host.mido.get_output_names() if 'SINCO SMC-Mixer-Master' in n]
    if len(ports) != 1:
        raise SystemExit('Expected exactly one SMC-Mixer-Master output.')
    print('Stop playback first. Watch ONLY the Shift LED. This pauses HostPi briefly.')
    if input('Press Enter to test or type cancel: ').strip():
        return
    marker = Path(host.SHIFT_LED_CALIBRATION)
    systemctl('stop', 'hostpi.service')
    try:
        with host.mido.open_output(ports[0]) as port:
            def led(v):
                port.send(host.mido.Message('note_on', note=note, channel=channel, velocity=v))
            try:
                for v in host.SHIFT_LED_LEVELS + host.SHIFT_LED_LEVELS[-2::-1]:
                    print('Shift test velocity:', v, flush=True)
                    led(v)
                    time.sleep(0.75)
            finally:
                led(0)
        answer = input('Did ALL nonzero steps visibly change brightness, not just turn on? Type YES to enable breathing: ')
        if answer.strip() == 'YES':
            fd, tmp = tempfile.mkstemp(dir=marker.parent, prefix='.shift-led-')
            try:
                with os.fdopen(fd, 'w') as f:
                    json.dump(dict(note=note, channel=channel, levels=list(host.SHIFT_LED_LEVELS)), f)
                os.chmod(tmp, 0o644)
                os.replace(tmp, marker)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            print('Calibrated brightness confirmed; breathing enabled.')
        else:
            marker.unlink(missing_ok=True)
            print('Brightness not confirmed. Retaining binary feedback.')
    finally:
        systemctl('start', 'hostpi.service')
        print('HostPi restarted.')


if __name__ == '__main__':
    main()
