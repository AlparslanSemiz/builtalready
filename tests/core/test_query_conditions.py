"""Conditions in the need (pure): excluded words and negation markers leave the search.

The Turkish samples are on purpose: the module parses Turkish queries."""

from builtalready.core import query_conditions


def test_excluded_words_and_negation_markers_are_removed():
    assert query_conditions.without_exclusions(
        "static site generator without Node.js", ["Node.js"]
    ) == ("static site generator")
    assert query_conditions.without_exclusions(
        "Docker's\u0131z çal\u0131şan, Docker kullanmadan kurulan", ["Docker"]
    ) == ("çal\u0131şan kurulan")
    assert (
        query_conditions.without_exclusions("no change without exclusions", [])
        == "no change without exclusions"
    )


def test_clean_queries_drops_empty_and_repeated_queries():
    queries = ["nodejs linter", "node", "markdown linter", "linter node"]
    assert query_conditions.clean_queries(queries, ["node.js"]) == ["linter", "markdown linter"]


def test_language_gate_uses_letters_function_words_and_suffixes():
    for text in (
        "pdf birleştirme",
        "markdown linter ve formatter",
        "dosyalari esitleyen",
        "resim kucultmek icin",
        "Zeiterfassung für kleine Teams auf dem eigenen Server",
        "JavaScript-Bibliothek zum Hochladen von Dateien per Drag and Drop",
        "outil pour fusionner des fichiers avec une interface web",
        "herramienta para comparar archivos",
        "Busco un servidor de streaming de música compatible con Subsonic y pocos recursos",
        "Quiero ejecutar en un dispositivo ARM un servidor HTTP que gaste poca memoria",
        "Ich brauche ein Audit-Log, das festhält, wer welches Feld geändert hat",
        "Preciso de um servidor de arquivos leve",
        "copias de un servidor Linux en un almacenamiento compatible con S3, con cifrado y deduplicación",
        "PYTHON DOCKER \u0130LE WEB",
    ):
        assert query_conditions.is_non_english(text), text
    for text in (
        "reverse proxy",
        "markdown linter",
        "terminal multiplexer session recorder",
        "golden file testing",
        "hidden files finder",
        "password manager for her team",
        "naïve bayes classifier library",
        "die rolling library with MIT license",
        "cost per user, pour over coffee timer",
        "Las Vegas and Los Angeles map viewer",
        "convert .las lidar files for LOS calculation",
        "naïve parser for .las lidar files",
        "Zürich LOS coverage tool",
        "read .las lidar point cloud files in Python",
        "compute RF LOS coverage from terrain DEM",
        "detect Windows reserved filenames like CON and NUL",
        "benchmark sidekiq vs que in ruby",
    ):
        assert not query_conditions.is_non_english(text), text


def test_negative_condition_markers():
    for text in (
        "linter without node",
        "no-docker? no docker",
        "dependency-free parser",
        "Docker's\u0131z",
        "bağ\u0131ml\u0131l\u0131ks\u0131z kurulum",
        "node olmas\u0131n",
        "DOCKER \u0130STEMEDEN KURULUM",
    ):
        assert query_conditions.is_conditional(text), text
    assert not query_conditions.is_conditional(
        "notebook viewer"
    ) and not query_conditions.is_conditional("annotation tool")
