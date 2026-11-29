#!/usr/bin/env python3
"""Offline fake MIDI tests: no hardware required or accessed."""
import importlib.util
from pathlib import Path
import mido
src=Path(__file__).with_name('hostpi_v17.py')
spec=importlib.util.spec_from_file_location('hostpi_v17',src)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
class Port:
    def __init__(self): self.messages=[]
    def send(self,msg): self.messages.append(msg)
fm=Port(); smc=Port()
m.LED_PROFILE=str(src.with_name('led_profile.json'))
m.BUTTON_MAP_FILE=str(src.with_name('button_map.json'))
m.LEVELS_FILE='/nonexistent/hostpi_v17_test_levels.json'
b=m.Bridge(fm,smc)
for i in range(6):
    b.levels[i]=64+i;b.touched[i]=True
b.button_pressed(70)
assert b.solo[0]
assert any(x.type=='control_change' and x.channel==1 and x.control==7 and x.value==0 for x in fm.messages)
b.button_pressed(70)
assert not b.solo[0]
# Select to track1, press note, change to track2, ensure off is sent to original track.
b.button_pressed(76)
b.keyboard(mido.Message('note_on',channel=0,note=60,velocity=100))
b.button_pressed(77)
assert any(x.type=='note_off' and x.channel==0 and x.note==60 for x in fm.messages)
prior=len(fm.messages)
b.keyboard(mido.Message('note_off',channel=0,note=60,velocity=0))
assert len(fm.messages)==prior
b.sync_leds(True)
assert any(x.type=='note_on' and x.note==24 and x.velocity==0 for x in smc.messages)
assert any(x.type=='note_on' and x.note==25 and x.velocity==127 for x in smc.messages)
print('PASS: Solo volumes, Solo off, note releases, delayed note-off, exclusive Select LEDs')
