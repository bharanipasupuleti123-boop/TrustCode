"""Natural-language requirement decomposition and ambiguity detection.

Given free-form natural-language software requirements, this module:

* breaks sentences with clearly coordinated actions into atomic requirements,
* preserves the original wording of every requirement,
* assigns unique, zero-padded identifiers (e.g. ``REQ-001``),
* flags vague or ambiguous language with an explanation, and
* extracts deterministic keyword lists for downstream candidate mapping, and
* never invents requirements that were not present in the input.

Keyword extraction helpers are also exposed here so that the AST and test
mappers can reuse the same vocabulary for matching.
"""

from __future__ import annotations

import re
from typing import Iterable, List

from .models import (
    AtomicRequirement,
    Requirement,
    RequirementExtractionResult,
    REQUIREMENT_ID_PREFIX,
)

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
    r"\bsecure(?:ly|r|st)?\b",
    r"\buser[\s-]+friendly\b",
)

# These verbs are used only to detect a clear two-action ``and`` construction.
# They do not represent a complete grammar or semantic parser.
_ACTION_VERBS = (
    "accept", "add", "apply", "approve", "archive", "assign", "authenticate",
    "authorize", "calculate", "cancel", "check", "clear", "close", "compare",
    "confirm", "connect", "create", "delete", "display", "download", "encrypt",
    "enter", "fetch", "filter", "find", "generate", "get", "hash", "log",
    "login", "notify", "open", "parse", "process", "provide", "read", "register",
    "remove", "render", "reset", "respond", "return", "save", "search", "secure",
    "send", "sign", "sort", "store", "submit", "support", "update", "upload",
    "validate", "verify", "write",
)
_ACTION_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(verb) for verb in _ACTION_VERBS) + r")"
    r"(?:s|es|ed|ing)?\b",
    re.IGNORECASE,
)
_CONJUNCTION_RE = re.compile(r"\band\b", re.IGNORECASE)
_MODAL_WORDS = {"must", "shall", "should", "will", "can", "may", "also", "then"}


def split_sentences(text: str) -> List[str]:
    """Split natural-language text into atomic sentences.

    Regardless of the number of lines, the input is split on ``.``, ``!``,
    ``?``, ``;`` and newlines. Terminating punctuation is retained with its
    sentence so that the original wording is preserved. Empty/noisy segments
    are dropped.
    """
    if not isinstance(text, str) or not text:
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
    if not isinstance(text, str) or not text:
        return []
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text.lower())
    return [w for w in words if w not in STOPWORDS and len(w) > 2]


def _ambiguity_matches(text: str) -> List[str]:
    """Return deterministic vague-language matches found in ``text``."""
    lowered = text.lower()
    matches: List[str] = []
    for pattern in _AMBIGUITY_PATTERNS:
        for match in re.finditer(pattern, lowered):
            phrase = match.group(0).strip().rstrip(".")
            if phrase not in matches:
                matches.append(phrase)
    return matches


def is_ambiguous(text: str) -> bool:
    """Return ``True`` when ``text`` matches a vague-language heuristic."""
    return bool(_ambiguity_matches(text))


def _split_clear_action_conjunction(text: str) -> List[str]:
    """Split coordinated action clauses when both sides contain known verbs.

    The shared subject and modal are copied into the second clause when the
    right side starts with an action or modal adverb. This is intentionally a
    conservative deterministic heuristic, not semantic language analysis.
    """
    for conjunction in _CONJUNCTION_RE.finditer(text):
        left = text[:conjunction.start()].rstrip()
        right = text[conjunction.end():].lstrip()
        left_actions = list(_ACTION_RE.finditer(left))
        right_action = _ACTION_RE.search(right)
        if not left_actions or right_action is None:
            continue

        right_prefix_words = right[:right_action.start()].lower().split()
        if all(word.strip(",") in _MODAL_WORDS for word in right_prefix_words):
            first_action = left_actions[0]
            shared_prefix = text[:first_action.start()]
            right = shared_prefix + right
        return [left, right]
    return [text]


def split_atomic_requirements(sentence: str) -> List[str]:
    """Split a sentence on clearly coordinated actions and retain punctuation.

    This covers common constructs such as ``validate input and hash passwords``.
    Other grammatical structures remain as a single requirement for review.
    """
    pending = [sentence]
    atomic: List[str] = []
    while pending:
        current = pending.pop(0).strip()
        parts = _split_clear_action_conjunction(current)
        if len(parts) == 1:
            atomic.append(current)
            continue
        pending[0:0] = [part.strip() for part in parts]

    if len(atomic) > 1:
        ending = sentence[-1] if sentence and sentence[-1] in ".!?;" else "."
        atomic = [
            item if item.endswith((".", "!", "?", ";")) else item + ending
            for item in atomic
        ]
    return atomic


def extract_requirements(
    text: str,
    prefix: str = REQUIREMENT_ID_PREFIX,
    start_index: int = 1,
) -> RequirementExtractionResult:
    """Build a structured extraction result from natural-language input.

    Clear coordinated actions may be split using deterministic verb heuristics.
    Each atomic record retains the complete ``original_input`` in
    ``original_text`` and receives its own ``atomic_text``. This simple parser
    does not claim advanced semantic understanding; complex compound statements
    may need human review.

    Args:
        text:        Natural-language requirements input. Non-string values
                     produce an empty result with an error message.
        prefix:      Identifier prefix (default ``REQ``).
        start_index: Starting number for the zero-padded id suffix.

    Returns:
        A :class:`RequirementExtractionResult` with requirement and ambiguity
        counts. Empty and whitespace-only strings produce an empty result.
    """
    if not isinstance(text, str):
        return RequirementExtractionResult(
            original_input="",
            error="requirements input must be a string.",
        )
    if not isinstance(prefix, str) or not prefix.strip():
        return RequirementExtractionResult(
            original_input=text,
            error="requirement ID prefix must be a non-empty string.",
        )
    if isinstance(start_index, bool) or not isinstance(start_index, int) or start_index < 1:
        return RequirementExtractionResult(
            original_input=text,
            error="start_index must be a positive integer.",
        )

    sentences = split_sentences(text)
    atomic_texts = [
        atomic
        for sentence in sentences
        for atomic in split_atomic_requirements(sentence)
    ]
    requirements: List[Requirement] = []
    for index, atomic_text in enumerate(atomic_texts, start=start_index):
        ambiguity_matches = _ambiguity_matches(atomic_text)
        reason = None
        if ambiguity_matches:
            reason = (
                "Vague or ambiguous term(s) detected: "
                + ", ".join(ambiguity_matches)
                + ". Specify measurable acceptance criteria."
            )
        requirements.append(
            Requirement(
                requirement_id=AtomicRequirement.make_id(index, prefix=prefix.strip()),
                original_text=text,
                atomic_text=atomic_text,
                index=index,
                is_ambiguous=bool(ambiguity_matches),
                ambiguity_reason=reason,
                keywords=extract_keywords(atomic_text),
            )
        )
    return RequirementExtractionResult(original_input=text, requirements=requirements)


def requirements_to_dicts(
    requirements: Iterable[AtomicRequirement | Requirement],
) -> List[dict]:
    """Serialize legacy or Pydantic requirement records to plain dictionaries."""
    return [
        requirement.model_dump()
        if isinstance(requirement, Requirement)
        else requirement.to_dict()
        for requirement in requirements
    ]
