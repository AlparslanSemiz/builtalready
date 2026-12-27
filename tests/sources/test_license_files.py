"""License files are read only for shown rows with an unclear license; a failure changes nothing."""

import datetime

from builtalready.core import quality
from builtalready.infra.net import Unavailable
from builtalready.search import own_registry_match
from builtalready.sources import license_files, remote_search
from tests import factories
from tests.core.texts.test_license_text import MIT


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


def test_the_judges_warning_goes_when_the_file_names_the_license(monkeypatch):
    """minimap2: "unclear license" stood beside "MIT (license file)"."""
    monkeypatch.setattr(remote_search, "read_github", lambda *_, **__: MIT)
    details = {"candidate": "o/a", "risks": ["unclear license", "no update for 2 years"]}
    row = factories.candidate("o/a", license="NOASSERTION")
    license_files.add(factories.result(row, judge={"verdict": "use", "details": details}))
    assert row["license"].startswith("MIT") and details["risks"] == ["no update for 2 years"]


def test_an_unknown_license_file_beside_the_packages_license_is_said(monkeypatch):
    """fastapi-limiter: Apache-2.0 on PyPI, a new license in the repository."""
    monkeypatch.setattr(
        remote_search, "read_github", lambda *_, **__: "MIT, EXCEPT any Excluded Party"
    )
    package = {"manager": "pypi", "name": "a", "confirmed_by": "manifest", "signed": True}
    row = factories.candidate(
        "o/a", license="NOASSERTION", packages=[package], package_license="Apache-2.0"
    )
    result = factories.result(row)
    license_files.add(result)
    own_registry_match.mark({"tools": [], "sources": []}, result)
    assert row["license"] == "NOASSERTION"  # the friendlier value would be believed
    assert own_registry_match.ODD_LICENSE in row["quality_notes"]
