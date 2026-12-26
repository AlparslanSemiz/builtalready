"""The news feeds (no network, small fixed feed texts)."""

import json
from datetime import UTC, datetime

import pytest

from builtalready.builders import catalog_builder
from builtalready.infra.net import NotApplicable, Unavailable
from builtalready.news import feeds

NOW = datetime(2026, 12, 16, 21, tzinfo=UTC)


def _rss(*items: str) -> str:
    return f'<?xml version="1.0"?><rss><channel><title>t</title>{"".join(items)}</channel></rss>'


def _item(
    title: str, link: str, day: str = "Fri, 11 Dec 2026 08:00:00 GMT", extra: str = ""
) -> str:
    return f"<item><title>{title}</title><link>{link}</link><pubDate>{day}</pubDate>{extra}</item>"


def _fake(monkeypatch, answers: dict[str, str]) -> list[str]:
    requested = []

    def fetch(address: str, size_max: int = 0) -> str:
        requested.append(address)
        for chunk, answer in answers.items():
            if chunk in address:
                return answer
        raise Unavailable("HTTP 404")

    monkeypatch.setattr(feeds, "fetch", fetch)
    return requested


@pytest.mark.parametrize("head", ["<!DOCTYPE rss [", '<!ENTITY x "y">', "<! doctype x>"])
def test_a_feed_with_a_dtd_or_entity_definition_is_rejected(head):
    with pytest.raises(Unavailable, match="DTD"):
        feeds.items(head + _rss(_item("a", "b")))


def test_item_count_is_limited_and_cdata_and_atom_links_are_read():
    assert len(feeds.items(_rss(*[_item("a", "b")] * (feeds.ITEM_MAX + 5)))) == feeds.ITEM_MAX
    atom = '<title><![CDATA[ A &amp; B ]]></title><link href="https://x.example/a?b=1&amp;c=2"/>'
    chunk = feeds.items(f"<feed><entry>{atom}</entry></feed>")[0]
    assert (feeds.field(chunk, "title").strip(), feeds.item_link(chunk)) == (
        "A & B",
        "https://x.example/a?b=1&c=2",
    )


def test_repo_address_must_be_a_root_address_with_a_real_owner():
    text = (
        '<a href="https://github.com/a/b">x</a> https://github.com/c/d.git. '
        "https://github.com/e/f/pull/3 https://github.com/sponsors/g "
        "https://github.com/h/i/ &quot;https://github.com/j/k&quot; https://github.com/a/b"
    )
    assert feeds.repos_from_text(text) == ["a/b", "c/d", "h/i", "j/k"]


def test_trending_notes_a_failed_language_and_raises_when_all_fail(monkeypatch):
    item = _item("o/r", "https://github.com/o/r")
    requested = _fake(monkeypatch, {"weekly/all": _rss(item, item), "weekly/go": _rss(item)})
    o = feeds.trending(7, NOW)
    assert (o.given, o.repos) == (3, ["o/r"])
    assert "python: HTTP 404" in o.note and "/weekly/" in requested[0]
    _fake(monkeypatch, {})
    with pytest.raises(Unavailable):
        feeds.trending(1, NOW)


def test_hn_takes_github_repos_and_safe_gitlab_addresses(monkeypatch):
    hits = [
        {"url": "https://github.com/o/r/tree/main", "title": "Show HN: R"},
        {"url": "https://gitlab.com/g/p/-/tree/main", "title": "Show HN: P - tool"},
        {"url": "https://site.example/", "title": "Show HN: site"},
        "broken",
    ]
    requested = _fake(monkeypatch, {"algolia": json.dumps({"hits": hits})})
    o = feeds.hn(7, NOW)
    assert (o.given, o.repos) == (4, ["o/r"])
    assert o.outside == [
        {"name": "gitlab.com/g/p", "url": "https://gitlab.com/g/p", "description": "P - tool"}
    ]
    assert "points%3E%3D20" in requested[0] and "show_hn" in requested[0]


