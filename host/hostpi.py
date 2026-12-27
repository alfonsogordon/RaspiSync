#!/usr/bin/env python3
"""HostPi v2.2-test - NI M32 + SMC-Mixer -> Skiff FM-1 USB MIDI bridge.

M32 or SMK37 keys: selected track or channel 16 (AUTO CHANNEL) by default.
SMC faders: 1-6 levels, 7 optional FX-layer filter, 8 software master.
SMC CC20-25: track mute toggles. CC30-35: per-track FX sends.
SMC channel-strip activity LEDs: MIDI note feedback from Skiff NOTES OUT ALL.
M32 HID encoder: rotate SELECT, LR ALGORITHM, UD PRESETS, push SEL.

Needs mido, python-rtmidi and ALSA USB MIDI. This script never changes firmware.
"""
import glob
import math
import json
import os
from pathlib import Path
import tempfile
import select
import signal
import time
import threading
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import mido
import socket

DISPLAY_SOCKET = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
DISPLAY_SOCKET.setblocking(False)
def display_event(*args):
    try:
        DISPLAY_SOCKET.sendto(json.dumps(args).encode(), ('127.0.0.1', 18426))
    except OSError:
        pass

RUN = True
KB_CHANNEL = int(os.getenv('HOSTPI_KB_CHANNEL', '16'))  # 1-16, 0 unchanged
MIXER_ENABLED = os.getenv('HOSTPI_MIXER_ENABLE', '1') == '1'
MASTER_ENABLED = os.getenv('HOSTPI_MASTER_ENABLE', '1') == '1'
HID_ENABLED = os.getenv('HOSTPI_HID_ENABLE', '1') == '1'
NAV_ENABLED = os.getenv('HOSTPI_NAV_ENABLE', '1') == '1'
MUTES_ENABLED = os.getenv('HOSTPI_MUTES_ENABLE', '1') == '1'
TRANSPORT_ENABLED = os.getenv('HOSTPI_TRANSPORT_ENABLE', '1') == '1'
SOLO_ENABLED = os.getenv('HOSTPI_SOLO_ENABLE', '1') == '1'
SELECT_ENABLED = os.getenv('HOSTPI_SELECT_ENABLE', '1') == '1'
FILTER_ENABLED = os.getenv('HOSTPI_FILTER_ENABLE', '0') == '1'
BUTTON_MAP_FILE = os.getenv('HOSTPI_BUTTON_MAP', '/opt/hostpi/button_map.json')
LEVELS_FILE = os.getenv('HOSTPI_LEVELS_FILE', '/opt/hostpi/fader_levels.json')
SCREEN_NAV_ENABLED = os.getenv('HOSTPI_SCREEN_NAV_ENABLE', '1') == '1'  # absolute Skiff TRACK cmd (27)
EXTRA_MUTES_ENABLED = os.getenv('HOSTPI_EXTRA_MUTES_ENABLE', '0') == '1'
VERBOSE = os.getenv('HOSTPI_VERBOSE', '1') == '1'
REMOTE_CHANNEL = int(os.getenv('HOSTPI_REMOTE_CHANNEL', '15'))
RETRY_SECONDS = 2
SKIFF_LIVE_READ = os.getenv('HOSTPI_SKIFF_LIVE_READ', '1') == '1'
FADER_SOFT_TAKEOVER = os.getenv('HOSTPI_FADER_SOFT_TAKEOVER', '1') == '1'
FX_CC = int(os.getenv('HOSTPI_FX_CC', '91'))  # 91 reverb, 93 chorus, 94 delay
FX_ZERO_ON_CONNECT = os.getenv('HOSTPI_FX_ZERO_ON_CONNECT', '1') == '1'  # explicitly clear send to avoid preset reverb
RELEASE_HELD_ON_SELECT = os.getenv('HOSTPI_RELEASE_HELD_ON_SELECT', '1') == '1'
ACTIVITY_ENABLED = os.getenv('HOSTPI_ACTIVITY_ENABLE', '1') == '1'
LED_ENABLED = os.getenv('HOSTPI_LED_ENABLE', '1') == '1'  # send feedback automatically; SMC must accept notes
LED_ACTIVITY_BASE = int(os.getenv('HOSTPI_LED_ACTIVITY_BASE', '100'))
LED_MUTE_BASE = int(os.getenv('HOSTPI_LED_MUTE_BASE', '110'))
LED_CHANNEL = int(os.getenv('HOSTPI_LED_CHANNEL', '1')) - 1
LED_MIN_MS = int(os.getenv('HOSTPI_LED_MIN_MS', '120'))
LED_PROFILE = os.getenv('HOSTPI_LED_PROFILE', '/opt/hostpi/led_profile.json')
CUSTOM_MIXER_ENABLED = os.getenv('HOSTPI_CUSTOM_MIXER', '0') == '1'
SHIFT_LED_CALIBRATION = '/opt/hostpi/shift_led_brightness.json'
SHIFT_LED_LEVELS = (0, 16, 32, 48, 64, 80, 96, 112, 127)
# Optional visual activity overlay on the SELECT buttons, not the fader indicators.
ACTIVITY_BUTTONS = False  # Exclusive Select LEDs: never flash for note activity
# Hardware fader indicators only operate in Preset 1 and mean pickup mismatch.
PICKUP_FEEDBACK = os.getenv('HOSTPI_PICKUP_FEEDBACK', '0') == '1'
# Optional manual pickup targets, 8 integers (0..127), supplied by the operator.
# These are NOT read from Skiff; do not mistake them for actual FM-1 feedback.
PICKUP_TARGETS_FILE = os.getenv('HOSTPI_PICKUP_TARGETS_FILE', '/opt/hostpi/pickup_targets.json')
PICKUP_CHANNELS = [int(v) - 1 for v in os.getenv('HOSTPI_PICKUP_CHANNELS', '1,2,3,4,5,6,7,8').split(',')]
if len(PICKUP_CHANNELS) != 8 or any(c not in range(16) for c in PICKUP_CHANNELS) or len(set(PICKUP_CHANNELS)) != 8:
    raise ValueError('HOSTPI_PICKUP_CHANNELS needs 8 unique MIDI channels (1-16)')

if FX_CC not in (91, 93, 94):
    raise ValueError('HOSTPI_FX_CC must be 91, 93 or 94')
if not 0 <= LED_CHANNEL < 16 or not 0 <= LED_ACTIVITY_BASE <= 122 or not 0 <= LED_MUTE_BASE <= 122:
    raise ValueError('LED MIDI channel or note range invalid')

if KB_CHANNEL not in range(17) or REMOTE_CHANNEL not in range(1, 17):
    raise ValueError('Keyboard channel must be 0-16, remote channel 1-16')


def stop(_sig, _frame):
    global RUN
    RUN = False


def log(*parts):
    print(*parts, flush=True)


def choose(names, fragment):
    matches = [n for n in names if fragment.lower() in n.lower()]
    if len(matches) != 1:
        raise RuntimeError('Expected one %s port; found: %r' % (fragment, matches))
    return matches[0]


def keyboard_kind(name):
    normalized = name.lower().replace('-', '').replace(' ', '')
    if 'smk37' in normalized:
        return 'smk37'
    if 'kompletekontrolm32' in normalized:
        return 'm32'
    return None


def keyboard_matches(names):
    # Keep an already-open keyboard until unplugged; prefer SMK37 on a fresh scan.
    smk = [name for name in names if keyboard_kind(name) == 'smk37']
    return smk or [name for name in names if keyboard_kind(name) == 'm32']


def custom_mixer_port(name):
    # Better SMC exposes a performance MIDI port and a separate config port.
    # Explicit opt-in is mandatory because its unpatched firmware is incompatible.
    n = name.lower().strip()
    return n == 'smc-mixer' or (
        n.startswith(('smc-mixer:smc-mixer midi 1 ', 'smc-mixer:smc-mixer ')) and n.endswith(':0')
        and 'config' not in n)


def mixer_matches(names, input_name=None):
    stock = [name for name in names if 'sinco smc-mixer-master' in name.lower()]
    matches = stock or ([name for name in names if custom_mixer_port(name)]
                        if CUSTOM_MIXER_ENABLED else [])
    if input_name is not None:
        if custom_mixer_port(input_name):
            return [name for name in matches if name == input_name]
        # Keep the stock match behavior even if ALSA gives its input/output
        # different names.
        return stock
    return matches


def smk37_return_matches(names, input_name):
    if keyboard_kind(input_name or '') != 'smk37':
        return []
    return [name for name in names if name == input_name]


def smk37_expression(msg):
    # The synth-mode and DAW-mode knob CCs differ and overlap the M32 map.
    # Route performance messages only until the user explicitly maps other controls.
    return (msg.type in ('note_on', 'note_off', 'pitchwheel', 'aftertouch', 'polytouch')
            or (msg.type == 'control_change' and msg.control in (1, 64)))


def pickup_state():
    return dict(physical=None, active=False, sent=None)


def pickup_crossed(previous, value, target):
    return abs(value - target) <= 1 or (
        previous is not None and min(previous, value) <= target <= max(previous, value))


