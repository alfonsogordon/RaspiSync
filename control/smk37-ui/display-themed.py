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

from functools import lru_cache

fast_pack = None
# Reuse the 16-bit wire buffer and one 8-bit scratch plane. The display has
# only one render thread; the encoder and host never access these buffers.
WIRE565=np.empty((240,240,2),dtype=np.uint8)
PACK_TMP=np.empty((240,240),dtype=np.uint8)

def pack_pixels(im):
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
        rgb=np.asarray(im)
        hi,lo=WIRE565[:,:,0],WIRE565[:,:,1]
        np.bitwise_and(rgb[:,:,0],248,out=hi)
        np.right_shift(rgb[:,:,1],5,out=PACK_TMP)
        np.bitwise_or(hi,PACK_TMP,out=hi)
        np.left_shift(rgb[:,:,1],3,out=lo)
        np.bitwise_and(lo,224,out=lo)
        np.right_shift(rgb[:,:,2],3,out=PACK_TMP)
        np.bitwise_or(lo,PACK_TMP,out=lo)
        pixels=WIRE565.tobytes()
    return pixels

def show(im):
    pixels=pack_pixels(im)
    cmd(0x2a, [0,0,0,239])
    cmd(0x2b, [0,0,0,239])
    cmd(0x2c)
    dc.on()
    spi.writebytes2(pixels)

from PIL import ImageChops

FRAME_INTERVAL = 1/40
RING_STEPS = 32
FPS_LOG = os.getenv('RASPISYNC_DISPLAY_FPS_LOG','1') == '1'
FONT_PATH = '/usr/share/fonts/truetype/dejavu/'
LABEL_FONT = ImageFont.truetype(FONT_PATH+'DejaVuSansMono-Bold.ttf',12)
ROUTE_FONT = ImageFont.truetype(FONT_PATH+'DejaVuSansMono-Bold.ttf',17)

def refresh_theme():
    global THEMES, PROFILE
    new=fx.read()
    if new==THEMES: return False
    active=new["active"]; profile=new["profiles"][active]
    changed=active!=THEMES["active"] or profile!=PROFILE
    THEMES=new; PROFILE=profile
    if not changed: return False
    for render in (fluid_colours,crt_dashboard,crt_ring,face_art,render_idle,idle_background,eye_sprite,playback_face_layer):
        render.cache_clear()
    return True
CYAN=(110,237,255)
PINK=(255,103,179)
AMBER=(255,186,79)
MINT=(110,247,185)

# Liquid Chaos: low-resolution radial light field, upsampled in Pillow's C
# renderer. Cache angle tables, palettes, numeral masks and text sprites,
# never the cross-product of animation phase, palette, BPM and route.
LIQ_SIZE=120
LIQ_PHASES=256
MORPH_PHASES=512
LIQ_COLOURS=192
RESAMPLE=getattr(Image,'Resampling',Image)
ly,lx=np.mgrid[:LIQ_SIZE,:LIQ_SIZE].astype(np.float32)
lx=(lx+.5)*240/LIQ_SIZE-120
ly=(ly+.5)*240/LIQ_SIZE-120
LIQ_RADIUS=np.hypot(lx,ly)
LIQ_ANGLE=np.round((np.arctan2(lx,-ly)%math.tau)*LIQ_PHASES/math.tau).astype(np.intp)%LIQ_PHASES
LIQ_THETA=np.arange(LIQ_PHASES,dtype=np.float32)*math.tau/LIQ_PHASES
LIQ_GRAD=np.clip((lx+ly+180)*255/360,0,255).astype(np.uint8)
LIQ_EDGE=np.clip((118-LIQ_RADIUS)*.8,0,1).astype(np.float32)
# 1-D phosphor response: bright liquid outside the membrane, soft inward glow.
LIQ_DIST=np.arange(-64,65,dtype=np.float32)
LIQ_GLOW=(.70/(1+np.exp(-LIQ_DIST*.45))+.28*np.exp(-(LIQ_DIST/5.5)**2)+.19*np.exp(-(LIQ_DIST/14)**2))
LIQ_GLOW=np.clip(LIQ_GLOW,0,1)

@lru_cache(maxsize=512)
def fluid_shape(morph):
    t=morph*math.tau/MORPH_PHASES
    a=LIQ_THETA
    # Integer harmonics form a seamless long cycle, with no obvious repeated beat.
    return 8*np.sin(a*2+3*t)+6*np.sin(a*3-4*t)+4*np.sin(a*5+2*t)+3*np.sin(a*7-t)

