"""Speech recognition engines behind one interface.

An Engine holds one recognizer per language, all fed the same audio. Each
recognizer reports the commands it has heard so far in the current stretch
of speech; a Tracker merges them so each command is emitted once.

Engine specs (used by tv-bench and tv-listen) are a name plus options:
    sherpa                     Kroko streaming Zipformer, hotwords on, early firing
    sherpa,hotwords=0          without hotword boosting
    sherpa,model=2023          older 2023 models (tv-fetch --extra)
    vosk                       Vosk small models restricted to the command words
    rhino                      Picovoice Rhino (needs PV_ACCESS_KEY and rhino/*.rhn)
    vosk,conf=0.8              Vosk: ignore words recognized with confidence below 0.8
    any,early=0                only act once the speaker stops (no partial results)
    any,extra=1                ignore speech with more than 1 non-command word
                               (commands are spoken on their own; sentences are chatter)
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

import numpy as np

from .commands import LANGS, CommandTable, Tracker
from .paths import MODELS, RHINO

SR = 16000


@dataclass
class Hit:
    command: str
    lang: str
    early: bool  # True: fired on a partial result, before the speaker stopped


class Recognizer:
    lang: str
    heard: str = ""  # what the last finalize() heard, for --debug
    clean: bool = False  # partial result so far is exactly a command, nothing else

    def reset(self) -> None: ...
    def accept(self, samples: np.ndarray) -> list[str] | None:
        """Feed audio; return the command sequence so far if it changed."""
    def finalize(self, strict: bool = False) -> list[str]:
        """End of speech: return the final command sequence, then reset.
        strict: accept only a result that is commands and nothing else."""


class TextRecognizer(Recognizer):
    """A recognizer that produces text, which the command table parses."""

    def __init__(self, table: CommandTable, lang: str, max_extra: int = 1):
        self.table = table
        self.lang = lang
        self.max_extra = max_extra
        self._last = ""

    def _feed(self, samples: np.ndarray) -> None: ...
    def _partial(self) -> str: ...
    def _final(self) -> str: ...
    def _restart(self) -> None: ...

    def reset(self) -> None:
        self._restart()
        self._last = ""
        self.clean = False

    def accept(self, samples):
        self._feed(samples)
        text = self._partial()
        if text == self._last:
            return None
        self._last = text
        seq, extra = self.table.match(text, final=False)
        self.clean = bool(seq) and extra == 0
        return seq if extra <= self.max_extra else []

    def finalize(self, strict=False):
        text = self._final()
        seq_all, extra = self.table.match(text, final=True)
        seq = seq_all if extra <= (0 if strict else self.max_extra) else []
        why = f"  (dropped: {extra} non-command words)" if seq_all and not seq else ""
        self.heard = f"{self._debug_text(text)!r} -> {seq}{why}"
        self.reset()
        return seq

    def _debug_text(self, text: str) -> str:
        return text

    def _commands(self, text: str, final: bool) -> list[str]:
        seq, extra = self.table.match(text, final)
        return seq if extra <= self.max_extra else []


# --- sherpa-onnx -----------------------------------------------------------

SHERPA_MODELS = {
    "kroko": "sherpa-onnx-streaming-zipformer-{lang}-kroko-2025-08-06",
    "2023": {"en": "sherpa-onnx-streaming-zipformer-en-2023-06-26",
             "fr": "sherpa-onnx-streaming-zipformer-fr-2023-04-14"},
}


def _sherpa_dir(model: str, lang: str):
    name = SHERPA_MODELS[model]
    name = name[lang] if isinstance(name, dict) else name.format(lang=lang)
    d = MODELS / name
    if not d.exists():
        raise SystemExit(f"missing {d}; run tv-fetch" + (" --extra" if model != "kroko" else ""))
    return d


def _pick(d, stem: str) -> str:
    """Model file: the full-precision one if present, else the int8 one."""
    files = sorted(d.glob(f"{stem}*.onnx"))
    full = [f for f in files if ".int8." not in f.name]
    return str((full or files)[0])


def _bpe_vocab(d) -> str:
    """Hotwords need a sentencepiece vocab to tokenize phrases. Some models
    ship only tokens.txt; for a BPE model, score = -id reproduces it."""
    vocab = d / "bpe.vocab"
    if not vocab.exists():
        with open(d / "tokens.txt") as f, open(vocab, "w") as out:
            for line in f:
                piece, idx = line.rstrip("\n").rsplit(" ", 1)
                out.write(f"{piece}\t{-int(idx)}\n")
    return str(vocab)


class SherpaRecognizer(TextRecognizer):
    TAIL = np.zeros(int(0.66 * SR), dtype=np.float32)  # flushes the last chunk

    def __init__(self, table, lang, model="kroko", hotwords=True, hotwords_score=2.0,
                 threads=1, max_extra=1):
        super().__init__(table, lang, max_extra)
        import sherpa_onnx

        d = _sherpa_dir(model, lang)
        kw = {}
        if hotwords:
            hw = d / f"hotwords.{lang}.txt"
            hw.write_text("\n".join(p.text for p in table.phrases) + "\n")
            kw = dict(decoding_method="modified_beam_search", hotwords_file=str(hw),
                      hotwords_score=hotwords_score, modeling_unit="bpe", bpe_vocab=_bpe_vocab(d))
        self.rec = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(d / "tokens.txt"), encoder=_pick(d, "encoder"),
            decoder=_pick(d, "decoder"), joiner=_pick(d, "joiner"),
            num_threads=threads, sample_rate=SR, **kw)
        self.stream = self.rec.create_stream()

    def _decode(self):
        while self.rec.is_ready(self.stream):
            self.rec.decode_stream(self.stream)

    def _feed(self, samples):
        self.stream.accept_waveform(SR, samples)
        self._decode()

    def _partial(self):
        return self.rec.get_result(self.stream)

    def _final(self):
        self.stream.accept_waveform(SR, self.TAIL)
        self.stream.input_finished()
        self._decode()
        return self.rec.get_result(self.stream)

    def _restart(self):
        self.stream = self.rec.create_stream()


# --- Vosk ------------------------------------------------------------------

VOSK_MODELS = {"en": "vosk-model-small-en-us-0.15", "fr": "vosk-model-small-fr-0.22"}


class VoskRecognizer(TextRecognizer):
    def __init__(self, table, lang, min_conf=0.0, max_extra=1):
        super().__init__(table, lang, max_extra)
        import vosk

        self.min_conf = min_conf
        vosk.SetLogLevel(-1)
        d = MODELS / VOSK_MODELS[lang]
        if not d.exists():
            raise SystemExit(f"missing {d}; run tv-fetch")
        self.model = vosk.Model(str(d))
        # Restricting to the phrases (plus [unk] for anything else) is what
        # makes Vosk accurate here and lets it reject non-commands.
        self.grammar = json.dumps([p.text for p in table.phrases] + ["[unk]"], ensure_ascii=False)
        self._vosk = vosk
        self._restart()

    def _restart(self):
        self.rec = self._vosk.KaldiRecognizer(self.model, SR, self.grammar)
        self.rec.SetWords(True)
        self.done: list[str] = []
        self.part = ""
        self.raw: list[str] = []  # words with confidences, for --debug

    def _feed(self, samples):
        pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes()
        if self.rec.AcceptWaveform(pcm):
            self.done.append(self._confident(self.rec.Result()))
            self.part = ""
        else:
            self.part = json.loads(self.rec.PartialResult())["partial"]

    def _partial(self):
        return " ".join(self.done + [self.part])

    def _final(self):
        self.done.append(self._confident(self.rec.FinalResult()))
        return " ".join(self.done)

    def _debug_text(self, text):
        return " ".join(self.raw) or "(nothing)"

    def _confident(self, result: str) -> str:
        """Final text, with low-confidence words replaced by [unk]."""
        words = json.loads(result).get("result", [])
        self.raw += [f"{w['word']}({w['conf']:.2f})" for w in words]
        return " ".join(w["word"] if w["conf"] >= self.min_conf else "[unk]" for w in words)


# --- Picovoice Rhino -------------------------------------------------------

class RhinoRecognizer(Recognizer):
    """Speech-to-intent: Rhino matches the command list itself, so no text."""

    def __init__(self, table, lang, sensitivity=0.5):
        import pvrhino

        self.lang = lang
        key = os.environ.get("PV_ACCESS_KEY")
        if not key:
            raise SystemExit("rhino: set PV_ACCESS_KEY (from console.picovoice.ai)")
        ctx = sorted(RHINO.glob(f"turret_{lang}*.rhn"))
        if not ctx:
            raise SystemExit(f"rhino: no {RHINO}/turret_{lang}*.rhn; see README")
        model = MODELS / "rhino_params_fr.pv" if lang == "fr" else None
        self.rh = pvrhino.create(
            access_key=key, context_path=str(ctx[0]),
            model_path=str(model) if model else None, sensitivity=sensitivity,
            endpoint_duration_sec=0.5, require_endpoint=False)
        self.n = self.rh.frame_length
        self.reset()

    def reset(self):
        self.rh.reset()
        self.buf = np.zeros(0, dtype=np.int16)
        self.seq: list[str] = []

    def _process(self, pcm: np.ndarray) -> bool:
        self.buf = np.concatenate([self.buf, pcm])
        changed = False
        while len(self.buf) >= self.n:
            frame, self.buf = self.buf[: self.n], self.buf[self.n:]
            if self.rh.process(frame.tolist()):
                inf = self.rh.get_inference()
                if inf.is_understood:
                    self.seq.append(inf.intent)
                    changed = True
                self.rh.reset()
        return changed

    def accept(self, samples):
        pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
        return list(self.seq) if self._process(pcm) else None

    def finalize(self, strict=False):
        # Push silence so Rhino reaches its endpoint for any unfinished phrase.
        self._process(np.zeros(int(0.6 * SR), dtype=np.int16))
        seq = list(self.seq)
        self.heard = f"intents {seq}"
        self.reset()
        return seq


# --- Engine ----------------------------------------------------------------

class Engine:
    def __init__(self, name: str, recognizers: list[Recognizer], early: bool = True):
        self.name = name
        self.recognizers = recognizers
        self.early = early
        self.tracker = Tracker()

    def reset(self) -> None:
        for r in self.recognizers:
            r.reset()
        self.tracker.reset()

    def pending(self) -> bool:
        """Some recognizer has heard exactly a command, and nothing else, so far."""
        return any(r.clean for r in self.recognizers)

    def accept(self, samples: np.ndarray) -> list[Hit]:
        hits = []
        for r in self.recognizers:
            seq = r.accept(samples)
            if seq is not None and self.early:
                hits += [Hit(c, r.lang, True) for c in self.tracker.update(seq)]
        return hits

    def finalize(self, strict: bool = False) -> list[Hit]:
        hits = []
        for r in self.recognizers:
            hits += [Hit(c, r.lang, False) for c in self.tracker.update(r.finalize(strict))]
        self.tracker.reset()
        return hits


def _opts(spec: str) -> tuple[str, dict[str, str]]:
    name, *rest = spec.split(",")
    return name, dict(kv.split("=", 1) for kv in rest)


def build_engine(spec: str, table: CommandTable, langs=LANGS) -> Engine:
    name, o = _opts(spec)
    early = o.pop("early", "1") != "0"
    extra = int(o.get("extra", 1))
    recs: list[Recognizer] = []
    for lang in langs:
        sub = table.subset(lang)
        if name == "sherpa":
            recs.append(SherpaRecognizer(
                sub, lang, model=o.get("model", "kroko"),
                hotwords=o.get("hotwords", "1") != "0",
                hotwords_score=float(o.get("score", 2.0)), max_extra=extra))
        elif name == "vosk":
            recs.append(VoskRecognizer(sub, lang, min_conf=float(o.get("conf", 0.0)), max_extra=extra))
        elif name == "rhino":
            recs.append(RhinoRecognizer(sub, lang, sensitivity=float(o.get("sensitivity", 0.5))))
        else:
            raise SystemExit(f"unknown engine {name!r}")
    return Engine(spec, recs, early=early)
