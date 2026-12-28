"""Local, hardware-free checks for the router, web proxy and display variants."""
import importlib.util
import os
from pathlib import Path
import sys
import types
import unittest
import numpy as np
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0,str(ROOT/'host/tests'))
from test_smk37_support import host, Port, mido, cc

def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class TestRouterUI(unittest.TestCase):
    def test_route_off_and_status(self):
        c=host.LiveControl()
        try:
            c.report_ui('SMK37','CUTOFF')
            self.assertEqual(c.snapshot()['keyboard'],'SMK37')
            self.assertEqual(c.snapshot()['mixer_layer'],'CUTOFF')
            self.assertEqual(c.select_route(True,True),'black')
            c.set_controls({'target':'off'})
            self.assertIsNone(c.select_route(True,True))
            self.assertFalse(c.running)
            c.set_controls({'target':'white'})
            self.assertEqual(c.select_route(True,True),'white')
            c.report_ui(None,None)
            self.assertIsNone(c.snapshot()['keyboard'])
        finally:
            c.close()

    def test_smk37_return_and_clock(self):
        import time
        c=host.LiveControl()
        p=Port()
        try:
            c.add_output('smk37', p)
            self.assertTrue(c.snapshot()['smk37'])
            self.assertEqual(c.select_route(False,False,True),'smk37')
            c.set_controls({'target':'smk37','bpm':120})
            self.assertEqual(c.select_route(True,True,True),'smk37')
            self.assertIsNone(c.select_route(True,True,False))
            c.set_controls({'running':True})
            deadline=time.monotonic()+1
            while time.monotonic()<deadline and not any(m.type=='clock' for m in p.messages):
                time.sleep(.01)
            c.set_controls({'running':False})
            deadline=time.monotonic()+1
            while time.monotonic()<deadline and not any(m.type=='stop' for m in p.messages):
                time.sleep(.01)
            self.assertIn('start',[m.type for m in p.messages])
            self.assertIn('clock',[m.type for m in p.messages])
            self.assertIn('stop',[m.type for m in p.messages])
            c.remove_output('smk37')
            self.assertFalse(c.snapshot()['smk37'])
        finally:
            c.close()

    def test_exact_return_port_and_note_release(self):
        smk='M-VAVE SMK-37:M-VAVE SMK-37 MIDI 1 20:0'
        self.assertEqual(host.smk37_return_matches(['FM-1',smk],smk),[smk])
        self.assertEqual(host.smk37_return_matches(['FM-1',smk],'M32'),[])
        self.assertEqual(host.smk37_return_matches([smk.replace('20:0','22:0')],smk),[])
        p=Port(); dest=host.ShrubKeyboard(p)
        dest.send(mido.Message('note_on',channel=0,note=60,velocity=100),'smk37')
        dest.send(cc(64,127),'smk37')
        dest.release()
        self.assertEqual([m.type for m in p.messages],['note_on','control_change','note_off','control_change'])
        self.assertEqual(p.messages[-1].value,0)

    def test_ap_proxy_and_host_token(self):
        c=host.LiveControl()
        try:
            with patch.dict(os.environ,{'HOSTPI_WEB_PORT':'0'}):
                c.start_web()
            port=c.server.server_address[1]
            c.report_ui('M32','FX')
            basic=load(HERE/'web-basic.py','basic_web')
            with patch.dict(os.environ,{'HOSTPI_WEB_PORT':str(port)}):
                self.assertEqual(basic.host_keyboard_route()['keyboard'],'M32')
                self.assertEqual(basic.host_keyboard_route('off')['target'],'off')
                self.assertEqual(basic.host_keyboard_route()['mixer_layer'],'FX')
                self.assertIsNone(c.select_route(True,True))
                self.assertEqual(basic.host_keyboard_route('black')['target'],'black')
                self.assertEqual(c.select_route(True,True),'black')
                self.assertEqual(basic.host_keyboard_route('smk37')['target'],'smk37')
                self.assertEqual(c.select_route(True,True,True),'smk37')
                # The AP's new connected-only selector must get the actual flags.
                import types
                with patch.dict(sys.modules,{'themes_fx':types.SimpleNamespace()}):
                    themed=load(HERE/'web-themed.py','themed_web')
                c.add_output('black',Port())
                c.add_output('smk37',Port())
                state=themed.host_keyboard_route()
                self.assertTrue(state['black'])
                self.assertTrue(state['smk37'])
                self.assertFalse(state['white'])
                self.assertEqual(state['bpm'],c.snapshot()['bpm'])
                self.assertFalse(state['running'])
                self.assertEqual(themed.host_keyboard_route('off')['target'],'off')
        finally:
            c.close()

