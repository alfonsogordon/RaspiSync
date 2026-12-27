# RaspiSync UI overhaul
Based on development/themed-wheel. This is a display/web-only update, with no host, service priorities, hotspot, configuration or mixer changes. Existing encoder actions and long press, connected-only route selection, live FX/CUTOFF and Chaos idle/play eyes remain. Every display uses the selected profile's colours; the web overview mirrors the Pi BPM, transport, connected keyboard and route. Draft pages remain draft-only. Known prior UI blobs and both theme modules are checked by the installer.
 
The new perimeter rail and watch-style typography replace the expensive full-screen NumPy glow layers. Ring frames, dashboard frames, theme wheel backgrounds and animation frames are cached; only a static ring frame is warmed. Menu frames are scheduled at the playing frame cadence, with a small yield after overrun. The existing raw RGB565 fast path and separate display process are preserved. Web status subprocess polling is reduced from 5s to 10s and routing polling from .75s to 1s; theme polling remains unchanged.
 
Install from the Pi repo:
```sh
git fetch origin development/ui-overhaul
git show FETCH_HEAD:control/smk37-ui/install-overhaul.sh | bash -s -- install FETCH_HEAD
```
Rollback: same fetch, then `git show FETCH_HEAD:control/smk37-ui/install-overhaul.sh | bash -s -- rollback`. The script also supports display/web or rollback-display/rollback-web independently. Unknown installed versions stop before replacing files.
 
Validation: Python UI tests render every palette and wheel frame; the AP routing proxy is checked against a real loopback HostPi test server; existing HostPi tests run unchanged. JavaScript syntax checked. A physical panel and its actual frame rate/CPU load need hardware verification. Browser visuals could not be verified because Chromium's executable is missing in this environment.
