"""Record your own test clips for tv-bench.

Command mode (default): prompts each phrase in commands.yaml in turn. Press
Enter, then say the phrase; recording stops by itself after a couple of seconds.
Clips go to recordings/mine/<command>/<lang>-<phrase>-<n>.wav. Existing
takes are kept, so you can stop and resume.

Noise mode (--noise SECONDS): records one long stretch of things that should
NOT trigger anything (talk normally, near-miss words like "fine", "light",
"tire", "bah", typing, music), split into 5-second clips under _noise/.
"""

import argparse
import time
from pathlib import Path

import numpy as np

from .audio import Mic, speech_bounds, write_wav
from .commands import CommandTable
from .engines import SR
from .paths import RECORDINGS


def capture(seconds: float) -> np.ndarray:
    chunks = []
    with Mic(1024) as mic:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            c = mic.read()
            if c is not None:
                chunks.append(c)
    return np.concatenate(chunks)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--takes", type=int, default=3, help="takes per phrase (default 3)")
    ap.add_argument("--seconds", type=float, default=2.0, help="length of each take")
    ap.add_argument("--lang", choices=["en", "fr"])
    ap.add_argument("--noise", type=float, metavar="SECONDS", help="record background/chatter instead")
    ap.add_argument("--out", type=Path, default=RECORDINGS / "mine")
    args = ap.parse_args()
    out = args.out

    if args.noise:
        input(f"Recording {args.noise:.0f}s of non-commands. Press Enter to start...")
        audio = capture(args.noise)
        n = len(list((out / "_noise").glob("*.wav")))
        step = 5 * SR
        for i in range(0, len(audio) - SR, step):
            write_wav(out / "_noise" / f"noise-{n:03d}.wav", audio[i:i + step])
            n += 1
        print(f"saved; {n} noise clips in {out / '_noise'}")
        return

    table = CommandTable.load()
    phrases = [p for p in table.phrases if not args.lang or p.lang == args.lang]
    print("For each prompt: press Enter, then speak. Type s+Enter to skip, q+Enter to quit.\n")
    for p in phrases:
        stem = f"{p.lang}-{'_'.join(p.words)}"
        for take in range(args.takes):
            path = out / p.command / f"{stem}-{take}.wav"
            while not path.exists():
                key = input(f"[{p.lang}] say «{p.text}»  ({p.command}, take {take + 1}/{args.takes}) ").strip()
                if key == "q":
                    return
                if key == "s":
                    break
                audio = capture(args.seconds)
                b = speech_bounds(audio)
                if b is None:
                    print("   didn't hear anything; again")
                elif b[0] < 0.05:
                    print("   started too early (speak after pressing Enter); again")
                elif b[1] > args.seconds - 0.25:
                    print("   cut off at the end (speak sooner, or use --seconds 3); again")
                else:
                    write_wav(path, audio)
                    print(f"   ok ({(b[1] - b[0]) * 1000:.0f} ms of speech)")
    print(f"\ndone; clips in {out}")


if __name__ == "__main__":
    main()
