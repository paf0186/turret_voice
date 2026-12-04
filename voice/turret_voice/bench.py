"""Score engines on recorded clips: accuracy, false triggers, latency, CPU.

Clips live in <data>/<command>/*.wav (one spoken command each) and
<data>/_noise/*.wav (speech or sounds that should trigger nothing).
Each clip is streamed through the full pipeline (VAD gate + engine) in
32 ms chunks, exactly as the live listener would see it.

Latency is measured from the end of speech (found by energy, independently
of the VAD) to the moment a command is emitted, including processing time.
Negative means the command fired before the speaker had finished, which
happens when a streaming engine recognizes the word mid-utterance.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from .audio import read_wav, speech_bounds
from .commands import CommandTable
from .engines import SR, build_engine
from .paths import RECORDINGS, RESULTS
from .pipeline import CHUNK, Pipeline

NOISE = "_noise"


@dataclass
class ClipResult:
    clip: str
    expected: str | None
    got: list[str]
    early: list[bool]
    latency_ms: float | None   # first hit, relative to end of speech
    outcome: str               # correct, wrong, missed, extra, false_trigger, quiet


@dataclass
class EngineResult:
    engine: str
    load_s: float
    audio_s: float = 0.0
    compute_s: float = 0.0
    clips: list[ClipResult] = field(default_factory=list)

    def count(self, outcome: str) -> int:
        return sum(c.outcome == outcome for c in self.clips)


def run_clip(pipe: Pipeline, path: Path, expected: str | None) -> tuple[ClipResult, float]:
    audio = read_wav(path)
    bounds = speech_bounds(audio)
    pipe.reset()
    hits = []  # (time_s, Hit)
    compute = 0.0
    n_chunks = -(-len(audio) // CHUNK)
    audio = np.pad(audio, (0, n_chunks * CHUNK - len(audio)))
    for k in range(n_chunks):
        t0 = time.perf_counter()
        got = pipe.process(audio[k * CHUNK:(k + 1) * CHUNK])
        dt = time.perf_counter() - t0
        compute += dt
        # The chunk is available once it has been fully captured, then takes dt to process.
        hits += [((k + 1) * CHUNK / SR + dt, h) for h in got]
    t0 = time.perf_counter()
    got = pipe.flush()
    dt = time.perf_counter() - t0
    compute += dt
    hits += [(len(audio) / SR + dt, h) for h in got]

    cmds = [h.command for _, h in hits]
    latency = None
    if hits and bounds:
        latency = (hits[0][0] - bounds[1]) * 1000
    if expected is None:
        outcome = "false_trigger" if hits else "quiet"
    elif not hits:
        outcome = "missed"
    elif cmds[0] != expected:
        outcome = "wrong"
    elif len(cmds) > 1:
        outcome = "extra"
    else:
        outcome = "correct"
    res = ClipResult(str(path), expected, cmds, [h.early for _, h in hits], latency, outcome)
    return res, compute


def find_clips(data: Path) -> list[tuple[Path, str | None]]:
    clips = []
    for d in sorted(p for p in data.iterdir() if p.is_dir()):
        for f in sorted(d.glob("*.wav")):
            clips.append((f, None if d.name == NOISE else d.name))
    return clips


def pct(xs, q):
    return f"{np.percentile(xs, q):6.0f}" if xs else "     -"


def summarize(results: list[EngineResult], noise_s: float) -> None:
    print()
    print(f"{'engine':28} {'correct':>9} {'wrong':>5} {'missed':>6} {'extra':>5} "
          f"{'false/min':>9} {'lat p50':>7} {'p90':>6} {'early':>5} {'CPU%':>5} {'load':>5}")
    for r in results:
        cmd = [c for c in r.clips if c.expected]
        ok = [c for c in cmd if c.outcome in ("correct", "extra")]
        lat = [c.latency_ms for c in ok if c.latency_ms is not None]
        early = sum(c.early[0] for c in ok) / len(ok) * 100 if ok else 0
        fpm = r.count("false_trigger") / (noise_s / 60) if noise_s else float("nan")
        print(f"{r.engine:28} {r.count('correct'):>4}/{len(cmd):<4} {r.count('wrong'):>5} "
              f"{r.count('missed'):>6} {r.count('extra'):>5} {fpm:>9.1f} {pct(lat, 50)}ms"
              f" {pct(lat, 90)} {early:>4.0f}% {r.compute_s / r.audio_s * 100:>5.1f}"
              f" {r.load_s:>4.1f}s")
    print("\nlatency: end of speech -> command emitted (negative = fired before you finished)")
    print("CPU%: processing time as a share of audio time, one core")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("engines", nargs="*", help="engine specs (default: sherpa vosk, plus rhino if PV_ACCESS_KEY is set)")
    ap.add_argument("--data", type=Path, default=RECORDINGS / "mine")
    ap.add_argument("--vad-threshold", type=float, default=0.3)
    ap.add_argument("--vad-min-speech", type=float, default=0.05)
    ap.add_argument("--vad-min-silence", type=float, default=0.15)
    ap.add_argument("--end-hold", type=float, default=0.15,
                    help="seconds of quiet after a command word before acting (fast path)")
    ap.add_argument("--end-drop-db", type=float, default=18.0, help="0 disables the fast path")
    ap.add_argument("-v", "--verbose", action="store_true", help="list every clip that wasn't correct")
    args = ap.parse_args()

    specs = args.engines or ["sherpa", "vosk"] + (["rhino"] if os.environ.get("PV_ACCESS_KEY") else [])
    clips = find_clips(args.data)
    if not clips:
        raise SystemExit(f"no clips under {args.data}; record some with tv-record (or tv-synth)")
    noise_s = sum(len(read_wav(p)) / SR for p, e in clips if e is None)
    print(f"{len(clips)} clips from {args.data} ({noise_s:.0f}s of noise)")

    table = CommandTable.load()
    results = []
    for spec in specs:
        t0 = time.perf_counter()
        pipe = Pipeline(build_engine(spec, table), threshold=args.vad_threshold,
                        min_speech=args.vad_min_speech, min_silence=args.vad_min_silence,
                        end_hold=args.end_hold, end_drop_db=args.end_drop_db)
        r = EngineResult(spec, time.perf_counter() - t0)
        for path, expected in clips:
            res, compute = run_clip(pipe, path, expected)
            r.clips.append(res)
            r.compute_s += compute
            r.audio_s += len(read_wav(path)) / SR
            if args.verbose and res.outcome not in ("correct", "quiet"):
                lat = f"{res.latency_ms:.0f}ms" if res.latency_ms is not None else ""
                print(f"  {spec}: {res.outcome:13} {Path(res.clip).relative_to(args.data)} -> {res.got} {lat}")
        results.append(r)

    summarize(results, noise_s)
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.data.name}.json"
    out.write_text(json.dumps([asdict(r) for r in results], indent=1, ensure_ascii=False))
    print(f"details: {out}")


if __name__ == "__main__":
    main()
