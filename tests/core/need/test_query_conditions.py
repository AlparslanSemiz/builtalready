"""Conditions in the need (pure): excluded words and negation markers leave the search.

The Turkish samples are on purpose: the module parses Turkish queries."""

import pytest

from builtalready.core.need import query_conditions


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
        "copias de un servidor Linux en un disco compatible con S3, con cifrado y deduplicación",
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
        "ICH E2B R3 XML validator for pharmacovigilance",
        "parser for ICH M4 eCTD submissions",
        "WIR wavelet impulse response library",
        "busco alternative: job search scraper",
        "tool named Quiero for flashcards",
        "preciso time tracking",
        "suche a search engine",
        "convert .las lidar files for LOS calculation",
        "naïve parser for .las lidar files",
        "Zürich LOS coverage tool",
        "read .las lidar point cloud files in Python",
        "compute RF LOS coverage from terrain DEM",
        "detect Windows reserved filenames like CON and NUL",
        "benchmark sidekiq vs que in ruby",
    ):
        assert not query_conditions.is_non_english(text), text


@pytest.mark.parametrize(
    "need",
    [  # real needs, two per language: a request word with a second sign, or one that stands alone
        "Ich suche einen Subsonic-kompatiblen Musik-Streaming-Server, der mit wenig Ressourcen "
        "auskommt; er soll nicht auf Java basieren.",
        "Ich brauche ein Audit-Log, das festhält, wie sich meine Java-Domänenobjekte im Lauf der "
        "Zeit verändert haben, wer welches Feld geändert hat.",
        "Busco un pastebin autoalojado para nuestro equipo que funcione sin un servidor de base de "
        "datos aparte (nada de PostgreSQL, MySQL ni MongoDB).",
        "Mi pipeline de entrenamiento necesita leer fotogramas de archivos mp4 directamente a "
        "tensores de Torch, idealmente decodificados en la GPU y sin llamar a ffmpeg desde fuera.",
        "Android için KeePass veritaban\u0131 açabilen, hesap ya da bulut sunucusu "
        "gerektirmeyen bir parola yöneticisi ar\u0131yorum.",
        "Birkaç yüz sat\u0131r C ile kodlay\u0131p çözebileceğim, "
        "bağ\u0131ml\u0131l\u0131ğ\u0131 olmayan, PNG'den çok daha h\u0131zl\u0131, küçük "
        "ve kay\u0131ps\u0131z bir görüntü biçimi istiyorum.",
    ],
)
def test_real_needs_in_other_languages_stay_recognised(need):
    assert query_conditions.is_non_english(need)


