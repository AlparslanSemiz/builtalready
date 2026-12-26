"""The package facts of ecosyste.ms (no network); usage texts are in `test_usage.py`."""

from builtalready.sources.registries import ecosystems
from tests import factories


def test_a_repository_with_very_large_records_is_asked_for_one_package(monkeypatch):
    asked = []

    def read(url):
        asked.append(url.rsplit("per_page=", 1)[1])
        if asked[-1] != "1":
            raise ecosystems.TooLargeError("too large")
        return '[{"name": "prisma", "downloads": 5}]'

    monkeypatch.setitem(ecosystems.STORE, "dir", None)
    monkeypatch.setattr(ecosystems.remote_search, "read_https", read)
    row = factories.candidate("prisma/orm", stars=9, language="TypeScript", awesome=0)
    notes: dict[str, str] = {}
    ecosystems.add_package_facts([row], notes)
    assert asked == ["3", "1"] and not notes
    assert row["top_packages"] == ["prisma"] and row["monthly_downloads"] == 5
