"""The bilingual command table, and turning recognized text into commands."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import yaml

from .paths import COMMANDS

LANGS = ("en", "fr")


def normalize(text: str) -> tuple[str, ...]:
    """Lowercase, strip accents and punctuation, split into words."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return tuple(re.findall(r"[a-z0-9]+", text))


@dataclass(frozen=True)
class Phrase:
    command: str
    lang: str
    text: str                 # as written in commands.yaml (with accents)
    words: tuple[str, ...]    # normalized


class CommandTable:
    def __init__(self, phrases: list[Phrase]):
        self.phrases = phrases
        self.commands = sorted({p.command for p in phrases})
        self._by_words: dict[tuple[str, ...], Phrase] = {}
        for p in phrases:
            other = self._by_words.get(p.words)
            if other and other.command != p.command:
                raise ValueError(f"'{p.text}' maps to both {other.command} and {p.command}")
            self._by_words.setdefault(p.words, p)
        self._max_len = max(len(p.words) for p in phrases)
        # Phrases that another, longer phrase starts with: wait for the end of speech.
        self.ambiguous = {
            p.words for p in phrases
            for q in phrases
            if len(q.words) > len(p.words) and q.words[: len(p.words)] == p.words
        }

    @classmethod
    def load(cls, path: Path = COMMANDS) -> "CommandTable":
        data = yaml.safe_load(path.read_text())
        phrases = [
            Phrase(cmd, lang, text, normalize(text))
            for cmd, by_lang in data["commands"].items()
            for lang, texts in by_lang.items()
            for text in texts
        ]
        return cls(phrases)

    def subset(self, lang: str) -> "CommandTable":
        """Only one language's phrases: each recognizer matches its own language."""
        return CommandTable([p for p in self.phrases if p.lang == lang])

    def warnings(self) -> list[str]:
        return [f"'{' '.join(w)}' is the start of a longer phrase, so it waits for the "
                f"speaker to stop (slower)" for w in sorted(self.ambiguous)]

    def parse(self, text: str, final: bool) -> list[str]:
        return self.match(text, final)[0]

    def match(self, text: str, final: bool) -> tuple[list[str], int]:
        """Commands found in text, in order, matching the longest phrase
        first, plus how many words weren't part of any phrase.

        When final is False (a partial result while the speaker may still be
        talking), a match at the very end that a longer phrase could still
        extend is held back.
        """
        words = normalize(text)
        out: list[str] = []
        extra = 0
        i = 0
        while i < len(words):
            for n in range(min(self._max_len, len(words) - i), 0, -1):
                key = words[i : i + n]
                phrase = self._by_words.get(key)
                if phrase is None:
                    continue
                at_end = i + n == len(words)
                if not final and at_end and key in self.ambiguous:
                    return out, extra
                out.append(phrase.command)
                i += n
                break
            else:
                extra += 1
                i += 1
        return out, extra


class Tracker:
    """Merges the command sequences heard by several recognizers (one per
    language) during one stretch of speech, so each spoken command is
    emitted once even when both languages hear it."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.emitted: list[str] = []

    def update(self, seq: list[str]) -> list[str]:
        new = seq[len(self.emitted):]
        self.emitted.extend(new)
        return new
