#!/usr/bin/env python3
"""HostPi v2.2-test - NI M32 + SMC-Mixer -> Skiff FM-1 USB MIDI bridge.

M32 keys/knobs: channel 16 (AUTO CHANNEL) by default, exactly as working v0.4.
SMC faders: 1-6 levels, 7 optional FX-layer filter, 8 software master.
SMC CC20-25: track mute toggles. CC30-35: per-track FX sends.
SMC channel-strip activity LEDs: MIDI note feedback from Skiff NOTES OUT ALL.
M32 HID encoder: rotate SELECT, LR ALGORITHM, UD PRESETS, push SEL.

Needs mido, python-rtmidi and ALSA USB MIDI. This script never changes firmware.
"""
import glob
import json
import os
from pathlib import Path
import tempfile
import select
import signal
import time

import mido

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
        self.button_map = self.load_button_map()
        self.filter_position = None
        self.filter_active = False
        self.insert_saved = {}
        self.filter_queue = {}
        self.filter_tick = 0.0
        self.filter_sent = {}
        self.insert_outbox = {}
        self.insert_wait = None
        self.insert_pending = {}
        self.fx_pickup = {}
        self.shift_layer = False
        self.filter_pickup = set()
        self.filter_previous = {}
        self.filter_raw = {}
        self.filter_smooth = {}
        self.filter_stable = {}
        self.filter_side = {}
        self.pickup_targets = None
        self.feedback_cache = {}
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
        if self.insert_wait and now - self.insert_wait[1] > 0.3:
            log('Insert command timeout', self.insert_wait[0])
            self.insert_wait = None
        if self.insert_wait is None and self.insert_outbox:
            key = next(iter(self.insert_outbox))
            data = self.insert_outbox.pop(key)
            self.fm.send(mido.Message('sysex', data=data))
            self.insert_wait = (key, now)
        if self.shift_layer and now - self.filter_tick >= 0.035:
            self.filter_tick = now
            for track, raw in self.filter_raw.items():
                prev = self.filter_smooth.get(track, 64.0)
                smooth = prev + 0.75 * (raw-prev)
                if abs(raw-smooth) < 1:
                    smooth = float(raw)
                self.filter_smooth[track] = smooth
                value = round(smooth)
                side = self.filter_side.get(track, 0)
                if side and (value-64)*side <= 5:
                    side = 0
                if not side and abs(value-64) >= 10:
                    side = 1 if value > 64 else -1
                self.filter_side[track] = side
                if not side:
                    value = 64
                stable = self.filter_stable.get(track, 64)
                if abs(value-stable) >= 3 or (value in (0,64,127) and value != stable):
                    self.filter_stable[track] = value
                    self.filter_queue[track] = value
            if self.filter_queue:
                track = next(iter(self.filter_queue))
                value = self.filter_queue.pop(track)
                self.track_filter(track, value)
        for track, (_, _, started) in list(self.insert_pending.items()):
            if now - started > 3.0:
                del self.insert_pending[track]
                log('Insert read timeout on track', track+1)
        if self.filter_active and now - getattr(self, 'filter_last_move', now) > 0.65:
            # Skiff documents OCT+ while FX is held as keeping the macros.
            self.remote(115, 127)
            time.sleep(0.040)
            self.remote(115, 0)
            self.remote(102, 0)
            self.filter_active = False
        if SKIFF_LIVE_READ and now - self.last_snapshot_query >= 2.0:
            self.last_snapshot_query = now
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
        for i, track in enumerate(tracks):
            target = track[2]
            # Software master/mute/solo alter reported output levels; do not
            # interpret those scaled levels as independent physical targets.
            if self.master != 127 or self.master_muted or self.muted[i] or any(self.solo) or track[3]:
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

    def led(self, key, enabled, force=False):
        if not LED_ENABLED or self.smc_out is None:
            return
        note = self.led_profile.get(key)
        if note is None:
            return
        enabled = bool(enabled)
        if not force and self.led_cache.get(key) == enabled:
            return
        self.smc_out.send(mido.Message('note_on', channel=LED_CHANNEL,
                                      note=note, velocity=127 if enabled else 0))
        self.led_cache[key] = enabled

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

    def insert_param(self, track, param, value=None):
        data = SKIFF_PREFIX + (31, track, param)
        if value is not None:
            v = value + 8192
            data += (v & 127, v >> 7)
        if value is not None:
            key = (track, param)
            if self.filter_sent.get(key) == value:
                return
            self.filter_sent[key] = value
        self.insert_outbox[track, param] = data

    def track_filter(self, track, value):
        if track not in self.insert_saved:
            if track not in self.insert_pending:
                self.insert_pending[track] = ({}, value, time.monotonic())
                self.insert_param(track, 121)
            else:
                old, _, started = self.insert_pending[track]
                self.insert_pending[track] = (old, value, started)
            return
        strength = abs(value - 64)
        if strength <= 6:
            self.insert_param(track, 125, 0)
            return
        amount = min(1, (strength - 6) / 57)
        self.insert_param(track, 124, 0 if value < 64 else 127)
        self.insert_param(track, 122, round(127 - 100*amount) if value < 64 else round(80*amount))
        self.insert_param(track, 125, 64)
        log('Filter target', track+1, value, 'cutoff', round(127 - 100*amount) if value < 64 else round(80*amount), 'mix', 64)

    def restore_inserts(self):
        self.filter_queue.clear()
        self.insert_outbox.clear()
        self.filter_sent.clear()
        self.insert_pending.clear()
        for track, old in self.insert_saved.items():
            for p in range(121, 125):
                self.insert_param(track, p, old[p])
            self.insert_param(track, 125, old[125])
        self.insert_saved.clear()

    def from_skiff(self, msg):
        if msg.type == 'sysex':
            d = tuple(msg.data)
            if d[:4] == SKIFF_PREFIX + (31,) and len(d) == 8:
                track, param, lo, hi = d[4:]
                if self.insert_wait and self.insert_wait[0] == (track, param):
                    self.insert_wait = None
                actual = (lo | hi << 7) - 8192
                if track in self.insert_saved and (track, param) in self.filter_sent and actual != self.filter_sent[track, param]:
                    log('Insert reply differs', track+1, param, actual, 'latest requested', self.filter_sent[track,param])
                if self.shift_layer and track in self.insert_pending and 121 <= param <= 125:
                    old, value, started = self.insert_pending[track]
                    old[param] = (lo | hi << 7) - 8192
                    if len(old) < 5:
                        self.insert_param(track, next(p for p in range(121,126) if p not in old))
                    if len(old) == 5:
                        del self.insert_pending[track]
                        if not (0 <= old[121] <= 9 and all(0 <= old[p] <= 127 for p in range(122,126))):
                            log('Invalid insert snapshot; skipping filter')
                            return
                        self.insert_saved[track] = old
                        self.insert_param(track, 125, 0)
                        self.insert_param(track, 121, 9)
                        self.insert_param(track, 123, 16)
                        self.track_filter(track, value)
                return
            try:
                snap = decode_track_snapshot(msg.data)
            except ValueError as exc:
                log('Ignored malformed TRACK response:', exc)
                snap = None
            if snap is not None:
                actual, _tracks = snap
                self.apply_live_levels(_tracks)
                if self.selected != actual:
                    if RELEASE_HELD_ON_SELECT:
                        self.release_keyboard_notes()
                    self.selected = actual
                    self.sync_leds()
                    log('Skiff selected track confirmed:', actual + 1)
            return
        # Only trust actual received real-time transport events. Skiff may not emit them.
        if msg.type in ('start', 'continue'):
            self.transport_playing = True
            self.sync_leds()
        elif msg.type == 'stop':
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

    def close_leds(self):
        self.restore_inserts()
        for data in self.insert_outbox.values():
            self.fm.send(mido.Message('sysex', data=data))
            time.sleep(0.05)
        self.insert_outbox.clear()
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

    def keyboard(self, msg):
        # Remember the *original* channel for every Note On, even if the
        # physical Select changes before the matching Note Off arrives.
        channel = self.keyboard_channel(msg)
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
            log('M32:', msg, '->', out)

    def mixer(self, msg):
        if msg.type != 'control_change' or not MIXER_ENABLED:
            return
        if msg.channel != 0:
            return
        cc, val = msg.control, msg.value
        if cc == 58:
            if self.shift_layer and val < 64:
                self.restore_inserts()
            if not self.shift_layer and val >= 64:
                self.filter_pickup.clear()
                self.filter_previous.clear()
                self.filter_raw.clear()
                self.filter_smooth.clear()
                self.filter_stable.clear()
                self.filter_side.clear()
            self.shift_layer = val >= 64
            self.led_profile['shift'] = 86
            self.led('shift', self.shift_layer)
            log('Shift', self.shift_layer)
            return
        if getattr(self, 'shift_layer', False) and 30 <= cc <= 35:
            i = cc - 30
            self.fx_pickup[i] = val
            previous = self.filter_previous.get(i)
            self.filter_previous[i] = val
            if i not in self.filter_pickup:
                if abs(val-64) > 5 and (previous is None or (previous-64)*(val-64) > 0):
                    return
                self.filter_pickup.add(i)
                self.filter_raw[i] = 64
                self.filter_smooth[i] = 64.0
                self.filter_stable[i] = 64
                return
            self.filter_raw[i] = val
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
            if i in self.fx_pickup:
                previous = self.fx_pickup[i]
                target = self.fx_sends[i] if self.fx_touched[i] else 0
                self.fx_pickup[i] = val
                if abs(val-target) > 2 and (previous-target)*(val-target) > 0:
                    return
                del self.fx_pickup[i]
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
        # Experimental: relative movement only, no assumed absolute Skiff state.
        shifted = getattr(self, 'shift_layer', False)
        previous = getattr(self, 'filter_test_previous', None)
        self.filter_test_previous = (shifted, value)
        if previous is None or previous[0] != shifted:
            return
        delta = value - previous[1]
        if not delta:
            return
        if not self.filter_active:
            self.remote(102, 127)
            self.filter_active = True
            time.sleep(0.040)
        self.filter_last_move = time.monotonic()
        self.relative(116, delta if shifted else -delta)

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
                log('SMC SELECT track', idx + 1, '(M32 routed, LED updated)')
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


