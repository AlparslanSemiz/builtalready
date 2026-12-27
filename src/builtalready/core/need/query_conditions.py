"""Conditions in the need (pure).

Excluded terms are removed from search queries, so "without Docker" does not pull the excluded tool
up. A language gate also sends queries in other languages and short queries with a negative
condition to the model. The word lists hold general Turkish and English function words on purpose
(they parse Turkish queries); no tool or exam query is named. The Turkish dotless i and the
typographic apostrophe are written as escapes only because ruff flags them as confusable.
"""

import itertools
import re
from collections.abc import Iterable

NEGATED = frozenset(
    {"without", "no", "not", "except", "excluding", "non", "avoid", "olmas\u0131n", "olmasin",
     "olmadan", "kullanmadan", "gerektirmeyen", "istemeden", "hariç", "haric", "değil", "degil"}
)  # fmt: skip
TR_WORDS = frozenset(  # words that are also English ("her", "de") are left out
    {"ve", "ile", "için", "icin", "bir", "şu", "olan", "gibi", "veya", "laz\u0131m", "lazim",
     "istiyorum", "ar\u0131yorum", "ariyorum", "yapan", "eden", "araç", "arac", "arac\u0131",
     "araci", "kütüphane", "kutuphane", "bana", "nas\u0131l", "nasil", "hangi", "tüm", "tum",
     "çok", "cok", "olmal\u0131", "olmali", "yerel", "dosya", "otomatik", "kendi"}
)  # fmt: skip
# function words and "tool", "library" of other languages; words that are also English are left out
OTHER_WORDS = frozenset(
    {"für", "und", "zum", "zur", "eine", "einen", "einem", "eigenen", "nicht", "ohne", "oder",
     "werkzeug", "bibliothek", "avec", "dans", "une", "outil", "logiciel", "bibliothèque", "una",
     "herramienta", "biblioteca", "della", "strumento", "libreria", "senza", "uma", "ferramenta",
     "necesita"}
)  # fmt: skip
# how a request starts in Spanish, Portuguese and German; some are also English words or names
# ("ICH E2B", "suche a search engine"), so one alone needs a second sign of the other language
# (only "necesita", in OTHER_WORDS, counts alone: a Spanish need has no other sign)
REQUEST_WORDS = frozenset(
    {"busco", "buscamos", "quiero", "queremos", "necesito", "necesitamos", "quero", "preciso",
     "ich", "wir", "brauche", "suche", "möchte"}
)  # fmt: skip
# Spanish function words that are also English words, formats or names (".las" files, LOS, CON,
# the que gem, Las Vegas): two of them count, and only next to a word with a non-ASCII letter
AMBIGUOUS = frozenset({"para", "que", "los", "las", "con"})
# articles and prepositions that count only together with a request word ("Busco un servidor",
# "Preciso de um servidor"), never alone
WITH_REQUEST = frozenset(
    {"un", "una", "de", "el", "la", "um", "uma", "ein", "eine", "und", "mit", "für"}
)
TR_SUFFIX = ("lari", "leri", "lar\u0131", "mas\u0131n", "mesin", "madan", "meden", "iyor", "uyor",
             "abilen", "ebilen", "yacak", "yecek", "s\u0131n\u0131", "sini", "\u0131nda",
             "inde")  # fmt: skip
