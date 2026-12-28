"""Property tests for the tooltip domain rules (testing rule 002).

OCR text is untrusted input: ``classify_tooltip`` decides harvest vs no-harvest
on tesseract output. The properties pin the documented contract against
independent oracles — a full-DP Levenshtein check for the hand-rolled bounded
edit comparison, explicit whole-word matching for names — over generated
noise, edit mutants of the tokens, and unicode text.
"""

from __future__ import annotations

import re
import unicodedata

from hypothesis import given
from hypothesis import strategies as st

from bot_dofus_3.domain.tooltip import (
    DEPLETED_TOKEN,
    HARVEST_TOKEN,
    _within_one_edit,
    classify_tooltip,
    normalize_name,
)

_LETTERS = "abcdefghijklmnopqrstuvwxyz"


def _dp_within_one_edit(a: str, b: str) -> bool:
    """Oracle: full-DP Levenshtein distance <= 1 (no shared code with the impl)."""
    if a == b:
        return True
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            current[j] = min(
                previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)
            )
        previous = current
    return previous[-1] <= 1


def _reference_classify(text: str, names: set[str]) -> str:
    """Oracle for the documented contract: depleted wins, then a whole-word name
    or the harvest token, then any 6+ letter word within one edit of the token."""
    if DEPLETED_TOKEN in text:
        return "depleted"
    if any(name and re.search(rf"\b{re.escape(name)}\b", text) for name in names) or (
        re.search(rf"\b{re.escape(HARVEST_TOKEN)}\b", text)
    ):
        return "available"
    for word in re.findall(r"[a-z]+", text):
        if len(word) >= 6 and _dp_within_one_edit(word, HARVEST_TOKEN):
            return "available"
    return "other"


@st.composite
def _single_edit(draw: st.DrawFn, word: str) -> str:
    """``word`` with exactly one substitution, insertion, or deletion (letters only,
    so the mutant stays a matchable ``[a-z]+`` run; ``word`` must be non-empty)."""
    kind = draw(st.sampled_from(["substitute", "insert", "delete"]))
    ch = draw(st.sampled_from(list(_LETTERS)))
    if kind == "substitute":
        i = draw(st.integers(min_value=0, max_value=len(word) - 1))
        return word[:i] + ch + word[i + 1 :]
    if kind == "insert":
        i = draw(st.integers(min_value=0, max_value=len(word)))
        return word[:i] + ch + word[i:]
    i = draw(st.integers(min_value=0, max_value=len(word) - 1))
    return word[:i] + word[i + 1 :]


@st.composite
def _double_substitution(draw: st.DrawFn, word: str) -> str:
    """``word`` with two substitutions at distinct positions, each to a different
    letter (Hamming distance exactly 2 -> Levenshtein distance >= 2)."""
    i = draw(st.integers(min_value=0, max_value=len(word) - 2))
    j = draw(st.integers(min_value=i + 1, max_value=len(word) - 1))
    ci = draw(st.sampled_from(list(_LETTERS)).filter(lambda c: c != word[i]))
    cj = draw(st.sampled_from(list(_LETTERS)).filter(lambda c: c != word[j]))
    return word[:i] + ci + word[i + 1 : j] + cj + word[j + 1 :]


@given(
    a=st.one_of(
        st.text(alphabet=_LETTERS, max_size=12),
        _single_edit(HARVEST_TOKEN),
    ),
    b=st.one_of(
        st.text(alphabet=_LETTERS, max_size=12),
        st.sampled_from([HARVEST_TOKEN, DEPLETED_TOKEN]),
    ),
)
def test_within_one_edit_matches_the_dp_oracle(a: str, b: str) -> None:
    # Both orders: the implementation swaps internally, the oracle is symmetric.
    assert _within_one_edit(a, b) == _dp_within_one_edit(a, b)
    assert _within_one_edit(b, a) == _dp_within_one_edit(b, a)