def find_hid():
    for item in glob.glob('/sys/class/hidraw/hidraw*'):
        try:
            with open(item + '/device/uevent', encoding='utf8') as stream:
                raw = stream.read().upper()
            if '000017CC:00001860' in raw:
                return '/dev/' + os.path.basename(item)
        except OSError:
            continue
    return None


SKIFF_PREFIX = (0x7D, 0x46, 0x4C)

# Skiff v2.7 and 2.8: the published engine-local CC74 parameter map.
# These are engine parameters, never the common channel INSERT filter.
SKIFF_BRIGHTNESS_SLOTS = {0:4, 2:2, 3:7, 4:4, 6:5, 8:7, 9:2,
                          11:2, 12:2, 13:7}
SKIFF_ENGINE_NAMES = {0:'ANALOG', 2:'PHASE', 3:'LOFI', 4:'SAMPLE', 6:'TRIO',
                      8:'GRAIN', 9:'PHYS', 11:'NOISE', 12:'FM6', 13:'SLICE'}


def skiff_engine_base(data):
    """Parse the documented INFO reply; refuse unknown layouts."""
    if tuple(data[:4]) != SKIFF_PREFIX + (1,):
        return None
    data = bytes(data[4:])
    try:
        end = data.index(0)
        if not data[:end].startswith(b'FELUCCA '):
            return None
        n, count, _globals, _steps, base = data[end+1:end+6]
        if n != 15:
            return None
        at = end + 6
        names = []
        for _ in range(n):
            end = data.index(0, at)
            names.append(data[at:end].decode('ascii'))
            at = end + 1
        if any(names[i] != name for i, name in SKIFF_ENGINE_NAMES.items() if i != 13):
            return None
        if names[13] not in ('SLICE', '-'):
            return None
        if data[at] != 6:
            return None
        at += 2  # track count, chain rows
        sizes = {0x55:1, 0x4d:2, 0x42:1, 0x46:2, 0x53:1, 0x50:1,
                 0x4e:1, 0x52:1, 0x4c:1, 0x54:4, 0x43:1, 0x4b:1, 0x57:1}
        while at + 2 <= len(data):
            tag, ver = data[at:at+2]
            at += 2
            if ver != 1:
                return None
            if tag == 0x49:
                c0, c1, e0, e1 = data[at:at+4]
                count, base = c0 | c1 << 7, e0 | e1 << 7
                # Only the verified 2.7/2.8 engine parameter layout.
                return base if base == 140 and count == base + 8 else None
            if tag not in sizes:
                return None
            at += sizes[tag]
    except (ValueError, IndexError, UnicodeError):
        pass
    return None


def skiff_track_param(track, param, value=None):
    data = SKIFF_PREFIX + (31, track | ((param & 128) >> 1), param & 127)
    if value is not None:
        raw = value + 8192
        data += (raw & 127, raw >> 7)
    return mido.Message('sysex', data=data)


def decode_track_snapshot(data):
    if tuple(data[:4]) != SKIFF_PREFIX + (27,):
        return None
    payload = data[4:]
    if len(payload) < 2:
        raise ValueError('Skiff TRACK reply too short')
    selected, count = payload[:2]
    if count != 6 or len(payload) != 2 + 6 * count or selected >= count:
        raise ValueError('Unexpected Skiff TRACK reply layout')
    tracks = []
    for i in range(count):
        eng, preset, lo, hi, muted, armed = payload[2 + 6*i:8 + 6*i]
        level = (lo | (hi << 7)) - 8192
        if not 0 <= level <= 127 or muted not in (0, 1) or armed not in (0, 1):
            raise ValueError('Invalid Skiff mixer value on track %d' % (i + 1))
        tracks.append((eng, preset, level, muted, armed))
    return selected, tracks


def read_skiff_snapshot(fm, fm_in, timeout=2.5):
    # This sends only SysEx TRACK query with no arguments; it never writes settings.
    for _ in fm_in.iter_pending():
        pass
    fm.send(mido.Message('sysex', data=SKIFF_PREFIX + (27,)))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for msg in fm_in.iter_pending():
            if msg.type != 'sysex':
                continue
            result = decode_track_snapshot(msg.data)
            if result is not None:
                return result
        time.sleep(0.005)
    raise TimeoutError('Skiff TRACK query timed out; retaining saved HostPi levels')


