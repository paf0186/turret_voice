# Voice control

Bilingual (English/French) voice commands for the turret. Press a key to start
listening, press it again to stop. Each recognized command is published to MQTT
(`robots/turret/cmd`), where the XIAO bridge forwards it to the Nano.

```
mic -> Silero VAD gate -> recognizer (one per language) -> command table -> MQTT
```

The commands mirror the IR remote's basic buttons (`left`, `right`, `up`, `down`,
`fire`). The phrases for each are in [commands.yaml](commands.yaml).

## Setup

Needs [uv](https://docs.astral.sh/uv/).

```
cd voice
uv sync
uv run tv-fetch          # about 260 MB of models into models/
```

## Use

```
uv run tv-listen                    # publish to the broker on localhost
uv run tv-listen --host 192.168.1.50
uv run tv-listen --no-mqtt          # just print what it hears
```

The first run asks for microphone access for your terminal app.

## Comparing engines

Three engines sit behind one interface. You pick one with a spec string:

| Spec | What it is |
|---|---|
| `vosk` | Vosk small models, restricted to the command words |
| `sherpa` | sherpa-onnx streaming Zipformer (Kroko, 2025) with hotword boosting |
| `rhino` | Picovoice Rhino speech-to-intent (see below) |

Options are added after commas, for example `vosk,early=0,conf=0.7`:

- `early=0`: act only once you stop speaking. The default acts on partial results.
- `conf=X` (Vosk): ignore words recognized with confidence below X.
- `extra=N`: ignore speech containing more than N non-command words (default 1).
- `hotwords=0`, `score=X`, `model=2023` (sherpa).
- `sensitivity=X` (Rhino).

To score them on your own voice:

```
uv run tv-record                    # each phrase 3 times
uv run tv-record --noise 60         # a minute of talk/noise that should trigger nothing
uv run tv-bench -v vosk,early=0,conf=0.7 sherpa rhino
```

The bench reports accuracy, false triggers per minute of noise, latency from the
end of speech to the command being sent, and CPU use.

`uv run tv-synth` makes a set of clips with macOS text-to-speech, which is useful
for checking that everything runs. It is no substitute for your own voice.

### Results so far (synthetic speech only)

| Engine | Correct | False triggers | Latency p50 | CPU |
|---|---|---|---|---|
| `vosk,early=0,conf=0.7` | 36/36 | 0 | 326 ms | 0.9% |
| `vosk` (acts on partials) | 24/36 (12 wrong) | 18.9/min | -39 ms | 0.9% |
| `sherpa` | 24/36 (12 missed) | 0 | 351 ms | 2.5% |

- **Vosk acting on partial results** fires before you finish, but it guesses wrong.
  Its English recognizer jumps to "up" on French words.
- **sherpa transcribes freely**, so it mishears isolated one-syllable words
  ("fire" becomes "Fa", "bas" becomes "Ben"). Hotword boosting didn't fix that.
- **Most of the ~330 ms latency is the 200 ms of silence** the VAD waits for
  before deciding you've stopped. That's the next thing to tune, on real recordings.

## Rhino setup

1. Make a free account at [console.picovoice.ai](https://console.picovoice.ai) and copy your AccessKey.
2. Run `uv run tv-rhino-yaml`, which writes `rhino/turret_en.yml` and `rhino/turret_fr.yml`.
3. In the console, create a Rhino context for each language, import the YAML, train
   it for **macOS (arm64)**, and save the `.rhn` file into `rhino/` (it's
   git-ignored). Name the files so they start with `turret_en` and `turret_fr`.
4. `export PV_ACCESS_KEY=...`, then run `uv run tv-bench rhino`.

Rhino's free tier is for non-commercial use. A `.rhn` file only works on the
platform it was trained for, so the Pi needs its own.

## Raspberry Pi notes

- Vosk has no macOS wheel newer than 0.3.44 (2022), so the Mac uses that version.
  The Pi gets the current one.
- Everything runs on the CPU. Vosk and the VAD together use about 1% of one Mac
  core; expect roughly 5–10 times that on a Pi.
