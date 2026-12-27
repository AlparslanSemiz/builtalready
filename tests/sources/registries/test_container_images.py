"""The image step: registry answers, the ghcr.io token, budget, time and failures (no network;
recorded registry answers)."""

import email.message
import hashlib
import io
import json
import os
import threading
import time
import urllib.request
import urllib.response
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pytest

from builtalready.core.failures import Side
from builtalready.infra import disk_cache, net, net_opener
from builtalready.infra.net import Http, Unavailable
from builtalready.sources import remote_search
from builtalready.sources.github import github_batch, github_files
from builtalready.sources.registries import (
    container_images,
    homebrew,
    image_registries,
    package_names,
)
from tests import factories

RECORDED = Path(__file__).parents[2] / "data" / "images" / "registries.json"
ANSWERS = json.loads(RECORDED.read_text(encoding="utf-8"))
TOKEN = ANSWERS["ghcr_token"]["token"]
HUB = "https://hub.docker.com/v2/repositories"


def _ghcr(path, tags="ghcr_tags_immich_server"):
    """The two ghcr.io answers of an image that exists (with `tags`)."""
    return {
        f"https://ghcr.io/token?scope=repository:{path}:pull": ANSWERS["ghcr_token"],
        f"https://ghcr.io/v2/{path}/tags/list?n=1": ANSWERS[tags],
    }


@pytest.fixture
def registries(monkeypatch, tmp_path):
    """`registries(pages)`: URL → JSON answer, or an int for an HTTP error. Returns the list of
    (URL, headers) that were sent. Every other URL answers 404 (ghcr.io: 403, as it does)."""
    container_images.enable(tmp_path / "images")
    sent: list[tuple[str, dict]] = []

    def install(pages):
        def fetch(url, headers=None, *_args):
            sent.append((url, dict(headers or {})))
            answer = pages.get(url, 403 if url.startswith("https://ghcr.io/token") else 404)
            if isinstance(answer, int):
                raise Unavailable(f"HTTP Error {answer}", None, Http(answer))
            return json.dumps(answer)

        monkeypatch.setattr(net, "fetch", fetch)
        return sent

    yield install
    container_images.STORE["dir"] = None


def _texts(texts):
    future: Future = Future()
    future.set_result(texts)
    return future


def _run(names, texts=None, readme="", started=None):
    candidates: list[dict[str, Any]] = [{"name": name} for name in names]
    known = {name: (False, []) for name in names} if texts is None else texts
    notes = container_images.add(
        candidates, _texts(known), started or time.monotonic(), lambda _: readme
    )
    return [candidate.get("images") for candidate in candidates], notes


def test_the_owners_ghcr_image_is_confirmed_and_the_token_is_never_kept(registries, tmp_path):
    sent = registries(_ghcr("immich-app/immich-server"))
    with disk_cache.run_scope():
        found, notes = _run(["immich-app/immich-server"])
        memory = [future.result() for future in (disk_cache.RUN.memory or {}).values()]
    assert found == [[{"name": "ghcr.io/immich-app/immich-server", "confirmed_by": "owner"}]]
    assert notes == {}
    assert sent[1] == (
        "https://ghcr.io/v2/immich-app/immich-server/tags/list?n=1",
        {"Authorization": f"Bearer {TOKEN}"},
    )
    stored = [file.read_text() for file in (tmp_path / "images").iterdir()]
    assert stored and not any(TOKEN in text for text in stored + memory + list(notes.values()))


def test_a_ghcr_package_without_tags_is_no_image(registries):
    registries(_ghcr("o/x", tags="ghcr_tags_none"))
    assert _run(["o/x"])[0] == [None]


def test_a_denied_token_means_no_image_and_no_note(registries):
    sent = registries({})
    assert _run(["o/x"]) == ([None], {})
    assert len(sent) == 1  # no tag request without a token


