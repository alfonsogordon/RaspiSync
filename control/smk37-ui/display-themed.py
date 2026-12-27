import time, math, socket, json, os
import numpy as np
import spidev
from gpiozero import OutputDevice
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageColor
import themes_fx as fx
THEMES = fx.read()
PROFILE = THEMES["profiles"][THEMES["active"]]


dc = OutputDevice(25)
rst = OutputDevice(24)
spi = spidev.SpiDev()
spi.open(0, 0)
spi.max_speed_hz = 40000000
spi.mode = 0

def cmd(c, data=()):
    dc.off()
    spi.writebytes([c])
    if data:
        dc.on()
        spi.writebytes(list(data))

LUT=np.arange(256,dtype=np.uint16)
RED565=(LUT&248)<<8
GREEN565=(LUT&252)<<3
BLUE565=LUT>>3

# CRT_CHAOS_V3
from functools import lru_cache

def scan_phase(now):
    return int(now * (5 + PROFILE["scan_speed"] * 5)) % 64

@lru_cache(maxsize=1)
def scan_overlay():
    # Only 17 rows of beam pixels are needed, regardless of position.
    im=Image.new("RGB",(240,17))
    d=ImageDraw.Draw(im)
    colour=ImageColor.getrgb(PROFILE["primary"])
    for row in range(17):
        strength=int((8+5*PROFILE["scan_strength"])*(1-abs(row-8)/9))
        d.line((0,row,239,row),fill=tuple(strength*c//255 for c in colour))
    return im

fast_pack = None

# PERF_V1: Pillow packs RGB565 in native C; only composite the moving beam rows.
def show(im):
    phase = scan_phase(time.monotonic())
    y = phase * 4 - 8
    top, bottom = max(0,y-8), min(240,y+9)
    if top < bottom:
        im = im.copy()
        box = (0,top,240,bottom)
        im.paste(ImageChops.add(im.crop(box),scan_overlay().crop((0,top-(y-8),240,bottom-(y-8)))),box)
    # Pillow's BGR;16 raw mode is little-endian RGB565.
    # Swap bytes for the GC9A01 wire format.
    global fast_pack
    if fast_pack is None:
        try:
            probe = Image.new('RGB',(3,1))
            probe.putdata([(255,0,0),(0,255,0),(0,0,255)])
            fast_pack = probe.tobytes('raw','BGR;16') == bytes.fromhex('00f8e0071f00')
        except (ValueError, OSError):
            fast_pack = False
        print('RGB565 fast pack:',fast_pack,flush=True)
    if fast_pack:
        raw = im.tobytes('raw','BGR;16')
        pixels = np.frombuffer(raw,dtype='<u2').byteswap().tobytes()
    else:
        rgb = np.asarray(im)
        pixels = (RED565[rgb[:,:,0]] | GREEN565[rgb[:,:,1]] | BLUE565[rgb[:,:,2]]).astype('>u2',copy=False).tobytes()
    cmd(0x2a, [0,0,0,239])
    cmd(0x2b, [0,0,0,239])
    cmd(0x2c)
    dc.on()
    spi.writebytes2(pixels)

from functools import lru_cache
from PIL import ImageChops

FRAME_INTERVAL = 1/40
RING_STEPS = 32
FPS_LOG = os.getenv('RASPISYNC_DISPLAY_FPS_LOG','1') == '1'
FONT_PATH = '/usr/share/fonts/truetype/dejavu/'
BPM_FONT = ImageFont.truetype(FONT_PATH+'DejaVuSansMono-Bold.ttf',72)
LABEL_FONT = ImageFont.truetype(FONT_PATH+'DejaVuSansMono-Bold.ttf',12)
ROUTE_FONT = ImageFont.truetype(FONT_PATH+'DejaVuSansMono-Bold.ttf',17)

# One full-colour phosphor palette, independent of keyboard destination.
Y,X = np.mgrid[-1:1:240j,-1:1:240j].astype(np.float32)
R = np.hypot(X,Y)
ANGLE = (np.arctan2(Y,X)+math.pi*2+math.pi/2)%math.tau
SCAN = np.broadcast_to(np.where(np.arange(240)%3==0,.70,1.)[:,None],(240,240))
def scan_mask():
    row = Image.new("RGB",(1,240))
    row.putdata([(255-25*PROFILE["scan_strength"],)*3 if y%3==0 else (255,)*3 for y in range(240)])
    return row.resize((240,240), getattr(Image,"Resampling",Image).NEAREST)
SCAN_MASK = scan_mask()

def tint(im):
    # Keep the existing full-colour dashboard for the default Chaos palette.
    if THEMES["active"]=="chaos" and (PROFILE["primary"],PROFILE["secondary"])==fx.COLORS["chaos"]:
        return im
    a,b = ImageColor.getrgb(PROFILE["primary"]),ImageColor.getrgb(PROFILE["secondary"])
    gray=im.convert("L")
    # Map luminance through both custom phosphor colours; preserve black.
    return Image.merge("RGB",tuple(gray.point(channel) for channel in tint_lut(a,b)))

@lru_cache(maxsize=8)
def tint_lut(a,b):
    return tuple(tuple(round(a[c]*min(1,v/150)) if v<150 else round(a[c]+(b[c]-a[c])*(v-150)/105) for v in range(256)) for c in range(3))

def refresh_theme():
    global THEMES, PROFILE, SCAN_MASK
    new=fx.read()
    if new==THEMES: return False
    active=new["active"]; profile=new["profiles"][active]
    changed=active!=THEMES["active"] or profile!=PROFILE
    THEMES=new; PROFILE=profile
    if not changed: return False
    SCAN_MASK=scan_mask()
    for render in (scan_overlay,render_crt,face_art,render_idle,idle_background,eye_sprite,play_sprite):
        render.cache_clear()
    return True
VIGNETTE = np.clip(1-R**2,0,1)
BG = Image.fromarray(np.stack([5+VIGNETTE*3,9+VIGNETTE*9,16+VIGNETTE*11],axis=-1).astype(np.uint8))
CORE = np.exp(-((R-.94)/.018)**2)
HALO = np.exp(-((R-.94)/.075)**2)
PALETTE = np.array([(255,83,155),(255,179,69),(76,240,184),(64,191,255),(255,83,155)],dtype=np.float32)
sector = ANGLE/math.tau*4
segment = np.minimum(sector.astype(np.intp),3)
fraction = (sector-segment)[:,:,None]
RING_RGB = PALETTE[segment]*(1-fraction)+PALETTE[segment+1]*fraction
CYAN=(110,237,255)
PINK=(255,103,179)
AMBER=(255,186,79)
MINT=(110,247,185)

@lru_cache(maxsize=RING_STEPS*2+1)
def crt_ring(step, accent=False):
    if step < 0:
        gain = CORE*.24+HALO*.055
    else:
        p = step/(RING_STEPS-1)
        energy = (1-p)**1.8
        # A bright moving sweep follows the beat; the whole ring blooms on beat one.
        dist = np.angle(np.exp(1j*(ANGLE-p*math.tau)))
        sweep = np.exp(-(dist/.38)**2)
        gain = CORE*(.24+(.68 if accent else .46)*energy+.65*sweep)
        gain += HALO*(.055+(.25 if accent else .14)*energy+.18*sweep)
    return Image.fromarray(np.clip(RING_RGB*gain[:,:,None],0,255).astype(np.uint8))

@lru_cache(maxsize=24)
def bpm_layer(label):
    mask = Image.new('L',(240,240))
    ImageDraw.Draw(mask).text((120,105),label,font=BPM_FONT,anchor='mm',fill=255)
    im = Image.new('RGB',(240,240))
    for m,c in ((mask.filter(ImageFilter.GaussianBlur(7)),(22,70,105)),
                (mask.filter(ImageFilter.GaussianBlur(2)),(40,155,204)),
                (mask,(174,245,255))):
        im.paste(c,(0,0),m)
    return im

def route_label(route,target):
    return 'ROUTING OFF' if target=='off' else {'black':'BLACK / SKIFF','white':'WHITE / SHRUB','smk37':'SMK37 / SHRUB'}.get(route,'NO SYNTH')


def keyboard_status(keyboard,layer):
    return (keyboard or 'NO KEYS') + (' / '+layer if layer else '')


@lru_cache(maxsize=24)
def crt_dashboard(label,route,playing,beat_index,offline,error,keyboard=None,layer=None,target=None):
    im = ImageChops.add(BG,bpm_layer(label))
    d = ImageDraw.Draw(im)
    d.text((120,52),'BPM',font=LABEL_FONT,anchor='mm',fill=CYAN)
    for i in range(4):
        x = 93+i*18
        active = playing and i == beat_index
        c = (AMBER if i==0 else CYAN) if active else (29,65,77)
        d.rounded_rectangle((x-5,149,x+5,155),radius=2,fill=c)
    d.text((120,174),keyboard_status(keyboard,layer),font=LABEL_FONT,anchor='mm',fill=AMBER if layer=='CUTOFF' else (107,137,157))
    destination = route_label(route,target)
    d.text((120,192),destination,font=ROUTE_FONT,anchor='mm',fill=MINT if route else AMBER)
    status = 'HOST OFFLINE' if offline else 'CONTROL ERROR' if error else 'PLAYING' if playing else 'STOPPED'
    d.text((120,211),status,font=LABEL_FONT,anchor='mm',fill=AMBER if offline or error else PINK if playing else (112,145,163))
    return im

@lru_cache(maxsize=96)
def render_crt(bpm,route,playing,beat_index,step,offline,error,keyboard=None,layer=None,target=None):
    base = crt_dashboard(str(round(bpm)) if bpm is not None else '--',route,playing,beat_index,offline,error,keyboard,layer,target)
    ring = crt_ring(step,playing and beat_index==0)
    return ImageChops.multiply(tint(ImageChops.add(base,ring)),SCAN_MASK)

# Dim cached faces; static frames need no SPI refresh, animation max 6 fps.
import random
IDLE_AFTER = 30.0
IDLE_FPS = 20
IDLE_FONT = ImageFont.truetype(FONT_PATH+'DejaVuSansMono-Bold.ttf',15)
IDLE_MESSAGES = ('NICE BPM','SEND BISCUITS','DO NOT BLINK','STEALING WIFI',
                 'FEED ME RAM','TRUST ME','NOT A VIRUS','I SEE YOU')

class IdleFace:
    def __init__(self):
        self.rng = random.Random()
        self.reset()
    def reset(self):
        self.started = None
        self.event = 'normal'
        self.event_start = 0
        self.event_end = 0
        self.next_event = 0
        self.look = 0
        self.message = ''
    def delay(self):
        rate=PROFILE["glitch_rate"]
        return self.rng.uniform(2,5)*3/max(1,rate)
    def state(self, now):
        if self.started is None:
            self.started = now
            self.next_event = now + self.delay()
        if self.event != 'normal' and now >= self.event_end:
            self.event = 'normal'
            self.look = self.rng.choice((-1,0,1))
            self.next_event = now + self.delay()
        if not PROFILE['glitch_rate']:
            self.event='normal'
        if PROFILE['glitch_rate'] and self.event == 'normal' and now >= self.next_event:
            self.event = self.rng.choice(('evil','glitch','glitch','look','code','rain','scope','corrupt','scan','split','tear','noise','blink'))
            self.event_start = now
            self.event_end = now + (.34 if self.event=='blink' else self.rng.uniform(.55,1.7))
            self.message = self.rng.choice(IDLE_MESSAGES) if self.event=='message' else ''
            self.look = self.rng.choice((-1,0,1))
        step = int(now*PROFILE["color_speed"]*6)%96

        if self.event in ('code','rain','corrupt','scope'): step=0
        return (self.event,self.look,step,int(now*8)%12 if self.event not in ("normal","look","evil","blink") else 0)

def eye_palette():
    a,b=map(ImageColor.getrgb,(PROFILE["primary"],PROFILE["secondary"]))
    if THEMES["active"]=="chaos":
        return (a,b,(255,175,30),(90,255,130),(170,70,255),(255,45,55))
    if THEMES["active"]=="neon": return (a,b,(255,70,185),a)
    return (a,b,a)

def blended(palette, phase):
    v=phase%1*len(palette); i=int(v); f=v-i
    return tuple(round(a+(b-a)*f) for a,b in zip(palette[i],palette[(i+1)%len(palette)]))

@lru_cache(maxsize=128)
def eye_sprite(look,step,evil=False):
    # Small sprites only: cache 96 colour phases and smear via simple strip pastes.
    im=Image.new("RGB",(136,36)); d=ImageDraw.Draw(im)
    palette=eye_palette()
    for i,x in enumerate((30,104)):
        points=[(x-28,2),(x+25,17),(x+18,30),(x-22,25)] if i==0 else [(x-25,17),(x+28,2),(x+22,25),(x-18,30)]
        mask=Image.new("L",(136,36)); ImageDraw.Draw(mask).polygon(points,fill=255)
        band=Image.new("RGB",(136,36)); bd=ImageDraw.Draw(band)
        for col in range(max(0,x-28),min(136,x+29)):
            offset=(col-x)/100 if PROFILE["gradient"] else 0
            c=blended(palette,step/96+offset+i*.23)
            if evil: c=tuple(min(255,int(v*.75+(100 if j==0 else 0))) for j,v in enumerate(c))
            bd.line((col,0,col,35),fill=c)
        im.paste(band,(0,0),mask)
        d.rectangle((x-3+look*5,13,x+3+look*5,23),fill=(5,9,16))
    return ImageChops.add(im,im.filter(ImageFilter.GaussianBlur(2)).point(lambda v:v//3))

@lru_cache(maxsize=96)
def face_art(event,look,step,frame):
    im=Image.new("RGB",(240,240)); d=ImageDraw.Draw(im)
    rng=random.Random(813+frame)
    colours=eye_palette()
    power=PROFILE["glitch_power"]
    if event in ("code","rain","corrupt","scope"):
        if event=="scope":
            for j,c in enumerate(colours[:3]):
                d.line([(x,int(120+24*math.sin(x*.08+frame*.45+j*2))) for x in range(30,211,3)],fill=c,width=2)
        elif event=="corrupt":
            for y,label in ((86,"SIGNAL LOST"),(116,"0xDEADBEEF")):
                d.text((120,y),label,font=IDLE_FONT,anchor="mm",fill=colours[frame%len(colours)])
            for _ in range(power*3):
                x=rng.randrange(35,180); y=rng.randrange(135,165)
                d.rectangle((x,y,x+20,y+2),fill=rng.choice(colours))
        elif event=="rain":
            for col in range(10):
                for j in range(5):
                    d.text((36+col*16,55+(frame*10+j*20+col*13)%120),rng.choice("01ABCDEF"),font=LABEL_FONT,fill=colours[col%len(colours)])
        else:
            for j in range(7):
                d.text((120,65+j*15),"".join(rng.choice("0123456789ABCDEF") for _ in range(17)),font=LABEL_FONT,anchor="mm",fill=colours[j%len(colours)])
        return im
    if event=="blink":
        for x in (83,157): d.line((x-22,105,x+22,105),fill=blended(colours,step/96),width=2)
    else:
        im.paste(eye_sprite(look,step,event=="evil"),(53,85))
    if event=="evil":
        d.line([(83,131),(98,145),(120,150),(142,145),(157,131)],fill=colours[1],width=3)
    if event in ("glitch","tear","split","noise"):
        for _ in range(power*3):
            y=rng.randrange(80,145); h=rng.randrange(1,6)
            strip=im.crop((50,y,190,y+h))
            im.paste((0,0,0),(50,y,190,y+h))
            shift=rng.randint(-power*5,power*5)
            im.paste(strip,(50+shift,y))
            if event in ("noise","split"):
                x=rng.randrange(40,170); d.line((x,y,x+rng.randrange(5,30),y),fill=rng.choice(colours))
    if event=="scan":
        y=78+frame*6; d.line((53,y,187,y),fill=colours[0],width=2)
    return im

@lru_cache(maxsize=96)
def play_sprite(face):
    # Tiny overlay above BPM label; never covers BPM / beat / routing.
    event,look,step,frame=face
    if event not in ("glitch","tear","split","noise","scan","evil","blink"):
        event="normal"
    return face_art(event,look,step,frame).crop((30,78,210,153)).resize((72,30),getattr(Image,"Resampling",Image).BILINEAR)

@lru_cache(maxsize=1)
def idle_background():
    return tint(ImageChops.add(BG.point(lambda p:p//2),crt_ring(-1).point(lambda p:p//2)))

@lru_cache(maxsize=96)
def render_idle(bpm,route,face,keyboard=None,layer=None,target=None):
    im=ImageChops.add(idle_background(),face_art(*face))
    d=ImageDraw.Draw(im)
    label = str(round(bpm)) if bpm is not None else '--'
    d.text((120,45),label+' BPM',font=IDLE_FONT,anchor='mm',fill=ImageColor.getrgb(PROFILE['primary']))
    destination=route_label(route,target)
    d.text((120,188),destination,font=LABEL_FONT,anchor='mm',fill=ImageColor.getrgb(PROFILE['secondary']))
    d.text((120,207),keyboard_status(keyboard,layer),font=LABEL_FONT,anchor='mm',fill=AMBER if layer=='CUTOFF' else (107,137,157))
    return ImageChops.multiply(im,SCAN_MASK)

# Physical encoder: BCM 17/27 (A/B), BCM 18 (push), active-low.
# Keep GPIO callbacks and HTTP requests off the SPI rendering thread.
import queue, threading, re
from urllib.request import Request, urlopen
from urllib.error import HTTPError
class EncoderPress:
    """Emit exactly one action per physical press, even when held."""
    HOLD_TIME = .7

    def __init__(self, emit, clock=time.monotonic):
        self.emit = emit
        self.clock = clock
        self.lock = threading.Lock()
        self.started = None
        self.sent = False

    def pressed(self):
        with self.lock:
            if self.started is None:
                self.started = self.clock()
                self.sent = False

    def held(self):
        with self.lock:
            if (self.started is not None and not self.sent
                    and self.clock()-self.started >= self.HOLD_TIME):
                self.sent = True
                self.emit('hold')

    def released(self):
        with self.lock:
            if self.started is None:
                return
            if not self.sent:
                # Fallback if release wins the race with gpiozero's hold worker.
                self.emit('hold' if self.clock()-self.started >= self.HOLD_TIME else 'press')
            self.started = None
            self.sent = False


class EncoderControl:
    OPTIONS = ('black', 'white', 'smk37', 'off', 'themes', 'back')
    @classmethod
    def visible_indices(cls, state):
        return tuple(i for i, key in enumerate(cls.OPTIONS)
                     if key not in ('black','white','smk37') or bool(state.get(key)))

    @classmethod
    def normalize_selection(cls, selected, state):
        return selected if selected in cls.visible_indices(state) else cls.OPTIONS.index('off')

    def __init__(self):
        self.events = queue.Queue()
        self.view = (False, 0, {}, '', 0.0)
        self.token = None
        self.stop = threading.Event()
        self.encoder = self.button = None
        self.thread = None
        try:
            from gpiozero import RotaryEncoder, Button
            self.encoder = RotaryEncoder(17, 27, max_steps=0)
            self.button = Button(18, pull_up=True, bounce_time=.06,
                                 hold_time=EncoderPress.HOLD_TIME, hold_repeat=False)
            self.encoder.when_rotated_clockwise = lambda: self.events.put(1)
            self.encoder.when_rotated_counter_clockwise = lambda: self.events.put(-1)
            self.press_gesture = EncoderPress(self.events.put)
            self.button.when_pressed = self.press_gesture.pressed
            self.button.when_held = self.press_gesture.held
            self.button.when_released = self.press_gesture.released
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()
            print('Encoder ready: A17 B27 SW18', flush=True)
        except Exception as exc:
            print('Encoder unavailable:', exc, flush=True)
            self.close()

    def request(self, path, data=None, retry=True):
        url = 'http://127.0.0.1:' + os.getenv('HOSTPI_WEB_PORT','8765') + path
        headers = {}
        if data is not None:
            if not self.token:
                page = self.request('/')
                # Use the same session token as the existing web controller.
                match = re.search(r"'X-RaspiSync-Token':'([^']+)'", page)
                if not match:
                    raise RuntimeError('Control token unavailable')
                self.token = match.group(1)
            headers = {'Content-Type':'application/json', 'X-RaspiSync-Token':self.token}
        req = Request(url, data=None if data is None else json.dumps(data).encode(), headers=headers)
        try:
            with urlopen(req, timeout=.5) as response:
                body = response.read().decode()
        except HTTPError as exc:
            if exc.code == 403:
                self.token = None
                if retry and data is not None:
                    return self.request(path, data, retry=False)
            raise
        return body if path == '/' else json.loads(body)

    def run(self):
        opened, selected, state, error, wake = self.view
        last_refresh = 0
        pending = None
        theme_menu = None
        while not self.stop.is_set():
            try:
                event = pending if pending is not None else self.events.get(timeout=.2)
                pending = None
            except queue.Empty:
                event = None
            try:
                if event == 'hold':
                    wake = time.monotonic() + 5
                    if theme_menu is not None:
                        # Changes are live; closing the theme submenu retains them.
                        theme_menu = None
                        selected = self.OPTIONS.index('themes')
                        error = ''
                    elif opened:
                        opened = False
                        error = ''
                    # A hold on the dashboard has no transport/routing action.
                elif event == 'press':
                    wake = time.monotonic() + 5
                    if not opened:
                        opened = True
                        error = ''
                        try:
                            state = self.request('/api/state')
                            key = state.get('target')
                            if key == 'auto':
                                key = state.get('route') or 'off'
                            selected = self.normalize_selection(self.OPTIONS.index(key) if key in self.OPTIONS else self.OPTIONS.index('off'), state)
                        except Exception:
                            state = {}; selected = self.OPTIONS.index('themes')
                        last_refresh = time.monotonic()
                    elif theme_menu is not None:
                        if not theme_menu.press(): theme_menu=None
                        error=''
                    elif self.OPTIONS[selected] == 'themes':
                        theme_menu=fx.ThemeMenu()
                        error=''
                    elif self.OPTIONS[selected] == 'back':
                        opened = False
                        error = ''
                    else:
                        # Confirm a hot-unplug did not invalidate the highlighted item.
                        key = self.OPTIONS[selected]
                        state = self.request('/api/state')
                        if selected not in self.visible_indices(state):
                            selected = self.OPTIONS.index('off')
                            error = 'Device unplugged'
                        else:
                            state = self.request('/api/control', {'target':key})
                            opened = False
                            error = ''
                elif isinstance(event, int):
                    # Combine adjacent queued detents without reordering clicks.
                    delta = event
                    while True:
                        try:
                            item = self.events.get_nowait()
                        except queue.Empty:
                            break
                        if not isinstance(item, int):
                            pending = item
                            break
                        delta += item
                    if theme_menu is not None:
                        if delta: theme_menu.rotate(delta)
                        error=''
                    elif opened:
                        visible = self.visible_indices(state)
                        selected = visible[(visible.index(self.normalize_selection(selected,state)) + delta) % len(visible)]
                        error = ''
                    elif delta:
                        wake = time.monotonic() + 5
                        state = self.request('/api/state')
                        bpm = max(30,min(300,state['bpm']+delta))
                        if bpm != state['bpm']:
                            state = self.request('/api/control', {'bpm':bpm})
                        error = ''
                elif opened and theme_menu is None and time.monotonic()-last_refresh >= 1:
                    last_refresh = time.monotonic()
                    state = self.request('/api/state')
                    error = ''
            except Exception as exc:
                error = 'Settings error - retry' if theme_menu else 'Host unavailable - retry'
                print('Encoder control:', exc, flush=True)
                if opened:
                    last_refresh = time.monotonic()
            selected = self.normalize_selection(selected,state)
            self.view = (opened, selected, dict(state, _fx_menu=theme_menu.view() if theme_menu else None), error, wake)

    def close(self):
        self.stop.set()
        if self.encoder is not None:
            self.encoder.close()
        if self.button is not None:
            self.button.close()
        if self.thread is not None:
            self.thread.join(timeout=1.5)

MENU_SMALL = ImageFont.truetype(FONT_PATH+'DejaVuSans.ttf', 11)
MENU_RING_FONT = ImageFont.truetype(FONT_PATH+'DejaVuSans-Bold.ttf', 10)
MENU_LABELS = ('Skiff', 'FM-1 / Shrub', 'SMK37 / Shrub', 'Off', 'Themes / FX', 'Back')
MENU_SHORT = ('SKIFF', 'FM SHRUB', 'SMK37', 'OFF', 'THEMES', 'BACK')

@lru_cache(maxsize=24)
def wheel_font(size, bold=False):
    return ImageFont.truetype(FONT_PATH+('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'), size)

def mix_colour(a,b,t):
    return tuple(round(x+(y-x)*t) for x,y in zip(a,b))

class MenuMotion:
    """Four quantized easing steps; retarget during rapid encoder motion."""
    def __init__(self):
        self.key = None
        self.start = self.end = self.at = 0.0

    def position(self, now):
        t = min(1., max(0., (now-self.at)/.20))
        ease = 1-(1-t)**2
        return self.start+(self.end-self.start)*ease

    def frame(self, key, index, count, now):
        if key != self.key:
            self.key = key
            self.start = self.end = float(index)
            self.at = now
        elif int(self.end) % count != index:
            current = self.position(now)
            delta = (index-current+count/2)%count-count/2
            self.start, self.end, self.at = current, current+delta, now
            # End is exactly an integer, even after rapid detents.
            self.end = float(round(self.end))
        return round(self.position(now)*4) % (count*4)

    def reset(self):
        self.key = None

@lru_cache(maxsize=4)
def menu_background(primary,secondary):
    # Build the themed rim and gradient focus capsule only on a theme change.
    a,b=map(ImageColor.getrgb,(primary,secondary))
    im=Image.new('RGB',(240,240),(5,7,10))
    d=ImageDraw.Draw(im)
    d.ellipse((4,4,235,235),outline=mix_colour((0,0,0),a,.22),width=1)
    for i in range(48):
        theta=i*math.tau/48
        colour=mix_colour(a,b,(1-math.cos(theta))/2)
        r=111 if i%4==0 else 114
        d.line((120+r*math.sin(theta),120-r*math.cos(theta),
                120+116*math.sin(theta),120-116*math.cos(theta)),
                fill=mix_colour((0,0,0),colour,.36),width=1)
    # Fixed focus slot; labels scroll through it, rather than jumping separately.
    size=(198,54)
    capsule=Image.new('RGB',size)
    cd=ImageDraw.Draw(capsule)
    for x in range(size[0]):
        colour=mix_colour(a,b,x/(size[0]-1))
        cd.line((x,0,x,size[1]-1),fill=colour)
    mask=Image.new('L',size)
    ImageDraw.Draw(mask).rounded_rectangle((0,0,197,53),radius=26,fill=255)
    im.paste(capsule,(21,93),mask)
    inner=Image.new('RGB',size)
    idraw=ImageDraw.Draw(inner)
    for x in range(size[0]):
        colour=mix_colour(a,b,x/(size[0]-1))
        idraw.line((x,0,x,size[1]-1),fill=mix_colour((5,8,13),colour,.21))
    mask=Image.new('L',size)
    ImageDraw.Draw(mask).rounded_rectangle((2,2,195,51),radius=24,fill=255)
    im.paste(inner,(21,93),mask)
    return im

def fit_text(d, text, xy, font, colour, width, anchor='mm'):
    text=str(text)
    if d.textlength(text,font=font)>width:
        while text and d.textlength(text+'…',font=font)>width:
            text=text[:-1]
        text+='…'
    d.text(xy,text,font=font,anchor=anchor,fill=colour)

def wheel_offsets(count,frame):
    position=frame/4
    return tuple((n,(n-position+count/2)%count-count/2) for n in range(count))

def draw_carousel(rows,index,frame,header,detail,hint,primary,error='',editing=False,active=None):
    secondary=PROFILE['secondary']
    a,b=map(ImageColor.getrgb,(primary,secondary))
    im=menu_background(primary,secondary).copy()
    d=ImageDraw.Draw(im)
    black=(5,7,10)
    # Draw distant rows first. A convex left edge and scale/fade give the
    # impression of a wheel wrapping around the round panel.
    for n,offset in sorted(wheel_offsets(len(rows),frame),key=lambda row:-abs(row[1])):
        distance=abs(offset)
        if distance>1.66: continue
        _,label,value=rows[n]
        y=120+44*offset
        left=34+round(18*distance**1.65)
        right=206-round(18*distance**1.65)
        focus=max(0.,1-distance)
        fade=max(0.,1-distance/1.7)
        accent=mix_colour(a,b,min(1.,distance/1.7))
        colour=mix_colour(black,accent,.43+.52*fade)
        colour=mix_colour(colour,(244,249,252),focus*.9)
        font=wheel_font(round(13+8*focus),focus>.55)
        if value:
            # Stack the focused setting/value so long labels and hex colours fit.
            if distance<.55:
                size=font.size
                while size>13 and d.textlength(label,font=font)>right-left-12:
                    size-=1; font=wheel_font(size,True)
                fit_text(d,label,(left,y-8),font,colour,right-left-12,'lm')
                fit_text(d,value,(left,y+13),wheel_font(12,True),accent,right-left-12,'lm')
            else:
                fit_text(d,label,(left,y),font,colour,right-left,'lm')
        else:
            size=font.size
            while size>13 and d.textlength(label,font=font)>right-left-12:
                size-=1; font=wheel_font(size,focus>.55)
            fit_text(d,label,(left,y),font,colour,right-left-12,'lm')
        if n==active:
            dot=mix_colour(black,b,.40+.60*fade)
            d.ellipse((right-6,y-3,right,y+3),fill=dot)
    # A small progress track follows the circular edge, not the scrolling rows.
    count=len(rows)
    if count>1:
        d.arc((10,10,230,230),-43,43,fill=mix_colour(black,a,.32),width=2)
        pos=(frame/4)%count
        mid=-43+86*pos/count
        d.arc((10,10,230,230),mid,min(43,mid+max(5,70/count)),fill=b,width=2)
    fit_text(d,header,(120,31),MENU_RING_FONT,a,142)
    fit_text(d,error or ('TURN · PRESS DONE' if editing else hint),(120,200),MENU_SMALL,
             (255,145,125) if error else a,162)
    d.text((120,216),'HOLD: BACK',font=MENU_RING_FONT,anchor='mm',fill=mix_colour(black,b,.62))
    return ImageChops.multiply(im,SCAN_MASK)

@lru_cache(maxsize=32)
def theme_menu_image(menu,error,primary,frame=None):
    index,edit,rows=menu
    items=tuple((label.upper(),label,value) for label,value in rows)
    return draw_carousel(items,index,index*4 if frame is None else frame,'THEMES / FX',
                         'Adjust value' if edit else 'Select setting',
                         'PRESS: DONE' if edit else 'PRESS: BACK' if rows[index][0]=='Back' else 'PRESS: EDIT',primary,error,edit)

def menu_frame(view,motion,now):
    _,selected,state,error,_=view
    theme=state.get('_fx_menu')
    if theme is not None:
        index,edit,rows=theme
        return motion.frame(('themes',tuple(label for label,_ in rows)),index,len(rows),now)
    visible=EncoderControl.visible_indices(state)
    return motion.frame(('main',visible),visible.index(EncoderControl.normalize_selection(selected,state)),len(visible),now)

def encoder_menu(view,frame=None):
    opened, selected, state, error, wake = view
    if state.get('_fx_menu') is not None:
        return theme_menu_image(state['_fx_menu'],error,PROFILE['primary'],frame)
    return main_menu_image(selected,state.get('target'),state.get('route'),error,state.get('keyboard'),EncoderControl.visible_indices(state),frame)

@lru_cache(maxsize=32)
def main_menu_image(selected,target,route,error,keyboard=None,visible=None,frame=None):
    visible=visible or EncoderControl.visible_indices({})
    if selected not in visible: selected=EncoderControl.OPTIONS.index('off')
    index=visible.index(selected)
    rows=tuple((MENU_SHORT[i],MENU_LABELS[i],'') for i in visible)
    key=EncoderControl.OPTIONS[selected]
    active_key=route if target=='auto' else target
    active=next((n for n,i in enumerate(visible) if EncoderControl.OPTIONS[i]==active_key),None)
    hint='PRESS: OPEN' if key=='themes' else 'PRESS: EXIT' if key=='back' else 'PRESS: SELECT'
    return draw_carousel(rows,index,index*4 if frame is None else frame,(keyboard or 'KEYBOARD')+' ROUTING',
                         route_label(route,target),hint,PROFILE['primary'],error,active=active)

# Warm only the static ring frames; no per-frame blur or firmware theme fades.
crt_ring(-1)
for accent_flag in (False,True):
    for step in range(RING_STEPS):
        crt_ring(step,accent_flag)

encoder = None
try:
    rst.on()
    time.sleep(.05)
    rst.off()
    time.sleep(.05)
    rst.on()
    time.sleep(.15)
    for c,d in [
        (0xef,()),(0xeb,(0x14,)),(0xfe,()),(0xef,()),(0xeb,(0x14,)),
        (0x84,(0x40,)),(0x85,(0xff,)),(0x86,(0xff,)),(0x87,(0xff,)),
        (0x88,(0x0a,)),(0x89,(0x21,)),(0x8a,(0,)),(0x8b,(0x80,)),
        (0x8c,(1,)),(0x8d,(1,)),(0x8e,(0xff,)),(0x8f,(0xff,)),
        (0xb6,(0,0x20)),(0x36,(0xc8,)),(0x3a,(0x05,)),
        (0x90,(8,8,8,8)),(0xbd,(6,)),(0xbc,(0,)),(0xff,(0x60,1,4)),
        (0xc3,(0x13,)),(0xc4,(0x13,)),(0xc9,(0x22,)),(0xbe,(0x11,)),
        (0xe1,(0x10,0x0e)),(0xdf,(0x21,0x0c,2)),
        (0xf0,(0x45,9,8,8,0x26,0x2a)),(0xf1,(0x43,0x70,0x72,0x36,0x37,0x6f)),
        (0xf2,(0x45,9,8,8,0x26,0x2a)),(0xf3,(0x43,0x70,0x72,0x36,0x37,0x6f)),
        (0xed,(0x1b,0x0b)),(0xae,(0x77,)),(0xcd,(0x63,)),
        (0x70,(7,7,4,0x0e,0x0f,9,7,8,3)),(0xe8,(0x34,)),
        (0x62,(0x18,0x0d,0x71,0xed,0x70,0x70,0x18,0x0f,0x71,0xef,0x70,0x70)),
        (0x63,(0x18,0x11,0x71,0xf1,0x70,0x70,0x18,0x13,0x71,0xf3,0x70,0x70)),
        (0x64,(0x28,0x29,0xf1,1,0xf1,0,7)),(0x66,(0x3c,0,0xcd,0x67,0x45,0x45,0x10,0,0,0)),
        (0x67,(0,0x3c,0,0,0,1,0x54,0x10,0x32,0x98)),
        (0x74,(0x10,0x85,0x80,0,0,0x4e,0)),(0x98,(0x3e,7)),(0x21,()),(0x11,())]:
        cmd(c,d)
    time.sleep(.15)
    cmd(0x29)
    time.sleep(.05)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(('127.0.0.1',18426))
    sock.setblocking(False)
    bpm = None
    playing = False
    route = None
    keyboard = layer = target = None
    beat = None
    ticks = 0
    last_clock = 0
    last_state = 0
    previous = None
    next_frame = time.monotonic()
    idle_start = next_frame
    last_activity = idle_start
    idle_face = IdleFace()
    play_face = IdleFace()
    play_until=0.0
    play_next=0.0
    theme_poll=0.0
    fps_start = idle_start
    fps_count = 0
    fps_playing = False
    encoder = EncoderControl()
    motion = MenuMotion()
    while True:
        now = time.monotonic()
        if now < next_frame:
            time.sleep(next_frame-now)
            now=time.monotonic()
        next_frame=max(next_frame+(FRAME_INTERVAL if playing else .05),now)
        while True:
            try:
                kind, value = json.loads(sock.recv(1024))
            except BlockingIOError:
                break
            if kind == 'bpm' and 20 <= value <= 400:
                if bpm != value:
                    last_activity = now
                bpm = value
                last_state = now
            elif kind == 'route':
                new_route = value if value in ('black','white','smk37') else None
                if new_route != route:
                    last_activity = now
                route = new_route
            elif kind == 'keyboard_ui' and isinstance(value,dict):
                new_ui = (value.get('keyboard'),value.get('mixer_layer'),value.get('target'))
                if new_ui != (keyboard,layer,target):
                    last_activity = now
                keyboard,layer,target = new_ui
            elif kind == 'activity':
                last_activity = now
            elif kind == 'playing':
                if bool(value) != playing:
                    last_activity = now
                if value and not playing:
                    ticks = 0
                    beat = None
                playing = value
            elif kind in ('start','continue'):
                last_activity = now
                playing = True
                ticks = 0
                beat = value
            elif kind == 'stop':
                last_activity = now
                playing = False
            elif kind == 'clock':
                last_clock = now
                if playing:
                    if ticks % 24 == 0:
                        beat = value
                    ticks += 1
        if now>=theme_poll:
            theme_poll=now+1
            if refresh_theme():
                previous=None
                theme_menu_image.cache_clear()
                main_menu_image.cache_clear()
                menu_background.cache_clear()
                idle_face.reset()
                play_until=play_next=0
        menu_view = encoder.view
        if menu_view[0]:
            last_activity = now
            idle_face.reset()
            menu_state = ('menu', menu_view[1], menu_view[2].get('target'), menu_view[2].get('route'), menu_view[2].get('keyboard'), EncoderControl.visible_indices(menu_view[2]), menu_view[3], menu_view[2].get('_fx_menu'))
            frame = menu_frame(menu_view,motion,now)
            if (menu_state, frame, scan_phase(now)) != previous:
                show(encoder_menu(menu_view,frame))
                previous = (menu_state, frame, scan_phase(now))
            # UDP clock/state is still drained above while the menu is open.
            fps_start=now
            fps_count=0
            continue
        motion.reset()
        offline = now-last_state > 4
        if offline:
            bpm = None
            route = None
            keyboard = layer = target = None
            playing = False
        if playing or now < menu_view[4] or offline:
            last_activity = now
        if PROFILE['idle_face'] and not playing and not offline and now-last_activity >= IDLE_AFTER:
            idle_state = ('idle',bpm,route,idle_face.state(now),keyboard,layer,target)
            if (idle_state, scan_phase(now)) != previous:
                show(render_idle(bpm,route,*idle_state[3:]))
                previous = (idle_state, scan_phase(now))
            fps_start=now
            fps_count=0
            continue
        if idle_face.started is not None:
            idle_face.reset()
        phase = (now-beat)*bpm/60 if playing and bpm and beat is not None and now-last_clock < 2.5 else 1
        beat_index = ((max(0,ticks-1)//24)%4) if playing else -1
        ring_step = min(RING_STEPS-1,max(0,int(phase*(RING_STEPS-1)))) if playing else -1
        error = bool(menu_view[3] and now < menu_view[4])
        state = (bpm,route,playing,beat_index,ring_step,offline,error,keyboard,layer,target)
        if playing != fps_playing:
            fps_start=now
            fps_count=0
            fps_playing=playing
        face=None
        if playing and PROFILE["play_eyes"]:
            if not play_next: play_next=now+play_face.delay()
            if now>=play_next:
                play_until=now+play_face.rng.uniform(.7,1.6)
                play_next=play_until+play_face.delay()*2
                play_face.reset()
                play_face.state(now)
                play_face.event=play_face.rng.choice(("normal","glitch","tear","split","noise","evil")) if PROFILE["glitch_rate"] else "normal"
                play_face.event_end=play_until
            if now<play_until: face=play_face.state(now)
        else:
            play_until=play_next=0
        key=(state,scan_phase(now),face)
        if key != previous:
            im = render_crt(*state)
            if face is not None:
                im=im.copy()
                box=(84,17,156,47)
                im.paste(ImageChops.add(im.crop(box),play_sprite(face)),box)
            show(im)
            previous = key
            fps_count+=1
        if now-fps_start>=10:
            if FPS_LOG and playing:
                print('Display FPS: %.1f' % (fps_count/(now-fps_start)),flush=True)
            fps_start=now
            fps_count=0
except KeyboardInterrupt:
    show(Image.new('RGB',(240,240)))
finally:
    if encoder is not None:
        encoder.close()
    spi.close()
    dc.close()
    rst.close()