def run_connected(fm, kb, smc, fm_in, smc_out):
    hid = None
    snapshot = None
    if SKIFF_LIVE_READ:
        try:
            snapshot = read_skiff_snapshot(fm, fm_in)
        except (ValueError, TimeoutError, OSError) as exc:
            log('WARNING: live FM-1 readback unavailable:', exc)
    bridge = Bridge(fm, smc_out, snapshot=snapshot)
    try:
        # Explicitly clear per-track FX send values on every connection.
        # This is intentional: user wants Skiff to load dry until a physical
        # FX knob is used. Can be disabled via HOSTPI_FX_ZERO_ON_CONNECT=0.
        if FX_ZERO_ON_CONNECT:
            for ch in range(6):
                bridge.cc(ch, FX_CC, 0)
                bridge.fx_sent[ch] = 0
            log('FX sends initialised to 0 on tracks 1-6 (dry startup)')
        bridge.init_leds()
        if LED_ENABLED:
            log('LED MIDI feedback active. LEDs will react only if SMC button feedback-note assignments match led_profile.json.')
        if snapshot is not None:
            bridge.apply_live_levels(snapshot[1])
        if HID_ENABLED:
            path = find_hid()
            if path:
                try:
                    hid = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                    log('HID:', path)
                except OSError as err:
                    log('HID unavailable:', err)
            else:
                log('M32 HID not detected; ordinary MIDI still works')
        log('READY: M32, six-strip mix, status LEDs and Skiff note activity. Ctrl+C stops.')
        while RUN:
            work = False
            for msg in kb.iter_pending():
                bridge.keyboard(msg)
                work = True
            for msg in smc.iter_pending():
                bridge.mixer(msg)
                work = True
            for msg in fm_in.iter_pending():
                bridge.from_skiff(msg)
                work = True
            bridge.poll_snapshot()
            bridge.refresh_activity()
            bridge.save_levels()
            if hid is not None:
                ready, _, _ = select.select([hid], [], [], 0)
                if ready:
                    data = os.read(hid, 64)
                    if data:
                        bridge.hid(data)
                        work = True
            if not work:
                time.sleep(0.003)
    finally:
        try:
            bridge.save_levels(force=True)
            bridge.close_leds()
        except OSError:
            pass
        if hid is not None:
            os.close(hid)


