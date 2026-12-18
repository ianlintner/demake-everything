"""Small, dependency-free Markdown renderer for generated wiki pages.

Only the subset used by authored notes and SOURCES.md is supported: headings,
lists, fenced code, inline code, bold, links and pipe tables.  Raw HTML is
escaped; link destinations are scheme-checked so pack data cannot inject
script URLs into a generated site.
"""
from __future__ import annotations

import html
import re
from urllib.parse import urlsplit

_SAFE_SCHEMES = frozenset({"http", "https", "mailto"})
_INLINE_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def _safe_url(url: str) -> bool:
    """Relative URLs and a small allowlist of absolute schemes are safe."""
    stripped = url.strip()
    if not stripped or stripped.startswith(("#", "//")):
        # Protocol-relative URLs are absolute destinations; treat them as http.
        return not stripped.startswith("//") if stripped else True
    parts = urlsplit(stripped)
    if parts.scheme:
        return parts.scheme.lower() in _SAFE_SCHEMES
    return not stripped.startswith("/") or not stripped.startswith("\\\\")


def _inline(text: str) -> str:
    """Render inline markup; every literal piece passes through html.escape."""
    out: list[str] = []
    pos = 0
    pattern = re.compile(
        f"({_INLINE_CODE.pattern})|({_BOLD.pattern})|({_LINK.pattern})"
    )
    for match in pattern.finditer(text):
        out.append(html.escape(text[pos:match.start()]))
        if match.group(1):
            out.append(f"<code>{html.escape(match.group(2))}</code>")
        elif match.group(3):
            out.append(f"<strong>{html.escape(match.group(4))}</strong>")
        else:
            label, url = match.group(6), match.group(7)
            if _safe_url(url):
                out.append(
                    f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
                )
            else:
                # Unsafe scheme: keep the visible label, drop the anchor.
                out.append(html.escape(label))
        pos = match.end()
    out.append(html.escape(text[pos:]))
    return "".join(out)


def _table_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _is_table_divider(line: str) -> bool:
    cells = _table_row(line)
    return bool(cells) and all(
        re.fullmatch(r":?-{1,}:?", cell) for cell in cells
    )


def render_markdown(text: str) -> str:
    """Render the supported Markdown subset as a list of HTML fragments."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            i += 1
            body: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            i += 1
            out.append(f"<pre><code>{html.escape(chr(10).join(body))}</code></pre>")
            continue
        heading = re.match(r"^(#{1,3})\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            i += 1
            continue
        if (i + 1 < len(lines) and "|" in stripped and _is_table_divider(lines[i + 1])):
            headers = _table_row(stripped)
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_table_row(lines[i]))
                i += 1
            out.append("<table><thead><tr>" + "".join(
                f"<th>{_inline(cell)}</th>" for cell in headers
            ) + "</tr></thead><tbody>" + "".join(
                "<tr>" + "".join(
                    f"<td>{_inline(cell)}</td>" for cell in row
                ) + "</tr>" for row in rows
            ) + "</tbody></table>")
            continue
        bullet = re.match(r"^\s*[-*+]\s+(.*)$", line)
        ordered = re.match(r"^\s*\d+[.)]\s+(.*)$", line)
        if bullet or ordered:
            tag = "ul" if bullet else "ol"
            items: list[str] = []
            matcher = r"^\s*[-*+]\s+(.*)$" if bullet else r"^\s*\d+[.)]\s+(.*)$"
            while i < len(lines):
                item = re.match(matcher, lines[i])
                if not item:
                    break
                items.append(f"<li>{_inline(item.group(1))}</li>")
                i += 1
            out.append(f"<{tag}>" + "".join(items) + f"</{tag}>")
            continue
        if not stripped:
            i += 1
            continue
        out.append(f"<p>{_inline(stripped)}</p>")
        i += 1
    return "\n".join(out)


def strip_markdown_text(text: str) -> str:
    """Return plain text without Markdown syntax (for checks and summaries)."""
    value = re.sub(r"```.*?```", " ", text, flags=re.S)
    value = re.sub(r"`([^`]*)`", r"\1", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"\*\*([^*]+)\*\*", r"\1", value)
    value = re.sub(r"^\s*#{1,3}\s+", "", value, flags=re.M)
    value = re.sub(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)", "", value, flags=re.M)
    value = re.sub(r"^\s*:?-{2,}:?\s*$", "", value, flags=re.M)
    return " ".join(value.split())