class Bridge:
    def __init__(self, fm, smc_out=None, snapshot=None):
        self.fm = fm
        self.smc_out = smc_out
        self.native_shift = False
        # Physical faders become authoritative once touched. Prior to touch,
        # we cannot know Skiff's saved on-device volume level.
        self.levels = self.load_levels()
        self.touched = [v is not None for v in self.levels]
        self.snapshot_ready = snapshot is not None
        self.pickup_last = [None] * 6
        self.pickup_done = [not self.snapshot_ready] * 6
        if snapshot is not None:
            selected, tracks = snapshot
            self.levels = [track[2] for track in tracks]
            self.touched = [True] * 6
            log('LIVE Skiff levels:', self.levels, '| selected track:', selected + 1)
        self.levels_dirty = False
        self.last_level_save = time.monotonic()
        self.muted = [bool(track[3]) for track in snapshot[1]] if snapshot else [False] * 6
        self.sent = [None] * 6
        self.master = 127
        self.master_muted = False
        self.fx = 127
        self.fx_sends = [127] * 6
        self.fx_touched = [False] * 6
        self.fx_pickup = [pickup_state() for _ in range(6)]
        self.shift_layer = False
        self.shift_pulse_next = 0.0
        self.shift_pulse_on = False
        self.shift_pulse_epoch = None
        self.skiff_engine_base = None
        self.fx_sent = [None] * 6
        self.fx_global_touched = False
        self.active_notes = [set() for _ in range(6)]
        self.activity_until = [0.0] * 6
        self.activity_led_state = [False] * 6
        self.mute_led_state = [None] * 6
        self.fx_muted = False
        self.button_down = set()
        self.last_hid = None
        self.solo = [False] * 6  # Software solo: only reliable for known/persisted levels
        self.record = [False] * 6  # no Skiff record-arm feedback verified
        self.selected = snapshot[0] if snapshot is not None else None  # actual selected Skiff track
        self.screen_anchor = None  # unknown FM-1 screen track until manually aligned
        self.transport_playing = None  # state is unknown until realtime transport received
        self.led_cache = {}
        self.led_profile = self.load_led_profile()
        # Existing Shift mapping is note 86; respect configured overrides.
        if 'shift' not in self.led_profile and 86 not in self.led_profile.values():
            self.led_profile['shift'] = 86
        self.shift_brightness = self.load_shift_brightness()
        self.button_map = self.load_button_map()
        self.filter_position = None
        self.filter_active = False
        self.pickup_targets = None
        self.feedback_cache = {}
        self.fader_moved_at = [float("-inf")] * 6
        self.last_snapshot_query = 0.0
        self.keyboard_held = {}  # (M32 input MIDI channel, note) -> actual Skiff MIDI channel
        self.keyboard_sustain = set()  # Skiff channels currently sustaining from M32


    def load_levels(self):
        try:
            data = json.loads(Path(LEVELS_FILE).read_text())
            levels = data.get('levels', [])
            if len(levels) != 6 or any(type(n) is not int or not 0 <= n <= 127 for n in levels):
                raise ValueError('expected six MIDI values, 0..127')
            log('Restored last known fader positions:', levels)
            return levels
        except (OSError, ValueError) as exc:
            log('Fader history unavailable:', exc, '- track volumes will not be guessed')
            return [None] * 6

    def save_levels(self, force=False):
        if not self.levels_dirty or any(v is None for v in self.levels):
            return
        now = time.monotonic()
        if not force and now - self.last_level_save < 0.8:
            return
        path = Path(LEVELS_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix='.hostpi_levels_', dir=str(path.parent))
        try:
            with os.fdopen(fd, 'w') as out:
                json.dump({'levels':self.levels}, out)
                out.write('\n')
            os.chmod(temp, 0o644)
            os.replace(temp, path)
            self.levels_dirty = False
            self.last_level_save = now
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def load_button_map(self):
        try:
            with open(BUTTON_MAP_FILE, encoding='utf8') as fp:
                data = json.load(fp)
        except (OSError, ValueError) as exc:
            log('Optional button map not available:', exc)
            return {}
        result = {}
        for group in ('solo', 'select'):
            entries = data.get(group, [])
            if len(entries) == 6 and all(isinstance(v, int) and 0 <= v <= 127 for v in entries):
                for i, cc in enumerate(entries):
                    result[cc] = (group, i)
        if len(result) != sum(len(data.get(g, [])) for g in ('solo', 'select')):
            log('WARNING: ambiguous Solo/Select CCs; disabling these mappings')
            return {}
        forbidden = set(range(20, 28)) | set(range(30, 36)) | set(range(40, 48)) | {52, 53}
        if forbidden.intersection(result):
            log('WARNING: mapped buttons conflict with working faders/knobs/mutes/transport; disabling:', sorted(forbidden.intersection(result)))
            return {}
        log('Additional SMC button map:', result)
        return result

    def cc(self, channel, control, value):
        self.fm.send(mido.Message('control_change', channel=channel, control=control, value=max(0, min(127, value))))

    def remote(self, control, value):
        self.cc(REMOTE_CHANNEL - 1, control, value)

    def remote_tap(self, control):
        self.remote(control, 127)
        self.remote(control, 0)

    def relative(self, control, step):
        # Skiff encoders use relative two's complement: 1 right, 127 left.
        if step:
            self.remote(control, min(63, step) if step > 0 else 128 - min(63, -step))

    def set_track(self, idx, force=False):
        if not self.touched[idx]:
            # Never overwrite stored Skiff level: its value is unknown until
            # this physical fader has actually emitted a CC in this session.
            return
        effective_master = 0 if self.master_muted else self.master
        raw = 0 if (self.muted[idx] or (any(self.solo) and not self.solo[idx])) else self.levels[idx]
        value = round(raw * effective_master / 127) if MASTER_ENABLED else raw
        if force or value != self.sent[idx]:
            self.cc(idx, 7, value)
            self.sent[idx] = value

    def update_tracks(self):
        for i in range(6):
            self.set_track(i)

    def update_fx(self):
        # Global fader 7 is a multiplier for six individual send knobs.
        # Never invent FX send levels for knobs not touched this session.
        # The old fallback (source=127) made moving fader 7 enable reverb on
        # every track even when no FX knob had been used.
        if not any(self.fx_touched):
            return
        for i in range(6):
            if not self.fx_touched[i]:
                continue
            source = self.fx_sends[i]
            value = source
            if self.fx_muted:
                value = 0
            if self.fx_sent[i] != value:
                self.cc(i, 91, value)
                self.cc(i, 94, round(value * 0.15))
                self.fx_sent[i] = value

    def load_led_profile(self):
        try:
            with open(LED_PROFILE, encoding='utf8') as fp:
                data = json.load(fp)
        except (OSError, ValueError) as exc:
            log('LED profile unavailable:', exc)
            return {}
        notes = data.get('notes', {})
        checked = {}
        for key, number in notes.items():
            if not isinstance(number, int) or not 0 <= number <= 127:
                raise ValueError('Invalid feedback note for ' + key)
            checked[key] = number
        if len(set(checked.values())) != len(checked):
            raise ValueError('LED feedback note assignments must be unique')
        return checked

    def load_pickup_targets(self):
        if not PICKUP_FEEDBACK:
            return None
        try:
            with open(PICKUP_TARGETS_FILE, encoding='utf8') as fp:
                targets = json.load(fp).get('targets')
        except (OSError, ValueError) as exc:
            log('Fader pickup disabled: target file unavailable:', exc)
            return None
        if not isinstance(targets, list) or len(targets) != 8 or any(type(v) is not int or not 0 <= v <= 127 for v in targets):
            log('Fader pickup disabled: expected 8 integer target values in range 0..127')
            return None
        return targets

    def poll_snapshot(self):
        now = time.monotonic()
        if now - getattr(self, 'display_query', -10) >= 0.5:
            self.display_query = now
            self.display_query_kind = not getattr(self, 'display_query_kind', False)
            self.fm.send(mido.Message('sysex', data=SKIFF_PREFIX + ((2,1,0) if self.display_query_kind else (76,))))
        if self.filter_active and now - getattr(self, 'filter_last_move', now) > 0.65:
            # Skiff documents OCT+ while FX is held as keeping the macros.
            self.remote(115, 127)
            time.sleep(0.040)
            self.remote(115, 0)
            self.remote(102, 0)
            self.filter_active = False
        if SKIFF_LIVE_READ and now - self.last_snapshot_query >= 2.0:
            self.last_snapshot_query = now
            if self.skiff_engine_base is None:
                self.fm.send(mido.Message('sysex', data=SKIFF_PREFIX + (1,)))
            self.fm.send(mido.Message('sysex', data=SKIFF_PREFIX + (27,)))

    def live_pickup_feedback(self, idx, target):
        if not PICKUP_FEEDBACK or self.smc_out is None:
            return
        if self.feedback_cache.get(idx) == target:
            return
        pitch = round(target * 16383 / 127) - 8192
        self.smc_out.send(mido.Message('pitchwheel', channel=PICKUP_CHANNELS[idx], pitch=pitch))
        self.feedback_cache[idx] = target

    def apply_live_levels(self, tracks):
        self.snapshot_ready = True
        now = time.monotonic()
        for i, track in enumerate(tracks):
            target = track[2]
            # Software master/mute/solo alter reported output levels; do not
            # interpret those scaled levels as independent physical targets.
            if self.master != 127 or self.master_muted or self.muted[i] or any(self.solo) or track[3]:
                continue
            # A TRACK response may predate a local fader move. Never roll back
            # the native mixer's feedback or re-arm pickup from that response.
            if self.native_shift and (now - self.fader_moved_at[i] < .25 or
                                      self.last_snapshot_query < self.fader_moved_at[i]):
                continue
            if target != self.levels[i]:
                self.levels[i] = target
                self.touched[i] = True
                self.pickup_done[i] = False
                self.sent[i] = None
                log('Live Skiff pickup target', i + 1, target)
            self.live_pickup_feedback(i, target)

    def send_pickup_reference(self):
        # Pitch bend is matched to physical fader position by the mixer ONLY
        # in preset slot 1. These values are operator-supplied reference
        # positions, not verified FM-1 track settings.
        if not PICKUP_FEEDBACK or self.pickup_targets is None or self.smc_out is None:
            return
        for channel, target in zip(PICKUP_CHANNELS, self.pickup_targets):
            pitch = round(target * 16383 / 127) - 8192
            self.smc_out.send(mido.Message('pitchwheel', channel=channel, pitch=pitch))
        log('Sent 8 manual pickup references to SMC. These are NOT live Skiff values.')

    def load_shift_brightness(self):
        # This file is only created after the physical LED calibration confirms
        # that the actual unit responds to ALL the tested intermediate levels.
        try:
            with open(SHIFT_LED_CALIBRATION, encoding='utf8') as stream:
                confirmation = json.load(stream)
            return confirmation == dict(note=self.led_profile.get('shift'),
                                        channel=LED_CHANNEL, levels=list(SHIFT_LED_LEVELS))
        except (OSError, ValueError):
            return False

    def led(self, key, enabled, force=False):
        self.led_velocity(key, 127 if enabled else 0, force)

    def led_velocity(self, key, velocity, force=False):
        if self.native_shift and key == 'shift':
            return
        if not LED_ENABLED or self.smc_out is None:
            return
        note = self.led_profile.get(key)
        if note is None:
            return
        if not force and self.led_cache.get(key) == velocity:
            return
        self.smc_out.send(mido.Message('note_on', channel=LED_CHANNEL,
                                      note=note, velocity=velocity))
        self.led_cache[key] = velocity

    def sync_leds(self, force=False):
        for i in range(6):
            n = i + 1
            self.led('mute%d' % n, self.muted[i], force)
            self.led('solo%d' % n, self.solo[i], force)
            self.led('record%d' % n, False, force)  # Skiff record-arm status unavailable
            activity = self.activity_led_state[i]
            selected = self.selected == i
            self.led('select%d' % n, selected or (ACTIVITY_BUTTONS and activity), force)
        self.led('play', self.transport_playing is True, force)
        self.led('pause', self.transport_playing is False, force)
        self.led('stop', self.transport_playing is False, force)

    def from_skiff(self, msg):
        # The Pi's master clock owns display/transport when running LiveControl.
        managed = getattr(self, 'master_transport', False)
        if not managed and msg.type in ('clock', 'start', 'continue', 'stop'):
            display_event(msg.type, time.monotonic())
        if not managed and msg.type == 'sysex':
            d = tuple(msg.data)
            if d[:6] == SKIFF_PREFIX + (2,1,0) and len(d) >= 8:
                display_event('bpm', (d[6] | d[7]<<7)-8192)
            if d[:4] == SKIFF_PREFIX + (76,) and len(d) >= 7 and d[4] == 0:
                display_event('playing', bool(d[5]))
        if msg.type == 'sysex':
            base = skiff_engine_base(msg.data)
            if base is not None and self.skiff_engine_base != base:
                self.skiff_engine_base = base
                log('Verified Skiff engine parameter base:', base)
            self.cutoff_reply(msg.data)
            try:
                snap = decode_track_snapshot(msg.data)
            except ValueError as exc:
                log('Ignored malformed TRACK response:', exc)
                snap = None
            if snap is not None:
                actual, _tracks = snap
                self.apply_live_levels(_tracks)
                self.cutoff_snapshot(_tracks)
                if self.selected != actual:
                    if RELEASE_HELD_ON_SELECT:
                        self.release_keyboard_notes()
                    self.selected = actual
                    self.sync_leds()
                    log('Skiff selected track confirmed:', actual + 1)
            return
        # Only trust actual received real-time transport events. Skiff may not emit them.
        if not managed and msg.type in ('start', 'continue'):
            self.transport_playing = True
            self.sync_leds()
        elif not managed and msg.type == 'stop':
            self.transport_playing = False
            self.sync_leds()
        if not ACTIVITY_ENABLED or msg.type not in ('note_on', 'note_off'):
            return
        ch = getattr(msg, 'channel', -1)
        if ch not in range(6):
            return
        now = time.monotonic()
        is_on = msg.type == 'note_on' and msg.velocity > 0
        if is_on:
            self.active_notes[ch].add(msg.note)
            self.activity_until[ch] = max(self.activity_until[ch], now + LED_MIN_MS / 1000)
        else:
            self.active_notes[ch].discard(msg.note)
        self.refresh_activity(now)

    def refresh_activity(self, now=None):
        now = now if now is not None else time.monotonic()
        changed = False
        for i in range(6):
            state = (bool(self.active_notes[i]) or now < self.activity_until[i]) and not self.muted[i]
            if state != self.activity_led_state[i]:
                self.activity_led_state[i] = state
                changed = True
                if VERBOSE:
                    log('Skiff track', i + 1, 'ACTIVE' if state else 'idle')
        if changed:
            self.sync_leds()

    def init_leds(self):
        if LED_ENABLED:
            # Clear every programmable button, then show only verified local state.
            for key in self.led_profile:
                self.led(key, False, True)
            self.sync_leds(True)
            self.shift_pulse_next = 0.0
            self.refresh_shift_led()

    def refresh_shift_led(self, now=None):
        if self.native_shift:
            return
        # Binary fallback until the actual mixer passes brightness calibration.
        # After calibration use a slow cosine envelope, at most 20 updates/sec.
        if not LED_ENABLED or self.smc_out is None:
            return
        now = time.monotonic() if now is None else now
        if self.shift_layer:
            self.led('shift', True)
        elif self.shift_brightness:
            if self.shift_pulse_epoch is None:
                self.shift_pulse_epoch = now
            if now >= self.shift_pulse_next:
                phase = (now - self.shift_pulse_epoch) / 2.8
                index = round((1 - math.cos(2 * math.pi * phase)) * 4)
                self.led_velocity('shift', SHIFT_LED_LEVELS[index])
                self.shift_pulse_next = now + 0.05
        elif now >= self.shift_pulse_next:
            self.shift_pulse_on = not self.shift_pulse_on
            self.led('shift', self.shift_pulse_on)
            self.shift_pulse_next = now + 0.65

    def set_shift(self, held):
        if self.shift_layer == held:
            return
        self.shift_layer = held
        # Moving the shared physical knobs in one layer invalidates their
        # previous positions in the other layer; each must reacquire its target.
        self.fx_pickup = [pickup_state() for _ in range(6)]
        for st in self.cutoff_state():
            st['pickup']['smc'] = pickup_state()
        self.shift_pulse_on = False
        self.shift_pulse_next = 0.0
        self.shift_pulse_epoch = None
        if not held:
            self.led('shift', False)
            self.shift_pulse_next = 0.0 if self.shift_brightness else time.monotonic() + 0.65
        else:
            self.refresh_shift_led()
        log('Shift', held)

    def reset_mixer_pickup(self):
        self.shift_layer = False
        self.shift_pulse_on = False
        self.shift_pulse_next = 0.0
        self.shift_pulse_epoch = None
        self.fx_pickup = [pickup_state() for _ in range(6)]
        for st in self.cutoff_state():
            st['pickup']['smc'] = pickup_state()

    def close_leds(self):
        self.release_keyboard_notes()
        if self.filter_active:
            self.remote(102, 0)
            self.filter_active = False
        if LED_ENABLED:
            for key in self.led_profile:
                self.led(key, False, True)

    def keyboard_channel(self, msg):
        # Selected track 0-5, or default Skiff AUTO CHANNEL (usually 16).
        if self.selected is not None:
            return self.selected
        return KB_CHANNEL - 1 if KB_CHANNEL else getattr(msg, 'channel', 0)

    def release_keyboard_notes(self):
        # Prevent stuck voices when Select changes the M32 target channel.
        # Release only notes received from the M32, not sequencer notes.
        for (_input_ch, note), out_ch in list(self.keyboard_held.items()):
            self.fm.send(mido.Message('note_off', channel=out_ch, note=note, velocity=0))
        self.keyboard_held.clear()
        for out_ch in self.keyboard_sustain:
            self.cc(out_ch, 64, 0)
        self.keyboard_sustain.clear()

    def cutoff_state(self):
        if not hasattr(self, 'cutoff_pickup'):
            self.cutoff_pickup = [dict(sound=None, param=None, target=None,
                                       pickup={k: pickup_state() for k in ('m32', 'smc')},
                                       moved=0.0) for _ in range(6)]
        return self.cutoff_pickup

    def cutoff_snapshot(self, tracks):
        # Skiff v2.7 MIDI_CC_ENG and core.h P_E0=140.
        slots = SKIFF_BRIGHTNESS_SLOTS  # DRUM and DRUM-X remain excluded
        now = time.monotonic()
        for i, track in enumerate(tracks):
            st = self.cutoff_state()[i]
            sound = tuple(track[:2])
            if st['sound'] != sound:
                st.update(sound=sound, param=None, target=None,
                          pickup={k: pickup_state() for k in ('m32', 'smc')},
                          moved=0.0, query_logged=False)
            slot = slots.get(sound[0])
            if slot is None:
                if not st.get('query_logged'):
                    log('Cutoff unsupported engine', i+1, sound[0])
                    st['query_logged'] = True
                continue
            pid = 140 + slot
            st['param'] = pid
            if not st.get('query_logged'):
                log('Cutoff query', i+1, 'engine', sound[0], 'param', pid)
                st['query_logged'] = True
            if now - st['moved'] < 0.4:
                continue
            self.fm.send(skiff_track_param(i, pid))

    def cutoff_reply(self, data):
        if len(data) != 8 or tuple(data[:4]) != SKIFF_PREFIX + (31,):
            return
        tr, low, lo, hi = data[4:]
        i, pid = tr & 63, low | ((tr & 64) << 1)
        if i >= 6:
            return
        st = self.cutoff_state()[i]
        if pid != st['param'] or time.monotonic() - st['moved'] < 0.4:
            return
        raw = (lo | (hi << 7)) - 8192
        # FM6 modulation level is bipolar; other mapped parameters are 0..127.
        target = raw + 64 if st['sound'][0] == 12 else raw
        if not 0 <= target <= 127:
            return
        if st['target'] != target:
            log('Cutoff readback', i+1, 'raw', raw, 'target', target)
            st.update(target=target, pickup={k: pickup_state() for k in ('m32', 'smc')})

    def cutoff_knob(self, i, value, source='m32'):
        st = self.cutoff_state()[i]
        state = st['pickup'][source]
        prev = state['physical']
        state['physical'] = value
        # Only send cutoff when the existing engine-specific Skiff readback
        # identified a supported parameter and provided a real target.
        if source == 'smc' and self.skiff_engine_base is None:
            return  # No direct writes until the live device confirms the layout.
        if st['target'] is None or prev == value or (source == 'm32' and prev is None):
            return
        if not state['active']:
            target = st['target']
            if not pickup_crossed(prev, value, target):
                return
            state.update(active=True, sent=target)
            log(source, 'cutoff pickup', i + 1, target)
            return
        if state['sent'] is not None and abs(value - state['sent']) < 2 and value not in (0, 127):
            return
        if state['sent'] == value:
            return
        if source == 'smc':
            # TRACK_PARAM explicitly addresses the synth engine slot and track,
            # bypassing any CC74 MIDI Learn mapping to an INSERT/filter.
            raw = value - 64 if st['sound'][0] == 12 else value
            self.fm.send(skiff_track_param(i, st['param'], raw))
        else:
            self.cc(i, 74, value)  # preserve existing M32 behaviour
        state['sent'] = value
        st.update(target=value, moved=time.monotonic())
        # Another physical controller must reacquire the now-changed target.
        for other in st['pickup']:
            if other != source:
                st['pickup'][other] = pickup_state()

    def keyboard(self, msg, kind='m32'):
        # Remember the original channel for matching Note Off even after selection.
        if kind == 'smk37' and not smk37_expression(msg):
            return
        channel = self.keyboard_channel(msg)
        if kind == 'm32' and msg.type == 'control_change' and 14 <= msg.control <= 21:
            if msg.control <= 19:
                self.cutoff_knob(msg.control - 14, msg.value)
            return
        if msg.type in ('note_on', 'note_off'):
            key = (msg.channel, msg.note)
            is_on = msg.type == 'note_on' and msg.velocity > 0
            if is_on:
                # Re-trigger of same pitch: release previous voice first.
                previous = self.keyboard_held.pop(key, None)
                if previous is not None:
                    self.fm.send(mido.Message('note_off', channel=previous, note=msg.note, velocity=0))
                self.keyboard_held[key] = channel
                out = msg.copy(channel=channel)
            else:
                previous = self.keyboard_held.pop(key, None)
                if previous is None:
                    return  # already released on track change
                out = msg.copy(channel=previous)
            self.fm.send(out)
        elif msg.type == 'control_change' and msg.control == 64:
            # Sustain must also be cleared from its old channel on selection.
            if msg.value >= 64:
                self.keyboard_sustain.add(channel)
                self.fm.send(msg.copy(channel=channel))
            else:
                for dest in (self.keyboard_sustain or {channel}):
                    self.fm.send(msg.copy(channel=dest, value=0))
                self.keyboard_sustain.clear()
        else:
            out = msg.copy(channel=channel) if hasattr(msg, 'channel') else msg
            self.fm.send(out)
        if VERBOSE and msg.type in ('note_on', 'note_off'):
            log(kind.upper() + ':', msg, '->', out)

    def mixer(self, msg):
        if msg.type != 'control_change' or not MIXER_ENABLED:
            return
        if msg.channel != 0:
            return
        cc, val = msg.control, msg.value
        if cc == 58:
            self.set_shift(val >= 64)
            return
        if self.shift_layer and 30 <= cc <= 35:
            self.cutoff_knob(cc - 30, val, 'smc')
            return
        if 40 <= cc <= 45:
            i = cc - 40
            # If Skiff has an authoritative level, the first physical movement
            # must cross that level before controlling it (soft takeover).
            if self.snapshot_ready and FADER_SOFT_TAKEOVER and not self.pickup_done[i]:
                previous = self.pickup_last[i]
                self.pickup_last[i] = val
                target = self.levels[i]
                hit = abs(val - target) <= 2
                crossed = previous is not None and (previous - target) * (val - target) <= 0
                if not (hit or crossed):
                    if previous is None:
                        log('Fader', i + 1, 'pickup pending: physical', val, 'Skiff', target)
                    return
                self.pickup_done[i] = True
                log('Fader', i + 1, 'pickup completed at', val)
            self.fader_moved_at[i] = time.monotonic()
            self.levels[i] = val
            self.live_pickup_feedback(i, val)
            self.touched[i] = True
            self.levels_dirty = True
            self.save_levels()
            self.set_track(i)
            if VERBOSE:
                log('SMC fader', i + 1, 'level', val, 'muted', self.muted[i])
        elif 30 <= cc <= 35:
            i = cc - 30
            state = self.fx_pickup[i]
            previous = state['physical']
            state['physical'] = val
            if not state['active']:
                # No authoritative FX readback exists: preserve first-touch
                # behavior for unknown sends, then use the last commanded value.
                if self.fx_touched[i]:
                    target = self.fx_sends[i]
                    if not pickup_crossed(previous, val, target):
                        return
                    state['active'] = True
                    return
                state['active'] = True
            self.fx_sends[i] = val
            self.fx_touched[i] = True
            self.update_fx()
            if VERBOSE:
                log('SMC knob', i + 1, 'FX CC', FX_CC, val)
        elif cc == 46:
            if True:
                self.filter_fader(val)
            else:
                self.fx = val
                self.fx_global_touched = True
                self.update_fx()
                if VERBOSE:
                    log('SMC fader 7: legacy global FX send', val)
        elif cc == 47:
            self.master = val
            if MASTER_ENABLED:
                self.update_tracks()
            if VERBOSE:
                log('SMC fader 8: software master', val)
        elif cc in range(20, 28) or cc in (52, 53) or cc in self.button_map:
            was_down = cc in self.button_down
            if val >= 64:
                self.button_down.add(cc)
                if not was_down:
                    self.button_pressed(cc)
            else:
                self.button_down.discard(cc)

    def filter_fader(self, value):
        # Skiff macro is -100..100; physical top (127) is neutral.
        shifted = getattr(self, 'shift_layer', False)
        magnitude = round((127 - max(0, min(127, value))) * 100 / 127)
        target = -magnitude if shifted else magnitude
        previous = getattr(self, 'master_filter_position', 0)
        delta = target - previous
        if not delta:
            return
        if not self.filter_active:
            self.remote(102, 127)
            self.filter_active = True
            time.sleep(0.040)
        self.filter_last_move = time.monotonic()
        # Split large moves rather than losing steps to relative()'s cap.
        while delta:
            step = max(-63, min(63, delta))
            self.relative(116, step)
            delta -= step
        self.master_filter_position = target

    def button_pressed(self, cc):
        if cc in self.button_map:
            group, idx = self.button_map[cc]
            if group == 'solo' and SOLO_ENABLED:
                if not all(self.touched):
                    log('SOLO warning: levels unknown on', [i+1 for i,ok in enumerate(self.touched) if not ok], '- changing software Solo state but cannot safely override those FM-1 volumes')
                self.solo[idx] = not self.solo[idx]
                for n in range(6):
                    self.set_track(n, force=True)
                self.sync_leds()
                log('SMC SOLO', idx + 1, 'ON' if self.solo[idx] else 'OFF')
            elif group == 'select' and SELECT_ENABLED:
                # Skiff editor TRACK is ABSOLUTE: payload (27, track_index).
                # Unlike remote CC85 it cannot drift by encoder clicks.
                if SCREEN_NAV_ENABLED:
                    self.fm.send(mido.Message('sysex', data=SKIFF_PREFIX + (27, idx)))
                    log('Skiff absolute screen select requested:', idx + 1)
                if self.selected != idx and RELEASE_HELD_ON_SELECT:
                    self.release_keyboard_notes()
                self.selected = idx
                self.sync_leds()
                log('SMC SELECT track', idx + 1, '(keyboard routed, LED updated)')
            return
        if 20 <= cc <= 25 and MUTES_ENABLED:
            idx = cc - 20
            if not self.touched[idx]:
                log('MUTE', idx + 1, 'warning: previous volume unknown; LED state will change but FM-1 level cannot be safely overridden until a position is known')
            self.muted[idx] = not self.muted[idx]
            self.set_track(idx)
            self.sync_leds()
            self.refresh_activity()
            log('SMC track', idx + 1, 'MUTED' if self.muted[idx] else 'UNMUTED')
        elif cc in (26, 27) and EXTRA_MUTES_ENABLED:
            if cc == 26:
                self.fx_muted = not self.fx_muted
                self.update_fx()
                log('SMC effect', 'MUTED' if self.fx_muted else 'ON')
            else:
                self.master_muted = not self.master_muted
                self.update_tracks()
                log('SMC master', 'MUTED' if self.master_muted else 'ON')
        elif cc in (52, 53) and TRANSPORT_ENABLED:
            # CC52=Play, CC53=Pause. Skiff remote PLAY is a toggle, not separate stop.
            # Avoid forcing toggles from unknown states.
            if self.transport_playing is None or self.transport_playing != (cc == 52):
                # Skiff accepted a 40 ms press in the direct hardware test.
                self.remote(112, 127)
                time.sleep(0.040)
                self.remote(112, 0)
                self.transport_playing = (cc == 52)
                self.sync_leds()
                log('SMC CC', cc, '-> Skiff PLAY toggle, assumed state', self.transport_playing)
        elif VERBOSE:
            log('SMC unmapped button CC', cc, 'value press observed')

    def hid(self, data):
        if len(data) < 26:
            return
        prev = self.last_hid
        self.last_hid = data
        if prev is None or not NAV_ENABLED:
            return
        raw = ((data[24] & 15) - (prev[24] & 15)) % 16
        delta = raw - 16 if raw > 8 else raw
        if delta:
            self.relative(87, delta)  # SELECT knob
            if VERBOSE:
                log('M32 rotation', delta, '-> Skiff SELECT encoder')
        # Trigger once per direction press, not again on release.
        for pos, mask, name, action in (
            (3, 0x40, 'LEFT', lambda: self.relative(85, -1)),
            (3, 0x80, 'RIGHT', lambda: self.relative(85, 1)),
            (3, 0x20, 'UP', lambda: self.relative(86, -1)),
            (4, 0x01, 'DOWN', lambda: self.relative(86, 1)),
            (5, 0x02, 'PUSH', lambda: self.remote_tap(103)),
        ):
            if (data[pos] & mask) and not (prev[pos] & mask):
                action()
                if VERBOSE:
                    log('M32', name, '-> Skiff remote')



