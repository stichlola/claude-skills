---
name: game-promo-video
description: How to make motion-design promo videos and covers for a game or mod from your own gameplay - capturing clean high-res footage, a frame-by-frame Python compositor (cv2 + PIL) with Ken Burns shots, beat-synced cuts, animated cards and titles, vertical 9:16 reels with per-shot reframing, social-media limits (59 s, 50 MB), and a still cover image. Use when the user asks for a trailer, reel, anniversary/tribute video, release video, story or cover image.
---

# Game promo videos and covers (motion design, made in code)

Lessons from the Jak Enhanced Trilogy reels (v0.14 trailer, 25th-anniversary reel, v0.17 cover).
Tools: Python 3 with opencv-python, numpy, Pillow; ffmpeg/ffprobe (winget Gyan.FFmpeg). No editor app.

## Ask first, once

- Format: **vertical 9:16 only** unless asked (the user dropped the horizontal cut). Length and target
  (YouTube Shorts / Instagram) decide the limits below.
- Voice or music only? Paid voice/music (ElevenLabs etc.) needs an explicit OK per generation. This user
  preferred **music only, little text** ("give more room to the music"), with a few short captions.
- A still cover is a different deliverable from a story/video: "copertina" = one image, no animation.

## Footage

- Use the **user's own gameplay** whenever there is some: it beats bot-recorded clips. Ask them to play
  the scenes; NVIDIA/OBS clips at native resolution (2560x1600 here) leave room to reframe to 9:16.
  NVIDIA instant-replay clips have no game audio: plan the music bed.
- Bot capture pitfalls: a game window larger than the screen silently dropped to 512x384 (OpenGOAL);
  use a window that fits (e.g. a portrait 884x1564) or real fullscreen. Never send keys to a focused
  window the user is using (it typed into their browser): drive the game through its own API/REPL.
- Cut highlights first: low-res contact sheets (`ffmpeg -vf fps=1/2,scale=320:-1,tile=6x4`), pick
  3-7 s moments with the character near the centre, save numbered clips + a note on 9:16 fit.

- **Bot footage that works (v0.18 reel):** run the game in a portrait window (864x1536) and record it with
  ffmpeg `gfxcapture=hwnd=<handle>` (Windows Graphics Capture, sharp 60 fps, even behind other windows),
  driving the pad and the settings through the game's own live tuning file. If a capture writes 0 frames,
  restart the game: always wrap it in a timeout. Turn minimap/subtitles off, crop the debug lines away.
- **Before/after with a locked camera**: one clip, settings switched halfway, then a wipe between the two
  halves in the edit. The strongest shot of the reel.
- Every feature shown must be on screen in the clip itself; numbers carry their test conditions in small.

## The compositor (build.py pattern)

- One shot table: `(start, end, file, in-point, zoom0, zoom1, pan_dx, anchor_y, label, audio)`; a Python
  loop renders every output frame with cv2/PIL (Ken Burns = eased zoom/pan per shot), crossfades and
  whip pans between shots, then pipes raw frames to ffmpeg; a second ffmpeg pass muxes music/voice.
- Cuts on the beat: detect beats/onsets in the music once, snap shot boundaries to them, keep shots
  2-3 beats; a shot with a caption gets 3.
- Text: gold title (Arial Black / Bahnschrift), chapter cards with the year, short captions, yellow-word
  subtitles only if there is a voice. Keep the game's own palette as accent (here: dark purple + amber).
- Opening idea that worked: **the three games side by side** — three stacked panels, each a moving clip
  with its year, sliding in from alternating sides on the beat, gold separators, then the title lands
  over them and the panels push out.
- Keep each version: rename the previous output `… vN.mp4` before rebuilding.

## Motion-design kit in numpy/cv2 (Christmas story, v0.20)

- Fix the cut times first (music with a round tempo: 180 BPM = 3 beats per second, cuts on whole seconds),
  then restyle freely: sound tracks made for those cuts keep fitting. Cut clips with 0.3 s of tail for the transitions.