def test_a_request_word_with_an_article_is_enough_and_alone_it_is_not():
    for need in (
        "Busco un servidor de correo autoalojado",
        "Preciso de um servidor de arquivos leve",
    ):
        assert query_conditions.is_non_english(need), need
    for text in (
        "tool named Quiero for flashcards",
        "busco alternative: job search scraper",
        "un de la",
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


@pytest.mark.parametrize(
    ("need", "stated"),
    [
        ("parse dates, must support German", True),
        ("Only MIT licensed date parser", True),
        ("queue that has  to run offline", True),
        ("a tool needs to work on Windows", True),
        ("wiki, no database", True),
        ("uptime monitor that does not need Docker", True),
        ("uptime monitor that doesn't need Docker", True),
        ("queue, don\u2019t use Redis", True),
        ("it shouldn't phone home", True),
        ("find imports that aren't declared", False),  # the job, like "are not"
        ("find imports that are not declared as dependencies", False),
        ("date library, not moment", True),
        ("editor but not electron", True),
        ("a queue, not just for Redis", False),
        ("node notebook for nothing", False),
        ("no-code app builder", False),
        ("read-only file system", False),
        ("I need to parse dates", False),
    ],
)
def test_a_condition_word_counts_only_as_a_whole_word(need, stated):
    assert query_conditions.states_condition(need) is stated


def test_a_word_of_six_letters_with_a_turkish_suffix_is_not_english():
    assert query_conditions.is_non_english("find evleri on a map")
    assert not query_conditions.is_non_english("find homes on a map")


def test_only_an_exclusion_of_one_thing_names_it():
    texts = ["requires Redis", "Docker", "needs a GPU", "macOS only", "requires a paid account"]
    assert query_conditions.excluded_names(texts) == {"redis", "docker", "gpu"}


@pytest.mark.parametrize(
    ("need", "refused"),
    [
        ("web analytics, not Matomo, must not need Docker", ["docker", "matomo"]),
        ("cache that doesn't require Redis", ["redis"]),
        ("queue, should not depend on a Redis server", ["redis"]),
        ("env validation without using zod", ["zod"]),
        ("I do not need docker images", []),
        ("date library, not only for browsers", []),
        ("find imports that are not declared", []),
    ],
)
def test_what_a_need_refuses_in_plain_words(need, refused):
    assert query_conditions.refused_words(need) == refused


@pytest.mark.parametrize(
    ("need", "stated"),
    [
        ("cron parser in TypeScript, with time zone support", True),
        ("Datumsbibliothek für JavaScript mit Zeitzonen, nicht moment", True),
        ("bibliothèque de graphiques pour React sans d3", True),
        ("Bibliothek für Diagramme", False),
        ("sans serif font viewer", False),
        ("tech support ticket system", False),
    ],
)
def test_a_condition_is_seen_in_other_wordings_and_languages(need, stated):
    assert query_conditions.states_condition(need) is stated


@pytest.mark.parametrize(
    ("need", "stated"),
    [
        ("cron parser with time zones", True),
        ("MIT-licensed PDF text extractor", True),
        ("job queue that works on Windows", True),
        ("PDF text extraction for Python 3.10", True),
        ("retry library for python", False),
        ("carousel component for React", False),
    ],
)
def test_more_wordings_of_a_condition(need, stated):
    assert query_conditions.states_condition(need) is stated


def test_the_conditions_are_named_in_the_words_of_the_need():
    need = "resumable file upload with progress bar, must not need a server"
    assert query_conditions.stated(need) == ["with progress bar", "must not need a server"]
    assert query_conditions.stated("carousel for React") == []


@pytest.mark.parametrize(
    ("need", "stated"),
    [
        ("ses kayd\u0131n\u0131 yaz\u0131ya dök, bulutsuz", True),
        ("monitor de contenedores sin docker", True),
        ("fast sin and cos approximation", False),
        ("sin(x) lookup table", False),
    ],
)
def test_without_in_turkish_and_spanish(need, stated):
    assert query_conditions.states_condition(need) is stated


@pytest.mark.parametrize(
    ("need", "things"),
    [
        ("uptime monitor with status page, not uptime kuma", ["uptime kuma"]),
        ("uptime monitor without uptime kuma", ["uptime kuma"]),
        ("queue without Redis for node", ["redis"]),
        ("photo library, not Immich", ["immich"]),
    ],
)
def test_the_whole_name_of_what_is_refused(need, things):
    assert query_conditions.refused_things(need) == things


def test_an_excluded_name_of_two_words_counts():
    texts = ["Uptime Kuma", "requires Google Cloud", "macOS only", "requires a paid account"]
    assert query_conditions.excluded_names(texts) == {"uptime kuma", "google cloud"}


def test_a_refused_clause_is_named_beside_another_condition():
    """Only "with OCR" was listed as not checked; the cloud was lost without a word."""
    need = "scanned PDF to searchable PDF with OCR on the command line, not a cloud service"
    assert query_conditions.stated(need) == ["with OCR on the command line", "not a cloud service"]
    assert query_conditions.stated("date library, not just browsers") == []


def test_zero_is_a_condition_and_the_next_run_is_none():
    need = "parse cron expressions and compute the next run in a time zone, zero dependencies"
    assert query_conditions.stated(need) == ["zero dependencies"]
    assert query_conditions.stated("a viewer that runs in the terminal")


@pytest.mark.parametrize(
    ("need", "name"),
    [
        ("PDF faturalardan tablo veren kütüphane, Java gerektirmesin", "java"),
        ("Webanalyse zum selbst hosten ohne Docker", "docker"),
        ("file d'attente de tâches pour Node, sans Redis", "redis"),
    ],
)
def test_an_exclusion_in_another_language_is_named(need, name):
    assert name in query_conditions.refused_things(need)
    assert "function" not in query_conditions.refused_things(
        "fast sin function for microcontrollers"
    )


def test_what_a_tool_must_tolerate_is_a_condition():
    need = "apply unified diff patches in Python, tolerant to wrong line numbers"
    assert query_conditions.states_condition(need)
