import time, math
import spidev
from gpiozero import OutputDevice
from PIL import Image, ImageDraw, ImageFont

dc = OutputDevice(25)
rst = OutputDevice(24)
spi = spidev.SpiDev()
spi.open(0, 0)
spi.max_speed_hz = 16000000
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
    buf = bytearray()
    for r,g,b in im.getdata():
        v = ((r & 248)<<8) | ((g & 252)<<3) | (b>>3)
        buf.extend((v>>8,v&255))
    spi.writebytes2(buf)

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
        (0xb6,(0,0x20)),(0x36,(0x08,)),(0x3a,(0x05,)),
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
    for color in ['red','green','blue','black']:
        print(color, flush=True)
        show(Image.new('RGB',(240,240),color))
        time.sleep(1)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',76)
    small = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',20)
    start = time.monotonic()
    while True:
        phase = (time.monotonic()-start)%0.5 / 0.5
        im = Image.new('RGB',(240,240))
        d = ImageDraw.Draw(im)
        for inset in range(30):
            strength = int(180*(1-inset/30)**2*(1-phase)**2)
            d.ellipse((inset,inset,239-inset,239-inset),outline=(0,strength//2,strength))
        d.text((120,110),'120',font=font,fill='white',anchor='mm')
        d.text((120,162),'BPM',font=small,fill='#a0c5cf',anchor='mm')
        show(im)
        time.sleep(.025)
except KeyboardInterrupt:
    show(Image.new('RGB',(240,240)))
finally:
    spi.close()
    dc.close()
    rst.close()
