"""Silero VAD gate in front of an engine.

The engine only sees audio while someone is speaking (plus a short pre-roll,
so the start of the first word isn't cut off). This saves CPU while the mic
is open, and keeps clicks, bumps and silence away from the recognizer. When
speech ends, the engine is told to finalize.
"""

from __future__ import annotations

from collections import deque

import numpy as np

from .engines import SR, Engine, Hit
from .paths import MODELS

CHUNK = 512  # samples (32 ms); Silero's window size


class Pipeline:
    def __init__(self, engine: Engine, preroll: float = 0.3, min_silence: float = 0.2,
                 threshold: float = 0.5, max_segment: float = 8.0,
                 max_command: float = 2.5):
        import sherpa_onnx

        cfg = sherpa_onnx.VadModelConfig()
        cfg.silero_vad.model = str(MODELS / "silero_vad.onnx")
        cfg.silero_vad.threshold = threshold
        cfg.silero_vad.min_silence_duration = min_silence
        cfg.silero_vad.min_speech_duration = 0.1
        cfg.silero_vad.window_size = CHUNK
        cfg.sample_rate = SR
        cfg.num_threads = 1
        self.vad = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=30)
        self.engine = engine
        self.preroll: deque[np.ndarray] = deque(maxlen=max(1, round(preroll * SR / CHUNK)))
        self.max_chunks = int(max_segment * SR / CHUNK)
        # Speech longer than this is conversation, not a command: drop what
        # it would emit at the end (anything already fired early stays fired).
        self.max_command_chunks = int(max_command * SR / CHUNK)
        self.reset()

    def reset(self) -> None:
        self.vad.reset()
        self.engine.reset()
        self.preroll.clear()
        self.active = False
        self.seg_chunks = 0

    def process(self, chunk: np.ndarray) -> list[Hit]:
        """Feed one CHUNK of float32 mono 16 kHz audio."""
        self.vad.accept_waveform(chunk)
        speaking = self.vad.is_speech_detected()
        while not self.vad.empty():  # we only use the on/off state
            self.vad.pop()

        hits: list[Hit] = []
        if not self.active:
            if speaking:
                self.active = True
                self.seg_chunks = 0
                hits = self.engine.accept(np.concatenate([*self.preroll, chunk]))
        else:
            self.seg_chunks += 1
            hits = self.engine.accept(chunk)
            if not speaking or self.seg_chunks >= self.max_chunks:
                final = self.engine.finalize()
                if self.seg_chunks <= self.max_command_chunks:
                    hits += final
                self.active = False
        self.preroll.append(chunk)
        return hits

    def flush(self) -> list[Hit]:
        """End of input (mic switched off, or end of a test clip)."""
        hits = self.engine.finalize() if self.active else []
        self.reset()
        return hits
