# Themed curved wheel
- Display-only successor to development/ui-cleanup. Fixed gradient focus slot, vertically curved scrolling rows with scale/fade, circular progress track, connected instruments and Off, and the existing Themes / FX settings.
- Uses the live profile's primary and secondary colours and scanline settings. No changes to the host, mixer firmware, theme JSON, web UI, GPIO controls, or services other than restarting the display.
- The installer requires a known prior display and themes module, keeps a rollback backup, validates the candidate and restores the last display if the service fails to start.
- Hardware-free tests render all palettes, settings, and animation frames. Actual panel/encoder performance still needs user confirmation.
