"""WAV files, the microphone, and finding where speech is in a clip."""

from __future__ import annotations

import queue
import wave
from pathlib import Path

import numpy as np

from .engines import SR


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        if w.getframerate() != SR or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{path}: need 16 kHz mono 16-bit WAV")
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return pcm.astype(np.float32) / 32768


def write_wav(path: Path, samples: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def speech_bounds(samples: np.ndarray, frame: float = 0.01) -> tuple[float, float] | None:
    """(start, end) of speech in seconds, by energy. Independent of the VAD
    used in the pipeline, so latency is measured against something neutral."""
    n = int(frame * SR)
    frames = samples[: len(samples) // n * n].reshape(-1, n)
    db = 10 * np.log10(np.mean(frames**2, axis=1) + 1e-10)
    floor, peak = np.percentile(db, 10), db.max()
    if peak - floor < 15:
        return None  # nothing clearly louder than the background
    loud = np.nonzero(db > max(floor + 12, peak - 35))[0]
    return loud[0] * frame, (loud[-1] + 1) * frame


class Mic:
    """Microphone as a stream of fixed-size float32 chunks."""

    def __init__(self, chunk: int, device=None):
        import sounddevice as sd

        self.q: queue.Queue[np.ndarray] = queue.Queue()
        # latency="low": the default buffers more audio before handing it over.
        self.stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=chunk,
                                     device=device, latency="low", callback=self._cb)

    def _cb(self, data, frames, time, status):
        self.q.put(data[:, 0].copy())

    def __enter__(self):
        self.stream.start()
        return self

    def __exit__(self, *exc):
        self.stream.stop()
        self.stream.close()

    def drain(self) -> None:
        while not self.q.empty():
            self.q.get_nowait()

    def read(self, timeout: float = 0.1) -> np.ndarray | None:
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None
