SMC-Mixer Preset 1 LED experiment - safeguarded hardware configuration write

Why: DAW Preset 1 supports pitch-bend fader mismatch indicators; user Preset 2 does not.

This trial operates on the current SMC configuration on the Pi, not an old binary dump.
The script saves a full binary backup BEFORE EACH WRITE to ~/hostpi_smc_backups.
The code copies only preset2[3141:6282] onto preset1[0:3141], verifies all bytes,
then sends the flash commit. It never touches preset2 or changes the global active preset.
RESTORE restores preset 1 only from a backup; preset 2 remains unchanged.

Preparation: run commands from hostpi_v?? folder after scp; stop service while testing.

  sudo systemctl stop hostpi
  python3 smc_preset1_led_trial.py --preview

Check active preset shows 2 before APPLY. Check backup files exist.

  python3 smc_preset1_led_trial.py --apply

Manually switch SMC to Preset 1 (SHIFT + Channel Left/Right; verify device's
preset indication - do not assume key direction).

  python3 smc_preset1_led_trial.py --test-led

LED tester runs 8 channels, 4 seconds each; watch the eight small LEDs under the knobs.
WARNING: This is deliberately exploratory. LEDs may not respond and some SMC
firmware can change behaviour on preset switch. Confirm all existing CCs before
re-enabling the HostPi service. If controls work, restart:

  sudo systemctl start hostpi

ROLLBACK: stop hostpi, activate Preset 2 on hardware (to keep controls working),
then restore preset1 from the backup created by --apply (not from a preview run):

  sudo systemctl stop hostpi
  python3 smc_preset1_led_trial.py --restore ~/hostpi_smc_backups/smc_before_preset1_copy_YYYYMMDD_HHMMSS_microseconds.bin
  sudo systemctl start hostpi

Restore does not revert global preset selection. Select preset 2 manually.

IMPORTANT: All faders in the existing CC mapping may use the same MIDI channel.
This test proves basic LED behaviour only; independent feedback will need
unique fader MIDI channels or an alternate verified method, and a router update.

Based on https://github.com/Davilka/midisuite-linux/blob/main/docs/protocol.md
