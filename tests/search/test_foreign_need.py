"""A need in another language that no model answers is scanned with its English words; the need
stays the query, matches your registry as written, and the result stays incomplete. With a model,
without a catalog or with too few words nothing changes. Turkish on purpose: the rule reads needs
in other languages."""

import pytest

from builtalready.search import foreign_need, pipeline, semantic

NEED = "KeePass uyumlu, Android için bir şifre yöneticisi ar\u0131yorum"
ROWS = {"keepass": 117, "android": 27580}
REASON = (
    "a non-English query without a model: the sources searched only its English words (keepass,"
    " android); ask in English or turn on a model"
)


def counts(words):
    return {word: ROWS[word] for word in words if word in ROWS}


@pytest.fixture
def scanned(empty_network, monkeypatch):
    """The texts that the sources were scanned with, in order; the catalog counts of `ROWS`."""
    texts = []
    scan = pipeline._scan

    def recorded(data, query, area, starred):
        texts.append(query)
        return scan(data, query, area, starred)

    monkeypatch.setattr(pipeline, "_scan", recorded)
    monkeypatch.setattr(foreign_need.word_counts, "literal_counts", counts)
    return texts


def test_without_a_model_the_english_words_are_scanned_and_the_need_stays(scanned, monkeypatch):
    matched = []
    monkeypatch.setattr(
        foreign_need.registry_match, "find_in_registry", lambda _d, text: matched.append(text) or []
    )
    result = pipeline.scan(NEED, model=False)
    assert scanned == ["keepass android"] and NEED in matched
    assert result["query"] == NEED and result["searched_text"] == "keepass android"
    assert result["incomplete"] and result["incomplete_reasons"][0] == REASON


def test_the_semantic_index_and_the_channels_get_the_english_words(scanned, monkeypatch):
    fused, added = [], []
    monkeypatch.setattr(semantic, "applies", lambda text: True)
    monkeypatch.setattr(semantic, "fuse", lambda _result, text: fused.append(text))
    pipeline.scan(NEED, model=False)
    monkeypatch.setattr(semantic, "applies", lambda text: False)
    monkeypatch.setattr(pipeline.slots, "add", lambda _r, text, *_a: added.append(text))
    pipeline.scan(NEED, model=False)
    assert fused == added == ["keepass android"]


def test_when_the_model_fails_only_the_scan_of_the_english_words_is_described(scanned, monkeypatch):
    def failed(*_a, **_k):
        raise pipeline.expansion.ModelUnavailable("codex 1")

    monkeypatch.setattr(pipeline.expansion, "suggest", failed)
    result = pipeline.scan(NEED)
    assert scanned[-1] == "keepass android" and result["searched_text"] == "keepass android"
    used = result["searches"]["used"]
    assert used and all("uyumlu" not in search for search in used)
    assert "model unavailable: codex 1" in result["incomplete_reasons"]


def test_the_reason_says_when_the_web_search_had_the_whole_need():
    result = {"searched_text": "keepass android", "web": {"family": "codex"}}
    assert foreign_need.reason(result) == REASON + foreign_need.WEB_NOTE


def test_with_a_model_without_a_catalog_or_with_one_word_the_need_is_scanned(scanned, monkeypatch):
    result = pipeline.scan(NEED, model={"queries": ["password manager"], "names": []})
    assert scanned[0] == NEED and "searched_text" not in result
    monkeypatch.setattr(foreign_need.word_counts, "literal_counts", lambda words: {})
    pipeline.scan(NEED, model=False)
    monkeypatch.setattr(
        foreign_need.word_counts, "literal_counts", lambda words: dict.fromkeys(words[:1], 117)
    )
    result = pipeline.scan(NEED, model=False)
    assert scanned[-2:] == [NEED, NEED] and result["incomplete_reasons"][0] == (
        pipeline.NON_ENGLISH_WARNING
    )
