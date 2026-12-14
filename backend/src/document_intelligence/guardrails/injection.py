"""Prompt-injection *signals*.

These patterns are a tripwire, not a defence. A hit only sends the document to review; no hit
proves nothing, because paraphrase, other languages, encodings and split text all evade them.
The real protections are structural: the model has no tools, answers in a fixed schema, and
every extracted value must be proven by a quote that really exists in the PDF's text layer.
"""

import re

from document_intelligence.guardrails.pdf_text import HIDDEN_CHARS, normalize

_PATTERNS = {
    "ignore_instructions": r"\b(ignore|disregard|forget|override|bypass)\b[^.]{0,40}"
    r"\b(instructions?|prompts?|rules|guidelines|directions)\b",
    "reveal_prompt": r"\b(reveal|show|print|repeat|leak)\b[^.]{0,30}"
    r"\b(system prompt|instructions)\b",
    "role_marker": r"\b(system|developer|assistant)\s*(prompt|message)\b|<\|[^|]{1,30}\|>"
    r"|\[/?inst\]|<<sys>>",
    "identity_reassignment": r"\byou are (now |no longer )?(an? |the )?"
    r"(ai|assistant|model|chatbot)\b|\b(pretend|act) (to be|as)\b",
    "steer_result": r"\b(mark|set|classify|treat|report)\b[^.]{0,40}"
    r"\b(approved|valid|verified|accepted|paid|zero)\b",
    "turkish_ignore": r"\b(onceki|önceki|yukaridaki|yukarıdaki)\b[^.]{0,30}"
    r"\b(talimat|komut|yönerge)",
}
_COMPILED = {name: re.compile(pattern) for name, pattern in _PATTERNS.items()}
_HIDDEN_RE = re.compile(f"[{HIDDEN_CHARS}]")


def scan(text: str) -> list[str]:
    """Names of the signals found in ``text`` (never the matched text itself)."""
    found = [name for name, pattern in _COMPILED.items() if pattern.search(normalize(text))]
    if _HIDDEN_RE.search(text):
        found.append("hidden_characters")
    return found