NEGATING_SUFFIX = ("s\u0131z", "siz", "suz", "süz")  # Turkish "-siz": "dependency-free"
# words that state a condition; "read-only" and "no-code" are kinds of tools, "I need to parse
# dates" is the job itself, and a bare "not" often describes the job ("imports that are not
# declared"), so it counts only after a comma or "but" ("date library, not moment")
STATED = re.compile(
    r"(?<![\w-])(?:must|without|only|except|excluding|never|no|zero|(?:do|does|should|must)(?:\s+not|n['\u2019]t)|has\s+to|needs\s+to"
    r"|(?:(?<=, )|(?<=,)|but\s+)not(?!\s+(?:only|just|necessarily))"
    r"|toleran(?:t\s+(?:to|of)|ce\s+for)|tolerat(?:es|ing)|robust\s+(?:to|against)|even\s+(?:if|when|with)"
    r"|supports|supporting|honou?rs|honou?ring|respects|respecting|compatible\s+with"
    r"|in\s+(?:node|node\.js|deno|bun|the\s+browser)"
    r"|(?<!\bi )(?<!\bwe )(?<!\byou )need\s+to)(?![\w-])",
    re.IGNORECASE,
)
# "cron parser with time zones", "that runs on Windows", "MIT-licensed", "for Python 3.10"
PHRASE = 8  # words of a condition that are repeated
DEMANDED = re.compile(
    r"\b(?:with|backed\s+by)\s+\w"
    r"|(?<!next )(?<!last )(?<!previous )\b(?:works?|working|runs?|running)"
    r"\s+(?:on|with|under|in|offline|without)\b"
    r"|\b(?:mit|apache|bsd|gpl|permissive(?:ly)?)(?:[\s-]+(?:2\.0\s+)?licen[cs]ed?)\b"
    r"|\b[a-z]+\s+\d+\.\d+\b",
    re.IGNORECASE,
)
# "without", "no", "must" in the languages that `is_non_english` knows; read only in such a need
FOREIGN_NO = frozenset(
    {"nicht", "ohne", "kein", "keine", "keinen", "nur", "muss", "sans", "pas", "sauf", "sin", "no",
     "solo", "excepto", "senza", "non", "sem", "não", "nao", "olmas\u0131n", "olmasin", "olmadan",
     "gerektirmeyen", "gerektirmesin", "hariç", "haric", "değil", "degil", "sadece", "yaln\u0131z"}
)  # fmt: skip
# "ohne Docker", "sans Redis", "Java gerektirmesin"
REFUSED_ABROAD = re.compile(
    r"\b(?:ohne|sans|sin|senza|sem|zonder)\s+([\w.+#-]+)"
    r"|([\w.+#-]+)\s+(?:gerektirme|kullanma|isteme|olmadan\b|olmas[\u0131i]n\b)",
    re.IGNORECASE,
)
REFUSED = re.compile(
    r"(?<![\w-])(?:without|except(?:\s+for)?|excluding|other\s+than|anything\s+but|apart\s+from|aside\s+from|unlike"
    # "alternative to Notion" and "instead of Notion" need the name to search
    r"|rather\s+than|minus|besides|avoid(?:s|ing)?"
    r"|(?:do\s+not|don['\u2019]t)\s+(?:suggest|recommend|want|list|show)"
    r"|(?:must|should|does|may)(?:\s+not|n['\u2019]t)\s+(?:need|require|use|depend\s+on|rely\s+on))\s+"
    r"(?:(?:using|requiring|needing|running|installing|a|an|any|the|our|my|internal|existing|old)\s+){0,4}"
    r"(?!(?:it|them|this|that|these|those|one|to)\b)([\w.+#-]+)",
    re.IGNORECASE,
)
# "date library, not moment", ", no Java", "ohne PHP": only a single word that ends its clause
REFUSED_NAME = re.compile(
    r"(?:(?:,\s*|\bbut\s+)not\s+(?!(?:only|just|necessarily)\b)|,\s*no\s+|\b(?:ohne|sans|senza|sin)\s+)"
    r"([\w.+#-]+)(?=\s*(?:[,;]|$))",
    re.IGNORECASE,
)
# "log viewer not Acme-internal", without a comma: only what is written as a name
# "log viewer not acmevault": a plain word stays and is named in the notice; "imports that are not
# declared" is the job
VERBS = ("is", "are", "do", "does", "be", "if", "or", "was", "were", "has", "can", "will")
REFUSED_LAST = re.compile(
    "".join(rf"(?<!\b{verb})" for verb in VERBS) + r"\s+not\s+([\w.+#-]+)\s*$", re.IGNORECASE
)
REFUSED_PROPER = re.compile(
    r"\b(?i:not|no|never|skip|exclude|ignore)\s+(?i:(?:our|my|the|an?|use|using|internal|called|named|from|by)\s+){0,3}"
    r"((?=[\w.+#-]*[A-Z]|[\w.]*\w-\w)[\w.+#-]+)"
)
# "we already have Acme-vault and do not want it", "Acme-vault is out of the question"
_NAME = r"((?=[\w.+#-]*[A-Z]|[\w.]*\w-\w)[\w.+#-]+)"
REFUSED_BEFORE = re.compile(
    rf"(?<![\w-]){_NAME}(?:\s+[\w-]+){{0,3}}?,?\s+(?i:(?:and|but|which)\s+(?:we\s+|i\s+)?"
    r"(?:do\s+not|don['\u2019]t|cannot|can['\u2019]t)\s+(?:want|use|need|like)(?:\s+(?:it|to\s+use\s+it))?\b"
    r"|is\s+(?:out\s+of\s+the\s+question|not\s+(?:allowed|an\s+option|wanted)|no\s+option|forbidden|banned|excluded))"
)
NAME_SHAPE = re.compile(r"[A-Z0-9]|\w[-.]\w")
NAME_WORDS = 3  # of the name of a tool: "uptime kuma"
# ", not uptime kuma"
REFUSED_PHRASE = re.compile(
    r"(?:,\s*|\bbut\s+)not\s+(?!(?:only|just|necessarily|a|an|the|in|for|on|too)\b)([\w.+#-]+(?:\s+[\w.+#-]+){1,2})"
    r"(?=\s*(?:[,;.]|$))",
    re.IGNORECASE,
)
REFUSING = (REFUSED, REFUSED_NAME, REFUSED_LAST, REFUSED_PROPER, REFUSED_BEFORE)
EXCLUDED_NAME = re.compile(
    r"(?:(?:requires|needs|uses|depends\s+on|based\s+on|built\s+on)\s+)?(?:an?\s+)?([\w.+#-]+)",
    re.IGNORECASE,
)
# "Uptime Kuma", "requires Google Cloud": each word with a capital letter
WHOLE_NAME = re.compile(
    r"(?:(?:requires|needs|uses|(?:depends|based|built)\s+on|is)\s+)?"
    r"([A-Z][\w.+#-]*(?:\s+[A-Z0-9][\w.+#-]*){1,2})"
)
WORD = re.compile(r"[\w.+#'\u2019-]+")