def test_a_readme_image_of_the_project_is_stated_not_confirmed(registries):
    registries({f"{HUB}/vaultwarden/server/": ANSWERS["docker_hub_vaultwarden_server"]})
    found, _ = _run(["dani-garcia/vaultwarden"], readme="docker pull vaultwarden/server:latest")
    assert found == [
        [{"name": "docker.io/vaultwarden/server", "confirmed_by": None, "stated_in": "readme"}]
    ]


def test_a_client_library_does_not_get_the_servers_image(registries):
    sent = registries({f"{HUB}/redis/redis-stack/": ANSWERS["docker_hub_redis_stack"]})
    readme = "docker run -p 6379:6379 -it redis:latest\ndocker run -it redis/redis-stack:latest"
    assert _run(["redis/redis-py"], readme=readme)[0] == [None]
    assert all("hub.docker.com" not in url for url, _ in sent)  # not even asked


def test_a_fork_gets_no_image_from_its_text(registries):
    sent = registries({f"{HUB}/louislam/uptime-kuma/": ANSWERS["docker_hub_vaultwarden_server"]})
    texts = {"someone/uptime-kuma": (True, [])}
    found, _ = _run(["someone/uptime-kuma"], texts, readme="docker run louislam/uptime-kuma:2")
    assert found == [None]
    assert all("hub.docker.com" not in url for url, _ in sent)


def test_a_stale_image_or_a_helm_chart_is_not_shown(registries):
    old = ANSWERS["docker_hub_vaultwarden_server"] | {"last_updated": "2021-01-01T00:00:00Z"}
    chart = ANSWERS["docker_hub_bitnamicharts_redis"]
    registries({f"{HUB}/o/xtool/": old, f"{HUB}/o/xchart/": chart})
    assert _run(["o/xtool"], readme="docker run o/xtool")[0] == [None]
    assert _run(["o/xchart"], readme="docker run o/xchart")[0] == [None]


def test_a_failing_registry_is_one_note_and_the_others_answer(registries, monkeypatch):
    monkeypatch.setattr(container_images, "WORKERS", 1)  # one check after the other
    sent = registries(
        {
            f"{HUB}/o/xtool/": 429,
            f"{HUB}/o/xtool-web/": 429,
            f"{HUB}/xtool/server/": 429,
            "https://quay.io/api/v1/repository/o/xtool?includeTags=false": ANSWERS["quay_keycloak"],
            **_ghcr("o/xtool"),
        }
    )
    readme = "docker run o/xtool\ndocker run o/xtool-web\ndocker run xtool/server\n"
    found, notes = _run(["o/xtool"], readme=readme + "docker run quay.io/o/xtool")
    assert [entry["name"] for entry in found[0] or []] == ["ghcr.io/o/xtool", "quay.io/o/xtool"]
    assert list(notes) == [Side("images", "docker hub")]
    assert "429" in notes[Side("images", "docker hub")]
    assert sum("hub.docker.com" in url for url, _ in sent) == 1  # not asked again after a 429


def test_a_registry_at_its_limit_is_not_asked_again_in_the_step():
    step = image_registries.Step(time.monotonic() + 9, 9)
    step.fail("docker hub", Unavailable("HTTP Error 429", None, Http(429)))
    with pytest.raises(Unavailable):
        step.take("docker hub")
    assert step.take("quay.io") > 0


def test_each_image_is_checked_once_and_a_handled_candidate_is_skipped(registries, tmp_path):
    sent = registries(_ghcr("o/xtool"))
    readme = "docker run ghcr.io/o/xtool\ndocker pull ghcr.io/o/xtool:2"
    candidates: list[dict[str, Any]] = [{"name": "o/xtool"}]
    for turn in range(2):  # the judge's call, then the pipeline's (no facts on disk)
        container_images.enable(tmp_path / str(turn))
        container_images.add(
            candidates, _texts({"o/xtool": (False, [])}), time.monotonic(), lambda _: readme
        )
    assert len(sent) == 2  # one token, one tag list
    assert candidates[0]["images"][0]["tag"] == "2"


