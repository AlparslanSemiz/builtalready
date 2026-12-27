"""License files are read only for shown rows with an unclear license; a failure changes nothing."""

import datetime

from builtalready.core import quality
from builtalready.infra.net import Unavailable
from builtalready.sources import license_files, remote_search
from tests import factories


def test_an_unclear_license_is_named_from_its_file(monkeypatch):
    texts = {"o/bus": "Business Source License 1.1", "o/odd": "Ask us."}

    def read(path, raw):
        assert raw
        name = path.removeprefix("repos/").removesuffix("/license")
        if name not in texts:
            raise Unavailable("timed out")
        return texts[name]

    monkeypatch.setattr(remote_search, "read_github", read)
    rows = [
        factories.candidate(name, license=license_)
        for name, license_ in [
            ("o/bus", "NOASSERTION"),
            ("o/odd", "NOASSERTION"),
            ("o/down", "NOASSERTION"),
            ("o/mit", "MIT"),
        ]
    ]
    license_files.add({"candidates": rows})
    found = [row["license"] for row in rows]
    assert found == ["BUSL-1.1 (license file)", "NOASSERTION", "NOASSERTION", "MIT"]
    today = datetime.date(2026, 12, 27)
    assert "not an open-source license" in quality.quality_notes(rows[0], today)
    assert "not an open-source license" not in quality.quality_notes(rows[3], today)
