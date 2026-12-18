"""The English words of a need in another language (pure): the literal catalog count decides, and
it is passed in. Turkish, German, Spanish, French and Italian samples are on purpose: the rule
reads needs in those languages."""

from builtalready.core.english_words import COMMON_MIN, NAME_MIN, english_words
from builtalready.sources import remote_search

ROWS = {  # catalog rows that hold the word itself
    "keepass": NAME_MIN + 60, "android": COMMON_MIN * 9, "linux": COMMON_MIN * 5,
    "docker": COMMON_MIN * 4, "python": COMMON_MIN * 15, "subsonic": NAME_MIN * 4,
    "servidor": NAME_MIN + 10, "streaming": COMMON_MIN * 2, "zeit": NAME_MIN * 3,
    "api": COMMON_MIN * 9,
    "audio": COMMON_MIN * 3, "ocr": NAME_MIN * 40, "ki": NAME_MIN * 7, "mit": COMMON_MIN + 260,
    "ffmpeg": COMMON_MIN + 500, "video": COMMON_MIN * 8, "pdf": COMMON_MIN * 3,
    "dateien": NAME_MIN * 2, "mass": COMMON_MIN * 2, "open": COMMON_MIN * 9,
    "source": COMMON_MIN * 9, "base": COMMON_MIN * 2, "real": COMMON_MIN * 2,
    "sdk": COMMON_MIN * 2,
}  # fmt: skip


def words(text):
    counted = []

    def counts(asked):
        counted.extend(asked)
        return {word: ROWS[word] for word in asked if word in ROWS}

    found = english_words(text, counts, remote_search.dictionary())
    assert not [word for word in counted if "+" in word or "#" in word]  # the index cannot count
    return found


def test_rare_names_stay_and_words_of_the_other_language_go():
    assert words("KeePass uyumlu, Android için bir şifre yöneticisi") == ["keepass", "android"]
    assert words("Busco un servidor de streaming compatible con Subsonic") == [
        "streaming",
        "subsonic",
    ]
    assert words("ffmpeg ile video kesmek, Linux'ta") == ["ffmpeg", "video", "linux"]


def test_capitals_name_nothing_in_german_in_capitals_or_in_two_letters():
    assert words("Ich suche ein Werkzeug für Zeit und KI mit Docker unter Linux") == [
        "docker",
        "linux",
    ]
    assert words("BUSCO UN SERVIDOR DE STREAMING PARA LINUX") == ["streaming", "linux"]
    assert words("Busco: Servidor de streaming para Linux") == ["streaming", "linux"]
    assert words("prüfen, wie groß die Dateien sind, in docker, linux") == ["docker", "linux"]
    assert words("Ein PDF-Werkzeug mit MIT-Lizenz und Python") == ["pdf", "mit", "python"]


def test_apostrophes_hyphens_and_symbols():
    assert words("Docker's\u0131z yedekleme, Linux\u2019ta çal\u0131şan") == ["docker", "linux"]
    assert words("outil de conversion d'audio pour l'API et l'OCR") == ["audio", "api", "ocr"]
    assert words("Eine Python-Bibliothek für Docker-Images") == ["python", "docker"]
    assert words("una biblioteca de C++ y C# para Linux") == []  # the search would look for "c"
    assert words("una biblioteca de C++ y C# para Linux y Docker") == ["linux", "docker"]


def test_only_terms_that_the_search_uses_count():
    assert words("busco software open source para Linux y Docker") == ["linux", "docker"]
    assert words("otomatik packages ve utilities için Docker") == []  # filler plurals
    assert words("Ein Werkzeug für Maß und Linux") == []  # ß is no ss
    assert words("una base de datos en tiempo real con Linux y Docker") == ["linux", "docker"]
    assert words("un SDK de Python para Linux") == ["sdk", "python", "linux"]


def test_one_word_or_none_left_gives_an_empty_list():
    assert words("Subsonic uyumlu bir müzik sunucusu ar\u0131yorum") == []
    assert words("sunucu izleme arac\u0131 for the team") == []
