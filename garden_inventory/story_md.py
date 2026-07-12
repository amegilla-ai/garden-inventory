"""Minimal, safe Markdown-to-HTML for plant story notes.

The stories written into plants.notes use only a small Markdown subset -
paragraphs, `## headings`, `**bold**`, `*italic*`, and `[text](url)` links.
Rather than pull in a full Markdown dependency, this renders exactly that
subset. Input is HTML-escaped first, so it is safe to mark the result safe in
the template.

Only http/https link targets are emitted; any other scheme is dropped to its
link text. Registered as the `story_md` Jinja filter in server.py.
"""

from __future__ import annotations

import html
import re

_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")


def _inline(text: str) -> str:
    """Escaped text -> inline HTML for links, bold, italic (in that order)."""
    text = _LINK.sub(
        lambda m: (
            f'<a href="{m.group(2)}" target="_blank" rel="noopener noreferrer">{m.group(1)}</a>'
        ),
        text,
    )
    text = _BOLD.sub(r"<strong>\1</strong>", text)
    text = _ITALIC.sub(r"<em>\1</em>", text)
    return text


def render(md: str | None) -> str:
    """Render the story Markdown subset to a safe HTML string."""
    if not md:
        return ""
    blocks = re.split(r"\n\s*\n", md.strip())
    out: list[str] = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", block)
        if heading:
            level = min(len(heading.group(1)) + 2, 6)  # ## note -> <h4>
            out.append(f"<h{level}>{_inline(html.escape(heading.group(2)))}</h{level}>")
        else:
            # a paragraph; single newlines inside become <br>
            lines = [_inline(html.escape(ln)) for ln in block.splitlines()]
            out.append("<p>" + "<br>".join(lines) + "</p>")
    return "\n".join(out)
