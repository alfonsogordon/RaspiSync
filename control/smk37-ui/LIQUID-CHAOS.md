# Liquid Chaos display

Based on development/ui-overhaul (ba2f49e). Only the display program is installed.
The existing host, web server, MIDI and USB/SPI configuration, mixer firmware,
systemd scheduling, saved theme settings and hotspot are not changed.

- Organic membrane with contiguous colour gradients, travelling per-beat ripples
  and a stronger beat-one attack/decay, with custom rounded Bézier BPM numerals.
- Connected-only radial destination and theme menus, curved rotation, focus
  glow, detent and confirmation pulses, and reverse back pulse.
- Existing encoder actions, 0.7-second hold, saved theme palette and controls,
  idle and optional playback eyes retained. All four themes use their colours.
- Polar radius/angle lookup tables, small 120x120 light field, bounded caches
  of palettes, text/numeral masks and morph shapes, C-backed image scaling.
  The existing RGB565 packer, SPI transfer and 40 fps ceiling remain intact.
  There are no render calls in the host or audio/MIDI callbacks.

## Validation and performance

5 UI tests (including render variants, four palettes, wrap directions, glow
pulses and beat-one intensity) and 21 existing host tests passed using mocked
hardware. Dashboard and radial menu rendered at native size in all themes.
Local x86_64 benchmark (400 timed frames after 20 warm-up frames, including
RGB565 fallback conversion; no SPI transfer or physical panel):

| Renderer | Dashboard mean / p95 ms | Menu mean / p95 ms |
| --- | ---: | ---: |
| Previous overhaul | 1.05 / 3.41 | 0.38 / 0.44 |
| Liquid Chaos | 2.13 / 3.16 | 2.60 / 4.61 |

This is not a Pi 3 benchmark or a MIDI timing measurement. The animated frame
cost is higher than the previous static menu. The real frame rate will depend
on SPI, the OS display CPU budget and Pi thermal/power state. To benchmark
on the Pi when not performing (no GPIO/SPI access in the benchmark):

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show FETCH_HEAD:control/smk37-ui/benchmark-liquid.py >/tmp/benchmark-liquid.py &&
PYTHONPATH=/opt/raspisync-display nice -n 19 python3 /tmp/benchmark-liquid.py /opt/raspisync-display/gc9a01_live_neon.py
```

During normal playback the existing display FPS logger is still available:
`journalctl -u raspisync-display -n 80 --no-pager | grep 'Display FPS'`.

## Original Liquid installation (superseded)

The original installer and rollback commands below refer to commit `e37c93bbae7f18b6c35217d88ede7c34812e4718`. For subsequent releases use the new installer below.

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show e37c93bbae7f18b6c35217d88ede7c34812e4718:control/smk37-ui/install-liquid-chaos.sh | bash -s -- e37c93bbae7f18b6c35217d88ede7c34812e4718
```

The installer accepts the verified overhaul, themed-wheel, cleanup and original
themed display blobs. It checks the theme module and candidate hashes, saves the
exact prior display file and automatically restores it if the display service
fails to start. Unknown versions are rejected without changes. The host remains
running and the AP and mixer are untouched.

## Roll back

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show FETCH_HEAD:control/smk37-ui/install-liquid-chaos.sh | bash -s -- rollback
```

Only the display file is restored. No firmware flash or main merge.


## Liquid Fast (scanlines removed; superseded by Liquid Smooth)

- Removed the static scanline mask, moving display beam and the idle scan-beam
  event. Other Chaos animations remain. The saved scanline settings are retained
  for rollback but ignored by the display and hidden from the physical menu.
- Cached expanded palette gradients (bounded at about 8.3 MB), cached menu
  caption glyphs, skipped inactive ripple calculations, and reused RGB565
  conversion buffers. Stopped dashboard updates can reach 30 Hz; playing/menu
  ceiling stays 40 Hz. Idle frames redraw only when the visual state changes.
- No service priority, SPI speed, clock, routing, web or hotspot changes.

Local x86_64 benchmark with actual display composition and packing, mocked
GPIO/SPI (not measured Pi FPS):

| Version | Dashboard mean / p95 ms | Menu mean / p95 ms |
| --- | ---: | ---: |
| Original Liquid | 1.93 / 2.47 | 2.40 / 3.49 |
| Liquid Fast | 1.45 / 2.25 | 1.22 / 1.87 |

All 26 automated tests passed, including bit-exact RGB565 verification.

Install:

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show ffcb9946e0d3c769ba8c7b242bcaa74e888210e7:control/smk37-ui/install-liquid-fast.sh | bash -s -- ffcb9946e0d3c769ba8c7b242bcaa74e888210e7
```

