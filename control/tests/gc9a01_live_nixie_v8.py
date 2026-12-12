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

def show(im):
    cmd(0x2a, [0,0,0,239])
    cmd(0x2b, [0,0,0,239])
    cmd(0x2c)
    dc.on()
    rgb = np.asarray(im, dtype=np.uint16)
    pixels = ((rgb[:,:,0]&248)<<8) | ((rgb[:,:,1]&252)<<3) | (rgb[:,:,2]>>3)
    spi.writebytes2(pixels.astype('>u2').tobytes())

from functools import lru_cache
from PIL import ImageFilter
@lru_cache(maxsize=64)
def tubes(label):
    S=3
    im=Image.new('RGB',(240*S,240*S)); mask=Image.new('L',im.size)
    d=ImageDraw.Draw(im); m=ImageDraw.Draw(mask)
    font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',65*S)
    for i,c in enumerate(label):
        x=120+(i-(len(label)-1)/2)*53
        def box(a,b,c,e): return tuple(round(v*S) for v in (x+a,b,x+c,e))
        d.rounded_rectangle(box(-25,62,25,177),22*S,fill=(13,8,11),outline=(91,73,76),width=S)
        d.rectangle(box(-24,87,24,173),fill=(13,8,11))
        for k in range(-23,24):
            v=int(9+25*(abs(k)/24)**5)
            d.line(box(k,87,k,169),fill=(v+5,v,v+2),width=S)
        d.line(box(-24,85,-24,172),fill=(100,87,95),width=S)
        d.line(box(24,85,24,172),fill=(65,54,66),width=S)
        d.line(box(-20,87,-20,160),fill=(80,69,78),width=S)
        d.arc(box(-24,63,24,110),180,360,fill=(105,92,105),width=S)
        for n in range(10):
            if str(n)==c: continue
            offset=(n-4.5)*.65
            d.text(((x+offset)*S,(120+offset)*S),str(n),font=font,anchor='mm',fill=(47+n*2,36+n,30+n),stroke_width=0)
        for row,y in enumerate(range(78,164,4)):
            for k in range(-19,20,5):
                xx=k+(row%2)*2.5
                pts=[((x+xx+2.6*math.cos(j*math.tau/6))*S,(y+2.6*math.sin(j*math.tau/6))*S) for j in range(7)]
                d.line(pts,fill=(78,62,53),width=1)
        for k in (-17,17):
            d.line(box(k,80,k,167),fill=(105,82,65),width=S)
        d.rounded_rectangle(box(-20,164,20,176),4*S,fill=(39,24,19),outline=(103,69,45))
        for k in range(-15,16,6):
            d.line(box(k,165,k,175),fill=(126,91,53),width=S)
        d.line(box(-22,88,-22,159),fill=(132,120,132),width=S)
        d.line(box(21,88,21,159),fill=(81,65,80),width=S)
        d.arc(box(-19,66,19,106),205,310,fill=(111,100,117),width=S)
        m.text((x*S,119*S),c,font=font,anchor='mm',fill=255)
    im=im.resize((240,240),Image.Resampling.LANCZOS)
    mask=mask.resize((240,240),Image.Resampling.LANCZOS)
    return im,mask,mask.filter(ImageFilter.GaussianBlur(3)),mask.filter(ImageFilter.GaussianBlur(8))

rng=np.random.default_rng(72)
PARAMS=rng.uniform(0,1,(8,7))
Q=np.linspace(0,1,25)
QENV=np.sin(Q*math.pi)
COLORS=np.array([(30,85,255),(0,180,255),(85,35,255),(160,35,255),(255,20,180),(255,70,210)],dtype=float)

def render(bpm=120,t=0,playing=False,phase=0,accent=False,mix=None):
    mix=float(playing) if mix is None else mix
    label=str(round(bpm)) if bpm is not None else '--'
    base=Image.new('RGB',(120,120)); d=ImageDraw.Draw(base)
    for i,p in enumerate(PARAMS):
        angle=p[0]*math.tau+.13*math.sin(t*.4+p[1]*6)
        target=60+(i%len(label)-(len(label)-1)/2)*26.5
        q=Q
        sx=60+59*math.cos(angle); sy=60+59*math.sin(angle)
        ex=target+12*math.cos(angle); ey=60+24*math.sin(angle)
        bend=QENV*(8*np.sin(q*(5+p[2]*8)+t*(.18+p[3]*.3)+p[4]*6)+5*np.sin(q*19-t*.4+p[5]*6))
        xs=sx+(ex-sx)*q-bend*math.sin(angle); ys=sy+(ey-sy)*q+bend*math.cos(angle)
        pts=list(zip(xs,ys)); hue=(p[6]*6+t*.12)%6; j=int(hue); col=COLORS[j]*(1-hue+j)+COLORS[(j+1)%6]*(hue-j)
        level=(.34-.22*mix)*(.5+.5*p[1]); d.line(pts,fill=tuple((col*level).astype(int)),width=1)
        if playing and phase<1:
            k=int(phase*(len(q)-1))
            for radius, gain in ((4,.25),(2,.55),(1,1.0)):
                lo=max(0,k-radius); hi=min(len(pts),k+radius+2)
                v=gain*mix*(1 if accent else .75)
                d.line(pts[lo:hi],fill=tuple(np.minimum(255,col*(level+v)).astype(int)),width=2)
    glow=base.filter(ImageFilter.GaussianBlur(2))
    from PIL import ImageChops
    im=ImageChops.add(base,glow,scale=1.0).resize((240,240),Image.Resampling.BILINEAR)
    tube,mask,near,far=tubes(label)
    im=ImageChops.lighter(im,tube)
    pulse=(max(0,1-phase)**2 if playing else 0)*mix
    level=.48+.32*mix+.2*pulse
    for layer,col in [(far,(180,30,0)),(near,(255,80,5)),(mask,(255,175,65))]:
        im.paste(tuple(int(c*level) for c in col),(0,0),layer)
    return im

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
        idle_frame = now-idle_start
        state = (bpm,strength,accent,colour_index,playing,blend,idle_frame)
        if state != previous:
            im = Image.new('RGB',(240,240))
            d = ImageDraw.Draw(im)
            im = render(bpm, idle_frame, playing, max(0,phase), accent, mix)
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
