"""Silero VAD gate in front of an engine, with a fast end-of-command check.

The engine only sees audio while someone is speaking (plus a short pre-roll,
so the start of the first word isn't cut off). This saves CPU while the mic
is open, and keeps clicks, bumps and silence away from the recognizer.

Ending a command: in a real room the VAD keeps hearing "speech" through the
echo and background noise after a word, which can add a quarter second or
more. So the engine is also finalized as soon as the loudness has dropped
well below the word's peak for a short hold time, provided what has been
heard so far is exactly a command (no other words). Anything else (the
start of "à gauche", or a sentence) waits for the VAD as before.

After a command ends that way, the echo that follows is ignored until the
level rises again (another word), so it isn't run through the recognizer.
"""

from __future__ import annotations

from collections import deque

import numpy as np

from .engines import SR, Engine, Hit
from .paths import MODELS

CHUNK = 512  # samples (32 ms); Silero's window size


def level_db(chunk: np.ndarray) -> float:
    return float(10 * np.log10(np.mean(chunk**2) + 1e-10))


class Pipeline:
    def __init__(self, engine: Engine, preroll: float = 0.3, min_silence: float = 0.15,
                 threshold: float = 0.3, min_speech: float = 0.05, max_segment: float = 8.0,
                 max_command: float = 2.5, end_drop_db: float = 18.0, end_hold: float = 0.15,
                 log=None):
        import sherpa_onnx

        cfg = sherpa_onnx.VadModelConfig()
        cfg.silero_vad.model = str(MODELS / "silero_vad.onnx")
        cfg.silero_vad.threshold = threshold
        cfg.silero_vad.min_silence_duration = min_silence
        # Low threshold and minimum length: short words like "up" are brief and
        # often quiet at laptop-mic distance. Anything that isn't really a
        # command is rejected by the recognizer anyway; it only costs CPU.
        cfg.silero_vad.min_speech_duration = min_speech
        cfg.silero_vad.window_size = CHUNK
        cfg.sample_rate = SR
        cfg.num_threads = 1
        self.vad = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=30)
        self.engine = engine
        self.log = log  # optional callable(str) for --debug
        self.preroll: deque[np.ndarray] = deque(maxlen=max(1, round(preroll * SR / CHUNK)))
        self.max_chunks = int(max_segment * SR / CHUNK)
        # Speech longer than this is conversation, not a command: drop what
        # it would emit at the end (anything already fired stays fired).
        self.max_command_chunks = int(max_command * SR / CHUNK)
        self.end_drop_db = end_drop_db  # 0 disables the fast end check
        self.end_hold = max(1, round(end_hold * SR / CHUNK))
        self.floor: float | None = None  # background level, tracked while nobody speaks
        self.n = 0                       # chunks processed
        self.last_loud = 0               # index of the last chunk that was part of a word
        self.reset()

    def reset(self) -> None:
        self.vad.reset()
        self.engine.reset()
        self.preroll.clear()
        self.active = False
        self.resting = False  # a command just ended; ignoring its echo
        self._start_span()

    def _start_span(self) -> None:
        self.span_chunks = 0  # chunks fed since the engine last finalized
        self.peak = -200.0
        self.quiet = 0

    def _finalize(self, reason: str, strict: bool = False) -> list[Hit]:
        hits = self.engine.finalize(strict)
        too_long = self.span_chunks > self.max_command_chunks
        if self.log:
            ms = self.span_chunks * CHUNK / SR * 1000
            self.log(f"[end] {reason} after {ms:.0f} ms of audio"
                     + ("  (too long for a command: dropped)" if too_long else ""))
            for r in self.engine.recognizers:
                self.log(f"      {r.lang}: {r.heard}")
        self._start_span()
        return [] if too_long else hits

    def ms_since_word(self) -> float:
        """How long ago the last loud chunk ended, for --debug timing."""
        return (self.n - self.last_loud) * CHUNK / SR * 1000

    def process(self, chunk: np.ndarray) -> list[Hit]:
        """Feed one CHUNK of float32 mono 16 kHz audio."""
        self.n += 1
        db = level_db(chunk)
        self.vad.accept_waveform(chunk)
        speaking = self.vad.is_speech_detected()
        while not self.vad.empty():  # we only use the on/off state
            self.vad.pop()

        hits: list[Hit] = []
        if not self.active:
            self.floor = db if self.floor is None else 0.95 * self.floor + 0.05 * db
            if speaking:
                self.active = True
                self._start_span()
                if self.log:
                    self.log("[vad] speech started")
                audio = np.concatenate([*self.preroll, chunk])
                self.span_chunks = len(audio) // CHUNK
                self.peak = db
                self.last_loud = self.n
                hits = self.engine.accept(audio)
        elif self.resting:
            # After a command: skip the echo until the level comes back up.
            if not speaking:
                self.active = self.resting = False
            elif db >= self.quiet_below + 6:
                self.resting = False
                self._start_span()
                if self.log:
                    self.log("[lvl] next word started")
                audio = np.concatenate([*list(self.preroll)[-3:], chunk])
                self.span_chunks = len(audio) // CHUNK
                self.peak = db
                self.last_loud = self.n
                hits = self.engine.accept(audio)
        else:
            self.span_chunks += 1
            hits = self.engine.accept(chunk)
            self.peak = max(self.peak, db)
            quiet_below = max(self.peak - self.end_drop_db, (self.floor or -200.0) + 6)
            self.quiet_below = quiet_below
            if db < quiet_below:
                self.quiet += 1
            else:
                self.quiet = 0
                self.last_loud = self.n
            if not speaking or self.span_chunks >= self.max_chunks:
                hits += self._finalize("speech ended (VAD)")
                self.active = False
            elif self.end_drop_db and self.quiet >= self.end_hold and self.engine.pending():
                hits += self._finalize("word ended (level dropped)", strict=True)
                self.resting = True
        self.preroll.append(chunk)
        return hits

    def flush(self) -> list[Hit]:
        """End of input (mic switched off, or end of a test clip)."""
        hits = self._finalize("input stopped") if self.active and not self.resting else []
        self.reset()
        return hits
