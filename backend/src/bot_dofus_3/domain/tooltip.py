"""Tooltip domain rules: name normalisation, depletion detection, harvest classification.

Pure string logic (stdlib only) extracted from the OCR service and the harvest loop,
so the matching rules are testable without tesseract or a screen capture. The
"Faucher" harvest token tolerates single-character OCR noise (live calibration
reads it as "Foucher"); resource names stay strict whole-word matches.
"""

from __future__ import annotations

import re
import unicodedata

__all__ = [
    "DEPLETED_TOKEN",
    "HARVEST_TOKEN",
    "classify_tooltip",
    "is_depleted",
    "normalize_name",
]

#: Normalised marker for a depleted ("Epuisé") node.
DEPLETED_TOKEN = "epuise"

#: Normalised marker for the harvest action button ("Faucher"). It is present on
#: every harvestable node and survives OCR noise that drops the short, accented
#: resource name, so it is a reliable "can harvest" signal on its own.
HARVEST_TOKEN = "faucher"


def normalize_name(text: str) -> str:
    """Lower-case, strip accents (NFD + drop marks), collapse whitespace."""
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.lower().split())


def is_depleted(normalized_text: str) -> bool:
    """True when the normalised tooltip marks the node as depleted ("Epuisé")."""
    return DEPLETED_TOKEN in normalized_text


def _within_one_edit(word: str, token: str) -> bool:
    """True when ``word`` differs from ``token`` by at most one edit.

    Bounded O(n) check, no DP table: length-diff gate, then either one
    substitution (equal lengths) or one insertion (found by skipping the
    common prefix).
    """
    if word == token:
        return True
    if abs(len(word) - len(token)) > 1:
        return False
    if len(word) == len(token):
        return sum(a != b for a, b in zip(word, token, strict=True)) == 1
    if len(word) > len(token):
        word, token = token, word
    i = 0
    while i < len(word) and word[i] == token[i]:
        i += 1
    return word[i:] == token[i + 1 :]


def classify_tooltip(normalized_text: str, names: set[str]) -> str:
    """Classify a normalised tooltip: ``depleted`` | ``available`` | ``other``.

    Depleted wins (a node marked "Epuisé" is never harvested); otherwise a
    **whole-word** resource-name match or the "Faucher" harvest button makes it
    harvestable — a stray "ble" inside "garbled" must not count as a match.
    Last resort, for OCR noise (live calibration reads the button as "Foucher"):
    any word of 6+ letters within one edit of "faucher" also counts. Resource
    names are never fuzzed — short names would match garbled text — but the
    long token makes a distance-1 match safe. Pure — no IO.
    """
    if is_depleted(normalized_text):
        return "depleted"
    if any(
        name and re.search(rf"\b{re.escape(name)}\b", normalized_text) for name in names
    ) or re.search(rf"\b{re.escape(HARVEST_TOKEN)}\b", normalized_text):
        return "available"
    # normalize_name keeps punctuation ("| foucher |"), so extract alphabetic
    # runs; the strict \b path above already handles punctuated text.
    if any(
        len(word) >= 6 and _within_one_edit(word, HARVEST_TOKEN)
        for word in re.findall(r"[a-z]+", normalized_text)
    ):
        return "available"
    return "other"
