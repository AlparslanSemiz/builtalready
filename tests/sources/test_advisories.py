"""Known vulnerabilities of the latest release (deps.dev; no network) and how they are shown."""

import json
from datetime import date

import pytest

from builtalready.core import packages, verdict
from builtalready.infra.net import Http, Unavailable
from builtalready.sources import enrich, remote_search


def _candidate(**extra):
    return {"name": "o/a", "package": ("@o/a", "1.0.0"), "ecosystem": "npm"} | extra


def test_ids_come_from_the_exact_package_version(monkeypatch):
    asked = []

    def read(url):
        asked.append(url)
        return json.dumps({"advisoryKeys": [{"id": "GHSA-1"}, {"id": "GHSA-2"}]})

    monkeypatch.setattr(remote_search, "read_https", read)
    assert enrich.advisories(_candidate()) == ["GHSA-1", "GHSA-2"]
    assert asked == ["https://api.deps.dev/v3/systems/npm/packages/%40o%2Fa/versions/1.0.0"]


@pytest.mark.parametrize("package", [None, (), ("a", None)])
def test_without_a_package_or_version_nothing_is_asked(monkeypatch, package):
    monkeypatch.setattr(remote_search, "read_https", pytest.fail)
    assert enrich.advisories(_candidate(package=package)) == []


def test_an_unknown_version_is_no_finding_but_an_error_is_reported(monkeypatch):
    def answer(status):
        def read(_url):
            raise Unavailable("deps.dev", None, Http(status))

        return read

    monkeypatch.setattr(remote_search, "read_https", answer(404))
    assert enrich.advisories(_candidate()) == []
    monkeypatch.setattr(remote_search, "read_https", answer(503))
    with pytest.raises(Unavailable):
        enrich.advisories(_candidate())


def test_the_warning_is_a_risk_and_a_quality_note():
    one = _candidate(advisories=["GHSA-1"], license="MIT", stars=900)
    assert packages.advisory_note(one) == ["1 known vulnerability in the latest release"]
    assert packages.advisory_note(_candidate()) == []
    risks = verdict.risks(one, date(2026, 12, 17), "Needs care. It requires Redis.")
    assert risks == ["1 known vulnerability in the latest release", "needs Redis"]
