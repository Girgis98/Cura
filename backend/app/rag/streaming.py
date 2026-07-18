"""Safe incremental extraction for structured, citation-bound model output.

The generation protocol remains JSON so the backend can validate the complete
answer.  This module permits low-latency presentation without releasing raw
provider JSON or an uncited partial claim: only complete answer sentences that
end in source IDs already present in the prompt can be released.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_ANSWER_START = re.compile(r'"answer"\s*:\s*"')
_INLINE_SOURCE = re.compile(r"\[(S[1-9][0-9]*)\]")
_CITATION_BOUND_SENTENCE = re.compile(r"(?:\s*\[S[1-9][0-9]*\])+\s*[.!?]\s*$")


class IncrementalAnswerExtractor:
    """Extract the JSON ``answer`` string without accepting arbitrary JSON.

    This is intentionally not a general streaming JSON parser.  The prompt
    requires ``answer`` as the first key; until that field is found no content
    is emitted.  Escape handling makes normal JSON string content safe to pass
    to the sentence gate below.
    """

    def __init__(self) -> None:
        self._prefix = ""
        self._answer_started = False
        self._answer_finished = False
        self._escaped = False
        self._unicode_digits: list[str] | None = None
        self.malformed = False

    @property
    def answer_finished(self) -> bool:
        return self._answer_finished

    def feed(self, value: str) -> str:
        if not value or self._answer_finished:
            return ""
        if not self._answer_started:
            self._prefix += value
            match = _ANSWER_START.search(self._prefix)
            if match is None:
                # Preserve enough of a possible split key while bounding memory
                # before a non-conforming provider response is rejected later.
                self._prefix = self._prefix[-128:]
                return ""
            self._answer_started = True
            remaining = self._prefix[match.end() :]
            self._prefix = ""
            return self._consume(remaining)
        return self._consume(value)

    def _consume(self, value: str) -> str:
        result: list[str] = []
        for character in value:
            if self._answer_finished:
                break
            if self._unicode_digits is not None:
                if character not in "0123456789abcdefABCDEF":
                    self.malformed = True
                    self._unicode_digits = None
                    continue
                self._unicode_digits.append(character)
                if len(self._unicode_digits) == 4:
                    result.append(chr(int("".join(self._unicode_digits), 16)))
                    self._unicode_digits = None
                continue
            if self._escaped:
                self._escaped = False
                mapping = {
                    '"': '"',
                    "\\": "\\",
                    "/": "/",
                    "b": "\b",
                    "f": "\f",
                    "n": "\n",
                    "r": "\r",
                    "t": "\t",
                }
                if character == "u":
                    self._unicode_digits = []
                elif character in mapping:
                    result.append(mapping[character])
                else:
                    self.malformed = True
                continue
            if character == "\\":
                self._escaped = True
            elif character == '"':
                self._answer_finished = True
            else:
                result.append(character)
        return "".join(result)


@dataclass
class CitationBoundedSentenceGate:
    """Hold answer text until it forms a complete known-source sentence."""

    allowed_source_ids: frozenset[str]
    _pending: str = ""
    _released: str = ""
    blocked: bool = False
    source_ids: list[str] = field(default_factory=list)

    @property
    def released_text(self) -> str:
        return self._released

    def feed(self, value: str) -> list[str]:
        if not value or self.blocked:
            return []
        self._pending += value
        released: list[str] = []
        while True:
            match = re.search(r"[.!?](?=\s|$)", self._pending)
            if match is None:
                # Never keep unbounded provider content waiting for a citation.
                if len(self._pending) > 24_000:
                    self.blocked = True
                return released
            sentence = self._pending[: match.end()]
            if not _CITATION_BOUND_SENTENCE.search(sentence):
                self.blocked = True
                return released
            ids = _INLINE_SOURCE.findall(sentence)
            if not ids or not set(ids).issubset(self.allowed_source_ids):
                self.blocked = True
                return released
            self._pending = self._pending[match.end() :]
            self._released += sentence
            for source_id in ids:
                if source_id not in self.source_ids:
                    self.source_ids.append(source_id)
            released.append(sentence)
