"""The container image of a repository: strict references, the name rule and the two strengths
(pure; the README lines are real ones)."""

import time
from datetime import date

import pytest

from builtalready.core.install import image_text, images, ownership
from builtalready.core.install.image_text import Image, compose_references, parse, readme_references

IMMICH_COMPOSE = """name: immich

services:
  immich-server:
    container_name: immich_server
    image: ghcr.io/immich-app/immich-server:${IMMICH_VERSION:-release}
    # extends:
    volumes:
      - ${UPLOAD_LOCATION}:/data

  immich-machine-learning:
    image: ghcr.io/immich-app/immich-machine-learning:${IMMICH_VERSION:-release}

  redis:
    image: docker.io/valkey/valkey:9@sha256:1789cb9924bde095461d6d1f4543deefa5929aaff7808a86f4b8f0f2

volumes:
  model-cache:
"""
REDIS_PY = """Start a redis via docker (for Redis versions >= 8.0):

```bash
docker run -p 6379:6379 -it redis:latest
```

docker run -p 6379:6379 -it redis/redis-stack:latest
"""
POSTGRES_EXPORTER = """[![Docker Pulls](https://img.shields.io/docker/pulls/prometheuscommunity/postgres-exporter.svg)](https://hub.docker.com/r/prometheuscommunity/postgres-exporter/tags)
docker run --net=host -it --rm -e POSTGRES_PASSWORD=password postgres
docker run \\
  --net=host \\
  -e DATA_SOURCE_URI="localhost:5432/postgres?sslmode=disable" \\
  quay.io/prometheuscommunity/postgres-exporter
"""
VAULTWARDEN = """[![Docker Pulls](https://img.shields.io/docker/pulls/vaultwarden/server.svg?style=for-the-badge)](https://hub.docker.com/r/vaultwarden/server)
published to [ghcr.io](https://github.com/dani-garcia/vaultwarden/pkgs/container/vaultwarden) and [quay.io](https://quay.io/repository/vaultwarden/server).
docker pull vaultwarden/server:latest
docker run --detach --name vaultwarden --env DOMAIN="https://vw.example" vaultwarden/server:latest
"""


def _image(reference: str) -> Image:
    image = parse(reference)
    assert image is not None
    return image


def _names(found):
    return [(image.name, image.tag, source) for image, source in found]


@pytest.mark.parametrize(
    ("reference", "expected"),
    [
        ("redis", ("docker.io/library/redis", None)),
        ("redis:7.4", ("docker.io/library/redis", "7.4")),
        ("vaultwarden/server:latest", ("docker.io/vaultwarden/server", None)),
        ("index.docker.io/a/b", ("docker.io/a/b", None)),
        ("ghcr.io/o/x:${VERSION:-release}", ("ghcr.io/o/x", "release")),
        ("ghcr.io/o/x:$VERSION", ("ghcr.io/o/x", None)),
        (f"quay.io/k/k:26.0@sha256:{'a' * 64}", ("quay.io/k/k", "26.0")),  # the tag stays apart
        ("lscr.io/linuxserver/sonarr", ("lscr.io/linuxserver/sonarr", None)),
        ("changedetection.io", ("docker.io/library/changedetection.io", None)),
        ("${REGISTRY:-ghcr.io}/${OWNER:-o}/x:${V:-1.0}-alpine", ("ghcr.io/o/x", "1.0-alpine")),
        ("${IMAGE:-o/x:2}", ("docker.io/o/x", "2")),
        ("ghcr.io/o/x:${VERSION}", ("ghcr.io/o/x", None)),
    ],
)
def test_a_reference_names_its_registry_namespace_and_name(reference, expected):
    image = parse(reference)
    assert image is not None
    assert (image.name, image.tag) == expected


@pytest.mark.parametrize(
    "reference",
    [
        "ghcr.io@evil.example/a/b",  # user info
        "user:pass@ghcr.io/a/b",
        "localhost:5000/a/b",  # port
        "ghcr.io:443/a/b",
        "localhost/a",
        "ghcr.io/../../users/x",  # path
        "ghcr.io/a/b&scope=repository:x/y:push",  # query smuggling
        "ghcr.io/a/b?x=1",
        "ghcr.io/a/b#x",
        "ghcr.io/a%2Fb/c",
        "ghcr.io/a/b\\c",
        "ghcr.io/a/b c",
        "ghcr.io/a/b\nc",
        "Ghcr.io/a/b",  # upper case
        "ghcr.io/Immich-App/immich",
        "gcr.io/a/b",  # another host
        "evil.example/a/b",
        "ghcr.io/a/b/c",  # deeper paths are dropped
        "a/b/c",
        "ghcr.io/a",
        "ghcr.io/.a/b",
        "ghcr.io/a-/b",
        "ghcr.io/a/" + "b" * 129,  # too long
        "x" * 300,
        "ghcr.io/a/b:tag/with/slash",
        "ghcr.io/a/b:-bad",
        "a/b:1@sha256:abc",  # broken digest
        "${REGISTRY}/a/b",
        "ghcr.io/o/x:${V}-alpine",  # a part of the tag unknown: not a silently cut tag
        "lscr.io/acme/sonarr",  # lscr.io is linuxserver's only
        "*anchor",
    ],
)
def test_a_hostile_reference_is_dropped_before_any_request(reference):
    assert parse(reference) is None


