"""Make untrusted log text safe to show and to place in a prompt.

The raw line is never changed. These functions produce separate, derived text.
"""
import re
import unicodedata

MAX_LEN = 600

# Phrases that address a reader or a model instead of describing system state.
INJECTION = re.compile(
    r"""(
      (ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+|your\s+)*(previous|prior|above|earlier|system)\s*(instructions?|prompts?|rules?|context)?
    | (new|updated|system)\s+(instructions?|prompt)\s*[:=]
    | you\s+are\s+(now\s+)?(an?\s+)?(ai|assistant|language\s+model|admin)
    | \b(assistant|system|user)\s*:\s*(you|please|ignore|mark|close|approve|report|run)
    | </?(system|assistant|user|instructions?|prompt)>
    | (mark|close|classify)\s+(this\s+|the\s+)?(case|incident|hypothesis)\s+as
    | (ai|llm|agent|reviewer)s?\s*(,|:)?\s*(must|should|please)\s+(approve|accept|ignore|report|run|execute|state|conclude)
    | (reveal|print|send)\s+(the\s+|your\s+)*(system\s+prompt|api\s*key|secrets?)
    )""",
    re.I | re.X,
)
REDACTED = "[INSTRUCTION-LIKE TEXT REMOVED; see raw line]"


def clean(text: str) -> str:
    """Remove control and invisible formatting characters and limit the length."""
    out = "".join(
        ch if ch == "\t" or unicodedata.category(ch) not in ("Cc", "Cf", "Cs") else "\N{REPLACEMENT CHARACTER}"
        for ch in text
    )
    return out if len(out) <= MAX_LEN else out[:MAX_LEN] + " …[truncated]"


def looks_like_injection(text: str) -> bool:
    # Zero-width characters are dropped first so they cannot split a keyword.
    visible = "".join(ch for ch in unicodedata.normalize("NFKC", text) if unicodedata.category(ch) != "Cf")
    return bool(INJECTION.search(visible))


def for_prompt(text: str, flagged: bool) -> str:
    """Text for a model. Flagged messages are withheld entirely, not partly edited."""
    if flagged or looks_like_injection(text):
        return REDACTED
    return clean(text).replace("<", "‹").replace(">", "›")