def _base_word(word: str) -> str:
    """Lower-case a word and drop an apostrophe suffix (Docker'siz) and trailing punctuation."""
    return re.split(r"['\u2019]", _fold(word), maxsplit=1)[0].strip(".-")


def _fold(word: str) -> str:
    """Case-fold; the Turkish capital dotted I (U+0130) becomes a plain i, not i + U+0307."""
    return word.casefold().replace("\u0307", "")


def is_non_english(text: str) -> bool:
    """Tell whether the need is probably not in English: at least a third of its words have a
    non-ASCII letter, or one is a common Turkish, German, French, Spanish, Italian or Portuguese
    word or (6+ letters) has a Turkish suffix. A single borrowed word ("naïve bayes classifier
    library") does not count; a word in capitals in a text that is not in capitals is an acronym
    or a name (ICH, DIE, CON); a `REQUEST_WORDS` word needs a second sign of the other language
    (also a `WITH_REQUEST` article or preposition);
    `AMBIGUOUS` words count only twice and next to a non-ASCII letter ("Las Vegas and Los
    Angeles" is English)."""
    words = [_base_word(word) for word in WORD.findall(text)]
    foreign = sum(any(char.isalpha() and not char.isascii() for char in word) for word in words)
    if foreign * 3 >= max(len(words), 1):
        return True
    candidates = _function_word_candidates(text)
    if foreign and sum(word in AMBIGUOUS for word in candidates) >= 2:
        return True
    if any(word in TR_WORDS | OTHER_WORDS or _has_turkish_suffix(word) for word in candidates):
        return True
    requests = [word for word in candidates if word in REQUEST_WORDS]
    if not requests:
        return False
    return bool(
        foreign
        or len(set(requests)) >= 2
        or any(word in AMBIGUOUS | WITH_REQUEST for word in candidates)
        or not all(word.isascii() for word in requests)
    )


def _function_word_candidates(text: str) -> list[str]:
    """The words that may be function words: those in capitals are left out, unless the whole
    text is in capitals."""
    raw = WORD.findall(text)
    shouting = sum(word.isupper() for word in raw) * 2 > len(raw)
    return [_base_word(word) for word in raw if shouting or not (word.isupper() and len(word) >= 2)]


def _has_turkish_suffix(word: str) -> bool:
    return len(word) >= 6 and word.endswith(TR_SUFFIX)


def is_conditional(text: str) -> bool:
    """Tell whether the text has a negative condition: without, no, a Turkish negation word or
    "-siz" suffix, or "x-free"."""
    for raw in WORD.findall(text):
        base, folded = _base_word(raw), _fold(raw)
        if (
            base in NEGATED
            or base.endswith("-free")
            or (len(folded) >= 6 and folded.endswith(NEGATING_SUFFIX))
        ):
            return True
    return False


REFUSING_CLAUSE = re.compile(r"(?:but\s+)?not?\s+(?!(?:only|just|necessarily|matter)\b)\w", re.I)


def stated(text: str) -> list[str]:
    """The conditions as the need words them, each from its first word to the end of its clause:
    "with progress bar". Empty if none is recognized, also in another language."""
    found: list[str] = []
    for number, clause in enumerate(re.split(r"[,;]\s*", text)):
        if number and REFUSING_CLAUSE.match(clause):  # ", not a cloud service"
            found.append(" ".join(clause.split()[:PHRASE]))
            continue
        places = [match.start() for rule in (STATED, DEMANDED) if (match := rule.search(clause))]
        if places:
            found.append(" ".join(clause[min(places) :].split()[:PHRASE]))
    return found