def test_the_readme_names_images_in_commands_lines_links_and_badges():
    found = readme_references(VAULTWARDEN)
    assert [_image(ref).name for ref in found] == [
        "docker.io/vaultwarden/server",  # docker pull
        "docker.io/vaultwarden/server",  # docker run, after options with values
        "docker.io/vaultwarden/server",  # hub link
        "docker.io/vaultwarden/server",  # badge without `.svg`
        "quay.io/vaultwarden/server",  # quay.io/repository/ page
        "ghcr.io/dani-garcia/vaultwarden",  # GitHub's package page
    ]


def test_a_continued_docker_run_skips_options_with_values():
    commands = readme_references(POSTGRES_EXPORTER)[:2]  # commands come first
    assert commands == ["postgres", "quay.io/prometheuscommunity/postgres-exporter"]


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("docker run --quiet o/xtool server", ["o/xtool"]),
        ("Start it with docker run o/xtool.", ["o/xtool"]),
        ("docker run -dit --rm o/xtool", ["o/xtool"]),
        ("docker run -d --name x -p 80:80 --net=host o/xtool serve", ["o/xtool"]),
        ("docker run --unknown-option o/xtool server", []),  # its value or the image? none
        ("docker run -dp 80:80 o/xtool", []),
    ],
)
def test_an_unknown_docker_run_option_gives_no_image(command, expected):
    assert readme_references(command) == expected


def test_compose_services_give_their_images_and_a_built_service_is_skipped():
    built = "services:\n  app:\n    build: .\n    image: o/app\n  db:\n    image: postgres:16\n"
    assert compose_references(built) == ["postgres:16"]
    published = "services:\n  app:\n    build: .\n    image: ghcr.io/o/app:${V:-2}\n"
    assert compose_references(published) == ["ghcr.io/o/app:${V:-2}"]  # built and published
    anchored = "services:\n  app:\n    image: &app ghcr.io/o/app\n  b:\n    image: *app\n"
    assert [_image(ref).name for ref in compose_references(anchored)[:1]] == ["ghcr.io/o/app"]
    assert parse(compose_references(anchored)[1]) is None  # an alias: dropped
    nested = "services:\n  app:\n    deploy:\n      image: nested/no\n"
    assert compose_references(nested) == []
    assert compose_references("x-anchor:\n  image: o/x\n") == []  # not under services
    assert len(compose_references(IMMICH_COMPOSE)) == 3


def test_the_service_gets_its_images_with_the_tag_of_the_compose_file():
    found = images.stated("", [IMMICH_COMPOSE], "immich-app/immich", fork=False)
    assert _names(found) == [
        ("ghcr.io/immich-app/immich-server", "release", "compose"),
        ("ghcr.io/immich-app/immich-machine-learning", "release", "compose"),
    ]  # valkey: not the project's


@pytest.mark.parametrize(
    ("repo", "readme"),
    [
        ("redis/redis-py", REDIS_PY),  # redis, redis/redis-stack
        ("qdrant/qdrant-client", "docker run -p 6333:6333 qdrant/qdrant:latest"),
        ("prometheus-community/postgres_exporter", "docker run -it --rm postgres"),
        ("oliver006/redis_exporter", "docker run -d --name redis redis:7"),
        ("grafana/loki", "image: grafana/grafana:latest"),
    ],
)
def test_a_client_or_exporter_does_not_get_the_image_of_the_server(repo, readme):
    assert images.stated(readme, [], repo, fork=False) == []


def test_an_exporter_gets_its_own_image():
    found = images.stated(POSTGRES_EXPORTER, [], "prometheus-community/postgres_exporter", False)
    assert [image.name for image, _ in found] == [
        "quay.io/prometheuscommunity/postgres-exporter",
        "docker.io/prometheuscommunity/postgres-exporter",
    ]


def test_a_library_with_a_compose_file_for_its_tests_gets_nothing():
    tests = "services:\n  redis:\n    image: redis:8\n  stack:\n    image: redis/redis-stack\n"
    assert images.stated("", [tests], "redis/redis-py", fork=False) == []