@lru_cache(maxsize=RING_STEPS)
def beat_ripple(step):
    d=LIQ_THETA-step*math.tau/(RING_STEPS-1)
    return 13*np.exp(3*(np.cos(d)-1))*(.7+.3*np.cos(d*4))

def fluid_clock(now):
    return int(now*38)%MORPH_PHASES

def colour_clock(now):
    return int(now*max(0,PROFILE['color_speed'])*8)%LIQ_COLOURS

@lru_cache(maxsize=192)
def fluid_colours(active,primary,secondary,colour):
    a,b=map(ImageColor.getrgb,(primary,secondary))
    t=colour/LIQ_COLOURS
    if active=='chaos' and (primary,secondary)==fx.COLORS['chaos']:
        import colorsys
        # One contiguous hue family per frame, not isolated rainbow lights.
        a=tuple(round(v*255) for v in colorsys.hsv_to_rgb(t,.92,.88))
        b=tuple(round(v*255) for v in colorsys.hsv_to_rgb((t+.15)%1,.77,1))
    else:
        f=(1-math.cos(t*math.tau))/2
        a,b=mix_colour(a,b,.28*f),mix_colour(b,a,.30*f)
    # Build a smooth 256-entry diagonal gradient; palette changes are cached.
    grad=np.rint(np.linspace(a,b,256,dtype=np.float32)).astype(np.uint8)
    return grad[LIQ_GRAD],a,b

def liquid_field(morph,colour,step=-1,downbeat=False,cue=0,menu=False,energy=None):
    # Signed cue: positive inward shock, negative outward/back pulse.
    morph=morph%MORPH_PHASES
    phase=max(0,step)/(RING_STEPS-1)
    surge=math.exp(-phase*4.5) if downbeat and step>=0 else 0
    shock=max(-1.,min(1.,cue/8))
    shape=fluid_shape(morph)
    if menu:
        radius=104+.49*shape
        brightness=.82
    else:
        # At rest the membrane retreats to a thin, dim outer rim. Keep
        # the first beat strong even during the short playback fade-in.
        if energy is None: energy=float(step>=0)
        energy=max(max(0.,min(1.,energy)),.70*surge)
        radius=112-8*energy+(.20+.68*energy)*shape
        brightness=.22+.72*energy
        if step>=0:
            radius=radius-.88*beat_ripple(step)
            if surge: radius=radius-surge*(11+4*np.sin(LIQ_THETA*4+morph*math.tau/MORPH_PHASES))
    if shock: radius=radius-shock*(9+3*np.sin(LIQ_THETA*4-morph*math.tau/MORPH_PHASES))
    distance=np.clip(np.rint(LIQ_RADIUS-radius[LIQ_ANGLE]).astype(np.int16)+64,0,128)
    light=LIQ_GLOW[distance]*LIQ_EDGE
    light=np.minimum(light*brightness*(1+.43*surge+.38*abs(shock)),1)
    grad,a,b=fluid_colours(THEMES['active'],PROFILE['primary'],PROFILE['secondary'],colour%LIQ_COLOURS)
    # C-backed lookup, one small RGB intermediate and one upscale per frame.
    rgb=(grad*light[:,:,None]).astype(np.uint8)
    return Image.fromarray(rgb,'RGB').resize((240,240),RESAMPLE.BILINEAR)

# These custom round-ended paths match the approved Liquid numeral concept.
LIQUID_PATHS=(
'M25 7 C4 7 4 57 25 57 S46 7 25 7 Z',
'M12 17 Q24 14 27 7 L27 57',
'M8 17 C9 -1 45 2 42 20 C40 33 9 36 8 56 Q25 59 43 55',
'M9 10 Q42 -2 42 18 Q42 29 25 31 Q46 30 43 46 Q38 65 8 54',
'M32 7 Q19 23 7 38 Q23 42 45 38 M34 8 Q30 35 34 57',
'M42 8 Q25 5 10 9 L9 30 Q43 19 43 43 Q42 65 8 53',
'M39 9 C8 -6 0 43 14 54 C37 71 55 38 34 29 Q18 21 9 38',
'M7 9 Q25 5 43 9 Q23 32 18 57',
'M25 7 C0 7 5 30 25 31 C50 31 49 57 25 57 C0 57 0 32 25 31 C48 29 50 7 25 7',
'M41 28 Q23 44 10 29 C-6 4 34 -4 41 16 Q51 56 13 57',
)

