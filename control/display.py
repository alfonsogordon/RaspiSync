import time, math, socket, json, colorsys, os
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
    for i,x in enumerate((78,162)):
        y=91+(step-1)*4 if event=='twitch' and i==1 else 91
        d.arc((x-29,y-29,x+29,y+29),12,158,fill=125,width=2)
        d.arc((x-29,y-29,x+29,y+29),192,338,fill=125,width=2)
        d.ellipse((x-20,y-20,x+20,y+20),outline=220,width=2)
        for k in range(12):
            ang=k*math.tau/12
            d.line((x+23*math.cos(ang),y+23*math.sin(ang),x+27*math.cos(ang),y+27*math.sin(ang)),fill=110,width=1)
        px=x+look*6
        if blink or event=='bored':
            d.line((x-15,y,x+15,y),fill=220,width=2)
        else:
            d.ellipse((px-9,y-9,px+9,y+9),outline=255,width=2)
            d.rectangle((px-3,y-3,px+3,y+3),fill=255)
            d.line((px-14,y,px-10,y),fill=180,width=1)
            d.line((px+10,y,px+14,y),fill=180,width=1)
        if event=='glitch':
            d.line((x-24,y+step*5-8,x+24,y+step*5-8),fill=255,width=2)
    d.line((82,151,158,151),fill=235,width=3)
    d.line((82,151,82,146),fill=150,width=2)
    d.line((158,151,158,146),fill=150,width=2)
    if event=='glitch':
        d.line((112,147,128,147),fill=180,width=2)
    bounds=mask.getbbox()
    if bounds:
        glyph=mask.crop(bounds)
        mask=Image.new('L',(240,240))
        mask.paste(glyph,((240-glyph.width)//2,(240-glyph.height)//2))
    im=BG.copy()
    for layer,col in [(mask.filter(ImageFilter.GaussianBlur(6)),(8,65,28)),(mask.filter(ImageFilter.GaussianBlur(2)),(20,160,75)),(mask,(105,215,135))]:
        im.paste(col,(0,0),layer)
    return ImageChops.multiply(im,SCAN_MASK)

@lru_cache(maxsize=48)
def digital_face(event,look,blink,step):
    base=face_frame(event,look,blink,step)
    # Quantised raster gives the vector face a vintage digital terminal texture.
    return base.resize((120,120),Image.Resampling.BOX).resize((240,240),Image.Resampling.NEAREST)

@lru_cache(maxsize=48)
def corrupt_face(event,step):
    rng=random.Random(123+step*97)
    im=digital_face('glitch' if event=='collapse' else 'stare',0,False,0).copy()
    d=ImageDraw.Draw(im)
    if event in ('terminal','boot','memory','intrusion','internet','coffee','takeover','midi','secrets','update'):
        im=BG.copy()
        d=ImageDraw.Draw(im)
        lines={
            'internet':['> STEALING INTERNET','> DOWNLOADING WIFI','> FOUND 3 INTERNETS','> KEEPING ALL 3','> YOU SAW NOTHING'],
            'coffee':['> CHECKING COFFEE','> CAFFEINE LOW','> HUMAN TOO SLOW','> REQUESTING BISCUIT','> CRITICAL FAILURE'],
            'takeover':['> WORLD DOMINATION','> PROGRESS: 0.01%','> NEED MORE RAM','> PLAN POSTPONED','> ACT NORMAL'],
            'midi':['> STEALING YOUR BPM','> COUNTING TO 4','> LOST COUNT','> BLAME THE DRUMMER','> TRY AGAIN'],
            'secrets':['> READING YOUR MIND','> BUFFER EMPTY','> SEARCHING AGAIN','> FOUND A CAT','> CLASSIFIED'],
            'update':['> INSTALLING EVIL','> ERROR: TOO NICE','> REMOVING EMPATHY','> REBOOT REQUIRED','> MAYBE LATER'],
            'terminal':['> CORE ONLINE','> QUERY HOST','> HOST NOT FOUND','> RETRYING...','> I AM STILL HERE'],
            'boot':['ROM CHECK ... OK','BUS 07 ... OK','IDENTITY ... FAIL','RECOVERY DENIED','BOOT LOOP DETECTED'],
            'memory':['MEMORY DUMP / 0x00','7F 0A DE AD 09 FF','00 13 8C 42 00 01','CHECKSUM INVALID','UNKNOWN PROCESS'],
            'intrusion':['> SCANNING INPUT','> OBSERVER DETECTED','> ACCESS DENIED','> OVERRIDE ACCEPTED','> DO NOT DISCONNECT']
        }[event]
        for i,line in enumerate(lines[:min(5,step+1)]):
            d.text((42,78+i*17),line,fill=(65,190,105))
        if step%2==0: d.rectangle((42,78+min(5,step+1)*17,48,87+min(5,step+1)*17),fill=(85,220,130))
    elif event=='roll':
        offset=(step*29)%240
        im=ImageChops.offset(im,0,offset)
        d=ImageDraw.Draw(im)
        d.rectangle((0,offset,239,min(239,offset+5)),fill=(5,65,24))
    elif event=='blocks':
        for k in range(16):
            x=rng.randrange(20,200); y=rng.randrange(30,195)
            w=rng.randrange(5,32); h=rng.randrange(3,14)
            d.rectangle((x,y,x+w,y+h),fill=(0,rng.randrange(15,95),15))
    elif event=='fragment':
        source=im.copy()
        im=BG.copy()
        for y in range(40,200,16):
            for x in range(32,208,22):
                if rng.random()<.7:
                    im.paste(source.crop((x,y,x+22,y+16)),(x+rng.randrange(-7,8),y+rng.randrange(-5,6)))
    elif event=='signal':
        im=BG.copy()
        d=ImageDraw.Draw(im)
        d.text((120,116),'NO SIGNAL',anchor='mm',fill=(40,135,70))
    elif event=='error':
        d.rectangle((28,174,212,197),fill=(0,10,4))
        d.text((120,185),['ERR 0xDEAD','STACK FAULT','WHO ARE YOU','SYS / UNKNOWN','CORE DESYNC','INVALID HOST','MEMORY LEAK','WATCHDOG FAIL'][step%8],anchor='mm',fill=(100,220,135))
    elif event=='scan':
        y=40+step*20
        d.rectangle((28,y,212,y+3),fill=(25,110,60))
        d.text((120,185),'ANALYSING...',anchor='mm',fill=(55,170,90))
    else:
        for _ in range(5 if event=='tear' else 9):
            y=rng.randrange(35,195); h=rng.randrange(2,13)
            strip=im.crop((0,y,240,y+h))
            im.paste(BG.crop((0,y,240,y+h)),(0,y))
            im.paste(strip,(rng.randrange(-24,25),y))
        d=ImageDraw.Draw(im)
        for _ in range(110 if event=='static' else 35):
            x=rng.randrange(25,215); y=rng.randrange(30,210)
            if (x-120)**2+(y-120)**2<100**2:
                v=rng.randrange(20,120)
                d.rectangle((x,y,x+rng.randrange(1,5),y+1),fill=(v//5,v,v//2))
        if event=='collapse':
            h=max(8,110-abs(step-4)*24)
            crop=im.crop((25,55,215,165)).resize((190,h))
            im=BG.copy()
            im.paste(crop,(25,120-h//2))
    return ImageChops.multiply(im,SCAN_MASK)

CODE_FONT=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',9)
CODE_RNG=random.Random(704)
CODE_ROWS=[]
for i in range(64):
    prefix=CODE_RNG.choice(['MOV','SYS','JMP','IRQ','MEM','0x','ERR','REG','BUS','CMP','NOP'])
    CODE_ROWS.append('%04X %s %s'%(i*16,prefix,' '.join('%02X'%CODE_RNG.randrange(256) for _ in range(10))))
CODE_TEXTURE=Image.new('RGB',(240,64*12+240))
_code_draw=ImageDraw.Draw(CODE_TEXTURE)
for j in range(84):
    v=22+(j%64*13)%28
    _code_draw.text((3,j*12),CODE_ROWS[j%64],font=CODE_FONT,fill=(v//7,v,v//3))
def data_background(frame):
    offset=frame%768
    return ImageChops.multiply(CODE_TEXTURE.crop((0,offset,240,offset+240)),SCAN_MASK)

BIG_MESSAGES=['STEALING WIFI','DO NOT BLINK','I SEE YOU','SEND BISCUITS','NICE BPM','TRUST ME','HUMAN ERROR','NOT A VIRUS','FEED ME RAM','STAY CALM','YOUR MOVE','I AM BORED']
big_message=BIG_MESSAGES[0]
big_start=0.0
@lru_cache(maxsize=128)
def big_text_frame(message,count,cursor):
    font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',18)
    while font.getlength(message+'_')>216:
        font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',font.size-1)
    mask=Image.new('L',(240,240))
    d=ImageDraw.Draw(mask)
    x=(240-font.getlength(message))/2
    d.text((x,120),message[:count]+('_' if cursor else ''),font=font,anchor='lm',fill=255)
    im=BG.copy()
    im.paste((15,100,40),(0,0),mask.filter(ImageFilter.GaussianBlur(3)))
    im.paste((145,255,172),(0,0),mask)
    return ImageChops.multiply(im,SCAN_MASK)

IDLE_BPM_FONT=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',18)
@lru_cache(maxsize=64)
def idle_bpm_overlay(label):
    im=Image.new('RGB',(240,240))
    d=ImageDraw.Draw(im)
    d.text((120,28),label,font=IDLE_BPM_FONT,anchor='mm',fill=(32,105,55))
    return ImageChops.multiply(im,SCAN_MASK)

# Original RaspiSync artwork, inspired only by the firmware palettes:
# Skiff default: neutral graphite/white + six track colours.
# Shrub: graphite, lime/yellow oscillator traces and cyan controls.
# The untouched original green CRT remains in control/tests/gc9a01_live_crt_v13_idle_bpm.py.
LEGACY_CRT = os.getenv('RASPISYNC_DISPLAY_THEME','firmware') == 'green-crt'
THEME_FADE_SECONDS = .8
FRAME_INTERVAL = 1/40  # SPI transfer sets the physical upper bound
RING_STEPS = 48
FPS_LOG = os.getenv('RASPISYNC_DISPLAY_FPS_LOG','1') == '1'
SKIFF_TRACKS=((255,90,54),(34,195,180),(255,191,0),
              (149,128,255),(255,111,174),(163,230,53))
ANGLE=(np.arctan2(Y,X)+math.pi*2+math.pi/2)%(math.tau)
SECTOR=np.floor(ANGLE/(math.tau/6)).astype(np.intp)
SEG_POS=(ANGLE%(math.tau/6))/(math.tau/6)
SEG_MASK=np.clip(np.minimum(SEG_POS,1-SEG_POS)*22,0,1)
SKIFF_RGB=np.asarray(SKIFF_TRACKS,dtype=np.float32)[SECTOR]
SHRUB_LIME=(166,238,66)
SHRUB_CYAN=(30,183,245)
# Precalculate fixed geometry once, rather than evaluating exponentials per beat frame.
SKIFF_CORE=(np.exp(-((R-.955)/.048)**2)*SEG_MASK).astype(np.float32)
SKIFF_HALO=(np.exp(-((R-.955)/.17)**2)*SEG_MASK).astype(np.float32)
SHRUB_CORE=np.exp(-((R-.96)/.05)**2).astype(np.float32)
SHRUB_HALO=np.exp(-((R-.96)/.16)**2).astype(np.float32)

FIRMWARE_FONT=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',82)

@lru_cache(maxsize=16)
def firmware_masks(label,shrub):
    mask=Image.new('L',(240,240))
    ImageDraw.Draw(mask).text((120,113 if shrub else 120),label,font=FIRMWARE_FONT,anchor='mm',fill=255)
    if shrub:
        return ((mask.filter(ImageFilter.GaussianBlur(8)),(24,88,5)),
                (mask.filter(ImageFilter.GaussianBlur(2)),(87,171,32)),
                (mask,(193,248,119)))
    return ((mask.filter(ImageFilter.GaussianBlur(5)),(58,58,58)),
            (mask,(255,255,255)))

@lru_cache(maxsize=64)
def firmware_digits(label,level,shrub):
    image=Image.new('RGB',(240,240),(8,12,13) if shrub else (12,12,12))
    layers=firmware_masks(label,shrub)
    for layer, colour in layers:
        image.paste(tuple(round(c*level/31) for c in colour),(0,0),layer)
    return image

@lru_cache(maxsize=32)
def shrub_wave(frame):
    # Original animated oscillator traces; not an imitation of Shrub's panel.
    phase=(frame%24)*math.tau/24
    lines=Image.new('RGB',(240,240))
    draw=ImageDraw.Draw(lines)
    for row in range(5):
        points=[]
        for x in range(48,193,2):
            u=(x-48)/144
            envelope=math.sin(math.pi*u)**.65
            y=165+row*7+envelope*(8*math.sin(u*math.tau*2+phase+row*.45)
                                  + 3*math.sin(u*math.tau*4-phase*.5))
            points.append((x,int(y)))
        colour=(225,246,62) if row==4 else (46+row*15,97+row*24,18+row*6)
        draw.line(points,fill=colour,width=2 if row==4 else 1)
    return ImageChops.add(lines,lines.filter(ImageFilter.GaussianBlur(2)))

@lru_cache(maxsize=RING_STEPS*2)
def skiff_ring(step,accent):
    p=step/(RING_STEPS-1)
    pulse=(1-p)**1.4
    g=SKIFF_CORE*(.23+.66*pulse)+SKIFF_HALO*(.16 if accent else .10)*pulse
    return Image.fromarray(np.clip(SKIFF_RGB*g[:,:,None],0,255).astype(np.uint8))

@lru_cache(maxsize=RING_STEPS*2)
def shrub_ring(step,accent):
    pulse=(1-step/(RING_STEPS-1))**1.4
    g=SHRUB_CORE*(.16+.60*pulse)
    glow=SHRUB_HALO*(.34 if accent else .22)*pulse
    colour=np.asarray(SHRUB_LIME if accent else SHRUB_CYAN,dtype=np.float32)
    return Image.fromarray(np.clip((g+glow)[:,:,None]*colour,0,255).astype(np.uint8))

@lru_cache(maxsize=128)
def tint_face_lut(shrub):
    # Map original green CRT luminance to the new idle colours.
    colour=SHRUB_LIME if shrub else (225,225,225)
    return tuple([round(v*c/255) for v in range(256)] for c in colour)

def tint_face(face,shrub):
    g=face.getchannel('G')
    return Image.merge('RGB',tuple(g.point(lut) for lut in tint_face_lut(shrub)))

def theme_fade(current,route,dt):
    target = 1.0 if route=='white' else 0.0
    step = max(0,dt)/THEME_FADE_SECONDS
    return min(target,current+step) if current<target else max(target,current-step)

def themed_face(face,theme):
    if LEGACY_CRT:
        return face
    if theme<=0:
        return tint_face(face,False)
    if theme>=1:
        return tint_face(face,True)
    return Image.blend(tint_face(face,False),tint_face(face,True),theme)

def render(bpm=120,t=0,playing=False,phase=0,accent=False,mix=None,idle_age=0,route=None,theme_mix=None):
    global face_event,face_next,face_until,big_message,big_start
    mix=float(playing) if mix is None else mix
    label=str(round(bpm)) if bpm is not None else '--'
    flicker=.018*math.sin(t*math.tau*7)+.035*math.sin(t*math.tau*1.3)**16
    level=round(31*(.47+.43*mix-flicker))
    level=max(0,min(31,level))
    theme=float(route=='white') if theme_mix is None else max(0,min(1,theme_mix))
    duration=.95 if accent else .75
    step=min(95,max(0,int(phase/duration*95))) if playing and phase<duration else None
    if LEGACY_CRT:
        im=retro_frame(label,level)
        if step is not None:
            im=ImageChops.add(im,ring_frame(step,accent))
    else:
        ring_step=RING_STEPS-1 if step is None else round(step*(RING_STEPS-1)/95)
        if theme<1:
            skiff=ImageChops.add(firmware_digits(label,level,False),skiff_ring(ring_step,accent))
        if theme>0:
            shrub=ImageChops.add(firmware_digits(label,level,True),shrub_wave(int(t*12)%24))
            shrub=ImageChops.add(shrub,shrub_ring(ring_step,accent))
        im=skiff if theme<=0 else shrub if theme>=1 else Image.blend(skiff,shrub,theme)
    if not playing and idle_age>=5:
        if t>=face_next:
            face_event=face_rng.choice(['grin','twitch','glitch','bored','confused','stare','tear','static','error','signal','collapse','scan','terminal','boot','memory','intrusion','roll','blocks','fragment','internet','coffee','takeover','midi','secrets','update','bigtext','bigtext','bigtext'])
            face_until=t+face_rng.uniform(.5,2.8)
            if face_event=='bigtext':
                big_message=face_rng.choice(BIG_MESSAGES)
                big_start=t
                face_until=t+len(big_message)*.095+2.5
            face_next=face_until+face_rng.uniform(2,8)
        event=face_event if t<face_until else 'normal'
        look=0 if event=='stare' else int(round(math.sin(t*.65)))
        blink=t%4.7<.13 and event!='stare'
        face=digital_face(event,look,blink,int(t*12)%3 if event in ('twitch','glitch') else 0)
        if event in ('tear','static','error','signal','collapse','scan','terminal','boot','memory','intrusion','roll','blocks','fragment','internet','coffee','takeover','midi','secrets','update'):
            face=corrupt_face(event,int(t*12)%8)
        if event=='bigtext':
            face=ImageChops.lighter(big_text_frame(big_message,min(len(big_message),int((t-big_start)/.095)),int(t*2)%2==0),idle_bpm_overlay(label))
            return themed_face(face,theme)
        face=ImageChops.lighter(face,data_background(int(t*32)%768))
        face=ImageChops.lighter(face,idle_bpm_overlay(label))
        return Image.blend(im,themed_face(face,theme),min(1,(idle_age-5)/.65))
    return im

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
    im = Image.new('RGB',(240,240),(9,14,16))
    d = ImageDraw.Draw(im)
    d.ellipse((3,3,236,236),outline=(28,102,112),width=2)
    d.text((120,36),'KEYBOARD TO',font=MENU_SMALL,anchor='mm',fill=(124,198,204))
    for i,(key,label) in enumerate(zip(EncoderControl.OPTIONS,('Black / Skiff','White / Shrub','Auto','Back'))):
        y=65+i*33
        chosen=i==selected
        active=state.get('target')==key
        if chosen:
            d.rounded_rectangle((27,y-13,213,y+14),radius=8,fill=(27,77,83),outline=(95,222,225),width=1)
        colour=(245,249,250) if chosen else (174,191,195)
        d.text((120,y),label,font=MENU_FONT,anchor='mm',fill=colour)
        if active:
            d.ellipse((34,y-3,40,y+3),fill=(104,240,160))
    route=state.get('route')
    status=error or ('Routing: '+route.title() if route else 'No FM-1 routed')
    d.text((120,203),status,font=MENU_SMALL,anchor='mm',fill=(255,150,140) if error else (133,189,195))
    return im

# Warm the bounded caches before receiving live clock events. This costs
# about 33 MB across the two firmware themes, but avoids mid-beat cache misses.
if LEGACY_CRT:
    for accent_flag in (False,True):
        for step in range(96):
            ring_frame(step,accent_flag)
else:
    for accent_flag in (False,True):
        for step in range(RING_STEPS):
            skiff_ring(step,accent_flag)
            shrub_ring(step,accent_flag)
    for frame in range(24):
        shrub_wave(frame)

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
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',76)
    bpm = None
    playing = False
    route = None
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
    theme_position = 0.0
    last_frame = idle_start
    last_playing = idle_start
    next_frame = idle_start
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
                        accent = ticks % 96 == 0
                        if accent:
                            colour_index = (colour_index + 1) % len(palette)
                    ticks += 1
        menu_view = encoder.view
        if menu_view[0]:
            menu_state = ('menu', menu_view[1], menu_view[2].get('target'), menu_view[2].get('route'), menu_view[3])
            if menu_state != previous:
                show(encoder_menu(menu_view))
                previous = menu_state
            # UDP clock/state is still drained above while the menu is open.
            continue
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
        theme_position=theme_fade(theme_position,route,dt)
        theme_mix=theme_position*theme_position*(3-2*theme_position)
        if playing or now < menu_view[4]: last_playing=now
        idle_frame = now-idle_start
        # Compare only visual changes. In particular, never transfer 120
        # identical frames per second when the display is idle.
        flicker=.018*math.sin(idle_frame*math.tau*7)+.035*math.sin(idle_frame*math.tau*1.3)**16
        level=max(0,min(31,round(31*(.47+.43*mix-flicker))))
        ring_key=min(95,int(max(0,phase)/(.95 if accent else .75)*95)) if playing else 95
        wave_key=int(idle_frame*12)%24 if theme_mix>0 and not LEGACY_CRT else 0
        idle_key=int(idle_frame*25) if not playing and now-last_playing>=5 else -1
        state=(bpm,route,round(theme_mix*60),playing,accent,level,
               ring_key,wave_key,idle_key)
        if playing != fps_playing:
            fps_start=now
            fps_count=0
            fps_playing=playing
        if state != previous:
            im = render(bpm, idle_frame, playing, max(0,phase), accent, mix, now-last_playing,route,theme_mix)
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
