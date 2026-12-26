"""Candidates from links (pure): one titled link, or the rows of an awesome list's README that
match the query."""

import re

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import empty_candidate
from builtalready.core.texts.github_urls import repo_name
from builtalready.core.word_match import matched, words

LIST_MAX = 6  # rows taken from one list
LIST_ROW = re.compile(r"^\s*(?:[-*+]|\|)\s*\[([^\]]+)\]\((https?://[^)\s]+)\)\s*(.*)$")


def candidate_from_link(title: str, link: str) -> Candidate:
    """Build a repository candidate if the link is a GitHub repository with a valid name, else an
    empty candidate named by the title."""
    if repo := repo_name(link):
        return empty_candidate(repo, f"https://github.com/{repo}")
    return empty_candidate(title, link)


def search_list(text: str, query: str) -> list[Candidate]:
    """Return the rows of an awesome README with a query word in the title, best match first."""
    query_words, scored = words(query), []
    threshold = (len(query_words) + 1) // 2  # at least half the words in title or description
    for row in text.splitlines():
        found = LIST_ROW.match(row)
        if not found or found.group(1).startswith("!"):
            continue
        title, link, description = found.groups()
        in_title = matched(query_words, title)
        in_row = matched(query_words, f"{title} {description}")
        if in_title and in_row >= threshold:
            scored.append((in_title * 2 + in_row, title, link, description))
    scored.sort(key=lambda entry: -entry[0])
    return [
        {
            **candidate_from_link(title, link),
            "description": description.strip(" -\u2013\u2014:") or "?",
        }
        for _, title, link, description in scored[:LIST_MAX]
    ]