class ShrubLocalControl:
    """Non-blocking, hardware-verified LOCAL setting for Shrub V2.74.

    Keep MIDI clock in the existing worker. The keyboard input router consumes
    only matching editor replies; one outstanding request at a time, bounded
    retry on a new route/reconnect. No patch reset, watch or generic write API.
    """
    PREFIX = (0x22, 0x24, 0x35)

    def __init__(self, port):
        self.port = port
        self.sequence = 80
        self.supported = None
        self.confirmed = None
        self.desired = None
        self.pending = None
        self.attempts = 0
        self.retry_at = 0.0

    def _send(self, cmd, args, state, now):
        self.sequence = (self.sequence + 1) & 127
        self.attempts += 1
        self.pending = (cmd, self.sequence, state, now + 0.65)
        try:
            self.port.send(mido.Message('sysex', data=self.PREFIX + (cmd, self.sequence) + args))
        except (OSError, RuntimeError):
            self.pending = None
            self.confirmed = None
            self.retry_at = now + 1.0
            log('SMK37 LOCAL send failed')

    def tick(self, desired, now):
        if desired != self.desired:
            self.desired = desired
            self.attempts = 0
            self.retry_at = now
        if self.pending is not None:
            if now < self.pending[3]:
                return
            self.pending = None
            self.confirmed = None
            self.retry_at = now + 1.0
            log('SMK37 LOCAL reply timed out')
        if self.supported is False or self.confirmed is desired:
            return
        if self.attempts >= 3 or now < self.retry_at:
            return
        if self.supported is None:
            self._send(0x20, (), None, now)
        else:
            # Only values independently captured and confirmed on hardware.
            # 492, four bytes; SET_PARAMS flags=0 (no reset or hold).
            packed = (0, 5, 127, 5, 109, 100 if desired else 0, 0, 0, 0)
            self._send(0x23, packed, desired, now)

    def receive(self, msg, now):
        if msg.type != 'sysex' or self.pending is None:
            return False
        data = tuple(msg.data)
        cmd, seq, state, _ = self.pending
        if len(data) < 6 or data[:5] != self.PREFIX + (cmd + 0x10, seq):
            return False
        self.pending = None
        if data[5] != 0:
            self.confirmed = None
            self.retry_at = now + 1.0
            log('SMK37 LOCAL request rejected:', data[5])
            return True
        if cmd == 0x20:
            # Captured protocol 8, firmware V2.74. Unknown builds get no writes.
            payload = data[6:]
            self.supported = (len(payload) >= 17 and payload[:2] == (8, 0)
                              and bytes(payload[16:]) == b'V2.74\0')
            self.attempts = 0
            self.retry_at = now
            log('SMK37 LOCAL protocol:', 'verified V2.74' if self.supported else 'unsupported firmware; no writes')
        elif cmd == 0x23:
            if len(data) < 8:
                self.confirmed = None
                self.retry_at = now + 1.0
                log('SMK37 LOCAL reply missing generation')
            else:
                self.confirmed = state
                self.attempts = 0
                self.retry_at = now
                log('SMK37 LOCAL acknowledged:', 'ON' if state else 'OFF')
        return True

    def external_ready(self):
        return self.desired is False and self.confirmed is False and self.pending is None

    @staticmethod
    def local_for_route(route):
        return route == 'smk37'


