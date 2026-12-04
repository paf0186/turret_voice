"""Make test clips with macOS text-to-speech (a smoke test, not a substitute
for recording your own voice: synthetic speech is far cleaner than a room).

Writes recordings/synth/<command>/<lang>-<voice>-<phrase>.wav, plus noise
clips of non-command speech under recordings/synth/_noise/.
"""

import argparse
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from .audio import read_wav, write_wav
from .commands import CommandTable
from .engines import SR
from .paths import RECORDINGS

VOICES = {"en": ["Samantha", "Daniel"], "fr": ["Thomas", "Amélie"]}

# Everyday sentences with no commands in them, including near-misses.
NOISE = {
    "en": ["I think the coffee is getting cold", "Where did I leave my keys",
           "That was a fine idea", "Let's go out for dinner tonight",
           "The hire car is outside", "It's warmer than last week"],
    "fr": ["Je crois que le café refroidit", "Où est-ce que j'ai mis mes clés",
           "On mange quoi ce soir", "Il fait beau aujourd'hui",
           "Le chat dort sur le canapé", "Tu peux fermer la porte"],
}


def tts(text: str, voice: str) -> np.ndarray:
    with tempfile.TemporaryDirectory() as d:
        aiff, wav = Path(d) / "a.aiff", Path(d) / "a.wav"
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True)
        subprocess.run(["afconvert", "-f", "WAVE", "-d", f"LEI16@{SR}", "-c", "1",
                        str(aiff), str(wav)], check=True)
        return read_wav(wav)


def pad(x: np.ndarray, rng) -> np.ndarray:
    """0.5 s before, 1 s after, with a little background hiss."""
    out = np.concatenate([np.zeros(SR // 2), x, np.zeros(SR)]).astype(np.float32)
    return out + rng.normal(0, 0.002, len(out)).astype(np.float32)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=RECORDINGS / "synth")
    args = ap.parse_args()
    rng = np.random.default_rng(0)
    table = CommandTable.load()
    n = 0
    for p in table.phrases:
        for v in VOICES[p.lang]:
            name = f"{p.lang}-{v}-{'_'.join(p.words)}.wav"
            write_wav(args.out / p.command / name, pad(tts(p.text, v), rng))
            n += 1
    for lang, sentences in NOISE.items():
        for i, s in enumerate(sentences):
            v = VOICES[lang][i % 2]
            write_wav(args.out / "_noise" / f"{lang}-{v}-{i}.wav", pad(tts(s, v), rng))
            n += 1
    print(f"wrote {n} clips to {args.out}")


if __name__ == "__main__":
    main()
