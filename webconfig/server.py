#!/usr/bin/env python3
"""Read-only development dashboard; no MIDI subscriptions or network changes."""
import argparse
import json
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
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
</style><main><button id='crt' style='float:right'>CRT ON</button><h1>RASPiSYNC</h1><small>WEB CONFIG / DEVELOPMENT 02</small>
<section><h2>System status</h2><span class="dot" id="dot"></span><div id="status">Connecting...</div></section>
<section><h2>MIDI devices & routing</h2><pre id="devices">Loading...</pre><button id="refresh">Refresh</button></section>
<section><details open><summary>Control assignments</summary><p><small>Draft profile — saved in this browser only; not applied to MIDI engine.</small></p><div id="assignments"></div><button id="save">Save draft</button> <button id="reset">Reset draft</button> <button id="export">Export JSON</button><p id="saved"></p></details></section>
<section><details><summary>Clock &amp; sync</summary><label>Clock source <select id="clock"><option>Internal</option><option>MIDI</option><option>Pico analogue</option></select></label><label>BPM <input id="bpm" type="number" min="20" max="300" value="120"></label><label>Analogue PPQN <select id="ppqn"><option>1</option><option>2</option><option>4</option><option>24</option></select></label><small>Draft settings only. Pico not required.</small></details></section>
<section><h2>Profiles & system</h2><small>Planned: save, restore and Wi-Fi access point.</small></section>
<small>Read-only preview. Existing MIDI routing is unchanged.</small></main>
<script>
let busy=false;
const defaults=[...Array.from({length:6},(_,i)=>['Fader '+(i+1),40+i]),['Master filter',46],['Master level',47],...Array.from({length:6},(_,i)=>['FX '+(i+1),30+i]),...Array.from({length:6},(_,i)=>['Mute '+(i+1),20+i]),...Array.from({length:6},(_,i)=>['Solo '+(i+1),70+i]),...Array.from({length:6},(_,i)=>['Select '+(i+1),76+i]),['Play',52],['Pause',53],['Record',54]];
const by=id=>document.getElementById(id);
function load(){let d={};try{d=JSON.parse(localStorage.getItem('raspisync-draft')||'{}')}catch(e){}
by('assignments').replaceChildren();defaults.forEach(([name,cc],i)=>{const l=document.createElement('label');l.textContent=name+' · CC ';const n=document.createElement('input');n.type='number';n.min=0;n.max=127;n.required=true;n.id='cc'+i;n.value=d.cc?.[name]??cc;l.append(n);by('assignments').append(l)});
by('clock').value=d.clock||'Internal';by('bpm').value=d.bpm||120;by('ppqn').value=d.ppqn||'2';}
function draft(){if(![...document.querySelectorAll('input')].every(n=>n.reportValidity()))return null;return {cc:Object.fromEntries(defaults.map(([name],i)=>[name,Number(by('cc'+i).value)])),clock:by('clock').value,bpm:Number(by('bpm').value),ppqn:Number(by('ppqn').value)}}
by('save').onclick=()=>{const d=draft();if(d){localStorage.setItem('raspisync-draft',JSON.stringify(d));by('saved').textContent='Draft saved locally. MIDI unchanged.'}};
by('reset').onclick=()=>{localStorage.removeItem('raspisync-draft');load();by('saved').textContent='Draft reset.'};
by('export').onclick=()=>{const d=draft();if(!d)return;const u=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=u;a.download='raspisync-draft.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)};
function crt(on){document.body.classList.toggle('crt',on);by('crt').textContent=on?'CRT ON':'CRT OFF';localStorage.setItem('raspisync-crt',on?'1':'0')}
by('crt').onclick=()=>crt(!document.body.classList.contains('crt'));crt(localStorage.getItem('raspisync-crt')!=='0');load();
async function refresh(){
 if(busy||document.hidden)return;busy=true;
 try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw Error(r.status);
 const d=await r.json();document.getElementById('status').textContent='MIDI engine: '+d.host+' | Display: '+d.display;
 document.getElementById('devices').textContent=d.midi;by('dot').classList.toggle('ok',d.host==='active');
 }catch(e){by('dot').classList.remove('ok');document.getElementById('status').textContent='Dashboard connection unavailable';}
 finally{busy=false;}
}
document.getElementById('refresh').onclick=refresh;
refresh();setInterval(refresh,5000);
</script></html>"""

def command(*args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=2)
        return (p.stdout or p.stderr).strip() or "Unavailable"
    except (OSError, subprocess.TimeoutExpired):
        return "Unavailable"

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            data, kind = PAGE.encode(), "text/html; charset=utf-8"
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
