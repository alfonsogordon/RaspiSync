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

# Rounded synth-style numerals, rendered with antialiasing and cached.
DIGITS = {
 '0': [[(12,4),(30,4),(39,13),(39,55),(30,64),(12,64),(3,55),(3,13),(12,4)]],
 '1': [[(10,15),(22,4),(22,64)],[(9,64),(35,64)]],
 '2': [[(3,13),(12,4),(30,4),(39,13),(39,24),(3,54),(3,64),(39,64)]],
 '3': [[(3,4),(30,4),(39,13),(39,25),(30,34),(15,34)],[(30,34),(39,43),(39,55),(30,64),(3,64)]],
 '4': [[(30,4),(3,42),(39,42)],[(30,20),(30,64)]],
 '5': [[(39,4),(3,4),(3,30),(30,30),(39,39),(39,55),(30,64),(3,64)]],
 '6': [[(35,4),(13,4),(3,17),(3,55),(12,64),(30,64),(39,55),(39,40),(30,31),(3,31)]],
 '7': [[(3,4),(39,4),(15,64)]],
 '8': [[(12,4),(30,4),(39,13),(39,25),(30,34),(12,34),(3,25),(3,13),(12,4)],[(12,34),(3,43),(3,55),(12,64),(30,64),(39,55),(39,43),(30,34)]],
 '9': [[(39,37),(12,37),(3,28),(3,13),(12,4),(30,4),(39,13),(39,51),(29,64),(7,64)]],
 '-': [[(9,34),(33,34)]]
}
glyph_cache = {}
tube_cache = {}
def bpm_glyph(label):
    if label not in glyph_cache:
        scale = 3
        w = len(label)*52-8
        mask = Image.new('L',(w*scale,76*scale))
        draw = ImageDraw.Draw(mask)
        for i,ch in enumerate(label):
            for path in DIGITS.get(ch,DIGITS['-']):
                pts = [((x+i*52+1)*scale,(y+5)*scale) for x,y in path]
                draw.line(pts,fill=255,width=6*scale,joint='curve')
                for x,y in pts:
                    q=3*scale
                    draw.ellipse((x-q,y-q,x+q,y+q),fill=255)
        mask = mask.resize((w,76),Image.Resampling.LANCZOS)
        glyph_cache[label]=(mask,mask.filter(ImageFilter.GaussianBlur(4)))
    return glyph_cache[label]

def nixie_tube(label):
    if label not in tube_cache:
        glyph, _ = bpm_glyph(label)
        w,h = glyph.size
        mask=Image.new('L',(w+16,h+24))
        mask.paste(glyph,(8,12))
        tube=Image.new('RGB',mask.size)
        d=ImageDraw.Draw(tube)
        for i in range(len(label)):
            x=i*52+3
            d.rounded_rectangle((x,2,x+49,h+20),radius=24,fill=(18,8,5),outline=(105,57,34),width=1)
            d.rounded_rectangle((x+3,5,x+46,h+17),radius=21,outline=(47,27,21))
            for y in range(15,h+10,4):
                for k in range(x+8,x+43,4):
                    d.line((k+(y//4%2)*2,y,k+2+(y//4%2)*2,y+2),fill=(58,31,15))
            d.arc((x+4,6,x+45,h+16),115,245,fill=(116,77,55),width=2)
            d.arc((x+5,7,x+44,h+15),285,345,fill=(75,47,35))
            d.rounded_rectangle((x+9,h+10,x+40,h+20),radius=3,fill=(48,23,12))
        tube.paste((205,39,2),(0,0),mask.filter(ImageFilter.GaussianBlur(5)))
        tube.paste((255,83,5),(0,0),mask.filter(ImageFilter.GaussianBlur(2)))
        tube.paste((255,155,35),(0,0),mask)
        tube.paste((255,230,145),(0,0),mask.filter(ImageFilter.MinFilter(3)))
        tube_cache[label]=(tube,mask.filter(ImageFilter.GaussianBlur(7)))
    return tube_cache[label]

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
            t = idle_frame
            label = str(round(bpm)) if bpm is not None else '--'
            # Each tube acts as an attraction point for the field.
            if field_label != label:
                centres = (np.arange(len(label))-(len(label)-1)/2)*52/120
                nearest = np.argmin(np.abs(xx[:,:,None]-centres),axis=2)
                dx = xx-centres[nearest]
                dist = np.hypot(dx,yy*.85)
                theta = np.arctan2(yy,dx)
                field_label = label
            bend = theta + .48*np.sin(dist*7-t*.45) + .22*np.sin(theta*3+t*.28)
            strand = np.exp(-7*np.abs(np.sin(bend*3+dist*4+t*.35)))
            secondary = np.exp(-5*np.abs(np.sin(bend*5-dist*3-t*.22)))
            cloud = np.clip(.8*strand+.35*secondary,0,1)
            hue = .5+.5*np.sin(bend*2+dist*4+t*.18)
            rgb = np.stack([.12+.88*hue,.08+.23*(1-hue),.85+.15*(1-hue)],axis=-1)
            p = np.clip(phase/duration,0,1)
            # Packets move along the existing curved strands towards each tube.
            travel = np.clip(dist/1.35,0,1)
            packet = np.exp(-((travel-(1-p))/.13)**2)*max(0,1-p**6)*mix
            power = (205-175*mix)+packet*(340 if accent else 240)
            plasma = np.clip(rgb*cloud[:,:,None]*envelope[:,:,None]*power[:,:,None],0,255).astype(np.uint8)
            im = Image.fromarray(plasma).resize((240,240),Image.Resampling.BILINEAR)
            tube, glow = nixie_tube(label)
            xy = ((240-tube.width)//2,(240-tube.height)//2)
            pulse = strength/255*mix
            level = min(1.0,.40+.43*mix+.17*pulse)
            lit = tube.point([round(i*level) for i in range(256)]*3)
            region = im.crop((xy[0],xy[1],xy[0]+tube.width,xy[1]+tube.height))
            im.paste(Image.fromarray(np.maximum(np.asarray(region),np.asarray(lit))),xy)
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