def test_known_facts_come_from_disk(registries):
    sent = registries(_ghcr("o/xtool"))
    _run(["o/xtool"])
    _run(["o/xtool"])
    assert len(sent) == 2


def test_the_request_budget_is_per_call_and_says_what_it_skipped(registries, monkeypatch):
    monkeypatch.setattr(container_images, "REQUESTS", 3)
    registries({})
    names = ["o/a1", "o/a2", "o/a3", "o/a4"]
    assert _run(names)[1] == {
        Side("images", "budget"): "3 registry requests used: 1 images not checked"
    }
    assert _run(["o/b1", "o/b2"])[1] == {}  # a new search has its own budget


def test_the_deadline_stops_the_step_and_says_so(registries):
    sent = registries({})
    found, notes = _run(["o/xtool"], started=time.monotonic() - container_images.TIME)
    time.sleep(0.05)  # a check that went on after the deadline would have sent by now
    assert found == [None] and sent == []
    assert notes == {
        Side("images", "time"): "stopped after 3 s: 1 images not checked, 1 READMEs not read"
    }


def test_the_step_is_off_unless_the_command_turns_it_on(registries):
    sent = registries({})
    container_images.STORE["dir"] = None
    assert _run(["o/xtool"]) == ([None], {}) and sent == []


def test_images_never_hold_up_the_package_names(registries, monkeypatch):
    """Through `package_names.add`: Docker Hub fails, the package and the ghcr image stay."""
    registries(
        {
            f"{HUB}/o/xtool/": 429,
            **_ghcr("o/xtool"),
            "https://api.deps.dev/v3/systems/npm/packages/xtool": {
                "versions": [{"versionKey": {"version": "1.0.0"}, "isDefault": True}]
            },
            "https://api.deps.dev/v3/systems/npm/packages/xtool/versions/1.0.0": {
                "relatedProjects": [{"projectKey": {"id": "github.com/o/xtool"}}]
            },
        }
    )
    monkeypatch.setattr(remote_search, "read_https", net.fetch)
    monkeypatch.setattr(
        remote_search, "read_github", lambda *_, **__: "npm install xtool\ndocker run o/xtool"
    )
    monkeypatch.setattr(github_files, "read_files", lambda names, _: {})
    monkeypatch.setattr(
        container_images, "repository_texts", lambda names: {"o/xtool": (False, [])}
    )
    monkeypatch.setattr(homebrew, "brew_index", lambda: ([], None))
    candidate = {"name": "o/xtool", "stars": 9, "last_release": "?"}
    notes: dict[str, str] = {}
    package_names.add([candidate], notes)
    assert factories.without_facts(candidate["packages"]) == [
        {"manager": "npm", "name": "xtool", "confirmed_by": "readme"}
    ]
    assert candidate["images"] == [{"name": "ghcr.io/o/xtool", "confirmed_by": "owner"}]
    assert list(notes) == [Side("images", "docker hub")]


class _Answer(urllib.response.addinfourl):
    msg = "Found"


class _Https(urllib.request.BaseHandler):
    """Every HTTPS request is recorded (address, Authorization, public only); `location` answers
    a pull token, every other address a redirect to it."""

    def __init__(self, location: str) -> None:
        self.location, self.sent = location, []

    def https_open(self, request: urllib.request.Request) -> Any:
        authorization = request.get_header("Authorization")
        self.sent.append((request.full_url, authorization, getattr(net_opener.PUBLIC, "only", 0)))
        headers = email.message.Message()
        headers["Location"] = self.location
        body = io.BytesIO(b'{"token": "t"}')
        code = 200 if request.full_url == self.location else 302
        return _Answer(body, headers, request.full_url, code)


