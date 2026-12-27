"""Hardware-free regression tests; use real mido when installed."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

try:
    import mido
except ModuleNotFoundError:
    # Only the test runner uses this minimal MIDI message stand-in.
    class Message:
        def __init__(self, kind, **kwargs):
            self.type = kind
            if kind in ('note_on', 'note_off', 'control_change', 'pitchwheel',
                        'aftertouch', 'polytouch'):
                self.channel = 0
            self.__dict__.update(kwargs)
        def copy(self, **kwargs):
            data = dict(self.__dict__)
            kind = data.pop('type')
            data.update(kwargs)
            return Message(kind, **data)
    mido = types.SimpleNamespace(Message=Message)
    sys.modules['mido'] = mido

spec = importlib.util.spec_from_file_location('hostpi', Path(__file__).resolve().parents[1] / 'hostpi.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)

class Port:
    def __init__(self):
        self.messages = []
    def send(self, msg):
        self.messages.append(msg)

def cc(control, value, channel=0):
    return mido.Message('control_change', channel=channel, control=control, value=value)

class TestShrubLocal(unittest.TestCase):
    HELLO = tuple(bytes.fromhex('08003b272d40077f03000000013a000056322e373400'))

    def setUp(self):
        self.port = Port()
        self.local = host.ShrubLocalControl(self.port)

    def reply(self, opcode, data, rc=0, seq=None):
        seq = self.local.sequence if seq is None else seq
        return self.local.receive(mido.Message('sysex', data=(0x22, 0x24, 0x35, opcode+16, seq, rc) + tuple(data)), 0.1)

    def handshake(self, desired=False):
        self.local.tick(desired, 0)
        self.assertEqual(tuple(self.port.messages[-1].data), (0x22,0x24,0x35,0x20,81))
        self.assertTrue(self.reply(0x20,self.HELLO))
        self.local.tick(desired, .1)

    def test_verified_commands_and_ack_guard(self):
        self.handshake()
        self.assertEqual(tuple(self.port.messages[-1].data), (0x22,0x24,0x35,0x23,82,0,5,127,5,109,0,0,0,0))
        self.assertFalse(self.local.external_ready())
        self.assertFalse(self.reply(0x23,(1,0),seq=81))
        self.assertTrue(self.reply(0x23,(1,0)))
        self.assertTrue(self.local.external_ready())
        self.local.tick(True,.2)
        self.assertFalse(self.local.external_ready())
        self.assertEqual(tuple(self.port.messages[-1].data), (0x22,0x24,0x35,0x23,83,0,5,127,5,109,100,0,0,0))
        self.reply(0x23,(2,0))
        self.local.tick(True,.3)
        self.assertEqual(len(self.port.messages),3)
        self.assertTrue(self.local.confirmed)

    def test_unknown_version_never_writes(self):
        self.local.tick(False,0)
        self.reply(0x20,self.HELLO[:-1]+(49,0))
        self.local.tick(False,1)
        self.assertEqual(len(self.port.messages),1)
        self.assertFalse(self.local.external_ready())

    def test_route_change_during_pending_write(self):
        self.handshake(True)
        self.local.tick(False,.2)
        self.assertFalse(self.local.external_ready())
        self.reply(0x23,(1,0))
        self.local.tick(False,.3)
        self.assertFalse(self.local.external_ready())
        self.reply(0x23,(2,0))
        self.assertTrue(self.local.external_ready())

    def test_timeout_and_negative_reply_no_external_notes(self):
        self.handshake()
        self.reply(0x23,(),rc=1)
        self.assertFalse(self.local.external_ready())
        self.local.tick(False,1.2)
        self.local.tick(False,2.0)
        self.assertFalse(self.local.external_ready())

    def test_route_policy(self):
        self.assertTrue(self.local.local_for_route('smk37'))
        for route in (None,'black','white'):
            self.assertFalse(self.local.local_for_route(route))


class TestSMK37(unittest.TestCase):
    def setUp(self):
        self.fm = Port()
        self.smc = Port()
        with patch.object(host.Bridge, 'load_levels', return_value=[None]*6), \
             patch.object(host.Bridge, 'load_led_profile', return_value={}), \
             patch.object(host.Bridge, 'load_shift_brightness', return_value=False), \
             patch.object(host.Bridge, 'load_button_map', return_value={78: ('select', 2)}):
            self.bridge = host.Bridge(self.fm, self.smc)
        self.bridge.selected = 1
        self.bridge.skiff_engine_base = 140

    def test_detect_and_prefer_smk(self):
        smk = 'M-VAVE SMK-37:M-VAVE SMK-37 MIDI 1 20:0'
        m32 = 'KOMPLETE KONTROL M32 MIDI 1'
        self.assertEqual(host.keyboard_matches([m32, smk]), [smk])
        self.assertEqual(host.keyboard_matches([m32]), [m32])
        self.assertEqual(host.keyboard_matches(['Felucca MIDI', 'SINCO SMC-Mixer-Master']), [])

    def test_custom_mixer_opt_in_and_performance_only(self):
        stock = 'SINCO SMC-Mixer-Master:SMC MIDI 1 20:0'
        performance = 'SMC-Mixer:SMC-Mixer MIDI 1 21:0'
        config = 'SMC-Mixer:SMC-Mixer MIDI 2 21:1'
        with patch.object(host, 'CUSTOM_MIXER_ENABLED', False):
            self.assertEqual(host.mixer_matches([performance, config]), [])
            self.assertEqual(host.mixer_matches([stock, performance]), [stock])
        with patch.object(host, 'CUSTOM_MIXER_ENABLED', True):
            self.assertEqual(host.mixer_matches([config, performance]), [performance])
            self.assertEqual(host.mixer_matches([performance, config], performance), [performance])
            self.assertEqual(host.mixer_matches([stock, performance]), [stock])

    def test_actual_custom_mixer_port_and_config_exclusion(self):
        perf = 'SMC-Mixer:SMC-Mixer 20:0'
        config = 'SMC-Mixer:SMC-Mixer Config 20:1'
        with patch.object(host, 'CUSTOM_MIXER_ENABLED', True):
            self.assertEqual(host.mixer_matches([config, perf]), [perf])
            self.assertEqual(host.mixer_matches([config, perf], perf), [perf])
        with patch.object(host, 'CUSTOM_MIXER_ENABLED', False):
            self.assertEqual(host.mixer_matches([config, perf]), [])

    def test_native_fader_feedback_ignores_old_snapshot(self):
        b = self.bridge
        b.native_shift = True
        b.snapshot_ready = True
        b.levels = [80]*6
        b.pickup_done = [True]*6
        tracks = [(0,0,80,0,0)]*6
        with patch.object(host, 'PICKUP_FEEDBACK', True), patch.object(b, 'save_levels'):
            b.last_snapshot_query = 10
            with patch.object(host.time, 'monotonic', return_value=10.1):
                b.mixer(cc(40,90))
                b.mixer(cc(40,90))
            with patch.object(host.time, 'monotonic', return_value=10.5):
                b.apply_live_levels(tracks)
            self.assertEqual(b.levels[0],90)
            self.assertTrue(b.pickup_done[0])
            self.assertEqual(len([m for m in self.smc.messages if m.channel==0]),1)
            # A new authoritative external change must still re-arm pickup.
            b.last_snapshot_query=11
            with patch.object(host.time, 'monotonic', return_value=11.1):
                b.apply_live_levels(tracks)
                b.apply_live_levels(tracks)
            self.assertEqual(b.levels[0],80)
            self.assertFalse(b.pickup_done[0])
            self.assertEqual(len([m for m in self.smc.messages if m.channel==0]),2)

    def test_native_shift_led_no_midi_feedback(self):
        self.bridge.led_profile = {'shift': 86, 'mute1': 48}
        self.bridge.native_shift = True
        self.bridge.refresh_shift_led(1)
        self.bridge.led('shift', True, True)
        self.bridge.led('mute1', True, True)
        self.assertEqual([m.note for m in self.smc.messages], [48])

    def test_selected_track_and_note_release(self):
        self.bridge.keyboard(mido.Message('note_on', channel=0, note=60, velocity=91), 'smk37')
        self.bridge.selected = 4
        self.bridge.keyboard(mido.Message('note_off', channel=0, note=60, velocity=64), 'smk37')
        self.assertEqual([x.channel for x in self.fm.messages], [1, 1])
        self.assertEqual(self.fm.messages[0].velocity, 91)
        self.bridge.keyboard(cc(1, 80), 'smk37')
        self.bridge.keyboard(cc(64, 127), 'smk37')
        self.bridge.release_keyboard_notes()
        self.assertEqual(self.fm.messages[-1].value, 0)
        self.assertEqual(self.fm.messages[-1].channel, 4)

    def test_smk_no_accidental_knob_or_transport_mapping(self):
        for control in (7, 11, 14, 21, 23, 74, 91):
            self.bridge.keyboard(cc(control, 90), 'smk37')
        self.bridge.keyboard(mido.Message('start'), 'smk37')
        self.assertEqual(self.fm.messages, [])
        self.bridge.keyboard(mido.Message('pitchwheel', pitch=1234), 'smk37')
        self.assertEqual((self.fm.messages[0].channel, self.fm.messages[0].pitch), (1, 1234))

    def test_shrub_and_m32_mapping(self):
        shrub = host.ShrubKeyboard(self.fm)
        shrub.send(mido.Message('note_on', channel=2, note=55, velocity=50), 'smk37')
        shrub.send(cc(21, 80), 'smk37')
        shrub.send(cc(14, 70), 'm32')
        shrub.release()
        self.assertEqual([(x.type, x.channel) for x in self.fm.messages],
                         [('note_on', 0), ('control_change', 0), ('note_off', 0)])
        self.assertEqual(self.fm.messages[1].control, 74)

    def test_shift_cutoff_and_fx_independent(self):
        b = self.bridge
        b.mixer(cc(30, 25))
        self.assertEqual([(x.control, x.value) for x in self.fm.messages], [(91,25),(94,4)])
        self.fm.messages.clear()
        st = b.cutoff_state()[0]
        st.update(sound=(0, 0), param=144, target=80)
        b.mixer(cc(58, 127))
        for value in (20, 40, 81):
            b.mixer(cc(30, value))
        self.assertEqual(self.fm.messages, [])
        b.mixer(cc(30, 90))
        self.assertEqual([tuple(x.data) for x in self.fm.messages], [host.SKIFF_PREFIX + (31,64,16,90,64)])
        b.mixer(cc(58, 0))
        for value in (90, 70, 25):
            b.mixer(cc(30, value))
        self.assertEqual(len(self.fm.messages), 1)
        b.mixer(cc(30, 30))
        self.assertEqual([(x.control,x.value) for x in self.fm.messages[1:]], [(91,30),(94,4)])
        b.mixer(cc(58, 127))
        b.mixer(cc(30, 31))
        self.assertEqual(len(self.fm.messages), 3)

    def test_all_six_mixer_cutoffs_use_independent_engine_parameters(self):
        b = self.bridge
        for st in b.cutoff_state():
            st.update(sound=(0, 0), param=144, target=80)
        b.mixer(cc(58, 127))
        for i in range(6):
            for v in (10, 80):
                b.mixer(cc(30+i, v))
        self.assertEqual(self.fm.messages, [])
        for i in range(6):
            b.mixer(cc(30+i, 90))
        self.assertEqual([tuple(m.data) for m in self.fm.messages],
                         [host.SKIFF_PREFIX + (31,64+i,16,90,64) for i in range(6)])

    def test_cutoff_requires_supported_engine_readback(self):
        b = self.bridge
        tracks = [(10, 0, 100, 0, 0)] * 6  # unsupported drums
        b.cutoff_snapshot(tracks)
        b.set_shift(True)
        for value in (5, 65, 100):
            b.mixer(cc(31, value))
        self.assertEqual(self.fm.messages, [])
        tracks[1] = (0, 2, 100, 0, 0)
        b.cutoff_snapshot(tracks)
        self.assertEqual(self.fm.messages[-1].type, 'sysex')
        # track 2, parameter 144 encoded as 7-bit ID and high flag
        raw = 8192 + 64
        b.cutoff_reply(host.SKIFF_PREFIX + (31, 65, 16, raw & 127, raw >> 7))
        self.fm.messages.clear()
        for value in (5, 64, 80):
            b.mixer(cc(31, value))
        self.assertEqual([tuple(x.data) for x in self.fm.messages], [host.SKIFF_PREFIX + (31,65,16,80,64)])
        tracks[1] = (10, 3, 100, 0, 0)
        b.cutoff_snapshot(tracks)
        b.mixer(cc(31, 90))
        self.assertEqual(len(self.fm.messages), 1)

    def test_m32_and_mixer_cutoff_pickup_independent(self):
        b = self.bridge
        st = b.cutoff_state()[0]
        st.update(sound=(0,0), param=144, target=60)
        for v in (20,60,70):
            b.keyboard(cc(14,v))
        b.set_shift(True)
        for v in (10,70,80):
            b.mixer(cc(30,v))
        self.assertEqual(self.fm.messages[0].value,70)
        self.assertEqual(tuple(self.fm.messages[1].data),host.SKIFF_PREFIX + (31,64,16,80,64))
        b.keyboard(cc(14,71))
        self.assertEqual(len(self.fm.messages), 2)

    def test_verified_info_and_no_unverified_write(self):
        names = ['ANALOG','-','PHASE','LOFI','SAMPLE','VOICE','TRIO','WHEEL',
                 'GRAIN','PHYS','DRUM','NOISE','FM6','SLICE','DRUM-X']
        info = (host.SKIFF_PREFIX + (1,) + tuple(b'FELUCCA 2.7\0') +
                (15,127,30,64,127) + tuple(b'\0'.join(n.encode() for n in names)+b'\0') +
                (6,16,0x55,1,0,0x4d,1,64,1,0x49,1,20,1,12,1))
        self.assertEqual(host.skiff_engine_base(info),140)
        self.assertIsNone(host.skiff_engine_base(info[:-1]))
        self.assertIsNone(host.skiff_engine_base(info[:-2]+(13,1)))
        b = self.bridge
        b.skiff_engine_base = None
        b.cutoff_state()[0].update(sound=(0,0),param=144,target=60)
        b.set_shift(True)
        for v in (20,60,90):
            b.mixer(cc(30,v))
        self.assertEqual(self.fm.messages,[])
        b.from_skiff(mido.Message('sysex',data=info))
        self.assertEqual(b.skiff_engine_base,140)

    def test_direct_fm6_bipolar_value_and_track_six(self):
        b = self.bridge
        b.cutoff_state()[5].update(sound=(12,0),param=142,target=64)
        b.set_shift(True)
        for v in (10,64,20):
            b.mixer(cc(35,v))
        # 20 - 64 = -44, encoded as 8148 = 63*128 + 84.
        self.assertEqual(tuple(self.fm.messages[-1].data),host.SKIFF_PREFIX + (31,69,14,84,63))

    def test_calibrated_led_breathing_and_hold(self):
        b = self.bridge
        b.shift_brightness = True
        with patch.object(host.time,'monotonic',return_value=10):
            b.init_leds()
            for i in range(1,57):
                b.refresh_shift_led(10 + i * .05)
            values = [x.velocity for x in self.smc.messages]
            self.assertEqual(set(values),set(host.SHIFT_LED_LEVELS))
            b.set_shift(True)
            b.refresh_shift_led(14)
            self.assertEqual(self.smc.messages[-1].velocity,127)
            b.set_shift(False)
            self.assertEqual(self.smc.messages[-1].velocity,0)

    def test_led_pulse_hold_and_disconnect_reset(self):
        b = self.bridge
        with patch.object(host.time, 'monotonic', return_value=10.0):
            b.init_leds()
            b.refresh_shift_led(10.1)
            b.refresh_shift_led(10.7)
            b.set_shift(True)
            b.refresh_shift_led(13.0)
            b.set_shift(False)
            b.refresh_shift_led(10.7)
        self.assertEqual([x.velocity for x in self.smc.messages if x.note == 86], [0,127,0,127,0,127])
        b.set_shift(True)
        b.reset_mixer_pickup()
        self.assertFalse(b.shift_layer)

if __name__ == '__main__':
    unittest.main()
