"""Heavy prerequisites: only clear statements of the README count (samples from real READMEs)."""

import pytest

from builtalready.core.judgment import prerequisites


@pytest.mark.parametrize(
    ("readme", "expected"),
    [
        ("- Single Go binary. Only PostgreSQL is required.", ["PostgreSQL"]),
        ("Resilience4j 3 requires Java 21.", ["Java"]),
        ("(Based on a 7B model, so it requires a GPU)", ["a GPU"]),
        ("To use kind, you will need to install docker.", ["Docker"]),
        ("## Requirements\n- Node.js 20\n- A PostgreSQL database v12.14+", ["PostgreSQL"]),
        ("Prerequisites: Docker + Docker Compose, Node.js 22, Redis", ["Redis", "Docker"]),
        ("## Requirements\n- SQLite or PostgreSQL", []),
        ("If your team is huge and you need a flexible DBMS, use MySQL", []),
        ("It does not require Docker.", []),
        ("Existing tools like Debezium require much infrastructure (Kafka).", []),
        ("Unlike others, which require Redis, it is one binary.", []),
        ("Supports PostgreSQL, MySQL and Redis.", []),
        ("- [Setup](setup.md): prerequisites, CA trust, Docker, cleanup", []),
        ("# whisper\n## Docker\n### Prerequisites\n- Docker must be installed", []),
        ("## GPU\nGPU execution requires the NVIDIA libraries", []),
        ("You need JavaScript enabled", []),
        ("## Clients\n- [Desktop App](https://x.example) (Requires Docker Desktop)", []),
        ("```\nrequires docker\n```", []),
    ],
)
def test_only_clear_requirements_count(readme, expected):
    assert prerequisites.heavy(readme) == expected


def test_a_heading_ends_the_requirements_list():
    readme = "## Requirements\n- Linux\n## Features\n- Kafka output"
    assert prerequisites.heavy(readme) == []


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Experimental, partially S3-compatible object storage", "experimental"),
        ("This project is still experimental.", "experimental"),
        ("Fast. Experimental support for Windows", ""),
    ],
)
def test_an_experimental_project_is_unfinished(text, said):
    assert prerequisites.unfinished(text) == said


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("**Status: pre-1.0 alpha.** The APIs may shift.", "alpha"),  # office-kit/xlsx
        ("Status: beta", "beta"),
        ("Status: stable, with a beta channel", ""),
        ("It shows the status of alpha and beta builds", ""),
    ],
)
def test_a_status_line_says_how_finished_it_is(text, said):
    assert prerequisites.unfinished(text) == said


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("The v4.0 series is provided as a **pre-release** and may change.", "pre-release"),
        ("Do NOT use this release in production!", "not ready for production"),
        ("Do not use the debug server in production.", ""),
        ("Install a pre-release with --pre.", ""),
    ],
)
def test_a_readme_that_is_ahead_of_the_release_says_so(text, said):
    assert prerequisites.unfinished(text) == said


def test_what_an_option_requires_is_no_requirement_of_the_tool():
    """knjcode/imgdupes: only `--faiss-cuda` needs a GPU."""
    option = "`--faiss-cuda`\n\nuses a CUDA device (requires an Nvidia GPU)\n"
    assert prerequisites.heavy(option) == []
    assert prerequisites.heavy(f"{option}\nIt requires an Nvidia GPU.") == ["a GPU"]
