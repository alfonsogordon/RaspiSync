import time, math, socket, json, os
import numpy as np
import spidev
from gpiozero import OutputDevice
from PIL import Image, ImageDraw, ImageFont, ImageFilter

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

def show(im):
    cmd(0x2a, [0,0,0,239])
    cmd(0x2b, [0,0,0,239])
    cmd(0x2c)
    dc.on()
    rgb = np.asarray(im)
    pixels = RED565[rgb[:,:,0]] | GREEN565[rgb[:,:,1]] | BLUE565[rgb[:,:,2]]
    spi.writebytes2(pixels.astype('>u2',copy=False).tobytes())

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
SCAN_MASK = Image.fromarray((SCAN*255).astype(np.uint8)).convert('RGB')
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

@lru_cache(maxsize=24)
def crt_dashboard(label,route,playing,beat_index,offline,error):
    im = ImageChops.add(BG,bpm_layer(label))
    d = ImageDraw.Draw(im)
    d.text((120,52),'BPM',font=LABEL_FONT,anchor='mm',fill=CYAN)
    for i in range(4):
        x = 93+i*18
        active = playing and i == beat_index
        c = (AMBER if i==0 else CYAN) if active else (29,65,77)
        d.rounded_rectangle((x-5,149,x+5,155),radius=2,fill=c)
    d.text((120,174),'KEYBOARD TO',font=LABEL_FONT,anchor='mm',fill=(107,137,157))
    destination = {'black':'BLACK / SKIFF','white':'WHITE / SHRUB'}.get(route,'NO FM-1')
    d.text((120,192),destination,font=ROUTE_FONT,anchor='mm',fill=MINT if route else AMBER)
    status = 'HOST OFFLINE' if offline else 'CONTROL ERROR' if error else 'PLAYING' if playing else 'STOPPED'
    d.text((120,211),status,font=LABEL_FONT,anchor='mm',fill=AMBER if offline or error else PINK if playing else (112,145,163))
    return im

def render_crt(bpm,route,playing,beat_index,step,offline,error):
    base = crt_dashboard(str(round(bpm)) if bpm is not None else '--',route,playing,beat_index,offline,error)
    ring = crt_ring(step,playing and beat_index==0)
    return ImageChops.multiply(ImageChops.add(base,ring),SCAN_MASK)

# Physical encoder: BCM 17/27 (A/B), BCM 18 (push), active-low.
# Keep GPIO callbacks and HTTP requests off the SPI rendering thread.
import queue, threading, re
from urllib.request import Request, urlopen
from urllib.error import HTTPError
class EncoderControl:
    OPTIONS = ('black', 'white', 'auto', 'back')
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
            self.button = Button(18, pull_up=True, bounce_time=.06)
            self.encoder.when_rotated_clockwise = lambda: self.events.put(1)
            self.encoder.when_rotated_counter_clockwise = lambda: self.events.put(-1)
            self.button.when_pressed = lambda: self.events.put('press')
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
        while not self.stop.is_set():
            try:
                event = pending if pending is not None else self.events.get(timeout=.2)
                pending = None
            except queue.Empty:
                event = None
            try:
                if event == 'press':
                    wake = time.monotonic() + 5
                    if not opened:
                        opened = True
                        error = ''
                        state = self.request('/api/state')
                        selected = self.OPTIONS.index(state['target'])
                        last_refresh = time.monotonic()
                    elif self.OPTIONS[selected] == 'back':
                        opened = False
                        error = ''
                    else:
                        state = self.request('/api/control', {'target':self.OPTIONS[selected]})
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
                    if opened:
                        selected = (selected + delta) % len(self.OPTIONS)
                        error = ''
                    elif delta:
                        wake = time.monotonic() + 5
                        state = self.request('/api/state')
                        bpm = max(30,min(300,state['bpm']+delta))
                        if bpm != state['bpm']:
                            state = self.request('/api/control', {'bpm':bpm})
                        error = ''
                elif opened and time.monotonic()-last_refresh >= 1:
                    last_refresh = time.monotonic()
                    state = self.request('/api/state')
                    error = ''
            except Exception as exc:
                error = 'Host unavailable - retry'
                print('Encoder control:', exc, flush=True)
                if opened:
                    last_refresh = time.monotonic()
            self.view = (opened, selected, state, error, wake)

    def close(self):
        self.stop.set()
        if self.encoder is not None:
            self.encoder.close()
        if self.button is not None:
            self.button.close()
        if self.thread is not None:
            self.thread.join(timeout=1.5)

