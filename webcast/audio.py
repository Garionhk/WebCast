"""System-audio capture for the opt-in sound stream.

Captures the host's default output device via **WASAPI loopback** (whatever is
playing on the machine, including the bundled Chromium's audio) using
``pyaudiowpatch``, and hands raw PCM to any connected ``/audio`` WebSocket
subscribers. The viewer plays it with the Web Audio API.

Threading model (important — this is why it doesn't crash the frozen exe):

* WASAPI is COM-based. Opening a stream on a thread that has **not** initialized
  COM crashes PortAudio natively (a hard process kill, not a Python error). The
  server runs on an asyncio thread that is *not* COM-initialized, so **all**
  PyAudio work happens on a dedicated capture thread that calls ``CoInitializeEx``
  first. Nothing here ever touches WASAPI from the event-loop thread.
* Callback mode, never blocking reads: WASAPI loopback delivers nothing during
  silence, so a blocking ``read()`` would hang. The PortAudio callback fans each
  PCM chunk out to subscriber queues via ``loop.call_soon_threadsafe``.
* Lazy: the capture thread starts on the first ``/audio`` subscriber and stops
  when the last one leaves. Default video-only mode costs nothing.

Format handed to the client: interleaved little-endian signed 16-bit PCM
(``pcm_s16le``) at the device's native sample rate and channel count.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Callable, Optional, Set

FRAMES_PER_BUFFER = 1024
# Bound per-subscriber buffering so a slow viewer adds latency, not memory.
QUEUE_MAXSIZE = 32

Logger = Callable[[str], None]

# COINIT_MULTITHREADED — a background audio worker belongs in the MTA.
_COINIT_MULTITHREADED = 0x0


class AudioCapture:
    """WASAPI-loopback PCM source shared by all ``/audio`` subscribers."""

    def __init__(self, log: Optional[Logger] = None) -> None:
        self._log = log or (lambda _m: None)
        self.available = False
        self.sample_rate = 0
        self.channels = 0
        self._device_index: Optional[int] = None
        self._device_name = ""

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._subscribers: Set[asyncio.Queue] = set()
        # Immutable snapshot read by the audio callback WITHOUT taking the lock.
        self._snapshot: tuple = ()
        self._lock = threading.Lock()

        self._worker: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._continue_flag = 0  # pa.paContinue, captured when the stream opens

        self._detect()

    # -- detection (runs on the main/COM-initialized thread) ---------------
    def _detect(self) -> None:
        """Locate the default output device's loopback endpoint (once)."""
        try:
            import pyaudiowpatch as pa
        except Exception as exc:  # noqa: BLE001 - lib absent / non-Windows
            self._log(f"Audio: pyaudiowpatch unavailable ({exc}); sound disabled.")
            return
        p = None
        try:
            p = pa.PyAudio()
            wasapi = p.get_host_api_info_by_type(pa.paWASAPI)
            default_out = p.get_device_info_by_index(
                wasapi["defaultOutputDevice"]
            )
            chosen = None
            for dev in p.get_loopback_device_info_generator():
                if default_out["name"] in dev["name"]:
                    chosen = dev  # prefer the current default output's loopback
                    break
                if chosen is None:
                    chosen = dev  # fallback: first loopback device
            if chosen is None:
                self._log("Audio: no WASAPI loopback device found; sound disabled.")
                return
            self.sample_rate = int(chosen["defaultSampleRate"])
            self.channels = int(chosen["maxInputChannels"]) or 2
            self._device_index = int(chosen["index"])
            self._device_name = str(chosen["name"])
            self.available = True
            self._log(
                f"Audio: capture available — '{self._device_name}' "
                f"({self.sample_rate} Hz, {self.channels} ch)."
            )
        except Exception as exc:  # noqa: BLE001 - any failure => no audio
            self.available = False
            self._log(f"Audio: device detection failed ({exc}); sound disabled.")
        finally:
            _terminate(p)

    @property
    def format(self) -> dict:
        """Format descriptor sent to the client before the PCM stream."""
        return {
            "type": "format",
            "codec": "pcm_s16le",
            "sampleRate": self.sample_rate,
            "channels": self.channels,
        }

    # -- subscription ------------------------------------------------------
    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        """Register a subscriber; start the capture thread if it's the first."""
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAXSIZE)
        with self._lock:
            self._loop = loop
            self._subscribers.add(q)
            self._snapshot = tuple(self._subscribers)
            self._ensure_worker()
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        """Deregister a subscriber; stop capture when the last one leaves."""
        with self._lock:
            self._subscribers.discard(q)
            self._snapshot = tuple(self._subscribers)
            if not self._subscribers:
                self._stop_event.set()

    def stop(self) -> None:
        """Full teardown (called on shutdown)."""
        with self._lock:
            self._subscribers.clear()
            self._snapshot = ()
            self._stop_event.set()

    # -- capture thread ----------------------------------------------------
    def _ensure_worker(self) -> None:
        """Start the capture thread if not already running (called under lock)."""
        if self._worker is not None and self._worker.is_alive():
            return
        self._stop_event.clear()
        self._worker = threading.Thread(
            target=self._run, name="webcast-audio", daemon=True
        )
        self._worker.start()

    def _run(self) -> None:
        """Own the PyAudio stream for the lifetime of a capture session.

        Runs on its own thread with COM initialized so WASAPI is safe to open.
        """
        com_ok = _co_initialize()
        pa_obj = None
        stream = None
        try:
            import pyaudiowpatch as pa

            self._continue_flag = pa.paContinue
            pa_obj = pa.PyAudio()
            stream = pa_obj.open(
                format=pa.paInt16,
                channels=self.channels,
                rate=self.sample_rate,
                input=True,
                input_device_index=self._device_index,
                frames_per_buffer=FRAMES_PER_BUFFER,
                stream_callback=self._on_audio,
            )
            stream.start_stream()
            self._log("Audio: capture started.")
            # Keep the PyAudio object alive until asked to stop; the callback
            # does the actual work on PortAudio's own thread.
            while not self._stop_event.wait(0.2):
                if not stream.is_active():
                    break
        except Exception as exc:  # noqa: BLE001 - never propagate into the app
            self._log(f"Audio: capture failed to start ({exc}).")
        finally:
            try:
                if stream is not None:
                    stream.stop_stream()
                    stream.close()
            except Exception:  # noqa: BLE001
                pass
            _terminate(pa_obj)
            if com_ok:
                _co_uninitialize()
            self._log("Audio: capture stopped.")

    # -- audio thread callback (NO lock, NO raising) -----------------------
    def _on_audio(self, in_data, _frame_count, _time_info, _status):
        try:
            loop = self._loop
            if loop is not None and in_data:
                for q in self._snapshot:
                    loop.call_soon_threadsafe(self._deliver, q, in_data)
        except Exception:  # noqa: BLE001 - a raise here would crash PortAudio
            pass
        return (None, self._continue_flag)

    @staticmethod
    def _deliver(q: asyncio.Queue, data: bytes) -> None:
        """Enqueue a chunk on the event-loop thread, dropping oldest if full."""
        if q.full():
            try:
                q.get_nowait()
            except Exception:  # noqa: BLE001
                pass
        try:
            q.put_nowait(data)
        except Exception:  # noqa: BLE001
            pass


# --- module helpers --------------------------------------------------------
def _terminate(pa_obj) -> None:
    if pa_obj is not None:
        try:
            pa_obj.terminate()
        except Exception:  # noqa: BLE001
            pass


def _co_initialize() -> bool:
    """Initialize COM (MTA) on the current thread; return True on success."""
    try:
        import ctypes

        # S_OK (0) or S_FALSE (1) both mean COM is usable on this thread.
        hr = ctypes.windll.ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
        return hr in (0, 1)
    except Exception:  # noqa: BLE001 - non-Windows / no ole32
        return False


def _co_uninitialize() -> None:
    try:
        import ctypes

        ctypes.windll.ole32.CoUninitialize()
    except Exception:  # noqa: BLE001
        pass
