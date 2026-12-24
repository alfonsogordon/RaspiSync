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
</style><main><h1>RASPiSYNC</h1><small>WEB CONFIG / DEVELOPMENT 01</small>
<section><h2>System status</h2><div id="status">Connecting...</div></section>
<section><h2>MIDI devices & routing</h2><pre id="devices">Loading...</pre><button id="refresh">Refresh</button></section>
<section><h2>Control assignments</h2><small>Planned: MIDI Learn, CC mapping and Shift functions.</small></section>
<section><h2>Clock & sync</h2><small>Planned: BPM, clock source and Pico sync.</small></section>
<section><h2>Profiles & system</h2><small>Planned: save, restore and Wi-Fi access point.</small></section>
<small>Read-only preview. Existing MIDI routing is unchanged.</small></main>
<script>
let busy=false;
async function refresh(){
 if(busy||document.hidden)return;busy=true;
 try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw Error(r.status);
 const d=await r.json();document.getElementById('status').textContent='MIDI engine: '+d.host+' | Display: '+d.display;
 document.getElementById('devices').textContent=d.midi;
 }catch(e){document.getElementById('status').textContent='Dashboard connection unavailable';}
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
