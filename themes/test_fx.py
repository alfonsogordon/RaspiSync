"""Host-independent checks: mocked display initialization, real Pillow and HTTP."""
import os
import sys
import tempfile
import types
import unittest
import json
import threading
import time
import queue
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from http.server import HTTPServer

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"themes"))
import themes_fx as fx

class Device:
    def __init__(self,*a,**k): pass
    def open(self,*a): pass

def display_namespace():
    sys.modules["spidev"]=types.SimpleNamespace(SpiDev=Device)
    sys.modules["gpiozero"]=types.SimpleNamespace(OutputDevice=Device)
    path=ROOT/"diagnostics/gc9a01_live_neon.py"
    text=path.read_text().split("# Warm only the static ring frames",1)[0]
    ns={}
    exec(compile(text,str(path),"exec"),ns)
    return ns

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        fx.PATH=Path(self.tmp.name)/"themes.json"
    def tearDown(self): self.tmp.cleanup()
    def test_settings(self):
        self.assertEqual(fx.read()["active"],"chaos")
        fx.update({"theme":"chaos","changes":{"primary":"#123456","play_eyes":True}})
        fx.update({"active":"green","theme":"green","changes":{"glitch_rate":0}})
        self.assertEqual(fx.read()["profiles"]["chaos"]["primary"],"#123456")
        self.assertEqual(fx.read()["profiles"]["green"]["glitch_rate"],0)
        with self.assertRaises(ValueError): fx.update({"theme":"green","changes":{"scan_strength":0}})
        with self.assertRaises(ValueError): fx.update({"active":[]})
        m=fx.ThemeMenu(); m.press(); m.rotate(1)
        self.assertEqual(fx.read()["active"],"amber")
        m.press();m.rotate(1);m.press();m.rotate(1)
        self.assertNotEqual(fx.read()["profiles"]["amber"]["primary"],fx.COLORS["amber"][0])
        fx.update({"theme":"amber","reset":True})
        self.assertEqual(fx.read()["profiles"]["amber"],fx.defaults()["profiles"]["amber"])
    def test_render(self):
        ns=display_namespace()
        for name in fx.NAMES:
            fx.update({"active":name})
            ns["refresh_theme"]()
            for playing in (False,True):
                im=ns["render_crt"](120,"black",playing,0,8,False,False)
                self.assertEqual(im.size,(240,240))
            for event in ("normal","evil","glitch","tear","split","noise","scan","blink","scope","corrupt","rain","code"):
                face=(event,0,12,4)
                self.assertEqual(ns["render_idle"](120,"white",face).size,(240,240))
                self.assertEqual(ns["play_sprite"](face).size,(72,30))
            self.assertNotEqual(ns["eye_sprite"](0,0).tobytes(),ns["eye_sprite"](0,1).tobytes())
            m=fx.ThemeMenu()
            self.assertEqual(ns["encoder_menu"]((True,3,{"_fx_menu":m.view()},'',0)).size,(240,240))
            self.assertEqual(ns["encoder_menu"]((True,3,{"target":"black"},'',0)).size,(240,240))
    def test_encoder_gestures(self):
        ns=display_namespace()
        t=[0.0]; events=[]
        g=ns["EncoderPress"](events.append,lambda:t[0])
        g.pressed(); t[0]=.2; g.released()
        self.assertEqual(events,["press"])
        t[0]=1; g.pressed(); t[0]=1.71; g.held(); g.held(); g.released()
        self.assertEqual(events,["press","hold"])
        t[0]=3; g.pressed(); t[0]=3.8; g.released(); g.held()
        self.assertEqual(events,["press","hold","hold"])
        # Delayed hold from prior gesture must not affect a new short click.
        t[0]=4; g.pressed(); g.held(); t[0]=4.2; g.released()
        self.assertEqual(events,["press","hold","hold","press"])

    def test_encoder_navigation(self):
        ns=display_namespace()
        cls=ns["EncoderControl"]
        c=cls.__new__(cls)
        c.events=queue.Queue(); c.stop=threading.Event()
        c.view=(False,0,{},"",0.0)
        state={"target":"black","route":"black","bpm":120}
        writes=[]
        def request(path,data=None):
            if data is not None:
                writes.append(data.copy()); state.update(data)
            return state.copy()
        c.request=request
        thread=threading.Thread(target=c.run,daemon=True);thread.start()
        def step(event,condition):
            c.events.put(event)
            deadline=time.monotonic()+1
            while time.monotonic()<deadline:
                if condition(c.view): return
                time.sleep(.005)
            self.fail("Unexpected encoder state: "+repr(c.view))
        try:
            step("press",lambda v:v[0] and v[1]==0)
            step(3,lambda v:v[1]==3)
            step("press",lambda v:v[2].get("_fx_menu") is not None)
            step("press",lambda v:v[2]["_fx_menu"][1])
            step(1,lambda v:fx.read()["active"]=="green")
            step("hold",lambda v:v[0] and v[1]==3 and v[2].get("_fx_menu") is None)
            step("hold",lambda v:not v[0])
            self.assertEqual(writes,[])
            self.assertEqual(fx.read()["active"],"green")
            step(2,lambda v:state["bpm"]==122)
            step("press",lambda v:v[0] and v[1]==0)
            step(1,lambda v:v[1]==1)
            step("press",lambda v:not v[0] and state["target"]=="white")
            self.assertEqual(writes,[{"bpm":122},{"target":"white"}])
        finally:
            c.stop.set();thread.join(timeout=1)
    def test_http(self):
        sys.path.insert(0,str(ROOT/"webconfig"))
        from server import Handler
        server=HTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url="http://127.0.0.1:"+str(server.server_port)
        def post(p,headers=None):
            return urlopen(Request(url+"/api/themes",data=json.dumps(p).encode(),
                headers=headers or {"Content-Type":"application/json","X-RaspiSync-FX":"1"}))
        try:
            self.assertEqual(json.load(urlopen(url+"/api/themes"))["active"],"chaos")
            self.assertIn(b"Live hardware theme",urlopen(url).read())
            self.assertEqual(json.load(post({"active":"neon"}))["active"],"neon")
            self.assertEqual(fx.read()["active"],"neon")
            with self.assertRaises(HTTPError) as e: post({"active":"green"},{"Content-Type":"application/json"})
            self.assertEqual(e.exception.code,403)
            with self.assertRaises(HTTPError) as e: post({"active":"green"},{"Content-Type":"application/json","X-RaspiSync-FX":"1","Origin":"https://elsewhere.invalid"})
            self.assertEqual(e.exception.code,403)
            with self.assertRaises(HTTPError) as e: post({"active":"bogus"})
            self.assertEqual(e.exception.code,400)
        finally:
            server.shutdown();server.server_close();thread.join()

if __name__=="__main__": unittest.main()
