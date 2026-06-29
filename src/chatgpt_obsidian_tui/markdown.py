from __future__ import annotations

import re
from datetime import date


def normalize_latex_delimiters(markdown_text: str) -> str:
    """Normalize common LaTeX delimiters to Obsidian-friendly forms."""

    def replace_block(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        return f"$$\n{inner}\n$$"

    def replace_inline(match: re.Match[str]) -> str:
        inner = " ".join(match.group(1).split())
        return f"${inner}$"

    normalized = re.sub(r"\\\[(.*?)\\\]", replace_block, markdown_text, flags=re.DOTALL)
    normalized = re.sub(r"\\\((.*?)\\\)", replace_inline, normalized, flags=re.DOTALL)
    return normalized.strip()


def extract_title(markdown_text: str) -> str:
    for line in markdown_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip() or "ChatGPT Note"

    for line in markdown_text.splitlines():
        stripped = re.sub(r"[#>*_`\[\]-]", "", line).strip()
        if stripped:
            return stripped[:80]

    return "ChatGPT Note"


def add_title_if_missing(markdown_text: str) -> tuple[str, str]:
    title = extract_title(markdown_text)
    has_h1 = any(line.strip().startswith("# ") for line in markdown_text.splitlines())
    if has_h1:
        return markdown_text.strip(), title
    return f"# {title}\n\n{markdown_text.strip()}", title


def build_frontmatter(model: str, created: date | None = None) -> str:
    created_date = created or date.today()
    return "\n".join(
        [
            "---",
            f"created: {created_date.isoformat()}",
            "source: chatgpt",
            f"model: {model}",
            "tags:",
            "  - chatgpt",
            "---",
        ]
    )


def build_obsidian_note(markdown_text: str, model: str, created: date | None = None) -> tuple[str, str]:
    normalized = normalize_latex_delimiters(markdown_text.strip())
    body, title = add_title_if_missing(normalized)
    frontmatter = build_frontmatter(model, created=created)
    content = f"{frontmatter}\n\n{body}\n"
    return content, title