@given(
    text=st.one_of(
        st.text(max_size=30),
        st.builds(
            lambda pre, tok, post, nm: f"{pre} {tok} {post} {nm}",
            st.text(alphabet=_LETTERS, max_size=8),
            st.sampled_from([HARVEST_TOKEN, DEPLETED_TOKEN, "faucher", "épuisé"]),
            st.text(alphabet=_LETTERS, max_size=8),
            st.sampled_from(["ble", "orge", "trefle", ""]),
        ),
    ),
    names=st.lists(st.text(max_size=6), max_size=3).map(set),
)
def test_classify_matches_the_reference_contract(text: str, names: set[str]) -> None:
    normalized = normalize_name(text)
    assert classify_tooltip(normalized, names) == _reference_classify(normalized, names)


@given(
    pre=st.text(alphabet=_LETTERS, max_size=8),
    post=st.text(alphabet=_LETTERS, max_size=8),
    names=st.lists(
        st.sampled_from([HARVEST_TOKEN, "ble", "orge", ""]), max_size=3
    ).map(set),
)
def test_depleted_always_wins(pre: str, post: str, names: set[str]) -> None:
    # A depleted marker beats every name and the token, accented or plain.
    assert classify_tooltip(f"{pre} {DEPLETED_TOKEN} {post}", names) == "depleted"
    assert classify_tooltip(normalize_name(f"{pre} Épuisé {post}"), names) == "depleted"


@st.composite
def _name_with_one_edit(draw: st.DrawFn) -> tuple[str, str]:
    """A short resource name (1-4 letters) plus a one-edit variant of it."""
    name = draw(st.text(alphabet=_LETTERS, min_size=1, max_size=4))
    kind = draw(st.sampled_from(["substitute", "insert", "delete"]))
    ch = draw(st.sampled_from(list(_LETTERS)))
    if kind == "substitute":
        i = draw(st.integers(min_value=0, max_value=len(name) - 1))
        return name, name[:i] + ch + name[i + 1 :]
    if kind == "insert":
        i = draw(st.integers(min_value=0, max_value=len(name)))
        return name, name[:i] + ch + name[i:]
    i = draw(st.integers(min_value=0, max_value=len(name) - 1))
    return name, name[:i] + name[i + 1 :]


@given(pair=_name_with_one_edit())
def test_short_names_are_never_fuzzed(pair: tuple[str, str]) -> None:
    # Names stay strict whole-word matches: a one-edit variant of a short name
    # (<= 5 letters) is too short for the token fuzz and shares no word
    # boundary with the name, so it never matches.
    name, word = pair
    if word == name:
        # A substitution can reproduce the name; that IS the whole-word match.
        assert classify_tooltip(word, {name}) == "available"
        return
    assert classify_tooltip(word, {name}) == "other"


@given(word=_single_edit(HARVEST_TOKEN))
def test_single_edit_mutants_of_the_token_are_available(word: str) -> None:
    # Live calibration reads "Faucher" as "Foucher": a distance-1 mutant is still
    # the harvest button. A mutant is 6-8 letters, so it never spells the 6-letter
    # depleted token, and the fuzz path always accepts it.
    assert classify_tooltip(word, set()) == "available"


@given(word=_double_substitution(HARVEST_TOKEN))
def test_two_substitutions_leave_the_token_fuzz(word: str) -> None:
    # Fuzz is bounded to ONE edit: two substitutions at distinct positions put the
    # word outside the distance-1 ball (equal lengths + Hamming 2 -> Levenshtein
    # >= 2), and the strict path still needs the exact token.
    assert classify_tooltip(word, set()) == "other"


@given(text=st.text(max_size=40))
def test_normalize_name_is_idempotent_and_canonical(text: str) -> None:
    once = normalize_name(text)
    assert normalize_name(once) == once
    assert once == once.lower()
    assert "  " not in once
    assert once == once.strip()
    assert all(unicodedata.category(ch) != "Mn" for ch in once)