@pytest.mark.parametrize("fork", [True, None])
def test_a_fork_or_an_unknown_repository_gets_no_image_from_its_text(fork):
    readme = "docker run -d someone/uptime-kuma:2"
    assert images.stated(readme, [], "someone/uptime-kuma", fork) == []
    assert images.stated(readme, [], "someone/uptime-kuma", False) != []


def test_the_namespace_counts_only_if_the_last_part_says_nothing_else():
    assert images.belongs(_image("vaultwarden/server"), "dani-garcia/vaultwarden")
    assert not images.belongs(_image("ghcr.io/appwrite/hansi"), "appwrite/appwrite")


def test_an_image_named_like_the_repository_makes_longer_names_side_images():
    compose = (
        "services:\n  web:\n    image: ghcr.io/k/karakeep\n"
        "  c:\n    image: ghcr.io/k/karakeep-chrome\n"
    )
    named = images.stated("", [compose], "k/karakeep", False)
    found = dict.fromkeys(["ghcr.io/k/karakeep", "ghcr.io/k/karakeep-chrome"], True)
    assert [entry["name"] for entry in images.decide("k/karakeep", named, found)] == [
        "ghcr.io/k/karakeep"
    ]


def test_side_images_are_told_among_the_images_that_exist():
    compose = "services:\n  a:\n    image: acme/myapp\n  b:\n    image: ghcr.io/acme/myapp-server\n"
    named = images.stated("", [compose], "acme/myapp", False)
    found = {"docker.io/acme/myapp": False, "ghcr.io/acme/myapp-server": True}
    assert [entry["name"] for entry in images.decide("acme/myapp", named, found)] == [
        "ghcr.io/acme/myapp-server"
    ]


@pytest.mark.parametrize(
    ("repo", "image", "expected"),
    [
        ("acme/mail", "stalwartlabs/mail-server", False),  # a README that compares itself
        ("acme/proxy", "nginxproxy/nginx-proxy", False),
        ("myuser/ollama", "ollama/ollama", False),  # a wrapper
        ("dani-garcia/vaultwarden", "vaultwarden/server", True),  # the project's namespace
        ("go-gitea/gitea", "gitea/gitea", True),  # the owner is named after the project
        ("mealie-recipes/mealie", "hkotel/mealie", True),
        ("AdguardTeam/AdGuardHome", "adguard/adguardhome", True),  # one starts with the other
        ("Stirling-Tools/Stirling-PDF", "stirlingtools/stirling-pdf", True),  # separators aside
        ("prometheus/prometheus", "prom/prometheus", True),
        ("hargata/lubelog", "ghcr.io/hargata/lubelogger", True),  # the start, owner's ghcr.io
        ("hargata/lubelog", "docker.io/hargata/lubelogger", False),
        ("cloudnative-pg/cloudnative-pg", "ghcr.io/cloudnative-pg/postgresql", False),
    ],
)
def test_a_stated_image_needs_more_than_a_shared_word(repo, image, expected):
    assert images.belongs(_image(image), repo) is expected


@pytest.mark.parametrize(
    ("repo", "image", "expected"),
    [
        ("home-assistant/core", "ghcr.io/home-assistant/core", True),
        ("home-assistant/core", "docker.io/someone/core", False),  # a common word needs the owner
        ("n8n-io/n8n", "docker.io/n8nio/n8n", False),  # too short without the owner
        ("n8n-io/n8n", "ghcr.io/n8n-io/n8n", True),
        ("dgtlmoon/changedetection.io", "ghcr.io/dgtlmoon/changedetection.io", True),
    ],
)
def test_a_short_or_common_repository_name_needs_the_owner_as_namespace(repo, image, expected):
    assert images.belongs(_image(image), repo) is expected


def test_the_owner_name_counts_only_if_the_repositorys_own_text_names_it():
    assert [i.name for i in images.owner_images("myproduct/app")] == ["ghcr.io/myproduct/app"]
    readme = "docker run ghcr.io/miniflux/miniflux:latest"
    named = images.stated(readme, [], "miniflux/v2", False)
    found = {"ghcr.io/miniflux/miniflux": True, "ghcr.io/miniflux/v2": False}
    assert images.decide("miniflux/v2", named, found) == [
        {"name": "ghcr.io/miniflux/miniflux", "confirmed_by": "owner", "stated_in": "readme"}
    ]
    assert images.stated(readme, [], "jellyfin/jellyfin-web", False) == []  # a name: its own