- **Knockout chapter card**: coloured striped card slides up 0.2 s before the cut, the giant number is a hole
  on the new shot, then the camera dives through it. Zoom towards the distance-transform maximum of the
  glyph (always inside the ink), scale ~1500 px / its radius, so the card surely leaves the screen.
- Letters as separate sprites (gradient, dark edge, glow, snow on the top edges of the mask): drop with
  bounce, hop on alternate beats. No motion on frame 0, which is the story's preview, and the character in it.
- Transitions, one per cut, never the same twice in a row: whip pan (concat + box blur), zoom punch with RGB
  split, diagonal split with gold seams, star iris, snow wave. 0.28 s each.
- Impacts read from the clip (jump of the mean brightness over 4 frames) drive shake, zoom and RGB split.
- Render in chunks of 1 s with 8 processes (cv2.setNumThreads(1)), join, encode once: 24 s of 1080x1920@60 in
  about a minute; re-render only the changed chunks.
- NVIDIA recordings have one audio track (game sound, game music, microphone): before recording set the game's
  music to 0 and the microphone off, or the added song clashes and can't be cleanly separated afterwards.
- Free music that is easy to clear: incompetech.com (Kevin MacLeod, CC BY 4.0: put the credit line in the caption).

## Vertical 9:16 reframing

- Centre slice of a 16:10 source drops corner HUDs/debug counters for free.
- Subject small or off-centre: per shot, find the character's x/y on ~4 frames, eased crop pan that
  follows it, zoom 1.25-1.35x max from a 2560-wide source (still sharp). Top-of-frame subjects can't be
  lowered past the source edge: pick another in-point.
- Dark clips: lift brightness per shot rather than globally.

## Delivery limits

- Instagram/Shorts reel: **≤ 59 s** and **< 50 MB**. Trim the middle (fewer montage cuts) not the title
  or the ending; fade the music over the last ~3 s. Encode libx264 two-pass ~5.5 Mbps, AAC 160k,
  yuv420p, `-movflags +faststart` (68 s → 58.5 s at 41.8 MB).
- Safe areas on 1080x1920: no key text in the top ~250 px and bottom ~300 px (app UI).

## Still cover image

- Pillow, 1080x1920: 2-3 angled panels of sharp gameplay frames with glowing seams, a dark card with
  the title, a version badge ("v0.17.1 OUT NOW"), 3 big feature lines, 2 small ones, a footer. Check it
  downscaled to 360x640 (phone) for legibility; JPG copy < 1 MB.

## Check the paid voice/music service first

One tiny call before planning on it: a failed subscription payment blocks everything (HTTP 401
`payment_issue`). Fallback: reuse a track generated earlier and make the video read without a voice, with
the voice as an optional input of the build script.

## Token economy

One agent does the whole edit with terse reports; verify with ~6 downscaled frames, not full renders
watched by the main thread. Re-use build.py between versions instead of rewriting.

## The game's own music, clean (OpenGOAL / 989snd games)

- A recording has steps and hits baked into the music. For a clean tune render the `.MUS` bank offline with
  the engine's own synth: a ~40-line C++ main linked with the engine's `sound` library that closes the audio
  device, loads the bank, plays sound 0 and calls `Player::Tick` by hand into a file (100 s in seconds).
  `Tick` is private: reach it with an explicit template instantiation on `&Player::Tick`; `#define private
  public` fails to link on MSVC-ABI (access is part of the mangled name). Run it with the build's `bin` on
  PATH (fmt.dll, common.dll).
- Play at the game's own volume (0x400): the synth's volume is not linear, a lower one changes the balance of
  the instruments (only the bass is left). Turn it down afterwards.
- Never two musics at once: one tune, the shots' isolated hits on top, and for the finale fade the tune out on
  the event and let the recording's own fanfare play in sync.
- Choose the start in the tune by scoring its accents at the cut times, and require a loud first 0.8 s.
- Measure the true peak on the final AAC, not on the WAV: AAC can overshoot the limiter by 2-3 dB.
