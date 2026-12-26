"""Stack Exchange download: it resumes from the last date, stays within the daily limit and the
remaining quota, obeys `backoff`, writes the counter before the request (a failure counts too) and
stops at the end. The network is faked."""

import contextlib
import json
import urllib.parse

import pytest

from builtalready.builders import hub_builder, stack_exchange
from builtalready.infra.net import Unavailable
from builtalready.sources.local import hub_index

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
        "link": f"https://softwarerecs.stackexchange.com/questions/{no}",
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


def test_an_empty_page_does_not_move_the_date_back(env, monkeypatch):
    """The next run would download everything again."""
    b, state = env
    stack_exchange.download(b, 1, HUB)
    with monkeypatch.context() as nothing_new:
        nothing_new.setattr(stack_exchange, "fetch", lambda *_: '{"items": [], "has_more": false}')
        stack_exchange.download(b, 1, HUB)
    stack_exchange.download(b, 1, HUB)
    assert state["request"] == [0, 1002]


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
    state["remaining"], state["backoff"] = stack_exchange.QUOTA_LEFT_MIN - 1, 7
    stack_exchange.download(b, 50, HUB)
    assert len(state["request"]) == 2  # it stopped below the quota share
    state["remaining"] = 100
    stack_exchange._write(b, day="2000-01-02")
    stack_exchange.download(b, 2, HUB)
    assert state["wait"][-1] == 7  # the next request of the same run waits for the backoff
    state["has_more"] = False
    stack_exchange.download(b, 50, HUB)
    assert len(state["request"]) == 5  # the end


def test_a_page_in_another_form_stops_the_download_and_stores_nothing(env, monkeypatch):
    """Field names as the API returns them (a real answer of 18 December 2026, shortened): the
    address of a question is `link`. A page of which no question can be read (here: the field has
    another name) must not move the date on, or the questions would be skipped for good."""
    b, _ = env
    assert stack_exchange.write_page(b, {"items": [_question(1)]}, HUB, "creation_date") == 1001

    def renamed(no):
        return {key if key != "link" else "url": value for key, value in _question(no).items()}

    page = json.dumps({"items": [renamed(2), renamed(3)]})
    monkeypatch.setattr(stack_exchange, "fetch", lambda *_: page)
    with pytest.raises(Unavailable):
        stack_exchange.download(b, 5, HUB)
    assert stack_exchange._read(b, "stack_last", "0") == "0"
    assert [r[0] for r in b.execute("SELECT part FROM done")] == ["stack:1"]
    # one question alone that cannot be read: it keeps its rows and does not stop the download
    assert stack_exchange.write_page(b, {"items": [renamed(1)]}, HUB, "creation_date") == 1001
    assert b.execute("SELECT count(*) FROM entry").fetchone()[0] == 2


def test_a_saved_date_without_any_stored_question_starts_again(env):
    """Versions 0.2.0 to 0.7.2 moved the date on without storing a question."""
    b, state = env
    stack_exchange._write(b, last=4000)
    stack_exchange.download(b, 1, HUB)
    assert state["request"] == [0]
    stack_exchange.download(b, 1, HUB)
    assert state["request"] == [0, 1002]  # with stored questions the saved date counts


def test_it_starts_again_even_when_the_activity_scan_stores_questions_first(env):
    b, state = env
    stack_exchange._write(b, last=4000, active=1)  # the activity scan is due and runs first
    stack_exchange.download(b, 50, HUB, now=1 + stack_exchange.ACTIVE_INTERVAL)
    creation = [request for request in state["request"] if not isinstance(request, tuple)]
    assert creation[0] == 0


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


@pytest.mark.parametrize("name", ["items", "question_id"])
def test_a_renamed_field_does_not_use_up_the_requests_of_the_day(env, monkeypatch, name):
    """Without an error the same page was asked 280 times and "0 questions" reported."""
    b, _ = env
    page = json.dumps({"items": [_question(1), _question(2)], "has_more": True})
    asked = []
    monkeypatch.setattr(
        stack_exchange,
        "fetch",
        lambda *_: asked.append(1) or page.replace(f'"{name}"', f'"{name}_2"'),
    )
    with pytest.raises(Unavailable):
        stack_exchange.download(b, 50, HUB)
    assert len(asked) == 1
