import time, math, socket, json, colorsys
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
from PIL import ImageFilter
@lru_cache(maxsize=64)
def tubes(label):
    S=3
    paths={
        '0':[[(9,0),(31,0),(40,9),(40,71),(31,80),(9,80),(0,71),(0,9),(9,0)]],
        '1':[[(7,16),(23,0),(23,80)],[(7,80),(39,80)]],
        '2':[[(0,10),(10,0),(30,0),(40,10),(40,29),(0,70),(0,80),(40,80)]],
        '3':[[(0,0),(30,0),(40,10),(40,30),(30,40),(12,40)],[(30,40),(40,50),(40,70),(30,80),(0,80)]],
        '4':[[(30,80),(30,0),(0,52),(40,52)]],
        '5':[[(40,0),(0,0),(0,38),(29,38),(40,49),(40,70),(30,80),(0,80)]],
        '6':[[(36,0),(13,0),(0,15),(0,70),(10,80),(30,80),(40,70),(40,49),(30,39),(0,39)]],
        '7':[[(0,0),(40,0),(13,80)]],
        '8':[[(10,0),(30,0),(40,10),(40,29),(30,40),(10,40),(0,29),(0,10),(10,0)],[(10,40),(0,50),(0,70),(10,80),(30,80),(40,70),(40,50),(30,40)]],
        '9':[[(40,41),(10,41),(0,31),(0,10),(10,0),(30,0),(40,10),(40,65),(27,80),(4,80)]],
        '-':[[(4,40),(36,40)]]
    }
    raw=Image.new('L',(240*S,120*S))
    d=ImageDraw.Draw(raw)
    for i,c in enumerate(label):
        for path in paths.get(c,paths['-']):
            pts=[((12+i*54+x)*S,(16+y)*S) for x,y in path]
            d.line(pts,fill=255,width=4*S,joint='curve')
            for x,y in (pts[0],pts[-1]):
                d.ellipse((x-2*S,y-2*S,x+2*S,y+2*S),fill=255)
    bounds=raw.getbbox()
    mask=Image.new('L',(240*S,240*S))
    if bounds:
        glyph=raw.crop(bounds)
        mask.paste(glyph,((240*S-glyph.width)//2,(240*S-glyph.height)//2))
    mask=mask.resize((240,240),Image.Resampling.LANCZOS)
    im=Image.new('RGB',(240,240))
    return im,mask,mask.filter(ImageFilter.GaussianBlur(2)),mask.filter(ImageFilter.GaussianBlur(6))

from PIL import ImageChops
Y,X=np.mgrid[-1:1:240j,-1:1:240j]
R=np.hypot(X,Y)
SCAN=np.where(np.arange(240)%3==0,.68,1.)[:,None]
VIGNETTE=np.clip(1.1-.45*R**2,0,1)
BG=Image.fromarray(np.stack([np.zeros_like(R),7*VIGNETTE*SCAN,3*VIGNETTE*SCAN],axis=-1).astype(np.uint8))
SCAN_MASK=Image.fromarray(np.broadcast_to((SCAN*255).astype(np.uint8),(240,240)).copy()).convert('RGB')
@lru_cache(maxsize=256)
def ring_frame(step,accent):
    p=step/95
    radius=.99
    glow=np.exp(-((R-radius)/.19)**2)*(1-p)**1.4*SCAN
    strength=240 if accent else 170
    return Image.fromarray(np.stack([glow*strength*.12,glow*strength,glow*strength*.43],axis=-1).astype(np.uint8))

@lru_cache(maxsize=96)
def retro_frame(label,level):
    tube,mask,near,far=tubes(label)
    im=ImageChops.add(BG,tube)
    for layer,col in [(far,(8,65,28)),(near,(20,160,75)),(mask,(145,255,172))]:
        im.paste(tuple(round(c*level/31) for c in col),(0,0),layer)
    return ImageChops.multiply(im,SCAN_MASK)

import random
face_rng=random.Random()
face_event='normal'
face_next=0
face_until=0
@lru_cache(maxsize=96)
def face_frame(event,look,blink,step):
    mask=Image.new('L',(240,240))
    d=ImageDraw.Draw(mask)
    for i,x in enumerate((82,158)):
        y=92+(step%3-1 if event=='twitch' and i==1 else 0)*4
        if blink or event=='bored':
            d.line((x-19,y,x+19,y),fill=255,width=4)
        elif event=='glitch':
            d.line((x-18,y-18,x+18,y+18),fill=255,width=4)
            d.line((x+18,y-18,x-18,y+18),fill=255,width=4)
        else:
            d.rounded_rectangle((x-19,y-23,x+19,y+23),radius=10,outline=255,width=4)
            px=x+look*7
            d.ellipse((px-5,y-8,px+5,y+8),fill=255)
    if event=='grin':
        d.rounded_rectangle((70,133,170,168),radius=13,outline=255,width=4)
        for x in range(85,170,15): d.line((x,137,x,163),fill=180,width=2)
        d.line((74,150,166,150),fill=180,width=2)
    elif event=='confused':
        d.ellipse((109,137,131,159),outline=255,width=4)
    elif event=='glitch':
        d.line((72,150,94,140,110,160,130,140,150,160,168,150),fill=255,width=4)
        d.line((48,63,192,63),fill=120,width=2)
    elif event=='bored':
        d.line((92,151,148,151),fill=255,width=4)
    else:
        d.arc((91,125,149,161),10,170,fill=255,width=4)
    im=BG.copy()
    for layer,col in [(mask.filter(ImageFilter.GaussianBlur(6)),(8,65,28)),(mask.filter(ImageFilter.GaussianBlur(2)),(20,160,75)),(mask,(105,215,135))]:
        im.paste(col,(0,0),layer)
    return ImageChops.multiply(im,SCAN_MASK)

def render(bpm=120,t=0,playing=False,phase=0,accent=False,mix=None,idle_age=0):
    global face_event,face_next,face_until
    mix=float(playing) if mix is None else mix
    label=str(round(bpm)) if bpm is not None else '--'
    flicker=.018*math.sin(t*math.tau*7)+.035*math.sin(t*math.tau*1.3)**16
    level=round(31*(.47+.43*mix-flicker))
    im=retro_frame(label,max(0,min(31,level)))
    duration=.95 if accent else .75
    if playing and phase<duration:
        im=ImageChops.add(im,ring_frame(min(95,int(phase/duration*95)),accent))
    if not playing and idle_age>=20:
        if t>=face_next:
            face_event=face_rng.choice(['grin','twitch','glitch','bored','confused','stare'])
            face_until=t+face_rng.uniform(.5,2.8)
            face_next=face_until+face_rng.uniform(5,15)
        event=face_event if t<face_until else 'normal'
        look=0 if event=='stare' else int(round(math.sin(t*.65)))
        blink=t%4.7<.13 and event!='stare'
        face=face_frame(event,look,blink,int(t*12)%3 if event=='twitch' else 0)
        return Image.blend(im,face,min(1,(idle_age-20)/.65))
    return im

for accent_flag in (False,True):
    for step in range(96):
        ring_frame(step,accent_flag)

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
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',76)
    bpm = None
    playing = False
    beat = None
    ticks = 0
    accent = False
    palette = [(0,239,255),(255,0,187),(101,255,0),(163,77,255),(255,105,0),(255,240,0)]
    colour_index = -1
    last_clock = 0
    last_state = 0
    previous = None
    yy, xx = np.mgrid[-1:1:96j,-1:1:96j].astype(np.float32)
    rr = np.hypot(xx,yy)
    envelope = np.clip((1.02-rr)*12,0,1)*(0.65+0.35*np.clip(rr,0,1))
    field_label = None
    nebula_time = 0.0
    nebula_last = 0.0
    nebula_image = Image.new('RGB',(240,240))
    idle_start = time.monotonic()
    blend = 0.0
    last_frame = idle_start
    last_playing = idle_start
    while True:
        now = time.monotonic()
        while True:
            try:
                kind, value = json.loads(sock.recv(1024))
            except BlockingIOError:
                break
            if kind == 'bpm' and 20 <= value <= 400:
                bpm = value
                last_state = now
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
                        accent = ticks % 96 == 0
                        if accent:
                            colour_index = (colour_index + 1) % len(palette)
                    ticks += 1
        if now-last_state > 4:
            bpm = None
            playing = False
        phase = (now-beat)*bpm/60 if playing and bpm and beat is not None and now-last_clock < 0.6 else 1
        duration = 0.95 if accent else 0.65
        peak = 255 if accent else 153
        strength = int(peak * max(0, 1-max(0,phase)/duration)**2)
        dt = max(0,now-last_frame)
        last_frame = now
        blend = min(1,blend+dt/.35) if playing else max(0,blend-dt/.35)
        mix = blend*blend*(3-2*blend)
        if playing: last_playing=now
        idle_frame = now-idle_start
        state = (bpm, playing, accent, round(mix*31), int(idle_frame*30), min(95,int(max(0,phase)/(.95 if accent else .75)*95)) if playing else -1)
        if state != previous:
            im = render(bpm, idle_frame, playing, max(0,phase), accent, mix, now-last_playing)
            show(im)
            previous = state
        else:
            time.sleep(.003)
except KeyboardInterrupt:
    show(Image.new('RGB',(240,240)))
finally:
    spi.close()
    dc.close()
    rst.close()
