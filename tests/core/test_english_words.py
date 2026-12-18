"""The English words of a need in another language (pure): the catalog count decides, passed in.

The Turkish, German and Spanish samples are on purpose: the rule reads needs in those languages."""

from builtalready.core.english_words import COMMON_MIN, NAME_MIN, english_words

ROWS = {  # catalog rows that hold the word
    "keepass": NAME_MIN + 60, "android": COMMON_MIN * 9, "linux": COMMON_MIN * 5,
    "docker": COMMON_MIN * 4, "python": COMMON_MIN * 15, "subsonic": NAME_MIN * 2,
    "sunucusu": 3, "servidor": 12, "de": COMMON_MIN + 700, "en": 1095, "s3": 1727,
    "streaming": COMMON_MIN * 2, "yocto": NAME_MIN + 40,
}  # fmt: skip


def words(text):
    return english_words(text, lambda word: ROWS.get(word, 0), filler={"for", "the"})


def test_rare_names_stay_and_common_words_of_the_other_language_go():
    assert words("KeePass uyumlu, Android için bir şifre yöneticisi") == ["keepass", "android"]
    assert words("Busco un servidor de streaming compatible con Subsonic y S3") == [
        "streaming",
        "subsonic",
        "s3",
    ]
    assert words("yocto için hafif bir web sunucusu") == []  # a rare name in lower case


def test_a_word_is_cut_at_an_apostrophe_and_split_at_hyphens():
    assert words("Docker's\u0131z yedekleme, Linux\u2019ta çal\u0131şan") == ["docker", "linux"]
    assert words("Eine Python-Bibliothek für Yocto-Images") == ["python", "yocto"]


def test_nothing_left_gives_an_empty_list():
    assert words("sunucu izleme arac\u0131 for the team") == []