Roll back to the exact previously installed display (separate backup from
the original Liquid installer):

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show FETCH_HEAD:control/smk37-ui/install-liquid-fast.sh | bash -s -- rollback
```

## Liquid Smooth (superseded by Liquid Rest)

Reverses the visual motion of the radial wheel only: a positive encoder detent
still advances the same logical item, but that item enters from above. BPM
rotation, menu actions, and destination selection are unchanged.

24 substeps per detent (previously eight), with continuous critically damped
motion even when reversing or turning repeatedly. Text now scales the same
cached glyphs rather than rerasterizing a different font size every frame.
Cached layouts, edge fading, and short-list wrap blending avoid popping.
The existing 40 Hz rendering ceiling and display service priorities remain.
All Chaos idle animations except the previously removed scan beam remain,
with the existing 30-second idle trigger when enabled and stopped.

All 26 hardware-free tests passed. Full-sweep menu benchmark remains about
1.3–1.4 ms mean per frame locally, with three times the position resolution.
Real Pi 3 FPS and subjective direction still need hardware confirmation.

Install:

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show 8234e556f6c00a664335a11154d06805b1ee4447:control/smk37-ui/install-liquid-smooth.sh | bash -s -- 8234e556f6c00a664335a11154d06805b1ee4447
```

Rollback:

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show FETCH_HEAD:control/smk37-ui/install-liquid-smooth.sh | bash -s -- rollback
```

## Liquid Rest (superseded by Liquid Glitch)

The membrane eases outward and dims when transport stops (550 ms release);
a real transport start restores the animated membrane (180 ms attack with a
strong downbeat). The stopped BPM remains readable, without a tempo ripple.
The menu styling and pulses are unchanged.

With idle enabled, the display enters Chaos idle 30 seconds after the last
physical encoder action or transport stop. Notes, expression, mixer activity,
route/status updates, BPM heartbeats and stray clock messages do not reset
the timer. Encoder rotation or a press wakes it immediately; actual playback
wakes it and resumes the tempo animation. Host-offline status is still shown
on a connection fault. The host's MIDI messaging and clock worker are unchanged.

All 26 hardware-free tests passed, including wake policy, stop/start envelope,
resting membrane brightness and radius, and existing routing regressions.

Install:

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show 4261eec60450915277b2533ed66e68c4373befb1:control/smk37-ui/install-liquid-idle.sh | bash -s -- 4261eec60450915277b2533ed66e68c4373befb1
```

Rollback:

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show FETCH_HEAD:control/smk37-ui/install-liquid-idle.sh | bash -s -- rollback
```

## Liquid Glitch

Optional playback face takeovers now replace the tiny eyes overlay with
full-size Chaos eyes and a glitching mouth. The live beat membrane and
compact BPM/route indicators are retained, with whole-frame tearing for
0.75–1.25 seconds. At the default glitch rate of 4 the gap is 28–60 seconds;
lower rates increase the gap. Rate zero disables glitches.

In the Pi Themes / FX menu, turn **Playback glitches** on or off. The
existing saved `play_eyes` per-theme flag is reused, so an existing Off
setting remains Off, and the AP web option ("Random eyes during playback")
still controls the same feature. Idle glitch timing and wake rules are
unchanged. Playback glitches cancel immediately on stop/menu entry or on
the next theme poll after disabling the setting.

All 26 hardware-free tests passed. The normal renderer is unchanged and
the takeover only adds visual composition within the existing display service.
No clock, routing, hotspot, firmware or service scheduling changes.

Install:

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show FETCH_HEAD:control/smk37-ui/install-liquid-glitch.sh | bash -s -- FETCH_HEAD
```

Rollback:

```sh
cd ~/RaspiSync && git fetch origin development/liquid-chaos &&
git show FETCH_HEAD:control/smk37-ui/install-liquid-glitch.sh | bash -s -- rollback
```