class ShrubKeyboard:
    """Standard MIDI messages, with M32 knobs mapped to Shrub's factory CC map."""
    KNOB_MAP = {14:74, 15:71, 16:20, 17:21, 18:73, 19:72, 20:94, 21:91}
    def __init__(self, port):
        self.port = port
        self.held = set()
        self.sustain = False

    def send(self, msg, kind='m32'):
        if kind == 'smk37' and not smk37_expression(msg):
            return
        if msg.type in ('note_on', 'note_off'):
            note = msg.note
            if msg.type == 'note_on' and msg.velocity:
                if note in self.held:
                    self.port.send(mido.Message('note_off', channel=0, note=note, velocity=0))
                self.port.send(msg.copy(channel=0))
                self.held.add(note)
            elif note in self.held:
                self.port.send(msg.copy(channel=0))
                self.held.discard(note)
        elif msg.type in ('pitchwheel', 'aftertouch', 'polytouch'):
            self.port.send(msg.copy(channel=0))
        elif msg.type == 'control_change' and msg.control in self.KNOB_MAP:
            self.port.send(msg.copy(channel=0, control=self.KNOB_MAP[msg.control]))
        elif msg.type == 'control_change' and msg.control in (1, 64):
            self.port.send(msg.copy(channel=0))
            if msg.control == 64:
                self.sustain = msg.value >= 64

    def release(self):
        try:
            for note in sorted(self.held):
                self.port.send(mido.Message('note_off', channel=0, note=note, velocity=0))
            if self.sustain:
                self.port.send(mido.Message('control_change', channel=0, control=64, value=0))
        except (OSError, RuntimeError):
            pass
        finally:
            self.held.clear()
            self.sustain = False


