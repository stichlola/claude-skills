---
name: klipper-touch-mod-release
description: Draw a custom fullscreen screensaver over a Klipper touchscreen UI (HelixScreen, DRM) and turn a private printer mod into a clean public repo (licences, fonts, names, installer). Use for touchscreen mods or before publishing any personal project.
---

# Touchscreen mod: display lessons and public release

## Display (HelixScreen 1.1.5, DRM, 800x480)
- Swap the framebuffer on the **primary** plane and restore the UI's fb on exit. An overlay plane can report success and still be black on the real panel: logs do not prove visibility, ask someone to look.
- Follow the UI journal (`[DisplaySleep]`, `[ScreensaverManager]`); its built-in screensaver must be on or it never announces idle.
- Send signals with `systemctl kill --kill-who=main`: without it the `journalctl` child dies too and the service exits.
- systemd sandbox: `ProtectHome=yes` hides settings.json, `ProtectSystem=strict` blocks saving. Test with `systemd-run` using the same properties, not by hand.
- Touch: detect by `INPUT_PROP_DIRECT` + `ABS_MT_POSITION_X`, not by device name; read rotation from the UI settings.
- Testing with a uinput finger while a print may start: compare timestamps with the Moonraker log before blaming the test.

## Before publishing
- **Fonts:** bitmap fonts baked from system fonts (Segoe UI, HarmonyOS Sans) are not yours to redistribute. Rebuild from an open font and ship its licence.
- **Name:** search GitHub AND trademarks (class 9/42). A free GitHub name can still be a registered software mark.
- **GPL upstream:** ship sources, keep credits, mark every changed file with a date, state "not affiliated".
- Generate the public repo with a script from the private files (rename, translate, strip comments), then grep for names, IPs, paths, users, tokens; use the GitHub noreply address in commits.
- Installer: refuse if printing or if Moonraker is silent, pin the tested UI version, back up first, re-check right before each restart, change settings.json only while the UI is stopped, uninstall restores only your own keys.
- Test install, second install and uninstall on a fake home with stub `sudo`/`curl`; the tree must come back identical.