@pytest.mark.parametrize("location", ["https://evil.example/steal", "https://127.0.0.1/steal"])
@pytest.mark.parametrize("headers", [None, {"Authorization": f"Bearer {TOKEN}"}])
def test_a_registry_redirect_to_another_host_is_never_followed(monkeypatch, location, headers):
    https = _Https(location)
    director = urllib.request.OpenerDirector()
    for handler in net_opener.HANDLERS:
        if handler not in (net_opener._TimedHTTPS, urllib.request.ProxyHandler):
            director.add_handler(handler())
    director.add_handler(https)
    monkeypatch.setattr(net.OPENER, "open", lambda request, timeout: director.open(request))
    step = image_registries.Step(time.monotonic() + 9, 9)
    with pytest.raises(Unavailable, match="302"):
        image_registries._get("ghcr.io", "https://ghcr.io/v2/o/x/tags/list", step, headers)
    assert len(https.sent) == 1 and https.sent[0][2] is True  # public addresses only
    net.fetch("https://ghcr.io/token", headers)  # another request follows it, with its headers
    assert https.sent[2][:2] == (location, headers and headers["Authorization"])


def test_a_check_that_ran_out_of_another_steps_time_is_asked_again(registries):
    """The judge's step ends while its check runs; the next step in the run asks itself."""
    sent = registries(_ghcr("o/xtool"))
    image = image_registries.Image("ghcr.io", "o", "xtool", None)
    started, release = threading.Event(), threading.Event()
    real = image_registries.ASK["ghcr.io"]

    def slow(namespace, name, step):
        started.set()
        release.wait(5)
        return real(namespace, name, step)

    expired = image_registries.Step(time.monotonic() + 0.05, 9)
    with disk_cache.run_scope():
        image_registries.ASK["ghcr.io"] = slow
        try:
            first = threading.Thread(target=_ignore_skipped, args=(image, expired))
            first.start()
            started.wait(5)
            image_registries.ASK["ghcr.io"] = real
            later = threading.Timer(0.1, release.set)
            later.start()
            assert image_registries.exists(image, image_registries.Step(time.monotonic() + 9, 9))
            first.join()
        finally:
            image_registries.ASK["ghcr.io"] = real
    assert len(sent) == 2


def _ignore_skipped(image, step):
    with pytest.raises(image_registries.Skipped):
        image_registries.exists(image, step)


def _late(texts, after):
    """A future that gets `texts` (or raises it) `after` seconds from now."""
    future: Future = Future()

    def finish():
        if isinstance(texts, Exception):
            future.set_exception(texts)
        else:
            future.set_result(texts)

    threading.Timer(after, finish).start()
    return future


def test_compose_files_that_fail_or_come_late_are_noted_and_the_candidate_stays_open(registries):
    registries(_ghcr("o/xtool"))
    candidate: dict[str, Any] = {"name": "o/xtool"}
    failed = _late(Unavailable("GraphQL down"), 0)
    time.sleep(0.01)
    notes = container_images.add([candidate], failed, time.monotonic(), lambda _: "")
    assert notes == {Side("images", "compose"): "compose files not read: GraphQL down"}
    assert not candidate[container_images.DONE]
    late = _late({"o/xtool": (False, [])}, container_images.TIME + 0.2)
    started = time.monotonic() - container_images.TIME + 0.6  # enough on a busy machine
    notes = container_images.add([candidate], late, started, lambda _: "")
    assert notes == {
        Side("images", "time"): "stopped after 3 s: compose files and READMEs not read"
    }
    assert not candidate[container_images.DONE]  # the next step checks it again
    assert candidate["images"] == [{"name": "ghcr.io/o/xtool", "confirmed_by": "owner"}]


def test_a_readme_that_comes_late_is_noted(registries):
    registries({})

    def readme(_name):
        time.sleep(1.2)
        return "docker run o/xtool"

    candidate: dict[str, Any] = {"name": "o/xtool"}
    started = time.monotonic() - container_images.TIME + 0.6  # enough on a busy machine
    notes = container_images.add([candidate], _texts({"o/xtool": (False, [])}), started, readme)
    assert notes == {Side("images", "time"): "stopped after 3 s: 1 READMEs not read"}
    assert not candidate[container_images.DONE]


