# RaspiSync Themes & FX v1

Development-only display + web config update, based on display-perf-v1 and the
web-config server. The host MIDI engine, service priorities, transport and
hotspot are not modified.

## Install on the Pi

From the existing ~/RaspiSync clone (no checkout or merge required):

```sh
cd ~/RaspiSync && git fetch origin development/themes-fx-v1 && git worktree add --detach /tmp/raspisync-themes-fx-v1 FETCH_HEAD && sudo bash /tmp/raspisync-themes-fx-v1/themes/install.sh install
```

For repeated installs, reuse the worktree or remove it with
`git worktree remove /tmp/raspisync-themes-fx-v1` before running the command again.

Rollback:

```sh
sudo bash /tmp/raspisync-themes-fx-v1/themes/install.sh rollback
```

Four installed scripts/modules are backed up once in
`/var/backups/raspisync-themes-fx-v1`. Only display and dashboard services
restart. Theme preferences survive rollback and reinstall.

## Controls

Press encoder: existing destination menu, now with Themes / FX.
Select Themes / FX, press to enter; turn to select a setting; press to edit,
turn to change it, press again to stop editing. Choose Back to return.
Colour changes on the encoder use a curated swatch list; the web page accepts
any RGB hex colour. The web Display tab changes Pi settings live. Existing
browser-only MIDI drafts remain independent.

Chaos is the original multi-colour ring/dashboard palette by default. Classic
CRT uses green phosphor; Amber uses golden phosphor; Neon blends purple and
cyan. Each theme stores its own colours, eye gradient, transition speed,
glitch rate/strength, idle face, optional playback eyes, scanline strength and
scan beam speed. The playback overlay stays above the BPM label. Rate 0
disables glitches, scanlines retain a minimum visible strength. Settings
are stored atomically at /var/lib/raspisync/themes.json, observed by the
display within one second, and refreshed on the web every 1.5 seconds.

The web settings endpoint is intended for the trusted local network; it
does not add authentication to the existing dashboard. Do not expose it
directly to the internet.

## Validation

On a development host with Pillow, numpy and DejaVu fonts:

```sh
python3 themes/test_fx.py
bash -n themes/install.sh
python3 -m py_compile diagnostics/gc9a01_live_neon.py webconfig/server.py themes/themes_fx.py
```

Hardware initialization and SPI are mocked in the unit test. Actual FPS,
encoder detents, SPI transfer and MIDI transport need a Pi test. No CPU quota
or scheduling policy changes are made.