CONTROL_PAGE = """<!DOCTYPE html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RaspiSync Control</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#101419;color:#f2f5f9;font:16px system-ui,sans-serif}
main{max-width:500px;margin:auto;padding:24px}h1{font-size:24px;margin:0 0 6px}p{color:#9ca8b5;margin:0 0 20px}
section{background:#192129;border:1px solid #303c48;border-radius:18px;padding:20px;margin:18px 0}
h2{font-size:14px;color:#aab6c3;letter-spacing:1px;text-transform:uppercase;margin:0 0 16px}
.row{display:flex;gap:10px;align-items:center}button{font:inherit;color:#fff;background:#293542;border:1px solid #435363;border-radius:12px;padding:14px;cursor:pointer;flex:1;min-height:48px}
button[hidden]{display:none!important}button.active{background:#164f62;border-color:#53d1f1}button:disabled{opacity:.5;cursor:default}button:focus-visible{outline:2px solid #62d9f4}
#bpm{font-size:58px;font-weight:700;text-align:center;flex:2;min-width:100px;font-variant-numeric:tabular-nums}
small{display:block;color:#9ca8b5;margin-top:12px}#error{color:#ffb2a8;min-height:22px}.status{color:#7ae0c3}
</style><main><h1>RaspiSync</h1><p>Temporary encoder &amp; USB MIDI clock</p>
<section><h2>Keyboard destination</h2><div class="row">
<button data-target="black" hidden>Black / Skiff</button><button data-target="white" hidden>White / Shrub</button></div><div class="row" style="margin-top:10px"><button data-target="smk37" hidden>SMK37 / Shrub</button></div>
<div class="row" style="margin-top:10px"><button data-target="auto">Auto</button><button data-target="off">Off</button></div>
<small id="devices">Connecting…</small><small id="route"></small><small id="layer"></small>
<small>Mixer stays on Black (Skiff).</small></section>
<section><h2>Master tempo</h2><div class="row"><button id="minus" aria-label="Decrease BPM">−</button><div id="bpm">120</div><button id="plus" aria-label="Increase BPM">+</button></div>
<small style="text-align:center;margin:0 0 20px">BPM · 24 PPQN USB MIDI</small>
<div class="row"><button id="start">Start</button><button id="stop">Stop</button></div><small id="clock"></small></section>
<div id="error" role="status"></div></main>
<script>
let state=null, pending=false;
const el=id=>document.getElementById(id);
function render(s){state=s;el('bpm').textContent=s.bpm;
 document.querySelectorAll('[data-target]').forEach(b=>{const t=b.dataset.target;b.hidden=['black','white','smk37'].includes(t)&&!s[t];b.classList.toggle('active',t===s.target);b.disabled=pending||b.hidden;});
 document.querySelectorAll('section .row').forEach(row=>{if(row.querySelector('[data-target]'))row.style.display=Array.from(row.querySelectorAll('[data-target]')).some(b=>!b.hidden)?'flex':'none';});
 el('devices').textContent=[s.black?'Black / Skiff':null,s.white?'White / Shrub':null,s.smk37?'SMK37 / Shrub':null].filter(Boolean).join(' · ')||'No synth connected';
 el('route').textContent=(s.keyboard||'No keyboard')+' → '+(s.target==='off'?'Off':({black:'Black / Skiff',white:'White / Shrub',smk37:'SMK37 / Shrub'}[s.route]||'No synth'));
 el('layer').textContent='Mixer knobs: '+(s.mixer_layer||'Unavailable');
 el('start').classList.toggle('active',s.running);el('start').disabled=pending||s.running||(!s.black&&!s.white&&!s.smk37);
 el('stop').disabled=pending||!s.running;
 el('minus').disabled=pending||s.bpm<=30;el('plus').disabled=pending||s.bpm>=300;
 el('clock').textContent=s.running?'Clock running → '+(s.clock_targets.join(' + ')||'starting'):'Clock stopped';
}
async function refresh(){if(pending)return;try{const r=await fetch('/api/state',{cache:'no-store'});if(!r.ok)throw Error('Host unavailable');if(!pending){render(await r.json());el('error').textContent='';}}catch(e){el('error').textContent='HostPi not responding';}}
async function command(data){if(pending)return;pending=true;try{const r=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json','X-RaspiSync-Token':'__TOKEN__'},body:JSON.stringify(data)});if(!r.ok)throw Error(await r.text());render(await r.json());el('error').textContent='';}catch(e){el('error').textContent=e.message;}finally{pending=false;if(state)render(state);}}
document.querySelectorAll('[data-target]').forEach(b=>b.onclick=()=>command({target:b.dataset.target}));
el('minus').onclick=()=>state&&command({bpm:Math.max(30,state.bpm-1)});el('plus').onclick=()=>state&&command({bpm:Math.min(300,state.bpm+1)});
el('start').onclick=()=>command({running:true});el('stop').onclick=()=>command({running:false});
refresh();setInterval(refresh,500);
</script></html>"""


