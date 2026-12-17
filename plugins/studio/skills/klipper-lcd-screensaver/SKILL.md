---
name: klipper-lcd-screensaver
description: Custom pixel graphics (clock, animations, print progress) on a Klipper 128x64 mono LCD (uc1701 / ssd1306 / sh1106, e.g. Sovol SV08, Ender mini12864) without touching Klipper's own code or the knob menu. Use when asked for a screensaver, custom status screen or animation on a printer's small display.
---

# Free-pixel screensaver on a Klipper 128x64 LCD

Verified on Klipper v0.14.0 mainline, SV08 (BTT CB1 host, uc1701), Dec 2026.

## What the stock display code allows (read it, don't guess)
- `[display_data]` / `[display_template]` jinja: only text cells (16x4 of 8x16 px), `printer.*`,
  `draw_progress_bar`. No pixel drawing, no system clock. `[display_glyph]` = 16x16 icons only.
  Too little for a big clock or a part that grows.
- `klippy/extras/display/uc1701.py` `DisplayBase` keeps a real framebuffer: `lcd_chip.vram` = 8 bytearrays
  (pages) x 128 columns; pixel (x,y) = `vram[y>>3][x + x_offset]` bit `y&7` (bit0 = top). `flush()` sends
  only changed bytes. (st7920/hd44780 are different: check `hasattr(chip, 'vram')`.)
- `PrinterLCD.screen_update_event` (every 0.5 s): `clear()` -> menu draws and returns if running ->
  else `self.show_data_group.show(self, templates, eventtime)` in try/except -> `flush()`.

## The hook
An extras module that, on `klippy:connect`, saves `display.show_data_group` and replaces it with an
object having `show(display, templates, eventtime)`. Draw into `display.lcd_chip.vram`. The menu keeps
priority automatically (code untouched). Fall back to the saved group on `print_stats.state == error`
and after repeated exceptions (self-disable after 3). Expose `get_status()` (enabled, scene, frames,
errors, last_render_ms) and gcode `SCREENSAVER ENABLE=0|1`, `SCREENSAVER_DUMP` (writes a PBM: lets you
verify frames over SSH without looking at the screen).

Full working module: `scripts/sv08_screensaver.py` (+ `scripts/screensaver.cfg`). Clock with 7-segment
digits, sun/clouds by day, moon/twinkling/shooting stars by night, printer bitmap with the slicer
thumbnail (`gcodes/.thumbs/<name>-WxH.png`, alpha -> mask, Bayer dither) growing by layer, toolhead at
`motion_report.live_position` X. `--preview DIR` renders PBM/PNG frames offline.

## Install without dirtying the Klipper repo
- Master copy in `~/printer_data/config/...` (backed up with the config), symlink into
  `~/klipper/klippy/extras/`, add the path to `~/klipper/.git/info/exclude`. Document in the .cfg that a
  re-clone of Klipper needs the symlink again.
- A `.cfg` dropped in a directory already included by glob (`[include options/lcd/*.cfg]`) needs no
  printer.cfg edit. Rollback = rename the cfg + host restart (`POST /printer/restart`).
- `RESTART` / `POST /printer/restart` reloads the config but NOT Python code: klippy runs in the same
  process and `importlib.import_module('extras.x')` stays cached. A first install works (module never
  imported), but an edited `.py` only goes live after a klipper *service* restart
  (`sudo systemctl restart klipper` or Moonraker `POST /machine/services/restart?service=klipper`) or a
  reboot. Verify new code offline (mock printer objects) and ask before the service restart.
- Time: `time.localtime()` in the host (TZ from /etc/localtime). Jinja has no clock.

## Performance (CB1 / Cortex-A53, CPython 3.9)
- Represent the canvas as 128 column ints (bit y = row): vline/fill = one mask OR per column; text and
  sprites OR shifted column ints. Convert to pages once per frame.
- Avoid per-pixel function calls in hot paths; cache drawn digits (column ints) and the fallback part.
  First version 10-16 ms/frame -> 2-4 ms after caching. Never rebuild procedural shapes every frame.
- Use continuous `eventtime` for animation (not a frame counter) so speed is independent of fps.
- Extra fps only when idle: own reactor timer calling `display.request_redraw()`; don't call it from
  inside `show()` (redraw_time is reset to +0.1 s -> ~10 Hz).
- `show()` runs in the reactor thread: any one-off work (thumbnail load) must stay < ~30 ms. Never loop
  in Python over source pixels (`getdata`/`putdata` on an opaque 300 px PNG = 0.6 s, 600 px = 2.3 s ->
  "Timer too close" risk). Reduce in C first (`im.thumbnail((96,96))`), key the background with
  `ImageChops.difference` + `split`/`add` + `point` (LUT), cap the source size (skip > 400x400 -> PNG
  decode alone is ~30 ms at 600 px), prefer the thumbnail 48..100 px. Result: 11-23 ms.

## Gotchas
- `klippy.log` shows `BlockingIOError ... gcode.py _respond_raw` at every restart on this host: pre-existing
  (pty write), not the module. Grep only after the config dump when looking for errors (macros contain
  "error" text).
- VGA font (`display/font8x14.py`) is row-major MSB-left, 16 rows, glyph in rows ~2..13; char 0xF8 = degree.
