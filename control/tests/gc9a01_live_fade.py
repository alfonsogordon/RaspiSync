import time, math, socket, json, colorsys
import numpy as np
import spidev
from gpiozero import OutputDevice
from PIL import Image, ImageDraw, ImageFont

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
    yy, xx = np.ogrid[:240,:240]
    radius = np.hypot(xx-119.5, yy-119.5)
    angles = np.arctan2(yy-119.5, xx-119.5)
    radial = (np.clip((radius-99)/19,0,1)**2 * np.clip((120-radius)/2,0,1)).astype(np.float32)
    mask = radial > 0
    ring_angles = angles[mask].astype(np.float32)
    ring_radial = radial[mask]
    idle_pixels = np.zeros((240,240,3),dtype=np.uint8)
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
        state = (bpm,strength,accent,colour_index,playing,blend,idle_frame if blend<1 else None)
        if state != previous:
            im = Image.new('RGB',(240,240))
            d = ImageDraw.Draw(im)
            if mix > 0:
                for inset in range(30):
                    v = int(strength*(1-inset/30)**2)
                    d.ellipse((inset,inset,239-inset,239-inset),outline=tuple(v*c//255 for c in palette[colour_index]) if accent else (v,v,v))
            if mix < 1:
                angle = idle_frame * math.tau / 6
                hue = (idle_frame / 20) % 1.0
                rgb = np.array(colorsys.hsv_to_rgb(hue,0.95,1.0),dtype=np.float32)
                tail = np.mod(angle-ring_angles,math.tau)
                fade = np.clip(1-tail/(math.pi*0.55),0,1)**2
                idle_pixels[mask] = (105*ring_radial[:,None]*fade[:,None]*rgb).astype(np.uint8)
                im = Image.blend(Image.fromarray(idle_pixels),im,mix)
                d = ImageDraw.Draw(im)
            level = round(92+163*mix)
            d.text((120,120),str(bpm) if bpm is not None else '--',font=font,fill=(level,level,level),anchor='mm')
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
