"""Pronunciation sanitizer applied strictly before kokoro-onnx TTS synthesis.

Loads ``config/pronunciation.json`` and normalizes cyber/scam acronyms,
lookalike domains, currencies, and shorthand magnitudes into natural spoken
English without mutating the clean visual caption text.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path("config/pronunciation.json")

_ONES = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = (
    "",
    "",
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "sixty",
    "seventy",
    "eighty",
    "ninety",
)
_SCALES = (
    (1_000_000_000, "billion"),
    (1_000_000, "million"),
    (1_000, "thousand"),
)
_MAGNITUDE_SUFFIX = {
    "k": "thousand",
    "m": "million",
    "b": "billion",
    "thousand": "thousand",
    "million": "million",
    "billion": "billion",
}

_CURRENCY_RE = re.compile(
    r"(?P<sign>-?)(?P<sym>[$£€])(?P<num>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<dec>\d{1,2}))?(?:\s*(?P<mag>billion|million|thousand|[KMBkmb]))?\b",
    re.IGNORECASE,
)
_DOMAIN_RE = re.compile(
    r"\b(?P<host>[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9-]+)*)(?P<tld>\.(?:com|org|gov|net|edu|io|co|xyz|top|info|vip|shop|app|ru|cn|tk))\b",
    re.IGNORECASE,
)
_STRIP_MARKDOWN_RE = re.compile(r"(?:[*`~]+|(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9]))")
_SNAKE_SEP_RE = re.compile(r"(?<=[A-Za-z0-9])_+(?=[A-Za-z0-9])")
_MULTI_SPACE_RE = re.compile(r"\s+")
# "Let us start" -> "Let's start" (natural speech), but keep "let us know" (= allow us to know).
_LET_US_RE = re.compile(r"\b([Ll])et\s+us\b(?!\s+know\b)")


def int_to_words(n: int) -> str:
    """Convert an integer into plain English words (e.g., 4500 -> 'four thousand five hundred')."""
    if n < 0:
        return f"minus {int_to_words(-n)}"
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, rem = divmod(n, 10)
        return _TENS[tens] if rem == 0 else f"{_TENS[tens]}-{_ONES[rem]}"
    if n < 1000:
        hundreds, rem = divmod(n, 100)
        head = f"{_ONES[hundreds]} hundred"
        return head if rem == 0 else f"{head} {int_to_words(rem)}"

    parts: list[str] = []
    remainder = n
    for value, label in _SCALES:
        if remainder >= value:
            chunk, remainder = divmod(remainder, value)
            parts.append(f"{int_to_words(chunk)} {label}")
    if remainder > 0:
        parts.append(int_to_words(remainder))
    return " ".join(parts)


def _digits_to_words(digits: str) -> str:
    return " ".join(_ONES[int(ch)] for ch in digits if ch.isdigit())


def _expand_currency(match: re.Match[str], symbols: dict[str, dict[str, str]]) -> str:
    sign = "minus " if match.group("sign") == "-" else ""
    sym = match.group("sym")
    meta = symbols.get(sym, {"singular": "dollar", "plural": "dollars"})
    whole = int(match.group("num").replace(",", ""))
    dec = match.group("dec")
    mag = match.group("mag")

    if mag:
        scale_word = _MAGNITUDE_SUFFIX[mag.lower()]
        if dec:
            return f"{sign}{int_to_words(whole)} point {_digits_to_words(dec)} {scale_word} {meta['plural']}"
        return f"{sign}{int_to_words(whole)} {scale_word} {meta['plural']}"

    unit = meta["singular"] if whole == 1 else meta["plural"]
    if dec:
        cents = int(dec.ljust(2, "0"))
        if cents > 0:
            cent_unit = "cent" if cents == 1 else "cents"
            if sym == "£":
                cent_unit = "penny" if cents == 1 else "pence"
            return f"{sign}{int_to_words(whole)} {unit} and {int_to_words(cents)} {cent_unit}"
    return f"{sign}{int_to_words(whole)} {unit}"


def _build_word_pattern(term: str, *, ignore_case: bool) -> re.Pattern[str]:
    flags = re.IGNORECASE if ignore_case else 0
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", flags)


class PronunciationSanitizer:
    """Applies deterministic pronunciation rules loaded from ``config/pronunciation.json``."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.expand_currencies = bool(config.get("expand_currencies", True))
        self.expand_domains = bool(config.get("expand_domains", True))
        self.contract_let_us = bool(config.get("contract_let_us", True))
        self.currency_symbols: dict[str, dict[str, str]] = dict(config.get("currency_symbols", {}))
        self.domain_tld_map: dict[str, str] = {
            k.lower(): str(v) for k, v in config.get("domain_tld_map", {}).items()
        }

        cs_raw: dict[str, str] = dict(config.get("case_sensitive_replacements", {}))
        ci_raw: dict[str, str] = dict(config.get("case_insensitive_replacements", {}))
        self._cs_rules: list[tuple[re.Pattern[str], str]] = [
            (_build_word_pattern(k, ignore_case=False), str(v))
            for k, v in sorted(cs_raw.items(), key=lambda kv: len(kv[0]), reverse=True)
        ]
        self._ci_rules: list[tuple[re.Pattern[str], str]] = [
            (_build_word_pattern(k, ignore_case=True), str(v))
            for k, v in sorted(ci_raw.items(), key=lambda kv: len(kv[0]), reverse=True)
        ]

    @classmethod
    def from_file(cls, path: Path = DEFAULT_CONFIG_PATH) -> PronunciationSanitizer:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(data)

    def sanitize(self, text: str) -> str:
        """Return TTS-ready spoken text with normalized acronyms, domains, and currency."""
        out = _STRIP_MARKDOWN_RE.sub("", text)
        out = out.replace("—", ", ").replace("–", " to ")
        out = out.replace("’", "'").replace("“", '"').replace("”", '"')
        if self.contract_let_us:
            out = _LET_US_RE.sub(lambda m: f"{m.group(1)}et's", out)

        if self.expand_domains and self.domain_tld_map:

            def _replace_domain(m: re.Match[str]) -> str:
                host = m.group("host").replace(".", " dot ").replace("-", " dash ")
                tld = m.group("tld").lower()
                spoken_tld = self.domain_tld_map.get(tld, f" dot {tld.lstrip('.')}")
                return f"{host}{spoken_tld}"

            out = _DOMAIN_RE.sub(_replace_domain, out)

        if self.expand_currencies and self.currency_symbols:
            out = _CURRENCY_RE.sub(lambda m: _expand_currency(m, self.currency_symbols), out)

        for pattern, replacement in self._cs_rules:
            out = pattern.sub(replacement, out)

        for pattern, replacement in self._ci_rules:
            out = pattern.sub(replacement, out)

        out = _SNAKE_SEP_RE.sub(" ", out)
        out = out.replace(" ,", ",").replace(" .", ".")
        out = _MULTI_SPACE_RE.sub(" ", out).strip()
        return out


def sanitize_text(text: str, config_path: Path = DEFAULT_CONFIG_PATH) -> str:
    """Convenience helper to sanitize a single string using ``config_path``."""
    return PronunciationSanitizer.from_file(config_path).sanitize(text)
