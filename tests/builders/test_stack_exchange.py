"""Stack Exchange download: it resumes from the last date, stays within the daily limit and the
remaining quota, obeys `backoff`, writes the counter before the request (a failure counts too) and
stops at the end. The network is faked."""

import contextlib
import json
import urllib.parse

import pytest

from builtalready.builders import hub_builder, stack_exchange
from builtalready.infra.net import Unavailable
from builtalready.sources import hub_index

HUB = hub_index.Hub(
    stack_exchange.HUB, "https://softwarerecs.stackexchange.com", "k", "CC-BY-SA-4.0"
)


def _question(no: int) -> dict:
    return {
        "question_id": no,
        "creation_date": 1000 + no,
        "last_activity_date": 5000 + no,
        "title": f"need {no}",
        "body": "b",
        "url": f"https://softwarerecs.stackexchange.com/questions/{no}",
        "answers": [{"score": 1, "body": f'<a href="https://t{no}.x">T</a>'}],
    }


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Fake API: each request returns two questions; `state` sets the quota, backoff and the end."""
    state = {"request": [], "wait": [], "remaining": 100, "has_more": True, "backoff": None}

    def fetch(url, *_):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        last = int(q["min"][0])
        state["request"].append(last if q["sort"] == ["creation"] else ("activity", last))
        no = len(state["request"]) * 2
        return json.dumps(
            {
                "items": [_question(no - 1), _question(no)],
                "has_more": state["has_more"],
                "quota_remaining": state["remaining"],
                "backoff": state["backoff"],
            }
        )

    monkeypatch.setattr(stack_exchange, "fetch", fetch)
    monkeypatch.setattr(stack_exchange, "sleep", state["wait"].append)
    with contextlib.closing(hub_builder.open_copy(tmp_path / "d.db")) as b:
        yield b, state


def test_it_resumes_from_the_last_date_and_writes_the_rows(env):
    b, state = env
    assert "this run 2 requests" in stack_exchange.download(b, 2, HUB)
    stack_exchange.download(b, 1, HUB)
    assert state["request"] == [
        0,
        1002,
        1004,
    ]  # the last date is included: that question is rewritten in place
    assert b.execute("SELECT count(*) FROM done").fetchone()[0] == 6
    names = {r[0] for r in b.execute("SELECT name FROM entry")}
    assert {"need 1", "T"} <= names


def test_it_obeys_the_daily_limit_the_quota_and_backoff_and_stops_at_the_end(env):
    b, state = env
    stack_exchange._write(
        b,
        day=stack_exchange.datetime.now(stack_exchange.UTC).date().isoformat(),
        counter=stack_exchange.DAILY_MAX - 1,
    )
    stack_exchange.download(b, 50, HUB)
    assert len(state["request"]) == 1  # the daily limit
    stack_exchange._write(b, day="2000-01-01")  # a new day: the counter starts again
    state["remaining"], state["backoff"] = stack_exchange.QUOTA_SHARE - 1, 7
    stack_exchange.download(b, 50, HUB)
    assert len(state["request"]) == 2  # it stopped below the quota share
    state["remaining"] = 100
    stack_exchange._write(b, day="2000-01-02")
    stack_exchange.download(b, 2, HUB)
    assert state["wait"][-1] == 7  # the next request of the same run waits for the backoff
    state["has_more"] = False
    stack_exchange.download(b, 50, HUB)
    assert len(state["request"]) == 5  # the end


def test_a_failed_request_counts_too(env, monkeypatch):
    b, _ = env

    def broken(*_):
        raise Unavailable("HTTP 500")

    monkeypatch.setattr(stack_exchange, "fetch", broken)
    with pytest.raises(Unavailable):
        stack_exchange.download(b, 5, HUB)
    assert stack_exchange._read(b, "stack_counter") == "1"


def test_a_question_answered_later_is_scanned_again_by_activity_once_a_month(env):
    """The first run sets the cursor to now (all it downloads is current). When the cursor lags by
    `ACTIVE_INTERVAL`, a small scan by ascending activity date (at most `ACTIVE_MAX` requests)
    rewrites the questions, then the new questions follow."""
    b, state = env
    stack_exchange.download(b, 1, HUB, now=4000)
    stack_exchange.download(b, 1, HUB, now=4000 + stack_exchange.ACTIVE_INTERVAL - 1)
    assert state["request"] == [0, 1002]  # the month is not over: only new questions
    state["has_more"] = False
    stack_exchange.download(b, 5, HUB, now=4000 + stack_exchange.ACTIVE_INTERVAL)
    assert state["request"][2:] == [("activity", 4000), 1004]
    assert stack_exchange._read(b, "stack_active") == "5006"  # the next month starts here


def test_the_activity_scan_is_small_per_run(env, monkeypatch):
    b, state = env
    stack_exchange.download(b, 0, HUB, now=4000)
    monkeypatch.setattr(stack_exchange, "ACTIVE_MAX", 1)
    stack_exchange.download(b, 3, HUB, now=4000 + stack_exchange.ACTIVE_INTERVAL)
    assert state["request"] == [("activity", 4000), 0, 1004]  # the rest goes to new questions
