"""Live voice control: press SPACE to start listening, SPACE again to stop,
q to quit. Recognized commands are printed and published to MQTT."""

from __future__ import annotations

import argparse
import queue
import sys
import termios
import threading
import time
import tty

from .audio import Mic
from .commands import CommandTable
from .engines import build_engine
from .pipeline import CHUNK, Pipeline

DEFAULT_ENGINE = "vosk,early=0,conf=0.7"  # best on the synthetic test so far; re-check with your voice


def keys(q: queue.Queue[str]) -> None:
    while True:
        ch = sys.stdin.read(1)
        q.put(ch)
        if ch in ("q", ""):
            return


def connect_mqtt(host: str, port: int):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="turret-voice")
    client.on_connect = lambda c, u, f, rc, p: print(f"\r[mqtt] connected to {host}:{port}" if rc == 0 else f"\r[mqtt] refused: {rc}")
    client.on_disconnect = lambda c, u, f, rc, p: print("\r[mqtt] disconnected; retrying")
    client.connect_async(host, port)
    client.loop_start()
    return client


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--engine", default=DEFAULT_ENGINE, help=f"engine spec (default {DEFAULT_ENGINE})")
    ap.add_argument("--host", default="localhost", help="MQTT broker")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--topic", default="robots/turret/cmd")
    ap.add_argument("--no-mqtt", action="store_true", help="just print commands")
    ap.add_argument("--device", help="input device name or number (see: python -m sounddevice)")
    ap.add_argument("--vad-threshold", type=float, default=0.3,
                    help="speech probability that opens the gate (lower = more sensitive)")
    ap.add_argument("--vad-min-speech", type=float, default=0.05, help="seconds of speech needed")
    ap.add_argument("--vad-min-silence", type=float, default=0.15,
                    help="seconds of silence that end a command (lower = faster, but may split phrases)")
    ap.add_argument("--end-hold", type=float, default=0.15,
                    help="seconds of quiet after a lone command word before acting")
    ap.add_argument("--debug", action="store_true",
                    help="show when speech starts/ends and what each recognizer heard")
    args = ap.parse_args()

    table = CommandTable.load()
    for w in table.warnings():
        print("note:", w)
    print(f"loading {args.engine} ...")
    pipe = Pipeline(build_engine(args.engine, table),
                    threshold=args.vad_threshold, min_speech=args.vad_min_speech,
                    min_silence=args.vad_min_silence, end_hold=args.end_hold,
                    log=(lambda s: print(f"  {s}")) if args.debug else None)
    mqtt = None if args.no_mqtt else connect_mqtt(args.host, args.port)

    kq: queue.Queue[str] = queue.Queue()
    old = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin.fileno())
    threading.Thread(target=keys, args=(kq,), daemon=True).start()
    print("SPACE: start/stop listening   q: quit\n")

    mic = None
    try:
        while True:
            try:
                k = kq.get_nowait()
            except queue.Empty:
                k = None
            if k in ("q", ""):
                break
            if k == " ":
                if mic is None:
                    pipe.reset()
                    mic = Mic(CHUNK, args.device).__enter__()
                    print("● listening")
                    if args.debug:
                        print(f"  [mic] input buffering {mic.stream.latency * 1000:.0f} ms")
                else:
                    mic.__exit__(None, None, None)
                    mic = None
                    pipe.flush()  # drop anything half-heard
                    print("○ stopped")
            if mic is None:
                time.sleep(0.05)
                continue
            chunk = mic.read()
            if chunk is None:
                continue
            for h in pipe.process(chunk):
                sent = ""
                if mqtt is not None:
                    sent = "-> mqtt" if mqtt.is_connected() else "(mqtt not connected, not sent)"
                    if mqtt.is_connected():
                        mqtt.publish(args.topic, h.command)
                timing = f"  ~{pipe.ms_since_word():.0f} ms after the word" if args.debug else ""
                print(f"  {time.strftime('%H:%M:%S')}  {h.command:6} [{h.lang}{', early' if h.early else ''}] {sent}{timing}")
    finally:
        if mic is not None:
            mic.__exit__(None, None, None)
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)
        if mqtt is not None:
            mqtt.loop_stop()


if __name__ == "__main__":
    main()
