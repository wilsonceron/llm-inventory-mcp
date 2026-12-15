"""Deterministic catalog lookup. Never use fuzzy matches to authorize writes."""

import re
import unicodedata
from difflib import SequenceMatcher

_UNITS = {"giga": "gb", "tera": "tb", "mega": "mb"}
_STOP = {"de", "da", "do", "das", "dos"}


def _tokens(value):
    folded = unicodedata.normalize("NFD", value.casefold())
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    plain = re.sub(r"(\d)\s*(giga|tera|mega|gb|tb|mb)s?\b",
                   lambda m: m[1] + _UNITS.get(m[2], m[2]), plain)
    words = re.findall(r"[^\W_]+", plain)
    return [_UNITS.get(w.removesuffix("s"), w) for w in words if w not in _STOP]


def _score(term, word):
    if term == word:
        return 1.0
    if term.isdecimal() and re.fullmatch(term + r"(gb|tb|mb)", word):
        return 1.0
    if term in {"gb", "tb", "mb"} and re.fullmatch(r"\d+" + term, word):
        return 1.0
    if not (term.isalpha() and word.isalpha()):
        return 0.0
    if len(term) >= 3 and term in word:
        return 0.95
    if min(len(term), len(word)) < 4 or abs(len(term) - len(word)) > 2:
        return 0.0
    return SequenceMatcher(None, term, word, autojunk=False).ratio()


def search(items, query):
    if not query.strip():
        return items
    terms = _tokens(query)
    if not terms:
        return []
    exact, ranked = [], []
    for item in items:
        name = _tokens(item["name"])
        if name == terms or ("".join(name) == "".join(terms)
                             and re.findall(r"\d+", " ".join(name)) == re.findall(r"\d+", " ".join(terms))):
            exact.append(item)
            continue
        words = name + _tokens(item["category"]) + _tokens(item["brand"] or "")
        scores = [max((_score(t, w) for w in words), default=0) for t in terms]
        if min(scores) >= 0.80:
            ranked.append((sum(scores), item))
    ranked.sort(key=lambda pair: (-pair[0], pair[1]["name"].casefold(), pair[1]["id"]))
    return exact or [item for _, item in ranked]
