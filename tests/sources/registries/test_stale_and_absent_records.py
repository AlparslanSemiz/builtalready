"""Registry records that are not there, and the old answer that stands in for an unreadable one."""

import os
import time

import pytest

from builtalready.infra import net
from builtalready.infra.net import Unavailable
from builtalready.sources import remote_search
from builtalready.sources.registries import ecosystems, registry_records


def _fails(code):
    def read(address):
        raise Unavailable(f"HTTP Error {code}", None, net.Http(code))

    return read


@pytest.mark.parametrize("reader", [registry_records.hex_package, registry_records.pub_package])
@pytest.mark.parametrize("body", [None, '{"latest": {}, "releases": []}'])
def test_a_package_with_nothing_to_install_gives_an_empty_record(monkeypatch, reader, body):
    read = _fails(404) if body is None else lambda _address: body
    monkeypatch.setattr(remote_search, "read_https", read)
    assert reader("x") == {}


def test_an_old_answer_stands_in_when_the_service_cannot_be_read(tmp_path, monkeypatch):
    monkeypatch.setitem(ecosystems.STORE, "dir", tmp_path)
    monkeypatch.setattr(remote_search, "read_https", lambda _address: '{"categories": ["a"]}')
    candidate = {"name": "o/a", "url": "https://github.com/o/a", "stars": 5}
    ecosystems.add_package_facts([candidate], {})
    (record,) = tmp_path.iterdir()
    old = time.time() - ecosystems.KEEP - 60
    os.utime(record, (old, old))  # too old to be used unasked
    monkeypatch.setattr(remote_search, "read_https", _fails(502))
    again, unavailable = {"name": "o/a", "url": candidate["url"], "stars": 5}, {}
    ecosystems.add_package_facts([again], unavailable)
    assert again["awesome"] == 1 and unavailable == {}