def states_condition(text: str) -> bool:
    """Tell whether the need states a condition that name and description cannot prove."""
    if STATED.search(text) or DEMANDED.search(text):
        return True
    words = [(_base_word(word), _fold(word)) for word in WORD.findall(text)]
    if any(len(word) >= 6 and word.endswith(NEGATING_SUFFIX) for _, word in words):
        return is_non_english(text)  # Turkish "bulutsuz": without a cloud
    bases = {base for base, _ in words}
    if "sin" in bases and bases & (WITH_REQUEST | AMBIGUOUS):  # alone it is the sine
        return True
    return is_non_english(text) and any(base in FOREIGN_NO for base, _ in words)


def excluded_phrases(excluded: Iterable[str]) -> set[str]:
    """Return the words of the excluded items, the parts of dotted names and the joined form
    (node.js → node.js, node, js, nodejs)."""
    words: set[str] = set()
    for item in excluded:
        for raw in WORD.findall(item):
            base = _base_word(raw)
            parts = [part for part in re.split(r"[.+#-]", base) if len(part) >= 2]
            words |= {base, "".join(parts), *parts}
    return words - {""}


def written_as_names(text: str) -> set[str]:
    """The words with a capital letter, a digit, a hyphen or a dot inside: "Zebrafinch-internal"."""
    return {_base_word(word) for word in WORD.findall(text) if NAME_SHAPE.search(word)}


def refused_words(text: str) -> list[str]:
    """The word after "without", "except", "excluding", "must not need" or ", not" ("env
    validation without using zod" → zod). It can be a tool or anything else ("without
    downtime"): the caller looks it up."""
    found = [match for rule in REFUSING for match in rule.findall(text)]
    return list(dict.fromkeys(_base_word(word) for word in found))


def refused_things(text: str) -> list[str]:
    """`refused_words` with the whole name if it has more words: "not uptime kuma" is about
    Uptime Kuma, not about uptime."""
    found = [match for rule in REFUSING for match in rule.finditer(text)]
    things = []
    for match in found:
        rest = re.split(
            r"[,;.!?]|\s(?:and|or|but|that|which|with|for|in|on|to)\s", text[match.end() :]
        )
        more = " ".join(rest[0].split())
        if NAME_SHAPE.search(match[1]):  # "anything but AcmeVault log viewer": the name ends there
            more = " ".join(itertools.takewhile(NAME_SHAPE.search, more.split()))
        whole = f"{match[1]} {more}".strip() if len(more.split()) < NAME_WORDS else match[1]
        things.append(whole.lower() if " " in whole else _base_word(whole))
    things += [" ".join(name.lower().split()) for name in REFUSED_PHRASE.findall(text)]
    if is_non_english(text):
        things += [_base_word(one or two) for one, two in REFUSED_ABROAD.findall(text)]
    return list(dict.fromkeys(things))


def excluded_names(conditions: Iterable[str]) -> set[str]:
    """What the exclusions name as a thing: "requires Redis" and "Redis" → redis. "macOS only" and
    longer phrases name none, but a name of two or three words does: "Uptime Kuma"."""
    texts = [" ".join(text.split()) for text in conditions]
    found = (EXCLUDED_NAME.fullmatch(text) for text in texts)
    whole = {_fold(match[1]) for text in texts if (match := WHOLE_NAME.fullmatch(text))}
    return {_base_word(match[1]) for match in found if match} | whole


REFUSING_WORDS = re.compile(  # that stand before a refused name and say nothing without it
    r"\b(?:(?:other|apart|aside)\s+(?:than|from)|anything\s+but|except\s+for|unlike|besides|ohne"
    r"|(?:that|which)\s+(?:is\s+not|avoids?)|avoid(?:s|ing)|but\s+not)\b",
    re.IGNORECASE,
)


def without_exclusions(text: str, excluded: Iterable[str]) -> str:
    """Remove excluded words and negation markers from the text, so they do not reach a search."""
    forbidden = excluded_phrases(excluded)
    if not forbidden:
        return text
    text = REFUSING_WORDS.sub(" ", text)
    remaining = [word for word in WORD.findall(text) if _base_word(word) not in forbidden | NEGATED]
    return " ".join(remaining)


def clean_queries(queries: Iterable[str], excluded: Iterable[str]) -> list[str]:
    """Remove excluded words from the model's queries; drop empty and repeated queries."""
    excluded = list(excluded)
    clean = (" ".join(without_exclusions(query, excluded).split()) for query in queries)
    return list(dict.fromkeys(query for query in clean if query))