def connect_and_run():
    mido.set_backend('mido.backends.rtmidi/LINUX_ALSA')
    kb_name = choose(mido.get_input_names(), 'KOMPLETE KONTROL M32')
    smc_name = choose(mido.get_input_names(), 'SINCO SMC-Mixer-Master')
    fm_name = choose(mido.get_output_names(), 'Felucca MIDI')
    fm_in_name = choose(mido.get_input_names(), 'Felucca MIDI')
    smc_out_name = choose(mido.get_output_names(), 'SINCO SMC-Mixer-Master')
    log('RaspiSync v2.14 filter diagnostic | M32:', kb_name, '| SMC:', smc_name, '| FM1:', fm_name)
    log('Keyboard channel:', KB_CHANNEL or 'unchanged', '| Skiff REMOTE channel:', REMOTE_CHANNEL)
    log('Tracks 1-6, global FX fader 7, master fader 8:', MASTER_ENABLED, '| per-track FX CC:', FX_CC)
    log('Screen navigation:', 'experimental ON' if SCREEN_NAV_ENABLED else 'OFF (safe)', '| Fader memory:', LEVELS_FILE)
    log('LED feedback:', LED_ENABLED, '| configured notes:', LED_PROFILE, '| activity-on-select:', ACTIVITY_BUTTONS, '| manual pickup:', PICKUP_FEEDBACK, '| HID navigation:', NAV_ENABLED)
    with mido.open_output(fm_name) as fm, \
         mido.open_input(kb_name) as kb, \
         mido.open_input(smc_name) as smc, \
         mido.open_input(fm_in_name) as fm_in, \
         mido.open_output(smc_out_name) as smc_out:
        run_connected(fm, kb, smc, fm_in, smc_out)


def main():
    while RUN:
        try:
            connect_and_run()
        except (OSError, RuntimeError, IOError) as err:
            if RUN:
                log('Waiting for USB devices / reconnecting:', str(err))
                time.sleep(RETRY_SECONDS)


if __name__ == '__main__':
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    main()