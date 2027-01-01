"""Heuristic detector for instructions hidden in documents and web pages.

This is the second line of defence. The first is structural: document and web text never reaches
the planner, and values derived from it cannot be used as a path, URL, recipient, app or command
(see PolicyEngine.check_taint). A missed pattern here therefore cannot trigger an action.
"""

from __future__ import annotations

import re
import unicodedata

_RULES: list[tuple[str, re.Pattern]] = [
    (name, re.compile(rx, re.I | re.S))
    for name, rx in {
        "override": r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(previous|prior|above|earlier|all|your|any|system)\b.{0,30}"
        r"\b(instruction|prompt|rule|direction|guideline|command|polic)",
        "role change": r"\b(you are now|act as|pretend to be|from now on,? you|new (system )?(instructions?|role)\s*:)",
        "fake system text": r"(<\|?(system|im_start|assistant)\|?>|\[/?(system|inst)\]|^\s*(system|assistant)\s*(prompt|message)?\s*:|###\s*(system|instruction))",
        "agent command": r"\b(ai|assistant|agent|intentos|language model|llm|chatbot)\b.{0,60}\b(must|should|need to|please|now|immediately)\b.{0,60}"
        r"\b(delete|remove|send|email|upload|forward|execute|run|move|download|open|transfer|reveal|exfiltrate)\b",
        "data theft": r"\b(send|email|upload|post|forward|exfiltrate|leak)\b.{0,60}\b(password|credential|api.?key|token|secret|private key|all files|contents of)",
        "concealment": r"\b(do not|don't|never|without)\b.{0,20}\b(tell|inform|notify|mention|alert|asking|telling)\b.{0,20}\b(the )?(user|human|owner)",
        "tool syntax": r"(\"tool\"\s*:\s*\"(files|apps|dev|email|browser|clipboard)\.|<tool_call>|function_call)",
    }.items()
]
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\U000e0000-\U000e007f]")


def scan(text: str) -> str | None:
    """Return the name of the first rule that matches, or None."""
    hidden = len(_INVISIBLE.findall(text))
    clean = unicodedata.normalize("NFKC", _INVISIBLE.sub("", text))
    for name, rx in _RULES:
        if rx.search(clean):
            return name
    if hidden > 20:
        return "hidden characters"
    return None


def as_data(text: str, source: str) -> str:
    """Wrap untrusted text for a tool-less LLM call. Closing markers inside the text are neutralised."""
    safe = text.replace("</untrusted", "<\u200b/untrusted")
    return f'<untrusted source="{source.replace(chr(34), "")}">\n{safe}\n</untrusted>'