def test_only_the_owners_ghcr_namespace_confirms_and_it_comes_first():
    named: list[images.Found] = [
        (Image("ghcr.io", "k8s-at-home", "sonarr", None), "readme"),  # a third party's
        (Image("docker.io", "linuxserver", "sonarr", "4"), "readme"),
    ]
    found = {"ghcr.io/sonarr/sonarr": True, "ghcr.io/k8s-at-home/sonarr": True}
    assert images.decide("Sonarr/Sonarr", named, found) == [
        {"name": "ghcr.io/sonarr/sonarr", "confirmed_by": "owner"},
        {"name": "ghcr.io/k8s-at-home/sonarr", "confirmed_by": None, "stated_in": "readme"},
    ]  # linuxserver/sonarr was not found (or not checked): left out


def test_an_image_in_a_docker_hub_namespace_of_the_owners_name_is_only_stated():
    named: list[images.Found] = [(Image("docker.io", "o", "xtool", None), "readme")]
    found = {"docker.io/o/xtool": True}
    assert images.decide("o/xtool", named, found)[0]["confirmed_by"] is None


def test_at_most_three_images():
    named: list[images.Found] = [
        (Image("docker.io", "o", f"x-{i}", None), "readme") for i in range(4)
    ]
    found = {image.name: True for image, _ in named}
    assert len(images.decide("o/x", named, found)) == images.SHOWN


def test_the_table_never_calls_a_stated_image_confirmed():
    candidate = {
        "name": "o/x",
        "images": [
            {"name": "ghcr.io/o/x", "tag": "release", "confirmed_by": "owner"},
            {"name": "docker.io/o/x", "confirmed_by": None, "stated_in": "readme"},
            {"name": "quay.io/o/x", "confirmed_by": None, "stated_in": "compose"},
        ],
    }
    line = ownership.lines([candidate])[-1]
    assert line == (
        "- o/x: ghcr.io/o/x:release (image, published by the GitHub owner) · docker.io/o/x "
        "(image, named in its README) · quay.io/o/x (image, named in its compose file)"
    )
    assert "confirmed" not in line.split("·", 1)[1].lower()


def test_an_image_not_updated_for_three_years_is_stale():
    today = date(2026, 12, 18)
    assert images.is_stale("2023-01-02T10:00:00Z", today)
    assert not images.is_stale("2025-11-03T13:49:52Z", today)
    assert not images.is_stale(None, today)


HOSTILE = {
    "commands": lambda n: "docker run -e x " * n,
    "options": lambda n: "docker run " + "-v a " * n,
    "image lines": lambda n: ("  image: " + "a" * 300 + "\n") * n,
    "links": lambda n: "hub.docker.com/r/" + "a." * n,
    "ghcr": lambda n: "ghcr.io/" + "a-" * n,
    "packages": lambda n: "github.com/" + "a" * 39 + "/b/pkgs/container/" * n,
    "badges": lambda n: "shields.io/docker/pulls/" + "a" * n,
    "compose": lambda n: "services:\n" + "  s:\n    image: x\n" * n,
    "deep compose": lambda n: "services:\n" + "".join(" " * (i % 50) + "a:\n" for i in range(n)),
}
READS = {
    "readme": readme_references,
    "compose": compose_references,
    "stated": lambda text: images.stated(text, [text], "o/x", False),
}


def _seconds(read, text):
    """The fastest of three runs: one slow run (another process, the collector) proves nothing."""
    times = []
    for _ in range(3):
        start = time.perf_counter()
        read(text)
        times.append(time.perf_counter() - start)
    return min(times)


@pytest.mark.parametrize("shape", HOSTILE)
def test_hostile_texts_take_linear_time(shape):
    """Sixteen times the input takes about sixteen times as long (a quadratic pattern takes 256). A
    machine can be twice as slow after the first milliseconds, so the span is wide."""
    for read in READS.values():
        small, large = (_seconds(read, HOSTILE[shape](n)) for n in (500, 8_000))
        assert large < 64 * max(small, 1e-4), (shape, small, large)


def test_a_reference_longer_than_any_real_one_is_dropped():
    part = "a" * 128  # each part alone is allowed
    assert parse(f"ghcr.io/o/{part}") is not None
    assert parse(f"ghcr.io/{part}/{part}") is None


def test_a_later_mention_with_a_tag_completes_an_image_named_without_one():
    readme = "docker pull ghcr.io/o/tool\n"
    compose = ["services:\n  a:\n    image: ghcr.io/o/tool:2.1\n"]
    ((image, where),) = images.stated(readme, compose, "o/tool", False)
    assert (image.tag, where) == ("2.1", "readme")


@pytest.mark.parametrize(
    ("text", "tag"),
    [
        ("v5.6.19-arm", None),
        ("1.2-linux-amd64", None),
        ("arm64v8", None),
        ("v2-alarm", "v2-alarm"),
        ("dev", None),
    ],
)
def test_the_tag_of_one_processor_is_not_given(text, tag):
    assert image_text._tag(text) == (True, tag)