def test_console_skips_sponsors_and_old_items_and_blanks_an_unsafe_link(monkeypatch):
    description = "&lt;p&gt;Short &lt;b&gt;text&lt;/b&gt;.&lt;/p&gt;&lt;p&gt;x&lt;/p&gt;"
    description = f"<description>{description}</description>"
    feed = _rss(
        _item("Sponsor: S", "https://console.dev/out/s"),
        _item("Old", "https://console.dev/out/e", "Mon, 01 Dec 2026 08:00:00 GMT"),
        _item("Tool", "https://console.dev/out/a", extra=description),
        _item("Bad", "javascript:alert(1)"),
    )
    _fake(monkeypatch, {"console.dev": feed})
    o = feeds.console(7, NOW)
    assert [(d["name"], d["url"]) for d in o.outside] == [
        ("Tool", "https://console.dev/out/a"),
        ("Bad", ""),
    ]
    assert o.outside[0]["description"] == "Short text."


def test_selfhst_reads_repos_from_the_page_of_an_issue_in_the_window(monkeypatch):
    feed = _rss(
        _item("Post", "https://selfh.st/post/x/"),
        _item("Issue", "https://selfh.st/weekly/2026-12-11/"),
        _item("Old", "https://selfh.st/weekly/2026-11-01/", "Sun, 01 Nov 2026 08:00:00 GMT"),
    )
    page = '<a href="https://github.com/s/h">'
    requested = _fake(monkeypatch, {"selfh.st/rss": feed, "weekly/2026-12-11": page})
    assert feeds.selfhst(7, NOW)[:2] == (1, ["s/h"])
    assert not any("2026-11-01" in a for a in requested)


def test_twir_ignores_the_template_link_and_the_window_is_by_day(monkeypatch):
    def count(day: str, *repos: str) -> str:
        body = "".join(f'&lt;a href="https://github.com/{d}"&gt;' for d in repos)
        return f"<entry><published>{day}</published><content>{body}</content></entry>"

    template = "rust-lang/twir"
    counts = [
        count("2026-12-09T00:00:00-05:00", template, "y/eni"),
        count("2026-12-02T00:00:00-05:00", template, "e/ski"),
        count("2026-11-25T00:00:00-05:00", template),
    ]
    feed = f"<feed>{''.join(counts)}</feed>"
    _fake(monkeypatch, {"this-week": feed})
    assert feeds.twir(7, NOW)[:2] == (1, ["y/eni"])


def test_fresh_catalog_gives_the_non_archived_repos_of_the_last_week(monkeypatch, tmp_path):
    path = tmp_path / "fresh.db"
    rows = [
        (1, "a/new", "x", "", 50, "mit", "Go", "2026-11-15", 0),
        (2, "b/archived", "x", "", 90, "mit", "Go", "2026-11-18", 1),
        (3, "c/old", "x", "", 99, "mit", "Go", "2026-10-01", 0),
    ]
    catalog_builder.write(path, rows, {}, {"last_snapshot": "2026-11-19 09:00:00"})
    monkeypatch.setenv("BUILTALREADY_FRESH_CATALOG", str(path))
    o = feeds.fresh(7, NOW)
    assert (o.repos, o.note) == (["a/new"], "latest snapshot 2026-11-19 (stale)")
    monkeypatch.setenv("BUILTALREADY_FRESH_CATALOG", str(tmp_path / "missing.db"))
    with pytest.raises(NotApplicable):
        feeds.fresh(7, NOW)


@pytest.mark.parametrize(
    "feed", [feeds.trending, feeds.hn, feeds.console, feeds.selfhst, feeds.twir]
)
def test_an_answer_that_is_no_feed_is_a_failure_and_not_an_empty_week(monkeypatch, feed):
    _fake(monkeypatch, {"": '{"message": "moved"}'})
    with pytest.raises(Unavailable):
        feed(7, NOW)


def test_two_issues_are_too_few_to_tell_a_template(monkeypatch):
    """A tool that both name stays; "in more than half" says something from three issues on."""
    body = '<content>&lt;a href="https://github.com/o/r"&gt;</content>'
    entry = f"<entry><published>2026-12-15T00:00:00Z</published>{body}</entry>"
    _fake(monkeypatch, {"this-week": f"<feed>{entry * 2}</feed>"})
    assert feeds.twir(7, NOW).repos == ["o/r"]