class TestDisplay(unittest.TestCase):
    def test_render_variants(self):
        # Mock GPIO/SPI initialisation; run display definitions only, not its loop.
        class Device:
            def __init__(self,*a): pass
            def open(self,*a): pass
        import PIL
        fx=types.SimpleNamespace(read=lambda: {'active':'chaos','profiles':{'chaos':{
            'primary':'#28e6ff','secondary':'#ff28a0','scan_strength':3,'scan_speed':3,
            'gradient':True,'color_speed':2,'glitch_rate':4,'glitch_power':3,
            'idle_face':True,'play_eyes':False}}},
            COLORS={'chaos':('#28e6ff','#ff28a0')})
        for name in ('basic','crt','themed'):
            with self.subTest(display=name):
                source=(HERE/f'display-{name}.py').read_text().split('# Warm only the static ring frames')[0]
                namespace={}
                fake={'spidev':types.SimpleNamespace(SpiDev=Device),
                      'gpiozero':types.SimpleNamespace(OutputDevice=Device),
                      'themes_fx':fx}
                with patch.dict(sys.modules,fake):
                    exec(compile(source,name,'exec'),namespace)
                self.assertIn('off',namespace['EncoderControl'].OPTIONS)
                self.assertIn('smk37',namespace['EncoderControl'].OPTIONS)
                self.assertEqual(namespace['route_label']('smk37','smk37'),'SMK37 / SHRUB')
                self.assertEqual(namespace['route_label'](None,'off'),'ROUTING OFF')
                self.assertEqual(namespace['keyboard_status']('SMK37','CUTOFF'),'SMK37 / CUTOFF')
                frame=namespace['render_crt'](120,None,False,-1,-1,False,False,'SMK37','CUTOFF','off')
                self.assertEqual(frame.size,(240,240))
                options=namespace['EncoderControl'].OPTIONS
                encoder=namespace['EncoderControl']
                connected={'black':True,'white':False,'smk37':True}
                visible=[options[i] for i in encoder.visible_indices(connected)]
                self.assertIn('black',visible)
                self.assertIn('smk37',visible)
                self.assertNotIn('white',visible)
                if name=='themed':
                    self.assertNotIn('auto',visible)
                else:
                    self.assertIn('auto',visible)
                self.assertIn('off',visible)
                self.assertEqual(options[encoder.normalize_selection(options.index('white'),connected)],'off' if name=='themed' else 'auto')
                self.assertIn(options.index('white'),encoder.visible_indices(dict(connected,white=True)))
                menu=namespace['encoder_menu']((True,options.index('off'),{'target':'off','keyboard':'SMK37','route':None},'',0))
                self.assertEqual(menu.size,(240,240))
                if name=='themed':
                    steps=namespace['MENU_STEPS']
                    motion=namespace['MenuMotion']()
                    self.assertEqual(motion.frame('test',0,5,0),0)
                    self.assertEqual(motion.frame('test',4,5,1),0)
                    mid=motion.frame('test',4,5,1.05)
                    self.assertNotIn(mid,(0,4*steps))
                    self.assertEqual(motion.frame('test',4,5,1.4),4*steps)
                    self.assertEqual(motion.frame('changed',1,3,2),steps)
                    self.assertEqual(namespace['main_menu_image'](options.index('black'),'black','black','', 'SMK37',encoder.visible_indices(connected),1).size,(240,240))
                    self.assertEqual(namespace['theme_menu_image']((0,False,(('Theme','Chaos'),('Eyes','On'),('Back',''))),'','#28e6ff',1).size,(240,240))
                    offsets=namespace['wheel_offsets']
                    self.assertEqual(dict(offsets(5,0))[4],1)
                    self.assertEqual(dict(offsets(5,5*steps-steps//4))[0],-.25)
                    self.assertEqual(len(dict(offsets(3,1))),3)
                    # Scan settings are now inert and fallback RGB565 is bit-exact.
                    pack=namespace['pack_pixels']
                    from PIL import Image
                    namespace['fast_pack']=False
                    pixels=np.random.default_rng(7).integers(0,256,(240,240,3),dtype=np.uint8)
                    expected=(namespace['RED565'][pixels[:,:,0]] |
                              namespace['GREEN565'][pixels[:,:,1]] |
                              namespace['BLUE565'][pixels[:,:,2]]).astype('>u2').tobytes()
                    self.assertEqual(pack(Image.fromarray(pixels)),expected)
                    args=(124,'black',True,0,8,False,False,'SMK37','FX','black')
                    before=namespace['render_crt'](*args,morph=20,colour=40).tobytes()
                    namespace['PROFILE'].update(scan_strength=5,scan_speed=5)
                    self.assertEqual(before,namespace['render_crt'](*args,morph=20,colour=40).tobytes())
                    # Notes/expression, mixer changes, heartbeat, route and tempo
                    # updates must never restart an idle countdown.
                    wake=namespace['IdleWake'](0)
                    for now,kind in enumerate(('activity','keyboard_ui','route','bpm','clock','playing'),25):
                        wake.observe(kind,False,False,now)
                    self.assertTrue(wake.idle(30,False,False,0,False,True))
                    for kind in ('activity','keyboard_ui','route','bpm','clock','playing'):
                        wake.observe(kind,False,False,35)
                        self.assertTrue(wake.idle(35,False,False,0,False,True))
                    wake.observe('start',False,True,36)
                    self.assertFalse(wake.idle(36,True,False,0,False,True))
                    wake.observe('stop',True,False,45)
                    self.assertFalse(wake.idle(74.9,False,False,0,False,True))
                    self.assertTrue(wake.idle(75,False,False,0,False,True))
                    self.assertFalse(wake.idle(76,False,False,76,False,True))
                    self.assertTrue(wake.idle(106,False,False,76,False,True))
                    self.assertFalse(wake.idle(107,False,True,76,False,True))
                    self.assertFalse(wake.idle(108,False,False,76,True,True))
                    # Transport envelope attacks quickly and releases gradually;
                    # resting membrane is substantially dimmer and further out.
                    envelope=namespace['MembraneActivity']()
                    self.assertEqual(envelope.level(False,0),0)
                    self.assertEqual(envelope.level(True,1),0)
                    self.assertTrue(0<envelope.level(True,1.09)<1)
                    self.assertEqual(envelope.level(True,1.2),1)
                    self.assertEqual(envelope.level(False,2),1)
                    self.assertTrue(0<envelope.level(False,2.25)<1)
                    self.assertEqual(envelope.level(False,2.6),0)
                    field=namespace['liquid_field']
                    rest=np.asarray(field(10,20,energy=0)).astype(float).sum(axis=2)
                    full=np.asarray(field(10,20,energy=1)).astype(float).sum(axis=2)
                    self.assertLess(rest.sum(),full.sum()*.4)
                    y,x=np.mgrid[:240,:240]
                    radius=np.hypot(x-119.5,y-119.5)
                    self.assertGreater((rest*radius).sum()/rest.sum(),(full*radius).sum()/full.sum())
                    # Stopped dashboards cannot accidentally render a beat.
                    stopped=(124,'black',False,0)
                    rest_a=namespace['render_crt'](*stopped,0,False,False,morph=20,colour=40)
                    rest_b=namespace['render_crt'](*stopped,20,False,False,morph=20,colour=40)
                    self.assertEqual(rest_a.tobytes(),rest_b.tobytes())
                    # Organic shape, travelling wave, stronger beat one, and interaction pulses.
                    field=namespace['liquid_field']
                    self.assertFalse(np.array_equal(field(10,20,4),field(55,20,4)))
                    self.assertFalse(np.array_equal(field(10,20,4),field(10,20,20)))
                    self.assertGreater(np.asarray(field(10,20,0,True)).sum(),
                                       np.asarray(field(10,20,0,False)).sum())
                    self.assertFalse(np.array_equal(field(10,20,cue=8),field(10,20,cue=-8)))
                    for digit in range(10):
                        self.assertIsNotNone(namespace['liquid_digit'](digit).getbbox())
                    cue=namespace['pulse_cue']
                    self.assertEqual(cue((1,8,0),1),8)
                    self.assertEqual(cue((1,-8,0),1),-8)
                    self.assertEqual(cue((1,5,1),2),0)
                    motion.reset()
                    self.assertEqual(motion.frame('wrap',4,5,0),4*steps)
                    self.assertEqual(motion.frame('wrap',0,5,1,1),4*steps)
                    self.assertEqual(motion.frame('wrap',0,5,1.4,1),0)
                    # Next item comes from above and current item moves down.
                    self.assertLess(dict(offsets(5,0))[1],0)
                    self.assertGreater(dict(offsets(5,steps//2))[0],0)
                    # Retarget preserves exact position AND velocity.
                    motion.reset()
                    motion.frame('rapid',0,5,0)
                    motion.frame('rapid',1,5,1,1)
                    old=motion.sample(1.08)
                    motion.frame('rapid',2,5,1.08,1)
                    new=motion.sample(1.08)
                    self.assertAlmostEqual(old[0],new[0])
                    self.assertAlmostEqual(old[1],new[1])
                    self.assertEqual(motion.frame('rapid',2,5,1.6,1),2*steps)
                    # The smallest connected menu wraps without disappearing.
                    rows=(('OFF','Off',''),('FX','Themes',''),('BACK','Back',''))
                    plan=namespace['wheel_layout'](rows,steps//2)
                    self.assertTrue(any(item[1]>1.4 for item in plan))
                    self.assertGreater(len(plan),len(rows))
                    # Playback takeover is rare, temporary, optional and separate
                    # from the idle face. Disabling it cancels an active burst.
                    import random
                    glitch=namespace['PlaybackGlitch'](random.Random(7))
                    self.assertIsNone(glitch.state(0,True,4,2))
                    self.assertTrue(28<=glitch.next_at<=60)
                    fire=glitch.next_at
                    self.assertIsNone(glitch.state(fire-.01,True,4,2))
                    face=glitch.state(fire,True,4,2)
                    self.assertIn(face[0],('glitch','tear','split','noise','evil'))
                    self.assertTrue(.75<=glitch.until-fire<=1.25)
                    self.assertTrue(28<=glitch.next_at-glitch.until<=60)
                    self.assertNotEqual(face[3],glitch.state(fire+.2,True,4,2)[3])
                    self.assertIsNone(glitch.state(fire+.3,False,4,2))
                    self.assertIsNone(glitch.next_at)
                    self.assertIsNone(glitch.state(fire+1,True,0,2))
                    self.assertIsNone(glitch.state(fire+2,True,4,2))
                    self.assertGreater(glitch.next_at,fire+29)
                    finish=glitch.next_at
                    glitch.state(finish,True,4,2)
                    self.assertIsNone(glitch.state(glitch.until+.01,True,4,2))
                    args=(124,'black',True,0,8,False,False,'SMK37','FX','black')
                    render=namespace['render_play_glitch']
                    normal=namespace['render_crt'](*args,morph=20,colour=40)
                    self.assertEqual(render(*args,morph=20,colour=40).tobytes(),normal.tobytes())
                    burst=render(*args,morph=20,colour=40,face=('glitch',0,25,2))
                    self.assertEqual(burst.size,(240,240))
                    self.assertNotEqual(burst.tobytes(),normal.tobytes())
                    next_beat=render(124,'black',True,1,20,False,False,'SMK37','FX','black',
                                     morph=20,colour=40,face=('glitch',0,25,2))
                    self.assertNotEqual(burst.tobytes(),next_beat.tobytes())
                    stopped=(124,'black',False,-1,-1,False,False,'SMK37','FX','black')
                    self.assertEqual(render(*stopped,face=('glitch',0,25,2)).tobytes(),
                                     namespace['render_crt'](*stopped).tobytes())
                    # Original idle glitches remain distinct and have the same trigger.
                    self.assertEqual(namespace['IDLE_AFTER'],30)
                    face=namespace['face_art']
                    self.assertNotEqual(face('normal',0,12,0).tobytes(),face('glitch',0,12,1).tobytes())
                    for event in ('code','rain','scope','corrupt','split','tear','noise','evil','blink'):
                        self.assertEqual(face(event,0,12,1).size,(240,240))
                    # Render every animation frame of a connected-device wheel,
                    # and all four palettes, including long setting names.
                    from PIL import ImageColor
                    for a,b in (('#28e6ff','#ff28a0'),('#45ff83','#b4ffb0'),
                                ('#ffaf1e','#ffe5a0'),('#9a46ff','#24f6ed')):
                        namespace['PROFILE'].update(primary=a,secondary=b)
                        grad=namespace['fluid_colours']('chaos',a,b,20)
                        self.assertIs(grad,namespace['fluid_colours']('chaos',a,b,20))
                        for cache in ('crt_dashboard','crt_ring','render_idle','idle_background','face_art','eye_sprite','playback_face_layer'):
                            namespace[cache].cache_clear()
                        self.assertEqual(namespace['render_crt'](128,'black',True,2,15,False,False,'SMK37','CUTOFF','black').size,(240,240))
                        self.assertEqual(namespace['render_idle'](128,'black',('normal',0,35,0),'SMK37','FX','black').size,(240,240))

                        for frame in range(len(visible)*steps):
                            im=namespace['main_menu_image'](options.index('black'),'black','black','',
                                'SMK37',encoder.visible_indices(connected),frame)
                            self.assertEqual(im.size,(240,240))
                        for frame in range(steps*3):
                            im=namespace['theme_menu_image']((1,True,(('Theme','Chaos'),
                                ('Glitch strength','3'),('Secondary colour','#24f6ed'))),'',a,frame)
                            self.assertEqual(im.size,(240,240))


if __name__=='__main__': unittest.main()