class LiveControl:
    """Local web control plus a dedicated, monotonic USB MIDI clock worker."""
    def __init__(self):
        self.cv = threading.Condition()
        self.target = 'auto'
        self.route = None
        self.keyboard = None
        self.mixer_layer = None
        self.bpm = 120
        self.running = False
        self.last_transport_change = float('-inf')
        self.black_playing = None
        self.outputs = {}
        self.active = {}
        self.closed = False
        self.token = secrets.token_urlsafe(24)
        self.worker = threading.Thread(target=self.clock_loop, daemon=True)
        self.worker.start()
        self.server = None

    def snapshot_locked(self):
        return {'target': self.target, 'route': self.route, 'bpm': self.bpm,
                'keyboard': self.keyboard, 'mixer_layer': self.mixer_layer,
                'running': self.running, 'black': 'black' in self.outputs,
                'white': 'white' in self.outputs, 'smk37': 'smk37' in self.outputs, 'clock_targets': list(self.active)}

    def snapshot(self):
        with self.cv:
            return self.snapshot_locked()

    def set_controls(self, data):
        if not isinstance(data, dict) or not data or set(data)-{'target', 'bpm', 'running'}:
            raise ValueError('Invalid control request')
        if 'target' in data and data['target'] not in ('auto', 'black', 'white', 'smk37', 'off'):
            raise ValueError('Invalid keyboard destination')
        if 'bpm' in data and (type(data['bpm']) is not int or not 30 <= data['bpm'] <= 300):
            raise ValueError('BPM must be 30–300')
        if 'running' in data and type(data['running']) is not bool:
            raise ValueError('Invalid transport state')
        with self.cv:
            if data.get('running') is True and not self.outputs:
                raise ValueError('Connect a synth first')
            if 'running' in data:
                self.transport_locked(data['running'], 'web')
            for key, value in data.items():
                if key != 'running':
                    setattr(self, key, value)
            self.cv.notify_all()
            return self.snapshot_locked()

    def transport_locked(self, running, source):
        if running == self.running or (running and not self.outputs):
            return False
        self.running = running
        self.last_transport_change = time.monotonic()
        log('Master transport:', 'START' if running else 'STOP', 'from', source)
        self.cv.notify_all()
        return True

    def transport_message(self, source, msg):
        """Consume realtime transport and SMC transport controls globally."""
        if msg.type in ('start', 'continue', 'stop'):
            running = msg.type != 'stop'
            with self.cv:
                # A device may echo the host's command. An identical command
                # is idempotent; discard contradictory echoes during settling.
                if source in ('fm_in', 'shrub_in'):
                    if running == self.running or time.monotonic()-self.last_transport_change < .30:
                        return True
                self.transport_locked(running, source)
            return True
        if msg.type in ('clock', 'songpos'):
            return True  # Pi is clock master; never forward another clock.
        if (source == 'smc' and TRANSPORT_ENABLED and MIXER_ENABLED and
                msg.type == 'control_change' and msg.channel == 0 and msg.control in (52, 53)):
            if msg.value >= 64:
                with self.cv:
                    self.transport_locked(msg.control == 52, 'SMC')
            return True
        return False

    def observe_black(self, playing):
        # Skiff reports its real playback state in editor command 76. Use an
        # observed edge, not a static mismatch (which might be a delayed reply).
        with self.cv:
            previous = self.black_playing
            self.black_playing = playing
            if previous is None or previous == playing:
                return
            if playing == self.running:
                return
            # A real observed edge must not be silently lost in a long lockout.
            # Keep the short echo guard used for standard realtime messages.
            if time.monotonic()-self.last_transport_change < .30:
                log('Skiff status edge inside echo guard:', playing)
                return
            self.transport_locked(playing, 'Skiff play status')

    def reset_black(self):
        with self.cv:
            self.black_playing = None

    def select_route(self, black, white, smk37=False):
        with self.cv:
            target = self.target
        if target == 'off':
            return None
        if target == 'auto':
            return 'black' if black else 'white' if white else 'smk37' if smk37 else None
        return target if {'black': black, 'white': white, 'smk37': smk37}.get(target, False) else None

    def report_route(self, route):
        with self.cv:
            self.route = route
            display_event('route', route)

    def report_ui(self, keyboard, mixer_layer):
        # Called by the router on changes and a low-rate heartbeat, not the clock worker.
        with self.cv:
            self.keyboard, self.mixer_layer = keyboard, mixer_layer
            status = {'keyboard': keyboard, 'mixer_layer': mixer_layer, 'target': self.target}
        display_event('keyboard_ui', status)

    def add_output(self, key, port):
        with self.cv:
            self.outputs[key] = port
            self.cv.notify_all()

    def remove_output(self, key):
        # Hold the same lock as the clock worker so no sends race with port.close().
        with self.cv:
            port = self.active.pop(key, None)
            if port is not None:
                self.send_rt(port, 'stop')
            self.outputs.pop(key, None)
            if self.running and not self.active and not self.outputs:
                self.transport_locked(False, 'USB disconnect')
            self.cv.notify_all()

    @staticmethod
    def send_rt(port, kind):
        try:
            port.send(mido.Message(kind))
            return True
        except (OSError, RuntimeError):
            return False

    def clock_loop(self):
        deadline = None
        last_bpm = None
        last_display = float('-inf')
        displayed_playing = None
        was_running = False
        with self.cv:
            while not self.closed:
                now = time.monotonic()
                if self.running and not was_running:
                    # Start both devices on the same host beat, including a
                    # device that requested Start. Never forward incoming ticks.
                    self.active = {k:p for k,p in self.outputs.items() if self.send_rt(p, 'start')}
                    log('Transport START destinations:', list(self.active), 'available:', list(self.outputs))
                    if not self.active:
                        self.transport_locked(False, 'no clock destinations')
                    else:
                        deadline = now
                        display_event('start', now)
                if not self.running and was_running:
                    for port in self.outputs.values():
                        if not self.send_rt(port, 'stop'):
                            log('Transport STOP send failed')
                    self.active.clear()
                    display_event('stop', now)
                was_running = self.running
                # The screen consumes the exact existing two-element UDP protocol.
                # Refresh even at idle so its 4-second state timeout never fires.
                if now-last_display >= .5 or last_bpm != self.bpm or displayed_playing != self.running:
                    display_event('bpm', self.bpm)
                    display_event('playing', self.running)
                    display_event('route', self.route)
                    last_display = now
                    displayed_playing = self.running
                interval = 60.0 / (self.bpm * 24)
                if deadline is None:
                    deadline = now
                elif last_bpm is not None and last_bpm != self.bpm:
                    deadline = now + interval
                last_bpm = self.bpm
                if not self.outputs:
                    deadline = None
                    self.cv.wait(.5)
                    continue
                if now < deadline:
                    self.cv.wait(min(deadline-now, .5))
                    continue
                # Standard MIDI clock also runs while stopped, allowing local
                # Play requests on externally synced devices and idle tempo lock.
                destinations = self.active if self.running else self.outputs
                for key, port in list(destinations.items()):
                    if not self.send_rt(port, 'clock') and self.running:
                        self.active.pop(key, None)
                if self.running:
                    if self.active:
                        display_event('clock', time.monotonic())
                    else:
                        self.transport_locked(False, 'clock destinations lost')
                deadline += interval
                if deadline <= now:
                    deadline = now + interval  # never burst overdue ticks
            for port in self.active.values():
                self.send_rt(port, 'stop')
            self.active.clear()
            display_event('stop', time.monotonic())

    def start_web(self):
        control = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def reply(self, status, body, kind='text/plain; charset=utf-8'):
                data = body.encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == '/':
                    self.reply(200, CONTROL_PAGE.replace('__TOKEN__', control.token), 'text/html; charset=utf-8')
                elif self.path == '/api/state':
                    self.reply(200, json.dumps(control.snapshot()), 'application/json')
                else:
                    self.reply(404, 'Not found')

            def do_POST(self):
                if self.path != '/api/control':
                    self.reply(404, 'Not found')
                    return
                if self.headers.get('X-RaspiSync-Token') != control.token:
                    self.reply(403, 'Reload the control page')
                    return
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                    if not 0 < size <= 1024 or self.headers.get('Content-Type') != 'application/json':
                        raise ValueError('Invalid request')
                    data = json.loads(self.rfile.read(size))
                    result = control.set_controls(data)
                except (ValueError, UnicodeError) as exc:
                    self.reply(400, str(exc))
                    return
                self.reply(200, json.dumps(result), 'application/json')

        port = int(os.getenv('HOSTPI_WEB_PORT', '8765'))
        try:
            self.server = ThreadingHTTPServer(('0.0.0.0', port), Handler)
        except OSError as exc:
            log('Web control unavailable:', exc)
            return
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        log('RaspiSync web control listening on port', port)

    def close(self):
        with self.cv:
            self.closed = True
            self.cv.notify_all()
        self.worker.join(2)
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()


