#!/usr/bin/env python3
"""Development dashboard with live display settings; MIDI remains read-only."""
import argparse
import json
import os
import re
from urllib.request import Request, urlopen
import subprocess
import themes_fx as fx
from http.server import BaseHTTPRequestHandler, HTTPServer

PAGE = r"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>RaspiSync</title><style>
*{box-sizing:border-box}body{margin:0;background:#091411;color:#d1f9e3;font:16px system-ui}
main{max-width:720px;margin:auto;padding:20px}h1{color:#59f5a5;letter-spacing:3px}
small{color:#9bbbaa}section{background:#10231b;border:1px solid #254d3c;border-radius:12px;padding:16px;margin:12px 0}
h2{font-size:17px;color:#59f5a5;margin:0 0 10px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}
button{background:#59f5a5;color:#091411;border:0;border-radius:8px;padding:12px;font-weight:bold}

body{font-family:ui-monospace,monospace;background:radial-gradient(ellipse at top,#173b2a,#07110d 75%);min-height:100vh}
body.crt:after{content:"";position:fixed;inset:0;pointer-events:none;background:repeating-linear-gradient(transparent 0 3px,#0003 3px 4px);z-index:10}
body.crt main{animation:flicker 5s infinite;text-shadow:0 0 8px #59f5a544}
@keyframes flicker{0%,94%,100%{opacity:1}95%{opacity:.94}96%{opacity:1}}
section{box-shadow:inset 0 0 18px #59f5a50a,0 0 12px #0005}
summary{cursor:pointer;color:#59f5a5;font-weight:bold}label{display:block;margin:12px 0}
input,select{background:#091411;color:#d1f9e3;border:1px solid #397456;border-radius:5px;padding:9px;max-width:100%;font:inherit}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:#888;margin-right:8px}.dot.ok{background:#59f5a5;box-shadow:0 0 10px #59f5a5}
@media(prefers-reduced-motion:reduce){body.crt main{animation:none}}
nav{display:flex;flex-wrap:wrap;gap:6px;margin:18px 0}nav button{background:#10231b;color:#59f5a5;border:1px solid #397456}nav button.active{background:#59f5a5;color:#091411}section[hidden]{display:none}#deviceCards section{margin:10px 0;background:#091411}#deviceCards small{color:#59f5a5}#deviceCards label{margin-bottom:0}label{display:flex;align-items:center;justify-content:space-between;gap:10px}label input,label select{width:48%}button{margin:3px 0}body.amber{filter:hue-rotate(-65deg)}body.blue{filter:hue-rotate(75deg)}
body.crt:before{content:"";position:fixed;inset:0;pointer-events:none;z-index:11;background:linear-gradient(180deg,transparent 0%,#8fffd509 45%,#b4fff324 50%,transparent 55%);background-size:100% 180px;background-repeat:no-repeat;animation:scanbeam 7s linear infinite;box-shadow:inset 0 0 70px #0008;border-radius:24px}
@keyframes scanbeam{from{background-position:0 -180px}to{background-position:0 calc(100% + 180px)}}
body.crt h1{text-shadow:1px 0 #ff448866,-1px 0 #00dfff88,0 0 18px #59f5a566}
body.crt .dot.ok{animation:ledpulse 2s ease-in-out infinite}
@keyframes ledpulse{50%{box-shadow:0 0 16px #59f5a5;opacity:.75}}
body.multicolor{background:radial-gradient(ellipse at top,#172c3c,#090e19 75%);color:#dcecff}
body.multicolor section{background:#111d2b;border-color:#34516b}
body.multicolor h1,body.multicolor h2{color:#70e9ff}
body.multicolor summary{color:#c7a0ff}
body.multicolor nav button{color:#83d9ff;background:#152235;border-color:#34516b}
body.multicolor nav button.active{background:#70e9ff;color:#091411}
body.multicolor button{background:#70e9ff}
body.multicolor input,body.multicolor select{background:#0b1523;border-color:#46647e;color:#dcecff}
body.multicolor #deviceCards section{background:#0b1523}
body.multicolor #deviceCards section:nth-child(even) h2{color:#c7a0ff}
body.multicolor #deviceCards small{color:#72f5ac}
body.multicolor #globalStatus{color:#ffd18a}
@media(prefers-reduced-motion:reduce){body.crt:before,body.crt .dot.ok{animation:none}body.crt:before{background:none}}
</style><main><button id='crt' style='float:right'>CRT ON</button><h1>RASPiSYNC</h1><small>WEB CONFIG / DEVELOPMENT 06</small>
<nav id='tabs'></nav><section data-tab='Status'><h2>System status</h2><span class="dot" id="dot"></span><div id="status">Connecting...</div><p id="liveSummary">Keyboard routing: connecting...</p></section>
<section data-tab="Devices"><h2 id="deviceCount">Connected devices</h2><div id="deviceCards">Detecting...</div><button id="refresh">Refresh</button><details><summary>Advanced diagnostics</summary><pre id="devices"></pre></details></section>
<section data-tab="Assignments"><details open><summary>Control assignments</summary><p><small>Draft profile — saved in this browser only; not applied to MIDI engine.</small></p><div id="assignments"></div><button id="save">Save draft</button> <button id="reset">Reset draft</button> <button id="export">Export JSON</button><p id="saved"></p></details></section>
<section data-tab="Clock"><details open><summary>Clock &amp; sync</summary><label>Clock source <select id="clock"><option>Internal</option><option>MIDI</option><option>Pico analogue</option></select></label><label>BPM <input id="bpm" type="number" min="20" max="300" value="120"></label><label>Analogue PPQN <select id="ppqn"><option>1</option><option>2</option><option>4</option><option>24</option></select></label><small>Draft settings only. Pico not required.</small></details></section>
<div id="roles" hidden></div>
<section data-tab="Routing"><h2>Live keyboard routing</h2>
<label>Destination <select id="liveRoute" disabled><option value="auto">Auto</option><option value="off">Off</option></select></label>
<p id="liveRouting" role="status">Connecting...</p><small>For SMK37 return routing, set LOCAL OFF and MIDI OUT NOTES to KEYS. Off stops routed notes, not local audio or clock.</small></section>
<section data-tab="Routing"><h2>Draft MIDI routing</h2><div id="routing"></div></section>
<section data-tab="Assignments"><h2>Control behaviour</h2><div id="behavior"></div></section>
<section data-tab="Display"><h2>Live hardware theme &amp; FX</h2>
<small>Changes apply to the Pi screen automatically; independent settings for every theme.</small>
<div id="fxSettings"></div><button id="fxReset">Reset active theme</button><p id="fxStatus" role="status">Connecting…</p></section>
<section data-tab="Display"><h2>Web appearance / draft options</h2><div id="display"></div></section>
<section data-tab="Profiles"><h2>Profiles</h2><label>Profile name <input id="profile" maxlength="40" value="Default"></label><button id="saveProfile">Save named profile</button> <select id="profiles"></select> <button id="loadProfile">Load</button><p id="profileStatus"></p><small>Profiles are stored in this browser. AP setup is not yet enabled.</small></section>
<section><button id="saveAll">Save all draft settings</button> <small id="globalStatus">Not applied to hardware</small></section>
<small>Display FX and keyboard destination are live. Other MIDI assignments remain drafts only.</small></main>
<script>
let busy=false;
const defaults=[...Array.from({length:6},(_,i)=>['Fader '+(i+1),40+i]),['Master filter',46],['Master level',47],...Array.from({length:6},(_,i)=>['FX '+(i+1),30+i]),...Array.from({length:6},(_,i)=>['Mute '+(i+1),20+i]),...Array.from({length:6},(_,i)=>['Solo '+(i+1),70+i]),...Array.from({length:6},(_,i)=>['Select '+(i+1),76+i]),['Play',52],['Pause',53],['Record',54]];
const by=id=>document.getElementById(id);
let deviceRoles={};let deviceNames={};let deviceFirmware={};let deviceSignature=null;
const fields=[
['roles','mixer','Mixer device','SMC-Mixer'],['roles','keyboard','Keyboard device','Komplete Kontrol M32'],['roles','synthA','Synth A','FM-1'],['roles','synthB','Synth B',''],
['routing','target','Controller target',['Active synth','Synth A','Synth B','Both']],['routing','keyboardChannel','Keyboard channel',['Selected track',...Array.from({length:16},(_,i)=>String(i+1))]],['routing','remoteChannel','Remote channel',Array.from({length:16},(_,i)=>String(i+1)), '15'],['routing','clockForward','Forward MIDI clock',['On','Off']],['routing','transportForward','Forward transport',['On','Off']],
['behavior','pickup','Fader pickup',['On','Off']],['behavior','shift','Shift mode',['Momentary','Toggle']],['behavior','shiftKnobs','Shift FX knobs',['Track filter','Delay','Reverb']],['behavior','masterFilter','Master filter',['HPF','LPF']],
['display','theme','Web theme',['Full colour','Green','Amber','Blue']],['display','brightness','Hardware brightness (draft)',['100%','75%','50%','25%']],['display','encoder','Encoder default',['BPM','Synth selection']]];
for(const [group,id,name,opts] of fields){const l=document.createElement('label');l.textContent=name;const el=document.createElement(Array.isArray(opts)?'select':'input');el.id=id;if(Array.isArray(opts)){for(const v of opts)el.add(new Option(v,v))}else{el.value=opts;el.maxLength=100}l.append(el);by(group).append(l)}
function theme(){document.body.classList.toggle('multicolor',by('theme').value==='Full colour');document.body.classList.toggle('amber',by('theme').value==='Amber');document.body.classList.toggle('blue',by('theme').value==='Blue')}
by('theme').onchange=theme;
for(const name of ['Status','Devices','Routing','Assignments','Clock','Display','Profiles']){const b=document.createElement('button');b.textContent=name;b.onclick=()=>{document.querySelectorAll('[data-tab]').forEach(s=>s.hidden=s.dataset.tab!==name);[...by('tabs').children].forEach(x=>x.classList.toggle('active',x===b))};by('tabs').append(b)}by('tabs').firstChild.click();
function load(){let d={};try{d=JSON.parse(localStorage.getItem('raspisync-draft')||'{}')}catch(e){}
deviceRoles=d.deviceRoles||{};deviceNames=d.deviceNames||{};deviceFirmware=d.deviceFirmware||{};deviceSignature=null;
by('assignments').replaceChildren();defaults.forEach(([name,cc],i)=>{const l=document.createElement('label');l.textContent=name+' · CC ';const n=document.createElement('input');n.type='number';n.min=0;n.max=127;n.required=true;n.id='cc'+i;n.value=d.cc?.[name]??cc;l.append(n);by('assignments').append(l)});
for(const [,id,,opts,def] of fields)by(id).value=d.options?.[id]??def??(Array.isArray(opts)?opts[0]:opts);theme();
by('clock').value=d.clock||'Internal';by('bpm').value=d.bpm||120;by('ppqn').value=d.ppqn||'2';}
function draft(){if(![...document.querySelectorAll('input')].every(n=>n.checkValidity())){by('globalStatus').textContent='Invalid draft: check CC (0–127) and BPM (20–300)';return null;}return {deviceNames:{...deviceNames},deviceFirmware:{...deviceFirmware},deviceRoles:{...deviceRoles},options:Object.fromEntries(fields.map(([,id])=>[id,by(id).value])),cc:Object.fromEntries(defaults.map(([name],i)=>[name,Number(by('cc'+i).value)])),clock:by('clock').value,bpm:Number(by('bpm').value),ppqn:Number(by('ppqn').value)}}
by('save').onclick=()=>{const d=draft();if(d){localStorage.setItem('raspisync-draft',JSON.stringify(d));by('saved').textContent='Draft saved locally. MIDI unchanged.'}};
by('reset').onclick=()=>{localStorage.removeItem('raspisync-draft');load();by('saved').textContent='Draft reset.'};
by('export').onclick=()=>{const d=draft();if(!d)return;const u=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=u;a.download='raspisync-draft.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)};
function crt(on){document.body.classList.toggle('crt',on);by('crt').textContent=on?'CRT ON':'CRT OFF';localStorage.setItem('raspisync-crt',on?'1':'0')}
by('crt').onclick=()=>crt(!document.body.classList.contains('crt'));crt(localStorage.getItem('raspisync-crt')!=='0');load();
by('saveAll').onclick=()=>{const d=draft();if(d){localStorage.setItem('raspisync-draft',JSON.stringify(d));by('globalStatus').textContent='Saved locally — hardware unchanged'}};
function profiles(){try{return JSON.parse(localStorage.getItem('raspisync-profiles')||'[]')}catch(e){return []}}
function listProfiles(){by('profiles').replaceChildren();for(const p of profiles())by('profiles').add(new Option(p.name,p.name))}
by('saveProfile').onclick=()=>{const d=draft(),name=by('profile').value.trim();if(!d||!name)return;const p=profiles().filter(x=>x.name!==name);p.push({name,data:d});localStorage.setItem('raspisync-profiles',JSON.stringify(p));listProfiles();by('profiles').value=name;by('profileStatus').textContent='Saved locally'};
by('loadProfile').onclick=()=>{const p=profiles().find(x=>x.name===by('profiles').value);if(p){localStorage.setItem('raspisync-draft',JSON.stringify(p.data));by('profile').value=p.name;load();by('profileStatus').textContent='Loaded draft — hardware unchanged'}};listProfiles();
function renderDevices(raw){
 const found=[];const counts={};
 for(const line of raw.split(String.fromCharCode(10))){
 const m=line.match(/^client (\d+): '(.*)' \[type=kernel,card=(\d+)\]/);
 if(!m)continue;const name=m[2];counts[name]=(counts[name]||0)+1;found.push({name,key:name+' #'+counts[name],card:m[3]});
 }
 const signature=JSON.stringify(found);if(signature===deviceSignature)return;deviceSignature=signature;
 by('deviceCount').textContent='Connected devices · '+found.length;const root=by('deviceCards');root.replaceChildren();
 if(!found.length){root.textContent='No hardware MIDI devices detected.';return}
 let synth=0;
 for(const d of found){const card=document.createElement('section');const title=document.createElement('h2');const guess=/^felucca$/i.test(d.name)?'Skiff':/^M-VAVE FM-1$/i.test(d.name)?'Shrub':'';title.textContent=deviceNames[d.key]||guess||d.name;card.append(title);const status=document.createElement('small');status.textContent='● Connected · '+d.name;card.append(status);const nl=document.createElement('label');nl.textContent='Display name';const ni=document.createElement('input');ni.maxLength=40;ni.value=deviceNames[d.key]||guess||d.name;ni.oninput=()=>{deviceNames[d.key]=ni.value;title.textContent=ni.value||guess||d.name;by('globalStatus').textContent='Unsaved draft — hardware unchanged'};nl.append(ni);card.append(nl);const fl=document.createElement('label');fl.textContent='Firmware';const fs=document.createElement('select');for(const f of ['Auto (suggested)','Skiff','Shrub','Felucca','Stock','Other'])fs.add(new Option(f,f));fs.value=deviceFirmware[d.key]||'Auto (suggested)';fs.onchange=()=>{deviceFirmware[d.key]=fs.value;by('globalStatus').textContent='Unsaved draft — hardware unchanged'};fl.append(fs);card.append(fl);if(guess){const hint=document.createElement('small');hint.textContent='Suggested firmware: '+guess+' (unverified)';card.append(hint)}
 const l=document.createElement('label');l.textContent='Device role';const sel=document.createElement('select');
 for(const role of ['Unassigned','Synth A','Synth B','Keyboard','Mixer','MIDI controller','Clock source','Ignore'])sel.add(new Option(role,role));
 let suggested='Unassigned';if(/felucca|fm-1|skiff|shrub/i.test(d.name)){suggested=['Synth A','Synth B'][synth++]||'Unassigned'}else if(/smc.mixer/i.test(d.name))suggested='Mixer';else if(/komplete|smk37/i.test(d.name))suggested='Keyboard';
 sel.value=deviceRoles[d.key]||suggested;deviceRoles[d.key]=sel.value;sel.onchange=()=>{deviceRoles[d.key]=sel.value;by('globalStatus').textContent='Unsaved draft — hardware unchanged'};l.append(sel);card.append(l);root.append(card);
 }
}
async function refresh(){
 if(busy||document.hidden)return;busy=true;
 try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw Error(r.status);
 const d=await r.json();document.getElementById('status').textContent='MIDI engine: '+d.host+' | Display: '+d.display;
 document.getElementById('devices').textContent=d.midi;renderDevices(d.midi);by('dot').classList.toggle('ok',d.host==='active');
 }catch(e){by('dot').classList.remove('ok');deviceSignature=null;by('deviceCards').textContent='Connection unavailable';document.getElementById('status').textContent='Dashboard connection unavailable';}
 finally{busy=false;}
}
document.getElementById('refresh').onclick=refresh;
refresh();setInterval(refresh,5000);
const liveRoute=by('liveRoute');
let routeBusy=false,routeReading=false,routeEpoch=0;
function renderLiveRoute(d){
 const available=[['auto','Auto'],['black','Black / Skiff'],['white','White / Shrub'],['smk37','SMK37 / Shrub'],['off','Off']].filter(([key])=>!['black','white','smk37'].includes(key)||d[key]);
 const signature=available.map(([key])=>key).join(',');
 if(liveRoute.dataset.available!==signature){liveRoute.replaceChildren(...available.map(([key,label])=>new Option(label,key)));liveRoute.dataset.available=signature;}
 liveRoute.value=available.some(([key])=>key===d.target)?d.target:'';
 const label=d.target==='off'?'Off':({black:'Black / Skiff',white:'White / Shrub',smk37:'SMK37 / Shrub'}[d.route]||'No synth');
 const line=(d.keyboard||'No keyboard')+' → '+label+' | Mixer: '+(d.mixer_layer||'Unavailable');
 by('liveRouting').textContent=line;by('liveSummary').textContent=line;
 liveRoute.disabled=false;
}
function routeUnavailable(){
 by('liveRouting').textContent='Live routing unavailable';
 by('liveSummary').textContent='Keyboard routing unavailable';
 liveRoute.disabled=true;
}
async function readLiveRoute(){
 if(routeBusy||routeReading||document.hidden)return;
 routeReading=true;const epoch=routeEpoch;
 try{const r=await fetch('/api/keyboard-routing',{cache:'no-store'});if(!r.ok)throw Error(r.status);
 const d=await r.json();if(epoch===routeEpoch&&!routeBusy)renderLiveRoute(d);}
 catch(e){if(epoch===routeEpoch&&!routeBusy)routeUnavailable();}
 finally{routeReading=false;}
}
liveRoute.onchange=async()=>{
 if(routeBusy)return;
 const target=liveRoute.value;routeBusy=true;routeEpoch++;liveRoute.disabled=true;
 try{const r=await fetch('/api/keyboard-routing',{method:'POST',headers:{'Content-Type':'application/json','X-RaspiSync-Routing':'1'},body:JSON.stringify({target})});
 if(!r.ok)throw Error(r.status);renderLiveRoute(await r.json());}
 catch(e){routeUnavailable();}
 finally{routeBusy=false;readLiveRoute();}
};
readLiveRoute();setInterval(readLiveRoute,750);
const fxNames={chaos:'Chaos',green:'Classic CRT',amber:'Amber',neon:'Neon'};
const fxFields={primary:['Primary colour','color'],secondary:['Secondary colour','color'],
 gradient:['Gradient eyes','checkbox'],color_speed:['Colour speed','range',0,5],
 glitch_rate:['Glitch frequency','range',0,5],glitch_power:['Glitch intensity','range',1,5],
 play_eyes:['Random eyes during playback','checkbox'],idle_face:['Idle face','checkbox'],
 scan_strength:['Scanline strength','range',1,5],scan_speed:['Scan beam speed','range',1,5]};
let fxData=null,fxPending=0,fxSeq=0,fxReading=false,fxQueue=Promise.resolve();
const fxRoot=by('fxSettings'),fxInputs={};
function fxLabel(name,el){const l=document.createElement('label');l.textContent=name;l.append(el);fxRoot.append(l)}
const fxTheme=document.createElement('select');
for(const [k,v] of Object.entries(fxNames))fxTheme.add(new Option(v,k));
fxLabel('Active theme',fxTheme);fxTheme.disabled=true;
fxTheme.onchange=()=>fxWrite({active:fxTheme.value});
for(const [key,[label,type,min,max]] of Object.entries(fxFields)){
 const input=document.createElement('input');input.type=type;input.disabled=true;
 if(type==='range'){input.min=min;input.max=max;input.step=1;input.title='Level';}
 fxInputs[key]=input;fxLabel(label,input);
 if(type==='range'){const o=document.createElement('output');input.after(o);input.oninput=()=>o.value=input.value;}
 input.onchange=()=>{if(!fxData)return;
 const value=type==='checkbox'?input.checked:type==='range'?Number(input.value):input.value;
 fxWrite({theme:input.dataset.profile,changes:{[key]:value}});};
}
function fxRender(data){
 fxData=data;fxTheme.value=data.active;fxTheme.disabled=false;const p=data.profiles[data.active];
 for(const [key,input] of Object.entries(fxInputs)){
  if(input.dataset.profile===data.active&&input===document.activeElement&&input.matches(':active')&&input.type==='range')continue;
  input.dataset.profile=data.active;
  input.disabled=false;if(input.type==='checkbox')input.checked=p[key];else input.value=p[key];
  if(input.type==='range')input.nextElementSibling.value=input.value;
 }
}
async function fxRead(){
 if(document.hidden||fxPending||fxReading)return;
 fxReading=true;const seq=fxSeq;
 try{const r=await fetch('/api/themes',{cache:'no-store'});if(!r.ok)throw Error(r.status);
 const d=await r.json();if(seq===fxSeq&&!fxPending){fxRender(d);by('fxStatus').textContent='Live · synchronized with encoder';}}
 catch(e){by('fxStatus').textContent='Display settings unavailable';}
 finally{fxReading=false;}
}
function fxWrite(patch){
 fxPending++;fxSeq++;by('fxStatus').textContent='Saving…';
 // Disable theme switching and field edits until the selected profile is confirmed.
 fxTheme.disabled=true;for(const input of Object.values(fxInputs))input.disabled=true;
 fxQueue=fxQueue.then(async()=>{
 try{const r=await fetch('/api/themes',{method:'POST',headers:{'Content-Type':'application/json','X-RaspiSync-FX':'1'},body:JSON.stringify(patch)});
 if(!r.ok)throw Error(r.status);fxRender(await r.json());by('fxStatus').textContent='Applied to Pi';
 }catch(e){by('fxStatus').textContent='Save failed — retry';}
 finally{fxPending--;if(!fxPending){fxTheme.disabled=false;for(const input of Object.values(fxInputs))input.disabled=false;}}
 });
}
by('fxReset').onclick=()=>{if(fxData&&!fxPending&&confirm('Reset this theme to its defaults?'))fxWrite({theme:fxData.active,reset:true})};
fxRead();setInterval(fxRead,1500);
</script></html>"""

def command(*args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=2)
        return (p.stdout or p.stderr).strip() or "Unavailable"
    except (OSError, subprocess.TimeoutExpired):
        return "Unavailable"

def host_keyboard_route(target=None):
    # Fixed loopback destination; never expose the host's CSRF token to clients.
    base = 'http://127.0.0.1:' + str(int(os.getenv('HOSTPI_WEB_PORT','8765')))
    if target is None:
        req = Request(base+'/api/state')
    else:
        with urlopen(base+'/',timeout=.5) as response:
            page = response.read(65536).decode()
        token = re.search(r"'X-RaspiSync-Token':'([^']+)'",page)
        if not token:
            raise ValueError('Host control token unavailable')
        req = Request(base+'/api/control',data=json.dumps({'target':target}).encode(),
                      headers={'Content-Type':'application/json','X-RaspiSync-Token':token.group(1)})
    with urlopen(req,timeout=.5) as response:
        state=json.loads(response.read(16384))
    if state.get('target') not in ('auto','black','white','smk37','off') or 'keyboard' not in state:
        raise ValueError('Host routing API unavailable')
    return {key:state.get(key) for key in ('target','route','keyboard','mixer_layer')}


class Handler(BaseHTTPRequestHandler):
    def keyboard_post(self):
        origin=self.headers.get('Origin')
        if (self.headers.get('X-RaspiSync-Routing')!='1' or
            self.headers.get_content_type()!='application/json' or
            (origin and origin not in ('http://'+self.headers.get('Host',''),'https://'+self.headers.get('Host','')))):
            self.send_error(403); return
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<=256: raise ValueError('Bad length')
            data=json.loads(self.rfile.read(length))
            if not isinstance(data,dict) or set(data)!={'target'} or data['target'] not in ('auto','black','white','smk37','off'):
                raise ValueError('Invalid target')
        except (ValueError,TypeError,UnicodeError):
            self.send_error(400,'Invalid target'); return
        try:
            payload=json.dumps(host_keyboard_route(data['target'])).encode()
        except (OSError,ValueError,TypeError):
            self.send_error(503,'Host routing unavailable'); return
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(payload)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        if self.path == "/api/keyboard-routing":
            self.keyboard_post(); return
        if self.path != "/api/themes":
            self.send_error(404); return
        # Browser same-origin requests only; no CORS permission or form posts.
        origin=self.headers.get("Origin")
        if (self.headers.get("X-RaspiSync-FX")!="1" or
            self.headers.get_content_type()!="application/json" or
            (origin and origin not in ("http://"+self.headers.get("Host",""),"https://"+self.headers.get("Host","")))):
            self.send_error(403); return
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=8192: raise ValueError("Bad length")
            data=fx.update(json.loads(self.rfile.read(length)))
        except (ValueError,TypeError,UnicodeError):
            self.send_error(400,"Invalid theme settings"); return
        except OSError:
            self.send_error(500,"Unable to save settings"); return
        payload=json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(payload)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/":
            data, kind = PAGE.encode(), "text/html; charset=utf-8"
        elif self.path == "/api/themes":
            data, kind = json.dumps(fx.read()).encode(), "application/json"
        elif self.path == "/api/keyboard-routing":
            try:
                data, kind = json.dumps(host_keyboard_route()).encode(), "application/json"
            except (OSError,ValueError,TypeError):
                self.send_error(503,"Host routing unavailable"); return
        elif self.path == "/api/status":
            data = json.dumps({
                "host": command("systemctl", "is-active", "hostpi.service"),
                "display": command("systemctl", "is-active", "raspisync-display.service"),
                "midi": command("aconnect", "-l"),
            }).encode()
            kind = "application/json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    HTTPServer((args.bind, args.port), Handler).serve_forever()

