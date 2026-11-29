#!/usr/bin/env python3
"""HostPi v2.1 live FM1 feedback one-shot Pi-side installer; no external downloads."""
import datetime, json, os, shutil, subprocess, sys, time
from pathlib import Path

HOME=Path('/home') / os.environ.get('SUDO_USER','steve')
ROOT=Path('/opt/hostpi')
SRC=ROOT/'hostpi.py'
LIB=HOME/'smc_led_trial'
BACKUP=HOME/'hostpi_backups'/('v21_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
DROP=Path('/etc/systemd/system/hostpi.service.d/99-v21-mixer.conf')

def inject_method(text, name, method):
    marker='    def '+name+'('
    if marker not in text:
        raise RuntimeError('Current router missing '+name)
    return text.replace(marker, method+'\n'+marker, 1)

def replace_once(src,old,new):
    if src.count(old)!=1:
        raise RuntimeError('Router version mismatch; expected one occurrence of '+repr(old[:65]))
    return src.replace(old,new,1)

# All changes are made only after successfully making filesystem backups.
if not SRC.is_file() or not (LIB/'smc_protocol_base.py').is_file():
    raise SystemExit('HostPi router or SMC protocol library missing; no changes.')
import mido
mido.set_backend('mido.backends.rtmidi/LINUX_ALSA')
sys.path.insert(0,str(LIB))
from smc_protocol_base import Device, read_large, PRESET_SIZE, BLOCK_SIZE

subprocess.run(['sudo','systemctl','stop','hostpi'],check=True)
try:
    d=Device()
    try:
        glob=read_large(d,4,128)
        raw=read_large(d,5,BLOCK_SIZE)
    finally:
        d.close()
    if len(glob)!=128 or glob[0]!=0 or len(raw)!=6282:
        raise RuntimeError('Select Preset 1 (DAW mode) before running this installer')
    p=raw[:PRESET_SIZE]
    fader_records=[list(p[3101+5*i:3106+5*i]) for i in range(8)]
    for i, rec in enumerate(fader_records):
        if rec[0]!=0 or rec[2]!=40+i or rec[3:]!=[0,127] or rec[1] not in (0,i):
            raise RuntimeError('Unexpected SMC fader mapping %s: %s; refusing write' %(i+1,rec))
    expected={**{20+i:'mute%d'%(i+1) for i in range(6)},
              **{70+i:'solo%d'%(i+1) for i in range(6)},
              **{76+i:'select%d'%(i+1) for i in range(6)}}
    notes={}
    for i in range(43):
        rec=p[71*i:71*(i+1)]
        if rec[0] not in (0,1,2) or rec[2] not in expected:
            continue
        key=expected[rec[2]]
        if key in notes or rec[1]!=0 or not 0<=rec[70]<=127:
            raise RuntimeError('Invalid LED assignment for '+key)
        notes[key]=rec[70]
    if len(notes)!=18 or len(set(notes.values()))!=18:
        raise RuntimeError('Expected 18 distinct LED assignments, found %s; refusing changes' %notes)
    old_src=SRC.read_text()
    if 'HostPi v2.1 live feedback' in old_src:
        raise RuntimeError('v2.1 router appears already installed; no change')
    if not ('def from_skiff(' in old_src and 'def mixer(' in old_src and 'def run_connected(' in old_src):
        raise RuntimeError('Unknown router source; no changes')

    # Existing v1.9 has no live polling; v2.0 already does. Both have same snapshot decoder.
    has_sync=('def tick_sync(' in old_src)
    src=old_src
    src='# HostPi v2.1 live feedback - backed up installer\n'+src
    src=replace_once(src,'        if msg.channel != 0:\n            return\n        cc, val = msg.control, msg.value',
      '        if msg.channel != 0 and not (40 <= msg.control <= 47 and msg.channel == msg.control - 40):\n            return\n        cc, val = msg.control, msg.value')

    # Start FM-1 level refresh on any successful snapshot and at startup.
    src=replace_once(src,'        self.pickup_targets = self.load_pickup_targets()',
     '        self.pickup_targets = self.load_pickup_targets()\n        self.feedback_cache = [None] * 6')
    send_method='''    def send_live_fader_feedback(self, force=False):
        # Hardware DAW mismatch indicators: one Pitch Bend channel per fader.
        # Use Skiff's unmuted base volumes, never the software-suppressed zero.
        if self.smc_out is None or not self.snapshot_ready:
            return
        for i, level in enumerate(self.levels):
            if level is None:
                continue
            if force or self.feedback_cache[i] != level:
                self.smc_out.send(mido.Message('pitchwheel', channel=i,
                                               pitch=round(level * 16383 / 127) - 8192))
                self.feedback_cache[i] = level
'''
    src=inject_method(src,'led',send_method)
    src=replace_once(src,'        bridge.send_pickup_reference()',
       '        bridge.send_live_fader_feedback(force=True)')

    # Changes from physical faders should immediately refresh the mismatch indicators.
    if not has_sync:
        src=replace_once(src,'            # If Skiff has an authoritative level, the first physical movement',
          '            self.physical_positions[i] = val\n            # If Skiff has an authoritative level, the first physical movement')
    src=replace_once(src,'            self.set_track(i)\n            if VERBOSE:',
      '            self.set_track(i)\n            self.send_live_fader_feedback()\n            if VERBOSE:')
    if has_sync:
        src=replace_once(src,'            log(\'Skiff volume changes:\', updated)\n        self.sync_leds()',
           '            log(\'Skiff volume changes:\', updated)\n        self.send_live_fader_feedback()\n        self.sync_leds()')
    else:
        src=replace_once(src,'        self.last_level_save = time.monotonic()',
           '''        self.last_level_save = time.monotonic()
        self.snapshot_pending_since = None
        self.next_snapshot_time = time.monotonic() + 3.0
        self.last_sync_warning = 0.0
        self.physical_positions = [None] * 6''')
        sync_methods='''    def apply_snapshot(self, snapshot):
        selected, tracks = snapshot
        self.snapshot_ready = True
        self.snapshot_pending_since = None
        self.next_snapshot_time = time.monotonic() + 3.0
        if self.selected != selected:
            if RELEASE_HELD_ON_SELECT:
                self.release_keyboard_notes()
            self.selected = selected
            log('Skiff selected track:', selected + 1)
        updated = []
        for i, track in enumerate(tracks):
            level = track[2]
            suppressed = self.muted[i] or (any(self.solo) and not self.solo[i])
            scaled = MASTER_ENABLED and (self.master != 127 or self.master_muted)
            if not suppressed and not scaled and self.levels[i] != level:
                updated.append((i+1,self.levels[i],level))
                self.levels[i] = level
                self.touched[i] = True
                self.sent[i] = level
                self.pickup_done[i] = False if FADER_SOFT_TAKEOVER else True
                self.pickup_last[i] = self.physical_positions[i]
        if updated:
            self.levels_dirty = True
            self.save_levels()
            log('FM-1 live volume changes:', updated)
        self.send_live_fader_feedback()
        self.sync_leds()

    def tick_sync(self):
        now=time.monotonic()
        if self.snapshot_pending_since is not None:
            if now-self.snapshot_pending_since>5:
                self.snapshot_pending_since=None
                self.next_snapshot_time=now+3
                if now-self.last_sync_warning>15:
                    log('FM-1 SysEx reply timeout')
                    self.last_sync_warning=now
            return
        if now >= self.next_snapshot_time:
            self.fm.send(mido.Message('sysex', data=SKIFF_PREFIX+(27,)))
            self.snapshot_pending_since=now
            self.next_snapshot_time=now+3
'''
        src=inject_method(src,'from_skiff',sync_methods)
        marker='''                actual, _tracks = snap
                if self.selected != actual:
                    if RELEASE_HELD_ON_SELECT:
                        self.release_keyboard_notes()
                    self.selected = actual
                    self.sync_leds()
                    log('Skiff selected track confirmed:', actual + 1)'''
        src=replace_once(src,marker,'                self.apply_snapshot(snap)')
        src=replace_once(src,'            bridge.refresh_activity()\n            bridge.save_levels()',
           '            bridge.refresh_activity()\n            bridge.tick_sync()\n            bridge.save_levels()')

    # Avoid the existing manual-pickup system, which uses stale operator-supplied values.
    src=replace_once(src,'PICKUP_FEEDBACK = os.getenv(\'HOSTPI_PICKUP_FEEDBACK\', \'0\') == \'1\'',
       'PICKUP_FEEDBACK = False  # v2.1 uses actual FM-1 live levels')
    compile(src,str(SRC),'exec')

    BACKUP.mkdir(parents=True,exist_ok=False)
    shutil.copy2(SRC,BACKUP/'hostpi.py')
    for filename in ('led_profile.json','button_map.json'):
        f=ROOT/filename
        if f.exists(): shutil.copy2(f,BACKUP/filename)
    (BACKUP/'smc_block5_before.bin').write_bytes(raw)
    (BACKUP/'smc_globals_before.bin').write_bytes(glob)
    if DROP.exists(): shutil.copy2(DROP,BACKUP/'99-v21-mixer.conf')
    print('Complete backup:',BACKUP,flush=True)

    # Writes only seven preset-1 fader channel bytes, preserves custom CC mode and other controls.
    changed=bytearray(raw)
    for i in range(8):
        changed[3102+5*i]=i
    changed=bytes(changed)
    if changed!=raw:
        d=Device()
        try:
            for i in range(8):
                off=3102+5*i
                if changed[off]!=raw[off]:
                    d.write(5,off,changed[off:off+1])
                    if d.read(5,off,1)!=changed[off:off+1]:
                        raise RuntimeError('SMC fader channel write failed at index '+str(i))
            if read_large(d,5,6282)!=changed:
                raise RuntimeError('SMC full RAM verification failed; restore before proceeding')
            d.write(5,0,b'')
            if read_large(d,5,6282)!=changed:
                raise RuntimeError('SMC flash verification failed; restore before proceeding')
        finally:
            d.close()
    print('SMC DAW preset: independent channels 1-8 verified; Preset 2 unchanged.')

    # Install atomically once the SMC configuration has verified successfully.
    temp=SRC.with_suffix('.v21.tmp')
    temp.write_text(src)
    os.chmod(temp,SRC.stat().st_mode)
    os.replace(temp,SRC)
    ledfile=ROOT/'led_profile.json'
    new_led=json.dumps({'description':'Read from SMC DAW preset v2.1','notes':notes},indent=2)+'\n'
    temp=ledfile.with_suffix('.v21.tmp'); temp.write_text(new_led); os.replace(temp,ledfile)
    DROP.parent.mkdir(parents=True,exist_ok=True)
    DROP.write_text('[Service]\nEnvironment=HOSTPI_PICKUP_FEEDBACK=0\nEnvironment=HOSTPI_SYNC_ENABLE=1\nEnvironment=HOSTPI_SCREEN_NAV_ENABLE=1\nEnvironment=HOSTPI_FILTER_ENABLE=0\n')
    subprocess.run(['sudo','systemctl','daemon-reload'],check=True)
    print('Updated router and LED map; Mute/Solo/Select notes:', notes, flush=True)
    print('Rollback original SMC block and router are in:', BACKUP,flush=True)
except Exception as err:
    print('INSTALL FAILED:', err, file=sys.stderr, flush=True)
    if (BACKUP/'smc_block5_before.bin').exists():
        try:
            orig=(BACKUP/'smc_block5_before.bin').read_bytes()
            dev=Device()
            try:
                now=read_large(dev,5,BLOCK_SIZE)
                for i in range(8):
                    off=3102+5*i
                    if now[off]!=orig[off]:
                        dev.write(5,off,orig[off:off+1])
                if read_large(dev,5,BLOCK_SIZE)[:PRESET_SIZE]!=orig[:PRESET_SIZE]:
                    raise RuntimeError('SMC rollback verification failed')
                dev.write(5,0,b'')
                print('SMC fader channel mappings restored.')
            finally: dev.close()
        except Exception as restore_error:
            print('WARNING: SMC restoration failed:',restore_error,file=sys.stderr)
        try:
            shutil.copy2(BACKUP/'hostpi.py',SRC)
            if (BACKUP/'led_profile.json').exists():
                shutil.copy2(BACKUP/'led_profile.json',ROOT/'led_profile.json')
            if (BACKUP/'99-v21-mixer.conf').exists():
                shutil.copy2(BACKUP/'99-v21-mixer.conf',DROP)
            elif DROP.exists(): DROP.unlink()
            subprocess.run(['sudo','systemctl','daemon-reload'],check=False)
            print('Original HostPi software restored.')
        except Exception as restore_error:
            print('WARNING: Router restoration failed:',restore_error,file=sys.stderr)
    raise
finally:
    subprocess.run(['sudo','systemctl','start','hostpi'],check=False)
    subprocess.run(['sudo','systemctl','status','hostpi','--no-pager','-l'],check=False)