def connect_and_run(control):
    mido.set_backend('mido.backends.rtmidi/LINUX_ALSA')
    ports = {}
    bridge = None
    shrub = None
    smk_synth = None
    smk_local = None
    route = None
    hid = None
    last_scan = -10
    last_display_activity = -10
    last_ui = -10
    last_ui_state = None
    discovered = {}
    log('RaspiSync | SMK37 / M32 routing, Shift cutoff and LED pulse')
    specs = {
        'fm': ('Felucca MIDI', False),
        'fm_in': ('Felucca MIDI', True),
        'shrub': ('M-VAVE FM-1', False),
        'shrub_in': ('M-VAVE FM-1', True),
        'kb': (None, True),  # selected from supported keyboard names
        'smk_out': (None, False),  # exact selected SMK37 input's matching output
        'smc': ('SINCO SMC-Mixer-Master', True),
        'smc_out': ('SINCO SMC-Mixer-Master', False),
    }
    def detach(key):
        nonlocal bridge, shrub, smk_synth, smk_local, route, hid
        if key not in ports:
            return
        if key in ('kb', 'shrub') and shrub is not None:
            shrub.release()
        if key == 'kb' and 'smk_out' in ports:
            detach('smk_out')
        if key == 'smk_out':
            if smk_synth is not None:
                smk_synth.release()
            control.remove_output('smk37')
            smk_synth = None
            smk_local = None
        if key == 'shrub':
            control.remove_output('white')
            shrub = None
        if key == 'fm':
            control.remove_output('black')
        if key == 'fm_in':
            control.reset_black()
        if key in ('fm', 'fm_in') and bridge and route == 'black':
            try:
                bridge.release_keyboard_notes()
            except (OSError, RuntimeError):
                pass
            route = None
            control.report_route(None)
        if key == 'kb' and hid is not None:
            os.close(hid)
            hid = None
        if bridge and key == 'kb':
            try:
                bridge.release_keyboard_notes()
            except (OSError, RuntimeError):
                pass
            bridge.keyboard_held.clear()
            bridge.keyboard_sustain.clear()
            bridge.last_hid = None
            for st in bridge.cutoff_state():
                st['pickup']['m32'] = pickup_state()
            if hid is not None:
                os.close(hid)
                hid = None
        if bridge and key in ('smc', 'smc_out'):
            bridge.reset_mixer_pickup()
            bridge.button_down.clear()
            bridge.filter_test_previous = None
            bridge.smc_out = None
            bridge.native_shift = False
        if bridge and key in ('fm', 'fm_in'):
            bridge.save_levels(force=True)
            bridge = None
        name, port = ports.pop(key)
        try:
            port.close()
        except (OSError, RuntimeError):
            pass
        log('USB disconnected:', key, name)
    try:
        while RUN:
            now = time.monotonic()
            if now-last_scan >= 0.5:
                last_scan = now
                ins = mido.get_input_names()
                outs = mido.get_output_names()
                # Inventory all ALSA MIDI endpoints, independently of routing.
                current = {}
                for name in set(ins + outs):
                    current[name] = ('input' if name in ins else '') + ('+output' if name in ins and name in outs else 'output' if name in outs else '')
                for name in sorted(discovered.keys() - current.keys()):
                    log('MIDI inventory removed:', name)
                for name in sorted(current):
                    if discovered.get(name) != current[name]:
                        log('MIDI inventory:', name, '|', current[name])
                discovered = current
                for key, (fragment, is_input) in specs.items():
                    names = ins if is_input else outs
                    if key in ports and ports[key][0] not in names:
                        detach(key)
                    if key not in ports:
                        if key == 'kb':
                            matches = keyboard_matches(names)
                        elif key == 'smk_out':
                            matches = smk37_return_matches(names, ports['kb'][0] if 'kb' in ports else '')
                        elif key == 'smc':
                            matches = mixer_matches(names)
                        elif key == 'smc_out':
                            matches = mixer_matches(names, ports['smc'][0]) if 'smc' in ports else []
                        else:
                            matches = [n for n in names if fragment.lower() in n.lower()]
                        if len(matches) == 1:
                            try:
                                port = (mido.open_input if is_input else mido.open_output)(matches[0])
                                ports[key] = (matches[0], port)
                                log('USB connected:', key, matches[0])
                                if key == 'shrub':
                                    shrub = ShrubKeyboard(port)
                                    control.add_output('white', port)
                                elif key == 'smk_out':
                                    smk_synth = ShrubKeyboard(port)
                                    smk_local = ShrubLocalControl(port)
                                    control.add_output('smk37', port)
                                elif key == 'fm':
                                    control.add_output('black', port)
                            except (OSError, RuntimeError) as exc:
                                log('USB open retry:', key, exc)
                if bridge is None and 'fm' in ports and 'fm_in' in ports:
                    bridge = Bridge(ports['fm'][1], None)
                    bridge.master_transport = True
                    bridge.pickup_done = [False]*6
                    bridge.last_snapshot_query = -10
                    log('FM-1 routing ready; requesting live levels')
                if bridge:
                    output = ports['smc_out'][1] if 'smc' in ports and 'smc_out' in ports else None
                    if output is not bridge.smc_out:
                        bridge.smc_out = output
                        bridge.native_shift = bool(output is not None and CUSTOM_MIXER_ENABLED and custom_mixer_port(ports['smc_out'][0]))
                        if output is not None:
                            bridge.feedback_cache.clear()
                            bridge.pickup_last = [None]*6
                            bridge.pickup_done = [False]*6
                            bridge.reset_mixer_pickup()
                            bridge.init_leds()
                            for i, level in enumerate(bridge.levels):
                                if level is not None and (not bridge.native_shift or bridge.snapshot_ready):
                                    bridge.live_pickup_feedback(i, level)
                if HID_ENABLED and 'kb' in ports and keyboard_kind(ports['kb'][0]) == 'm32' and hid is None:
                    path = find_hid()
                    if path:
                        try:
                            hid = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                        except OSError:
                            pass
            next_route = control.select_route(bridge is not None, shrub is not None, smk_synth is not None)
            if next_route != route:
                if route == 'black' and bridge:
                    bridge.release_keyboard_notes()
                elif route == 'white' and shrub:
                    shrub.release()
                elif route == 'smk37' and smk_synth:
                    smk_synth.release()
                route = next_route
                control.report_route(route)
                log('Keyboard destination:', route or 'none')
            if smk_local is not None:
                smk_local.tick(smk_local.local_for_route(route), now)
            for key in ('kb', 'smc', 'fm_in', 'shrub_in'):
                if key not in ports:
                    continue
                try:
                    messages = list(ports[key][1].iter_pending())
                except (OSError, RuntimeError):
                    detach(key)
                    continue
                for msg in messages:
                    try:
                        if key in ('kb','smc') and (msg.type in ('control_change','pitchwheel','aftertouch','polytouch') or (msg.type == 'note_on' and msg.velocity)):
                            if now-last_display_activity >= .25:
                                display_event('activity', now)
                                last_display_activity = now
                        kind = keyboard_kind(ports[key][0]) if key == 'kb' else None
                        if kind == 'smk37':
                            if smk_local is not None and smk_local.receive(msg, now):
                                continue
                            if not smk37_expression(msg):
                                continue
                            # Its own synth plays physical keys locally, never
                            # return arp-processed MIDI to the same keyboard.
                            # External routing waits for acknowledged LOCAL OFF.
                            if route not in ('black', 'white') or smk_local is None or not smk_local.external_ready():
                                continue
                        if control.transport_message(key, msg):
                            continue
                        if key == 'shrub_in':
                            continue  # do not route Shrub notes/CC back into the system
                        if key == 'fm_in' and msg.type == 'sysex':
                            d = tuple(msg.data)
                            if d[:4] == SKIFF_PREFIX + (76,) and len(d) >= 7 and d[4] == 0:
                                control.observe_black(bool(d[5]))
                        if key == 'kb':
                            if route == 'black' and bridge:
                                bridge.keyboard(msg, kind)
                            elif route == 'white' and shrub:
                                shrub.send(msg, kind)
                            elif route == 'smk37' and smk_synth:
                                smk_synth.send(msg, kind)
                        elif bridge:
                            {'smc': bridge.mixer, 'fm_in': bridge.from_skiff}[key](msg)
                    except (OSError, RuntimeError) as exc:
                        log('MIDI routing error:', exc)
                        last_scan = -10
                        break
            if bridge:
                try:
                    with control.cv:
                        playing = control.running
                    if bridge.transport_playing != playing:
                        bridge.transport_playing = playing
                        bridge.sync_leds()
                    bridge.poll_snapshot()
                    bridge.refresh_activity()
                    bridge.refresh_shift_led()
                    bridge.save_levels()
                except (OSError, RuntimeError) as exc:
                    log('MIDI maintenance retry:', exc)
                    last_scan = -10
            keyboard = {'smk37': 'SMK37', 'm32': 'M32'}.get(keyboard_kind(ports['kb'][0])) if 'kb' in ports else None
            layer = ('CUTOFF' if bridge.shift_layer else 'FX') if bridge and 'smc' in ports else None
            ui_state = (keyboard, layer, route)
            if ui_state != last_ui_state or now-last_ui >= .5:
                control.report_ui(keyboard, layer)
                last_ui_state, last_ui = ui_state, now
            if hid is not None:
                try:
                    ready, _, _ = select.select([hid], [], [], 0)
                    if ready:
                        data = os.read(hid, 64)
                        if data and bridge and route == 'black':
                            bridge.hid(data)
                except (OSError, RuntimeError):
                    os.close(hid)
                    hid = None
                    if bridge:
                        bridge.last_hid = None
            time.sleep(0.003)
    finally:
        if bridge:
            try:
                bridge.save_levels(force=True)
                bridge.close_leds()
            except (OSError, RuntimeError):
                pass
        for key in list(ports):
            detach(key)
        control.report_route(None)
        control.report_ui(None, None)
        if hid is not None:
            os.close(hid)


def main():
    control = LiveControl()
    try:
        control.start_web()
        while RUN:
            try:
                connect_and_run(control)
            except (OSError, RuntimeError, IOError) as err:
                if RUN:
                    log('Waiting for USB devices / reconnecting:', str(err))
                    time.sleep(RETRY_SECONDS)
    finally:
        control.close()


if __name__ == '__main__':
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    main()