def test_a_slow_image_step_does_not_delay_the_packages(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(container_images, "add", lambda *_: release.wait(5) and {})
    monkeypatch.setattr(container_images, "repository_texts", lambda names: {})
    monkeypatch.setattr(github_files, "read_files", lambda names, _: {})
    monkeypatch.setattr(github_batch, "prefetch_readmes", lambda names: None)
    monkeypatch.setattr(remote_search, "read_github", lambda *_, **__: "")
    package = {"manager": "npm", "name": "xtool", "confirmed_by": "readme"}
    monkeypatch.setattr(package_names, "_registered", lambda *_: ([package], []))
    candidate: dict[str, Any] = {"name": "o/xtool"}
    run = threading.Thread(target=package_names.add, args=([candidate], {}))
    run.start()
    deadline = time.monotonic() + 2
    while "packages" not in candidate and time.monotonic() < deadline:
        time.sleep(0.01)
    written = "packages" in candidate
    release.set()
    run.join()
    assert written  # while the image step still ran


@pytest.mark.live
def test_the_real_registries_still_answer_as_recorded():
    """Asks ghcr.io, Docker Hub and quay.io for three known images (`-m live`)."""
    container_images.STORE["dir"] = None
    step = image_registries.Step(time.monotonic() + 30, 10)
    assert image_registries.ASK["ghcr.io"]("immich-app", "immich-server", step)
    assert image_registries.ASK["docker hub"]("vaultwarden", "server", step)
    assert image_registries.ASK["quay.io"]("keycloak", "keycloak", step)
    assert not image_registries.ASK["ghcr.io"]("immich-app", "no-such-image-here", step)


def test_compose_files_that_github_did_not_give_are_noted(registries, monkeypatch, tmp_path):
    """Both GraphQL attempts fail: that is not "no compose file"."""
    registries({})
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setattr(github_batch, "answer", lambda _: {})
    texts: Future = Future()
    texts.set_result(container_images.repository_texts(["o/xtool"]))
    candidate: dict[str, Any] = {"name": "o/xtool"}
    notes = container_images.add([candidate], texts, time.monotonic(), lambda _: "")
    assert notes == {
        Side("images", "compose"): "compose files not read, GitHub gave no answer: o/xtool"
    }
    assert not candidate[container_images.DONE]  # the next step reads them again


def test_a_missing_image_is_asked_again_after_a_day_a_known_one_after_a_week(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setitem(image_registries.STORE, "dir", tmp_path)
    monkeypatch.setitem(image_registries.ASK, "ghcr.io", lambda *_: asked.append(1) or True)
    image = image_registries.Image("ghcr.io", "o", "tool", None)
    two_days_ago = time.time() - 2 * 24 * 3600

    def exists(record):
        (tmp_path / hashlib.sha256(b"ghcr.io/o/tool").hexdigest()).write_text(record)
        os.utime(next(tmp_path.iterdir()), (two_days_ago, two_days_ago))
        asked.clear()
        with disk_cache.run_scope():
            step = image_registries.Step(time.monotonic() + 9, 9)
            return image_registries.exists(image, step), len(asked)

    assert exists("1") == (True, 0)
    assert exists("0") == (True, 1)


def test_the_linked_compose_folder_is_read(monkeypatch):
    listed = [
        {"type": "file", "path": f"docker/compose/{name}"}
        for name in ("docker-compose.sqlite.yml", "docker-compose.yml", "notes.md")
    ]

    def read(path, **_):
        return json.dumps(listed) if path.endswith("/compose") else path

    monkeypatch.setattr(container_images.remote_search, "read_github", read)
    readme = "[files](https://github.com/o/r/tree/main/docker/compose)"
    found = container_images.linked_compose_files("o/r", readme)
    assert [text.rsplit("/", 1)[-1] for text in found] == [
        "docker-compose.yml",
        "docker-compose.sqlite.yml",
    ]
    assert container_images.linked_compose_files("o/r", "no link") == []
