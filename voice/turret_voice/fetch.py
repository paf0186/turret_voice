"""Download the speech models into models/ (git-ignored)."""

import argparse
import shutil
import tarfile
import urllib.request
import zipfile
from pathlib import Path

from .paths import MODELS

SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
VOSK = "https://alphacephei.com/vosk/models/"
RHINO = "https://raw.githubusercontent.com/Picovoice/rhino/v4.1/lib/common/"

# name -> (url, kind). "file" downloads as-is; archives unpack into models/<name>.
DEFAULT = {
    "silero_vad.onnx": (SHERPA + "silero_vad.onnx", "file"),
    "sherpa-onnx-streaming-zipformer-en-kroko-2025-08-06": (
        SHERPA + "sherpa-onnx-streaming-zipformer-en-kroko-2025-08-06.tar.bz2", "tar"),
    "sherpa-onnx-streaming-zipformer-fr-kroko-2025-08-06": (
        SHERPA + "sherpa-onnx-streaming-zipformer-fr-kroko-2025-08-06.tar.bz2", "tar"),
    "vosk-model-small-en-us-0.15": (VOSK + "vosk-model-small-en-us-0.15.zip", "zip"),
    "vosk-model-small-fr-0.22": (VOSK + "vosk-model-small-fr-0.22.zip", "zip"),
    "rhino_params_fr.pv": (RHINO + "rhino_params_fr.pv", "file"),
}

# Older, larger sherpa models, for comparison only.
EXTRA = {
    "sherpa-onnx-streaming-zipformer-en-2023-06-26": (
        SHERPA + "sherpa-onnx-streaming-zipformer-en-2023-06-26.tar.bz2", "tar"),
    "sherpa-onnx-streaming-zipformer-fr-2023-04-14": (
        SHERPA + "sherpa-onnx-streaming-zipformer-fr-2023-04-14.tar.bz2", "tar"),
}


def fetch(name: str, url: str, kind: str) -> None:
    dest = MODELS / name
    if dest.exists():
        print(f"have  {name}")
        return
    MODELS.mkdir(parents=True, exist_ok=True)
    tmp = MODELS / (name + ".part")
    print(f"get   {url}")
    with urllib.request.urlopen(url) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    if kind == "file":
        tmp.rename(dest)
        return
    unpack = MODELS / (name + ".unpack")
    shutil.rmtree(unpack, ignore_errors=True)
    if kind == "zip":
        with zipfile.ZipFile(tmp) as z:
            z.extractall(unpack)
    else:
        with tarfile.open(tmp) as t:
            t.extractall(unpack, filter="data")
    # Archives contain a single top-level folder; move it into place.
    (inner,) = list(unpack.iterdir())
    inner.rename(dest)
    unpack.rmdir()
    tmp.unlink()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--extra", action="store_true", help="also fetch the older 2023 sherpa models")
    args = ap.parse_args()
    todo = dict(DEFAULT, **(EXTRA if args.extra else {}))
    for name, (url, kind) in todo.items():
        fetch(name, url, kind)


if __name__ == "__main__":
    main()
