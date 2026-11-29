"""Natural-language requirement decomposition and ambiguity detection.

Given free-form natural-language software requirements, this module:

* breaks the input into smaller, atomic sentence-level requirements,
* preserves the original wording of every requirement,
* assigns unique, zero-padded identifiers (e.g. ``REQ-001``),
* flags potentially ambiguous requirements using linguistic heuristics, and
* never invents requirements that were not present in the input.

Keyword extraction helpers are also exposed here so that the AST and test
mappers can reuse the same vocabulary for matching.
"""

from __future__ import annotations

import re
from typing import Iterable, List

from .models import AtomicRequirement, REQUIREMENT_ID_PREFIX

#: Characters that terminate an atomic requirement sentence.
_SENTENCE_TERMINATORS = (".", "!", "?", ";", "\n")

#: Common function words excluded from keyword extraction.
STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "else", "elif",
    "for", "while", "of", "to", "in", "on", "by", "with", "at", "from",
    "into", "through", "during", "before", "after", "above", "below",
    "between", "out", "off", "over", "under", "again", "further", "then",
    "once", "here", "there", "when", "where", "why", "how", "all", "any",
    "both", "each", "few", "more", "most", "other", "some", "such", "no",
    "nor", "not", "only", "own", "same", "so", "than", "too", "very",
    "can", "will", "just", "should", "shall", "must", "may", "could",
    "would", "that", "this", "these", "those", "it", "its", "be", "is",
    "are", "was", "were", "been", "being", "have", "has", "had", "do",
    "does", "did", "which", "who", "whom", "what", "about", "been",
    "now", "here", "there", "when", "where",
}

#: Heuristics used to flag ambiguous, vague or unverifiable requirements.
_AMBIGUITY_PATTERNS = (
    r"\betc\.?\b",
    r"\b(?:et\s+cetera|and\s+so\s+on|so\s+on\s+and\s+so\s+forth)\b",
    r"\band/or\b",
    r"\bapproximately\b",
    r"\b(?:roughly|around|about)\b",
    r"\b(?:faster|extremely|highly|really|very)\b",
    r"\b(?:quick|fast|quickly)\b",
    r"\b(?:various|multiple|several|many)\b",
    r"\b(?:appropriate|sufficient|reasonable|best|optimal|improved)\b",
    r"\b(?:should|may|might|could|can)\s+support\b",
    r"\b(?:and\s+so\s+forth)\b",
)


def split_sentences(text: str) -> List[str]:
    """Split natural-language text into atomic sentences.

    Regardless of the number of lines, the input is split on ``.``, ``!``,
    ``?``, ``;`` and newlines. Terminating punctuation is retained with its
    sentence so that the original wording is preserved. Empty/noisy segments
    are dropped.
    """
    if not text:
        return []
    segments: List[str] = []
    buffer: List[str] = []
    for index, char in enumerate(text):
        buffer.append(char)
        if char in _SENTENCE_TERMINATORS:
            if (
                char == "."
                and index > 0
                and index + 1 < len(text)
                and text[index - 1].isalnum()
                and text[index + 1].isalnum()
            ):
                continue
            segment = "".join(buffer).strip()
            if segment:
                segments.append(segment)
            buffer = []
    tail = "".join(buffer).strip()
    if tail:
        segments.append(tail)
    return segments


def extract_keywords(text: str) -> List[str]:
    """Lower-case significant keywords from ``text``.

    Punctuation and stop words are removed; only alpha-numeric words of length
    greater than two remain. The returned list preserves word order and may
    contain duplicates (callers use ``set`` when uniqueness matters).
    """
    if not text:
        return []
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text.lower())
    return [w for w in words if w not in STOPWORDS and len(w) > 2]


def is_ambiguous(text: str) -> bool:
    """Return ``True`` when ``text`` matches an ambiguity heuristic."""
    lowered = text.lower()
    return any(re.search(pattern, lowered) for pattern in _AMBIGUITY_PATTERNS)


def extract_requirements(
    text: str,
    prefix: str = REQUIREMENT_ID_PREFIX,
    start_index: int = 1,
) -> List[AtomicRequirement]:
    """Decompose ``text`` into a list of :class:`AtomicRequirement`.

    Each returned requirement preserves the original wording, receives a unique
    identifier (``<prefix>-NNN``), and is tagged with an ``ambiguous`` flag.

    Args:
        text:        Natural-language requirements input.
        prefix:      Identifier prefix (default ``REQ``).
        start_index: Starting number for the zero-padded id suffix.

    Returns:
        A (possibly empty) list of atomic requirements. No requirement is ever
        invented beyond the sentences actually present in ``text``.
    """
    sentences = split_sentences(text)
    requirements: List[AtomicRequirement] = []
    for index, sentence in enumerate(sentences, start=start_index):
        requirement = AtomicRequirement(
            id=AtomicRequirement.make_id(index, prefix=prefix),
            text=sentence,
            index=index,
            ambiguous=is_ambiguous(sentence),
        )
        requirements.append(requirement)
    return requirements


def requirements_to_dicts(requirements: Iterable[AtomicRequirement]) -> List[dict]:
    """Serialze an iterable of requirements to a list of dictionaries."""
    return [requirement.to_dict() for requirement in requirements]