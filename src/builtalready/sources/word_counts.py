"""How many rows of the local catalog hold a word itself, the measure of a word of the field for
`core.english_words`. The full-text index stems ("cliente" matches "client", "alles" "all"), while
GitHub and the other sources search the word as written, so the rows that the index finds are
read and only those whose name, description or topics hold the word count; a word of several
tokens (socket.io, node.js) counts where they stand next to each other. Up to `SAMPLE` rows
are read per word; for a more frequent stem the share among them is scaled to all its rows (at
most `CAP`). One read-only connection per need; without a catalog every count is missing."""

import re
import sqlite3
from collections.abc import Iterable

from builtalready.infra.net import NotApplicable
from builtalready.sources import catalog

SAMPLE, CAP = 2000, 50_000
TOKEN = re.compile(r"[a-z0-9]+")
COUNT = "SELECT count(*) FROM (SELECT 1 FROM search WHERE search MATCH ? LIMIT ?)"
ROWS = "SELECT name, description, topics FROM search WHERE search MATCH ? LIMIT ?"


def literal_counts(words: Iterable[str]) -> dict[str, int]:
    """Word → rows that hold it as written (estimated above `SAMPLE` rows); {} without a
    catalog or with a broken one."""
    try:
        with catalog.connect(None) as connection:
            return {word: _literal(connection, word) for word in words}
    except (NotApplicable, sqlite3.Error):
        return {}


def _literal(connection: sqlite3.Connection, word: str) -> int:
    expression = '"{}"'.format(word.replace('"', '""'))
    rows = connection.execute(ROWS, (expression, SAMPLE)).fetchall()
    tokens = TOKEN.findall(word.casefold())
    held = sum(
        _holds(TOKEN.findall(" ".join(filter(None, row)).casefold()), tokens) for row in rows
    )
    if len(rows) < SAMPLE:
        return held
    total = connection.execute(COUNT, (expression, CAP)).fetchone()[0]
    return round(held * total / len(rows))


def _holds(text: list[str], tokens: list[str]) -> bool:
    """The tokens stand next to each other, in order, in the text."""
    size = len(tokens)
    return bool(tokens) and any(text[i : i + size] == tokens for i in range(len(text) - size + 1))