MENU_FONT = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 17)
MENU_SMALL = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 12)
def encoder_menu(view):
    opened, selected, state, error, wake = view
    im = ImageChops.add(BG,crt_ring(-1))
    d = ImageDraw.Draw(im)
    d.text((120,36),'KEYBOARD TO',font=MENU_SMALL,anchor='mm',fill=CYAN)
    for i,(key,label) in enumerate(zip(EncoderControl.OPTIONS,('Black / Skiff','White / Shrub','Auto','Back'))):
        y=65+i*33
        chosen=i==selected
        active=state.get('target')==key
        if chosen:
            d.rounded_rectangle((27,y-13,213,y+14),radius=8,fill=(27,62,83),outline=CYAN,width=1)
        colour=(245,249,250) if chosen else (174,191,195)
        d.text((120,y),label,font=MENU_FONT,anchor='mm',fill=colour)
        if active:
            d.ellipse((34,y-3,40,y+3),fill=MINT)
    route=state.get('route')
    status=error or ('Routing: '+route.title() if route else 'No FM-1 routed')
    d.text((120,203),status,font=MENU_SMALL,anchor='mm',fill=(255,150,140) if error else (133,189,195))
    return ImageChops.multiply(im,SCAN_MASK)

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
    beat = None
    ticks = 0
    last_clock = 0
    last_state = 0
    previous = None
    next_frame = time.monotonic()
    idle_start = next_frame
    fps_start = idle_start
    fps_count = 0
    fps_playing = False
    encoder = EncoderControl()
    while True:
        now = time.monotonic()
        if now < next_frame:
            time.sleep(next_frame-now)
            now=time.monotonic()
        next_frame=now+FRAME_INTERVAL
        while True:
            try:
                kind, value = json.loads(sock.recv(1024))
            except BlockingIOError:
                break
            if kind == 'bpm' and 20 <= value <= 400:
                bpm = value
                last_state = now
            elif kind == 'route':
                route = value if value in ('black','white') else None
            elif kind == 'playing':
                if value and not playing:
                    ticks = 0
                    beat = None
                playing = value
            elif kind in ('start','continue'):
                playing = True
                ticks = 0
                beat = value
            elif kind == 'stop':
                playing = False
            elif kind == 'clock':
                last_clock = now
                if playing:
                    if ticks % 24 == 0:
                        beat = value
                    ticks += 1
        menu_view = encoder.view
        if menu_view[0]:
            menu_state = ('menu', menu_view[1], menu_view[2].get('target'), menu_view[2].get('route'), menu_view[3])
            if menu_state != previous:
                show(encoder_menu(menu_view))
                previous = menu_state
            # UDP clock/state is still drained above while the menu is open.
            fps_start=now
            fps_count=0
            continue
        offline = now-last_state > 4
        if offline:
            bpm = None
            route = None
            playing = False
        phase = (now-beat)*bpm/60 if playing and bpm and beat is not None and now-last_clock < 2.5 else 1
        beat_index = ((max(0,ticks-1)//24)%4) if playing else -1
        ring_step = min(RING_STEPS-1,max(0,int(phase*(RING_STEPS-1)))) if playing else -1
        error = bool(menu_view[3] and now < menu_view[4])
        state = (bpm,route,playing,beat_index,ring_step,offline,error)
        if playing != fps_playing:
            fps_start=now
            fps_count=0
            fps_playing=playing
        if state != previous:
            im = render_crt(*state)
            show(im)
            previous = state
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
