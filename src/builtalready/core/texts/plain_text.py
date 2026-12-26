"""Bounded reading of untrusted text (pure): Markdown or HTML to plain text, capped lines and
plain YAML.

The patterns are linear (no ReDoS): no repeat can cross its neighbor's limit, or it is bounded and
possessive."""

import html
import re

TEXT_MAX = 400  # characters of one field
ROW_MAX = 50_000  # lines of one document
BYTES_MAX = 4 << 20  # characters of one document
ROW_LENGTH = 4096  # characters per line: patterns are linear, this also caps work per line
LINK = re.compile(
    r"!?\[([^\[\]]{0,300})\]\(\s{0,20}<?(https?://[^()\[\]\s<>]{1,500}+)>?[^()\n]{0,300}+\)"
)
MARK = re.compile(r"<[^<>]*>|[*_`|]+|\s/\s*$")
LABEL = re.compile(r"<[^<>]+>")
YAML_KEY = re.compile(r"^([A-Za-z_][\w-]*):\s*(.*)$")
YAML_ITEM = re.compile(r"^\s*-\s+(.+)$")


def plain(text: object, limit: int = TEXT_MAX) -> str:
    """Return the plain text of Markdown or HTML: links become their text, tags and marks drop."""
    if not isinstance(text, str):
        return ""
    content = MARK.sub(" ", LINK.sub(r"\1", html.unescape(LABEL.sub(" ", text))))
    return " ".join(content.split()).strip(" -\u2013\u2014:")[:limit]


def rows_of(text: str) -> list[str]:
    """Return the document's first `ROW_MAX` lines (from its first `BYTES_MAX` characters), each
    cut at `ROW_LENGTH`."""
    return [line[:ROW_LENGTH] for line in text[:BYTES_MAX].splitlines()[:ROW_MAX]]


def plain_yaml(text: str) -> tuple[dict[str, str | list[str]], str]:
    """Read plain YAML or Markdown with front matter: (`key: value` and `- item` lists, body).
    Only those two line forms are read, so no YAML loader is needed; nesting, anchors and tags
    are not read: text only."""
    rows = rows_of(text)
    front_matter = rows[:1] == ["---"]
    end = rows.index("---", 1) if front_matter and "---" in rows[1:] else len(rows)
    fields: dict[str, str | list[str]] = {}
    open_key = ""
    for row in rows[int(front_matter) : end]:
        if found := YAML_KEY.match(row):
            open_key, value = found.group(1), found.group(2).strip().strip("'\"")
            fields[open_key] = value if value else []
        elif (found := YAML_ITEM.match(row)) and isinstance(fields.get(open_key), list):
            open_list = fields[open_key]
            if isinstance(open_list, list):
                open_list.append(found.group(1).strip().strip("'\""))
    return fields, "\n".join(rows[end + 1 :]) if front_matter else ""
