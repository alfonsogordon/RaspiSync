"""Local, hardware-free checks for the router, web proxy and display variants."""
import importlib.util
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0,str(ROOT/'host/tests'))
from test_smk37_support import host, Port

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
                self.assertEqual(namespace['route_label'](None,'off'),'ROUTING OFF')
                self.assertEqual(namespace['keyboard_status']('SMK37','CUTOFF'),'SMK37 / CUTOFF')
                frame=namespace['render_crt'](120,None,False,-1,-1,False,False,'SMK37','CUTOFF','off')
                self.assertEqual(frame.size,(240,240))
                options=namespace['EncoderControl'].OPTIONS
                menu=namespace['encoder_menu']((True,options.index('off'),{'target':'off','keyboard':'SMK37','route':None},'',0))
                self.assertEqual(menu.size,(240,240))
if __name__=='__main__': unittest.main()