@lru_cache(maxsize=10)
def liquid_digit(n):
    # Rasterize the original curves at 3x with rounded joins, then downsample.
    tokens=iter(re.findall(r'[MLQCSZ]|-?[0-9]+',LIQUID_PATHS[n])); paths=[]; points=[]; p=(0,0); prev=None
    def point(): return (float(next(tokens)),float(next(tokens)))
    for op in tokens:
        if op=='M':
            if points: paths.append(points)
            p=point(); points=[p]; prev=None; continue
        if op=='Z':
            points.append(points[0]); p=points[0]; prev=None; continue
        if op=='L':
            p=point(); points.append(p); prev=None; continue
        if op=='C':
            c1,c2,end=point(),point(),point()
        elif op=='S':
            c1=(2*p[0]-prev[0],2*p[1]-prev[1]) if prev else p
            c2,end=point(),point()
        else: # quadratic
            q,end=point(),point()
            c1=tuple(p[i]+2*(q[i]-p[i])/3 for i in (0,1))
            c2=tuple(end[i]+2*(q[i]-end[i])/3 for i in (0,1))
        for j in range(1,17):
            t=j/16; u=1-t
            points.append(tuple(u**3*p[i]+3*u*u*t*c1[i]+3*u*t*t*c2[i]+t**3*end[i] for i in (0,1)))
        p=end; prev=c2 if op in ('C','S') else None
    if points: paths.append(points)
    mask=Image.new('L',(52*3,70*3)); d=ImageDraw.Draw(mask)
    width=26; r=width/2
    for path in paths:
        xy=[((x+1)*3,(y+2)*3) for x,y in path]
        d.line(xy,fill=255,width=width,joint='curve')
        for x,y in xy: d.ellipse((x-r,y-r,x+r,y+r),fill=255)
    return mask.resize((52,70),RESAMPLE.LANCZOS)

