# WebCast — Audio streaming (opt-in)

Design + implementation notes for adding **sound** to WebCast as an opt-in
addition that leaves the existing video pipeline untouched.

> Status: **implemented.** This document describes what was built.

---

## 1. Goal & the chosen approach

WebCast streamed **video only** — CDP `Page.startScreencast` JPEG frames over the
`/stream` WebSocket, drawn to a `<canvas>`. There was no audio anywhere.

We evaluated three architectures (see §6). The one built is the **simplest that
reliably delivers sound**:

- **Video is unchanged.** Default mode is exactly today's JPEG→canvas path.
- **Audio is a separate `/audio` WebSocket** carrying raw PCM.
- **The browser plays it with the Web Audio API** — works in every browser, no
  MSE, no WebCodecs, no codecs to negotiate.
- **One new dependency:** `pyaudiowpatch` (WASAPI loopback). **No ffmpeg**, no
  bundled binaries, nothing meaningful added to the exe size.
- **Client toggle** (🔊 button); default off.

Trade-off accepted: audio and video are independent streams, so A/V sync is
**loose** — right for "watch a video / listen to music remotely," not for tight
lip-sync. Good enough for the goal, and dramatically less code and risk.

It goes through the Cloudflare quick tunnel with no special handling: it's a
plain WebSocket. (The earlier failed attempt almost certainly used WebRTC, which
can't traverse an HTTP-only `cloudflared` tunnel — no UDP/STUN path. This design
avoids WebRTC entirely.)

---

## 2. Architecture

```
        ┌──────── Host machine ────────┐
 Chrome audio ─┐                        │
 (+ any other  │                        │
  app audio)   ▼                        │
   WASAPI loopback (pyaudiowpatch)      │
   default output device               │
        │ PCM s16le (callback mode)     │
        ▼                               │
   AudioCapture  ──►  /audio WebSocket ─┼──►  Viewer: Web Audio API
   (lazy, shared)     (binary PCM)      │     (🔊 toggle, jitter buffer)
                                        │
   BrowserManager ─►  /stream WebSocket ┼──►  Viewer: <canvas>  (unchanged)
   (JPEG frames)      (JSON frames)     │
        └───────────────────────────────┘
```

The screencast is untouched; audio is a parallel channel the viewer opens on
demand.

---

## 3. What each piece does

### `webcast/audio.py` — `AudioCapture`
- Detects the **default output device's loopback** endpoint once at startup via
  `pyaudiowpatch`. If the library is missing or no device exists, `available` is
  `False` and the feature silently disables.
- **Callback mode only** (never blocking reads): WASAPI loopback delivers nothing
  during silence, so a blocking read would hang the server. The PortAudio
  callback fans each PCM chunk out to subscriber `asyncio.Queue`s via
  `loop.call_soon_threadsafe`.
- **Lazy:** capture starts on the first `/audio` subscriber and stops when the
  last leaves — default video-only mode costs nothing.
- **Deadlock-safe:** the audio callback reads an immutable subscriber snapshot
  tuple and never takes the lock (stream teardown waits for the callback, so a
  lock there could deadlock). Bounded per-subscriber queues drop the oldest chunk
  when full, so a slow viewer adds latency, not memory.
- Format handed to the client: `pcm_s16le`, native sample rate, native channels.

### `webcast/server.py` — `/audio` route + capability flag
- `AppContext` gains an optional `audio: AudioCapture`.
- `GET /` passes `audio_available` ("1"/"0") into `viewer.html`.
- `WS /audio`: same signed-cookie auth as `/stream`; refuses with close code
  `4404` if audio isn't available; sends the format JSON, then streams PCM as
  **binary** frames; unsubscribes cleanly on disconnect. It is *independent* of
  the single-viewer video lock — a secondary channel the same viewer opens.

### `webcast/main.py`
- The controller constructs `AudioCapture()` (detection happens here), passes it
  into `AppContext`, and calls `audio.stop()` during shutdown.

### `webcast/templates/viewer.html`
- Canvas path unchanged. Adds a `🔊` button (hidden unless `audio_available`).
- Clicking it (the required **user gesture** for audio autoplay) opens `/audio`,
  creates/resumes an `AudioContext`, and schedules each PCM chunk on the audio
  clock with a ~120 ms jitter buffer, re-priming on underrun. Toggling off closes
  the socket.

### i18n / deps / build
- `i18n.py`: `sound_enable` / `sound_disable` (en + zh-Hant).
- `requirements.txt`: `PyAudioWPatch` (Windows only).
- `build/webcast.spec`: `pyaudiowpatch` added to `hiddenimports`. **No binary
  bundling needed** (pure pip dependency).

---

## 4. Capability gating (why it can't get "stuck connecting")

The viewer only shows the 🔊 toggle when the server reports `audio_available`,
which is true only if `pyaudiowpatch` imported **and** a loopback device was
found. If audio isn't possible, the toggle never appears and `/audio` refuses
cleanly — so a missing/broken audio stack can never leave the viewer hanging (the
failure mode of the earlier WebRTC attempt).

---

## 5. Testing

- Unit/route checks (done): capture detection reports available; `/audio` rejects
  without a cookie and delivers the PCM format handshake with a valid one;
  `viewer.html` renders in both languages with no leftover placeholders and the
  button hidden by default.
- **Requires a real desktop to fully verify hearing audio:** WASAPI loopback only
  emits bytes while something is playing, so end-to-end "I can hear it" must be
  checked on the host with Chrome actually playing sound. Steps: run
  `python -m webcast.main`, open the tunnel URL, navigate to a page with audio,
  click 🔊.

---

## 6. Alternatives considered (and why not)

| Option | Why not (for now) |
|---|---|
| **B. True muxed A/V via MSE + ffmpeg** (H.264/AAC fragmented MP4 over one WS) | Tight sync, but the most code and most failure modes: bundle ~40–80 MB ffmpeg, two Windows named pipes, MSE buffer management, re-encode the JPEG video. Deferred. |
| **C. Single interleaved JPEG+PCM stream, JS-synced** | Better sync than the chosen design without ffmpeg, but needs a custom timestamped player. Deferred. |
| **WebRTC** | Cannot traverse the HTTP-only Cloudflare quick tunnel (no UDP/STUN). Ruled out. |

If tight A/V sync is later required, **B** is the upgrade path; this PCM channel
can stay as a low-dependency fallback.

---

## 7. Out of scope

- Per-process (Chrome-only) audio isolation — captures whole-system output.
- Opus/other codecs (raw PCM only; ~1.5 Mbps at 48 kHz stereo).
- Mic / viewer→host audio (host→viewer only).
- Multi-viewer fan-out.
