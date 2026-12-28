"""Hardware-free rendering benchmark, safe only as a separate low-priority diagnostic."""
import sys,types,time,statistics,platform
from pathlib import Path
class Dev:
 def __init__(self,*a):pass
 def open(self,*a):pass
sys.modules.update(spidev=types.SimpleNamespace(SpiDev=Dev),gpiozero=types.SimpleNamespace(OutputDevice=Dev))
def load(path):
 n={};exec(compile(Path(path).read_text().split('# Warm only the static ring frames')[0],path,'exec'),n);return n
def measure(n,new,menu):
 samples=[]
 for i in range(420):
  t=time.perf_counter()
  if menu:
   kwargs=dict(morph=i%512,colour=i%192,cue=i%9) if new else {}
   frame=i%(40 if new else 20)
   im=n['main_menu_image'](2,'black','black','','SMK37',(0,2,3,4,5),frame,**kwargs)
  else:
   kwargs=dict(morph=i%512,colour=i%192) if new else {}
   im=n['render_crt'](124,'black',True,(i//32)%4,i%32,False,False,'SMK37','FX','black',**kwargs)
  # Native conversion from show(), with no SPI writes.
  rgb=n['np'].asarray(im)
  (n['RED565'][rgb[:,:,0]] | n['GREEN565'][rgb[:,:,1]] | n['BLUE565'][rgb[:,:,2]]).astype('>u2',copy=False).tobytes()
  if i>=20:samples.append((time.perf_counter()-t)*1000)
 return round(statistics.mean(samples),2),round(sorted(samples)[379],2)
print(platform.machine(),platform.processor())
paths = sys.argv[1:] or [str(Path(__file__).with_name('display-themed.py'))]
for p in paths:
 n=load(p)
 new='liquid_field' in n
 print(p,'dashboard mean/p95 ms',measure(n,new,False),'menu mean/p95 ms',measure(n,new,True))
