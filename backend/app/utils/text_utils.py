import re
from typing import Any

# PDF/DOCX exporters emit single-codepoint ligatures that break unit and name
# matching (e.g. "ﬂ" instead of "fl" in "81.2 fL").
LIGATURES = str.maketrans(
    {
        "\ufb00": "ff",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
        "\ufb05": "st",
        "\ufb06": "st",
    }
)


def normalize_text(text: str) -> str:
    """Normalize line endings and common PDF/DOCX text artifacts."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = text.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    text = text.replace("×", "x").translate(LIGATURES)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clean_lines(text: str) -> list[str]:
    """Return normalized, non-empty lines."""
    return [line.strip() for line in normalize_text(text).splitlines() if line.strip()]


def clean_cell(cell: Any) -> str:
    """Convert a table cell (possibly None) to clean text."""
    if cell is None:
        return ""
    return normalize_text(str(cell)).replace("\n", " ")


def truncate(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