@lru_cache(maxsize=48)
def liquid_bpm(label,bounce):
    mask=Image.new('L',(172,78)); d=ImageDraw.Draw(mask)
    if label.isdigit() and len(label)<=3:
        for i,n in enumerate(label):
            digit=liquid_digit(int(n))
            if bounce: digit=digit.resize((52,70+bounce),RESAMPLE.BILINEAR)
            mask.paste(digit,((172-len(label)*50)//2+50*i,(78-digit.height)//2))
    else:
        d.text((86,39),label,font=wheel_font(48,True),anchor='mm',fill=255)
    return mask,mask.filter(ImageFilter.GaussianBlur(4))

def route_label(route,target):
    return 'ROUTING OFF' if target=='off' else {'black':'BLACK / SKIFF','white':'WHITE / SHRUB','smk37':'SMK37 / SHRUB'}.get(route,'NO SYNTH')

def keyboard_status(keyboard,layer):
    return (keyboard or 'NO KEYS') + (' / '+layer if layer else '')

def friendly_route(route,target):
    return 'Off' if target=='off' else {'black':'Skiff','white':'FM-1 / Shrub','smk37':'SMK37 / Shrub'}.get(route,'No synth')

@lru_cache(maxsize=32)
def crt_dashboard(label,route,playing,beat_index,offline,error,keyboard=None,layer=None,target=None):
    im=Image.new('RGB',(240,240)); d=ImageDraw.Draw(im)
    a,b=map(ImageColor.getrgb,(PROFILE['primary'],PROFILE['secondary']))
    fit_text(d,'BPM',(120,60),wheel_font(12,True),(174,194,201),100)
    for i in range(4):
        x=90+i*20
        colour=b if playing and i==beat_index else (40,48,55)
        length=7 if playing and i==beat_index else 3
        d.ellipse((x-length,154,x+length,158),fill=colour)
    fit_text(d,friendly_route(route,target),(120,179),wheel_font(16,True),(218,233,235),166)
    fit_text(d,keyboard_status(keyboard,layer),(120,194),wheel_font(10,True),
             AMBER if layer=='CUTOFF' else (164,184,194),132)
    if offline or error or not playing:
        status='HOST OFFLINE' if offline else 'CONTROL ERROR' if error else 'STOPPED'
        fit_text(d,status,(120,42),wheel_font(10,True),
                 (255,145,112) if offline or error else (156,175,183),120)
    return im

def render_crt(bpm,route,playing,beat_index,step,offline,error,keyboard=None,layer=None,target=None,morph=0,colour=0,cue=0,energy=None):
    label=str(round(bpm)) if bpm is not None else '--'
    step=step if playing else -1
    im=liquid_field(morph,colour,step,playing and beat_index==0,cue,energy=energy)
    _,a,b=fluid_colours(THEMES['active'],PROFILE['primary'],PROFILE['secondary'],colour%LIQ_COLOURS)
    phase=max(0,step)/(RING_STEPS-1)
    bounce=round(4*math.exp(-phase*4.5)) if playing and beat_index==0 else 0
    digit,glow=liquid_bpm(label,bounce)
    im.paste(mix_colour((0,0,0),b,.52),(34,72,206,150),glow)
    im.paste((240,255,251),(34,72,206,150),digit)
    im=ImageChops.add(im,crt_dashboard(label,route,playing,beat_index,offline,error,keyboard,layer,target))
    return im

@lru_cache(maxsize=1)
def crt_ring(step, accent=False):
    # Compact watch-style progress rail, composited from pre-rendered frames.
    a,b=map(ImageColor.getrgb,(PROFILE['primary'],PROFILE['secondary']))
    im=Image.new('RGB',(240,240)); d=ImageDraw.Draw(im)
    d.ellipse((5,5,234,234),outline=mix_colour((0,0,0),a,.24),width=2)
    for i in range(60):
        angle=i*math.tau/60
        r=108 if i%15==0 else 112
        colour=mix_colour((0,0,0),a,.34 if i%15==0 else .16)
        d.line((120+r*math.sin(angle),120-r*math.cos(angle),
                120+115*math.sin(angle),120-115*math.cos(angle)),fill=colour)
    if step>=0:
        end=max(2,round(360*step/(RING_STEPS-1)))
        for start in range(0,end,6):
            d.arc((5,5,234,234),start-90,min(start+7,end)-90,
                  fill=mix_colour(a,b,start/360),width=3 if accent else 2)
    return im

# Dim cached faces; static frames need no SPI refresh, animation max 6 fps.
import random
IDLE_AFTER = 30.0
IDLE_FPS = 20
IDLE_FONT = ImageFont.truetype(FONT_PATH+'DejaVuSansMono-Bold.ttf',15)
IDLE_MESSAGES = ('NICE BPM','SEND BISCUITS','DO NOT BLINK','STEALING WIFI',
                 'FEED ME RAM','TRUST ME','NOT A VIRUS','I SEE YOU')

class MembraneActivity:
    """Smooth attack/release on transport changes, never tied to MIDI notes."""
    def __init__(self):
        self.start=self.target=self.at=0.

    def sample(self,now):
        duration=.18 if self.target else .55
        t=max(0.,min(1.,(now-self.at)/duration))
        weight=t*t*(3-2*t)
        return self.start+(self.target-self.start)*weight

    def level(self,playing,now):
        target=float(bool(playing))
        if target!=self.target:
            self.start,self.target,self.at=self.sample(now),target,now
        # Quantize very fine brightness levels for the frame cache key.
        return round(self.sample(now)*24)/24

class IdleWake:
    """Only transport, the physical encoder, or a host fault wake the screen."""
    def __init__(self,now):
        self.last_activity=now

    def observe(self,kind,was_playing,playing,now):
        if kind in ('playing','start','continue','stop') and was_playing!=playing:
            self.last_activity=now

    def idle(self,now,playing,menu_open,last_interaction,offline,enabled):
        self.last_activity=max(self.last_activity,last_interaction)
        if playing or menu_open or offline:
            self.last_activity=now
        return enabled and not (playing or menu_open or offline) and now-self.last_activity>=IDLE_AFTER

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
            self.event = self.rng.choice(('evil','glitch','glitch','look','code','rain','scope','corrupt','split','tear','noise','blink'))
            self.event_start = now
            self.event_end = now + (.34 if self.event=='blink' else self.rng.uniform(.55,1.7))
            self.message = self.rng.choice(IDLE_MESSAGES) if self.event=='message' else ''
            self.look = self.rng.choice((-1,0,1))
        step = int(now*PROFILE["color_speed"]*6)%96

        if self.event in ('code','rain','corrupt','scope'): step=0
        return (self.event,self.look,step,int(now*8)%12 if self.event not in ("normal","look","evil","blink") else 0)

class PlaybackGlitch:
    """Rare visual-only face takeover; independent of the idle scheduler."""
    def __init__(self,rng=None):
        self.rng=rng if rng is not None else random.Random()
        self.reset()

    def reset(self):
        self.next_at=None
        self.started=self.until=0.
        self.event=None
        self.look=0

    def delay(self,rate):
        # Default rate 4: approximately 28–60 seconds between appearances.
        return self.rng.uniform(28,60)*4/max(1,rate)

    def state(self,now,enabled,rate,colour_speed):
        if not enabled or not rate:
            self.reset()
            return None
        if self.next_at is None:
            self.next_at=now+self.delay(rate)
        if now>=self.next_at:
            self.started=now
            self.until=now+self.rng.uniform(.75,1.25)
            self.next_at=self.until+self.delay(rate)
            self.event=self.rng.choice(('glitch','tear','split','noise','evil'))
            self.look=self.rng.choice((-1,0,1))
        if now>=self.until or self.event is None:
            return None
        # Relative animation time prevents uneven jumps between glitch bursts.
        frame=int((now-self.started)*12)
        step=int(now*colour_speed*6)%96
        return self.event,self.look,step,frame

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
    return im

@lru_cache(maxsize=48)
def playback_face_layer(label,route,keyboard,layer,target,face):
    # Full-size Chaos eyes replace the centre digits during a short takeover.
    # Keep compact BPM and routing labels in the same positions as idle.
    im=face_art(*face).copy()
    d=ImageDraw.Draw(im)
    a,b=map(ImageColor.getrgb,(PROFILE['primary'],PROFILE['secondary']))
    if face[0]!='evil':
        d.line([(83,131),(98,145),(120,150),(142,145),(157,131)],fill=b,width=3)
    d.text((120,45),label+' BPM',font=wheel_font(14,True),anchor='mm',fill=a)
    fit_text(d,friendly_route(route,target),(120,179),wheel_font(16,True),(218,233,235),166)
    fit_text(d,keyboard_status(keyboard,layer),(120,194),wheel_font(10,True),
             AMBER if layer=='CUTOFF' else (164,184,194),132)
    return im

def render_play_glitch(bpm,route,playing,beat_index,step,offline,error,keyboard=None,layer=None,target=None,
                       morph=0,colour=0,cue=0,energy=None,face=None):
    # The real beat still drives the membrane. Only the visual composition
    # changes; no clock state is paused, restarted, or generated here.
    if face is None or not playing:
        return render_crt(bpm,route,playing,beat_index,step,offline,error,keyboard,layer,target,morph,colour,cue,energy)
    im=liquid_field(morph,colour,step,beat_index==0,cue,energy=energy)
    label=str(round(bpm)) if bpm is not None else '--'
    im=ImageChops.add(im,playback_face_layer(label,route,keyboard,layer,target,face))
    # Tear the entire frame, including the membrane, in a few narrow bands.
    # A seeded local PRNG keeps the same pattern until the next glitch frame.
    frame=face[3]
    rng=random.Random(1709+frame*37)
    power=PROFILE['glitch_power']
    for _ in range(2+power):
        y=rng.randrange(28,213); h=rng.randrange(2,5+power)
        shift=rng.choice((-1,1))*rng.randrange(3,5+power*4)
        strip=im.crop((0,y,240,y+h))
        im.paste((0,0,0),(0,y,240,y+h))
        im.paste(strip,(shift,y))
    return im

@lru_cache(maxsize=1)
def idle_background():
    return ImageChops.add(Image.new('RGB',(240,240),(5,7,10)),crt_ring(-1).point(lambda p:p//2))

@lru_cache(maxsize=96)
def render_idle(bpm,route,face,keyboard=None,layer=None,target=None):
    im=ImageChops.add(idle_background(),face_art(*face))
    d=ImageDraw.Draw(im)
    label = str(round(bpm)) if bpm is not None else '--'
    d.text((120,45),label+' BPM',font=wheel_font(14,True),anchor='mm',fill=ImageColor.getrgb(PROFILE['primary']))
    destination=friendly_route(route,target)
    fit_text(d,destination,(120,184),wheel_font(17,True),ImageColor.getrgb(PROFILE['secondary']),166)
    fit_text(d,keyboard_status(keyboard,layer),(120,203),wheel_font(10,True),AMBER if layer=='CUTOFF' else ImageColor.getrgb(PROFILE['primary']),140)
    return im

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
        self.visual_event = (0.0, 0, 0)
        self.last_interaction = 0.0
        self.token = None
        self.stop = threading.Event()
        self.encoder = self.button = None
        self.thread = None
        try:
            from gpiozero import RotaryEncoder, Button
            self.encoder = RotaryEncoder(17, 27, max_steps=0)
            self.button = Button(18, pull_up=True, bounce_time=.06,
                                 hold_time=EncoderPress.HOLD_TIME, hold_repeat=False)
            self.encoder.when_rotated_clockwise = lambda: self.enqueue(1)
            self.encoder.when_rotated_counter_clockwise = lambda: self.enqueue(-1)
            self.press_gesture = EncoderPress(self.enqueue)
            self.button.when_pressed = self.press_gesture.pressed
            self.button.when_held = self.press_gesture.held
            self.button.when_released = self.press_gesture.released
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()
            print('Encoder ready: A17 B27 SW18', flush=True)
        except Exception as exc:
            print('Encoder unavailable:', exc, flush=True)
            self.close()

    def enqueue(self,event):
        # Timestamp physical action before a possibly slow host request.
        self.last_interaction=time.monotonic()
        self.events.put(event)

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
                    if opened: self.visual_event = (time.monotonic(), -8, -1)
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
                    back = opened and (self.OPTIONS[selected]=='back' if theme_menu is None else theme_menu.KEYS[theme_menu.index]=='back')
                    self.visual_event = (time.monotonic(), -8 if back else 8, 0)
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
                        theme_menu.KEYS=tuple(k for k in theme_menu.KEYS if k not in ('scan_strength','scan_speed'))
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
                    if delta and opened:
                        self.visual_event = (time.monotonic(), 5, 1 if delta>0 else -1)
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

MENU_STEPS=24
MENU_OMEGA=22.0

class MenuMotion:
    """Time-based critically damped wheel; retarget with continuous velocity."""
    def __init__(self):
        self.key=None
        self.start=self.end=self.at=self.velocity=0.0

    def sample(self,now):
        t=max(0.,now-self.at)
        d=self.start-self.end
        k=self.velocity+MENU_OMEGA*d
        decay=math.exp(-MENU_OMEGA*t)
        pos=self.end+(d+k*t)*decay
        velocity=(self.velocity-MENU_OMEGA*k*t)*decay
        if abs(pos-self.end)<1/(2*MENU_STEPS) and abs(velocity)<.25:
            return self.end,0.
        return pos,velocity

    def position(self,now):
        return self.sample(now)[0]

    def frame(self,key,index,count,now,direction=0):
        if key!=self.key:
            self.key=key
            self.start=self.end=float(index)
            self.at=now
            self.velocity=0.
        elif round(self.end)%count!=index:
            current,velocity=self.sample(now)
            old=round(self.end)
            delta=(index-old)%count
            if direction<0: delta-=count
            elif not direction and delta>count/2: delta-=count
            self.start,self.end,self.at,self.velocity=current,float(old+delta),now,velocity
        return round(self.position(now)*MENU_STEPS)%(count*MENU_STEPS)

    def reset(self):
        self.key=None

def pulse_cue(event,now):
    when,amplitude,_=event
    elapsed=max(0,now-when)
    return round(amplitude*math.exp(-elapsed/(.14 if abs(amplitude)<8 else .19))) if elapsed<.55 else 0

def fit_text(d,text,xy,font,colour,width,anchor='mm'):
    text=str(text)
    if d.textlength(text,font=font)>width:
        while text and d.textlength(text+'…',font=font)>width:
            text=text[:-1]
        text+='…'
    d.text(xy,text,font=font,anchor=anchor,fill=colour)

def wheel_offsets(count,frame):
    position=frame/MENU_STEPS
    # Reverse the SCREEN motion only: next encoder item enters from above.
    return tuple((n,(position-n+count/2)%count-count/2) for n in range(count))

@lru_cache(maxsize=128)
def base_wheel_text(text,size,bold,width):
    mask=Image.new('L',(178,32))
    font=wheel_font(size,bold)
    while size>11 and font.getlength(text)>width:
        size-=1; font=wheel_font(size,bold)
    fit_text(ImageDraw.Draw(mask),text,(89,16),font,255,width)
    return mask

@lru_cache(maxsize=512)
def radial_text(label,value,offset_q):
    offset=offset_q/MENU_STEPS
    dist=abs(offset)
    # Rasterize each string once; scale the same glyphs continuously instead
    # of switching font sizes and weights while the wheel is moving.
    focus=max(0.,1-dist)
    reveal=max(0.,min(1.,(focus-.22)/.78)) if value else 0.
    scale=max(.52,1-.27*dist)
    mask=Image.new('L',(178,48))
    base=base_wheel_text(label,21,True,166)
    mask.paste(base,(0,round(8-8*reveal)))
    if reveal:
        val=base_wheel_text(value,12,True,166)
        val=val.point([round(i*reveal) for i in range(256)])
        layer=Image.new('L',mask.size)
        layer.paste(val,(0,18))
        mask=ImageChops.lighter(mask,layer)
    # Keep a symmetric crop around the original centre (consistent pivot).
    box=mask.getbbox()
    if box is None: return mask,None
    halfw=min(89,max(89-box[0],box[2]-89)+10)
    mask=mask.crop((89-halfw,0,89+halfw,48))
    if scale!=1:
        mask=mask.resize((max(1,round(mask.width*scale)),max(1,round(mask.height*scale))),RESAMPLE.BILINEAR)
    if offset_q:
        mask=mask.rotate(-offset*15,RESAMPLE.BICUBIC,expand=True)
    # Fade completely at the far edge; no popping during short-list wraps.
    opacity=max(0.,min(1.,(1.85-dist)/.8))
    if opacity<1: mask=mask.point([round(i*opacity) for i in range(256)])
    return mask,mask.filter(ImageFilter.GaussianBlur(3)) if focus>.15 else None

@lru_cache(maxsize=128)
def wheel_layout(rows,frame):
    count=len(rows)
    offsets=[]
    for n,offset in wheel_offsets(count,frame):
        # On a short wheel an item may leave one edge while entering the
        # other. Render both wrapped copies near the edge with alpha falloff.
        for wrapped in (offset,offset-count,offset+count):
            if abs(wrapped)<1.85: offsets.append((n,wrapped))
    plan=[]
    for n,offset in sorted(offsets,key=lambda row:-abs(row[1])):
        dist=abs(offset)
        _,label,value=rows[n]
        angle=offset*.52
        x=120+(math.cos(angle)-1)*103
        y=120+math.sin(angle)*76
        mask,glow=radial_text(label,value,round(offset*MENU_STEPS))
        xy=(round(x-mask.width/2),round(y-mask.height/2))
        focus=max(0.,1-dist)
        fade=max(.12,1-dist*.43)
        plan.append((n,dist,x,y,mask,glow,xy,focus,fade))
    return tuple(plan)

@lru_cache(maxsize=96)
def menu_caption(text,font,width):
    mask=Image.new('L',(width,22))
    fit_text(ImageDraw.Draw(mask),text,(width//2,11),font,255,width)
    return mask

def paste_caption(im,text,y,font,colour,width):
    mask=menu_caption(text,font,width)
    im.paste(colour,(120-width//2,y-11),mask)

def draw_carousel(rows,index,frame,header,detail,hint,primary,error='',editing=False,active=None,morph=0,colour=0,cue=0):
    im=liquid_field(morph,colour,cue=cue,menu=True)
    _,a,b=fluid_colours(THEMES['active'],PROFILE['primary'],PROFILE['secondary'],colour%LIQ_COLOURS)
    d=ImageDraw.Draw(im)
    for n,dist,x,y,mask,glow,xy,focus,fade in wheel_layout(rows,frame):
        # Glow follows the physical centre, not the destination index, so
        # the old and new options naturally crossfade through the focus.
        if glow is not None:
            glow_col=mix_colour((0,0,0),b,min(1,focus*(.86+abs(cue)*.04)))
            im.paste(glow_col,xy,glow)
        text_col=mix_colour((20,27,32),(241,255,251),fade)
        im.paste(text_col,xy,mask)
        if n==active and dist<1.5:
            dot_x=min(209,round(x+mask.width/2+3))
            d.ellipse((dot_x-2,round(y)-2,dot_x+2,round(y)+2),fill=b)
    paste_caption(im,header,40,wheel_font(10,True),(180,200,209),142)
    paste_caption(im,error or ('TURN · PRESS DONE' if editing else hint),192,MENU_SMALL,
                  (255,145,125) if error else (174,197,203),162)
    paste_caption(im,'HOLD: BACK',205,MENU_RING_FONT,(145,166,174),112)
    return im

def theme_menu_image(menu,error,primary,frame=None,morph=0,colour=0,cue=0):
    index,edit,rows=menu
    items=tuple((label.upper(),'Playback glitches' if label=='Playback eyes' else label,value) for label,value in rows)
    return draw_carousel(items,index,index*MENU_STEPS if frame is None else frame,'THEMES / FX',
                         'Adjust value' if edit else 'Select setting',
                         'PRESS: DONE' if edit else 'PRESS: BACK' if rows[index][0]=='Back' else 'PRESS: EDIT',
                         primary,error,edit,morph=morph,colour=colour,cue=cue)

def menu_frame(view,motion,now,direction=0):
    _,selected,state,error,_=view
    theme=state.get('_fx_menu')
    if theme is not None:
        index,edit,rows=theme
        return motion.frame(('themes',tuple(label for label,_ in rows)),index,len(rows),now,direction)
    visible=EncoderControl.visible_indices(state)
    return motion.frame(('main',visible),visible.index(EncoderControl.normalize_selection(selected,state)),len(visible),now,direction)

def encoder_menu(view,frame=None,morph=0,colour=0,cue=0):
    opened,selected,state,error,wake=view
    if state.get('_fx_menu') is not None:
        return theme_menu_image(state['_fx_menu'],error,PROFILE['primary'],frame,morph,colour,cue)
    return main_menu_image(selected,state.get('target'),state.get('route'),error,state.get('keyboard'),
                           EncoderControl.visible_indices(state),frame,morph,colour,cue)

def main_menu_image(selected,target,route,error,keyboard=None,visible=None,frame=None,morph=0,colour=0,cue=0):
    visible=visible or EncoderControl.visible_indices({})
    if selected not in visible: selected=EncoderControl.OPTIONS.index('off')
    index=visible.index(selected)
    rows=tuple((MENU_SHORT[i],MENU_LABELS[i],'') for i in visible)
    key=EncoderControl.OPTIONS[selected]
    active_key=route if target=='auto' else target
    active=next((n for n,i in enumerate(visible) if EncoderControl.OPTIONS[i]==active_key),None)
    hint='PRESS: OPEN' if key=='themes' else 'PRESS: EXIT' if key=='back' else 'PRESS: SELECT'
    return draw_carousel(rows,index,index*MENU_STEPS if frame is None else frame,'KEYBOARD',
                         route_label(route,target),hint,PROFILE['primary'],error,active=active,
                         morph=morph,colour=colour,cue=cue)

# Warm only the static ring frames; no per-frame blur or firmware theme fades.
crt_ring(-1)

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
    idle_wake = IdleWake(idle_start)
    membrane = MembraneActivity()
    idle_face = IdleFace()
    playback_glitch = PlaybackGlitch()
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
        next_frame=max(next_frame+(FRAME_INTERVAL if playing or encoder.view[0] else 1/30),now+.002)
        while True:
            try:
                kind, value = json.loads(sock.recv(1024))
            except BlockingIOError:
                break
            was_playing=playing
            if kind == 'bpm' and 20 <= value <= 400:
                bpm = value
                last_state = now
            elif kind == 'route':
                new_route = value if value in ('black','white','smk37') else None
                route = new_route
            elif kind == 'keyboard_ui' and isinstance(value,dict):
                new_ui = (value.get('keyboard'),value.get('mixer_layer'),value.get('target'))
                keyboard,layer,target = new_ui
            elif kind == 'activity':
                pass  # Notes, expression and mixer changes must NOT wake idle.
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
            idle_wake.observe(kind,was_playing,playing,now)
        if now>=theme_poll:
            theme_poll=now+1
            if refresh_theme():
                previous=None
                idle_face.reset()
                playback_glitch.reset()
        menu_view = encoder.view
        visual_event=encoder.visual_event
        morph=fluid_clock(now); colour=colour_clock(now); cue=pulse_cue(visual_event,now)
        if menu_view[0]:
            playback_glitch.reset()
            membrane.level(playing,now)
            idle_wake.idle(now,playing,True,encoder.last_interaction,False,PROFILE['idle_face'])
            idle_face.reset()
            menu_state = ('menu', menu_view[1], menu_view[2].get('target'), menu_view[2].get('route'), menu_view[2].get('keyboard'), EncoderControl.visible_indices(menu_view[2]), menu_view[3], menu_view[2].get('_fx_menu'))
            frame = menu_frame(menu_view,motion,now,visual_event[2] if now-visual_event[0]<.4 else 0)
            menu_key=(menu_state,frame,morph,colour,cue)
            if menu_key != previous:
                show(encoder_menu(menu_view,frame,morph,colour,cue))
                previous=menu_key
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
        energy=membrane.level(playing,now)
        face=playback_glitch.state(now,playing and PROFILE["play_eyes"],PROFILE["glitch_rate"],PROFILE["color_speed"])
        if idle_wake.idle(now,playing,False,encoder.last_interaction,offline,PROFILE['idle_face']):
            idle_state = ('idle',bpm,route,idle_face.state(now),keyboard,layer,target)
            if idle_state != previous:
                show(render_idle(bpm,route,*idle_state[3:]))
                previous = idle_state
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
        key=(state,morph,colour,cue,face,energy)
        if key != previous:
            im = render_play_glitch(*state,morph=morph,colour=colour,cue=cue,energy=energy,face=face)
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
