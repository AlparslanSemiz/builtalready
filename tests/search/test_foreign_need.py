"""A need in another language that no model answers is scanned with its English words; the need
stays the query and the result stays incomplete. With a model or without a catalog nothing
changes. Turkish on purpose: the rule reads needs in other languages."""

import pytest

from builtalready.search import pipeline

NEED = "KeePass uyumlu, Android için bir şifre yöneticisi ar\u0131yorum"
ROWS = {"keepass": 117, "android": 27580}


@pytest.fixture
def scanned(empty_network, monkeypatch):
    """The texts that the sources were scanned with, in order."""
    texts = []
    scan = pipeline._scan

    def recorded(data, query, area, starred):
        texts.append(query)
        return scan(data, query, area, starred)

    monkeypatch.setattr(pipeline, "_scan", recorded)
    return texts


def test_without_a_model_the_english_words_are_scanned_and_the_need_stays(scanned, monkeypatch):
    monkeypatch.setattr(pipeline.catalog, "row_count", lambda word: ROWS.get(word, 0))
    result = pipeline.scan(NEED, model=False)
    assert scanned == ["keepass android"]
    assert result["query"] == NEED and result["searched_text"] == "keepass android"
    assert result["incomplete"] and result["incomplete_reasons"][0] == (
        "a non-English query without a model: searched only its English words (keepass, android);"
        " ask in English or turn on a model"
    )


def test_when_the_model_fails_the_english_words_are_scanned_too(scanned, monkeypatch):
    monkeypatch.setattr(pipeline.catalog, "row_count", lambda word: ROWS.get(word, 0))

    def failed(*_a, **_k):
        raise pipeline.expansion.ModelUnavailable("codex 1")

    monkeypatch.setattr(pipeline.expansion, "suggest", failed)
    result = pipeline.scan(NEED)
    assert scanned[-1] == "keepass android" and result["searched_text"] == "keepass android"
    assert "model unavailable: codex 1" in result["incomplete_reasons"]


def test_with_a_model_or_without_a_catalog_the_need_is_scanned(scanned, monkeypatch):
    pipeline.scan(NEED, model=False)  # no catalog in the tests: every count is 0
    monkeypatch.setattr(pipeline.catalog, "row_count", lambda word: ROWS.get(word, 0))
    result = pipeline.scan(NEED, model={"queries": ["password manager"], "names": []})
    assert scanned[:2] == [NEED, NEED] and "searched_text" not in result
    assert not any("English words" in reason for reason in result["incomplete_reasons"])
