"""A compose file that starts what the need excludes."""

import pytest

from builtalready.core.judgment import judging, services

CONDITIONS = [
    {"kind": "job", "text": "analytics", "origin": "stated"},
    {"kind": "must_not", "text": "requires ClickHouse", "origin": "stated"},
]


@pytest.mark.parametrize(
    ("exclusion", "text", "image"),
    [
        ("requires ClickHouse", "  db:\n    image: clickhouse/clickhouse-server:24", "clickhouse/"),
        ("needs PostgreSQL", "    image: 'postgres:16'", "postgres:16"),
        ("requires Docker", "image: docker.io/o/app:1", ""),  # the registry's host
        ("requires a separate server", "image: clickhouse/clickhouse-server", ""),
        ("requires Redis", "  # image: redis\n  image: o/app", ""),
    ],
)
def test_only_an_image_called_like_the_excluded_thing_counts(exclusion, text, image):
    found = services.image_of(exclusion, [text])
    assert found.startswith(image) if image else found == ""


def test_a_tool_that_starts_it_is_no_fit_and_is_not_eliminated():
    states = {1: "met", 2: "unknown"}
    assert judging.label(CONDITIONS, states)[0] == "fit"
    proofs = services.suspect(CONDITIONS, states, ["image: clickhouse/clickhouse-server"])
    assert judging.label(CONDITIONS, states)[0] == "job_proven"
    assert proofs[0]["condition"] == "not: requires ClickHouse"


def test_a_settled_exclusion_stays_as_it_is():
    states = {1: "met", 2: "met"}  # "ClickHouse is optional", says the README
    assert not services.suspect(CONDITIONS, states, ["image: clickhouse/clickhouse-server"])
    assert states[2] == "met"


def test_a_compose_example_in_the_readme_counts_too():
    """Seen in a real run: norish starts PostgreSQL, but only its README has the compose file."""
    block = "```yaml\nservices:\n  db:\n    image: postgres:17-alpine\n```"
    examples = services.compose_examples(f"# tool\n{block}\n```sh\nimage: redis\n```")
    assert services.image_of("requires PostgreSQL", examples) == "postgres:17-alpine"
    assert not services.image_of("requires Redis", examples)


def test_compose_places_that_the_readme_links_to_and_valkey_for_redis():
    """paperless-ngx: its compose files start Valkey and lie in docker/compose."""
    readme = (
        "The files in [`/docker/compose`](https://github.com/o/r/tree/main/docker/compose) and "
        "[other](https://github.com/x/y/tree/main/compose), [here](./deploy/compose.yaml)"
    )
    assert services.compose_paths(readme, "o/r") == ["docker/compose", "deploy/compose.yaml"]
    image = "docker.io/valkey/valkey:9"
    assert services.image_of("requires Redis", [f"services:\n  b:\n    image: {image}\n"]) == image


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("With the default configuration, Healthchecks stores data in a **SQLite** file.", True),
        ("SQLite is used by default.", True),
        ("Data is stored in PostgreSQL by default.", False),
        ("SQLite is supported.", False),
    ],
)
def test_a_default_without_a_server(text, said):
    assert services.has_other_default(text) is said
