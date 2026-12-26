"""The golden queries and the query dictionary do not give the answers away."""

import re

from builtalready.eval import exam
from builtalready.infra import json_schema
from builtalready.infra.files import read_toml
from builtalready.search import one_query


def test_golden_set_has_a_schema_twenty_core_queries_and_no_answer_in_the_query():
    """The golden set is not made easier: exactly 20 core queries, and the answer itself (the
    repository name) is not in the query."""
    data = read_toml(exam.GOLDEN)
    assert json_schema.validator("golden_queries")(data) == []
    assert sum(s["core"] for s in data["query"]) == 20
    for s in data["query"]:
        phrases = set(re.findall(r"[\w-]+", s["text"].lower()))
        assert not {k.split("/")[1].lower() for k in s["accepted"]} & phrases, s["text"]


def test_dictionary_does_not_carry_the_name_of_an_answer():
    """Synonyms and the language filter never add the name, or a part of the name, of an accepted
    answer to the query (except a word that is already in the query and the general word of a
    two-way synonym pair such as lint/linter; the filler only removes). So the dictionary cannot
    become a copy of the golden set."""
    dictionary = one_query.remote_search.dictionary()
    synonyms = dictionary["synonyms"]
    two_way = {d for k, v in synonyms.items() for d in v if k in synonyms.get(d, [])}
    values = set(dictionary["languages"].values())
    values |= {s for v in synonyms.values() for d in v for s in d.split()} - two_way
    for s in read_toml(exam.GOLDEN)["query"]:
        query = set(re.findall(r"[\w]+", s["text"].lower()))
        for k in s["accepted"]:
            name = k.split("/")[1].lower()
            chunks = {name, *re.split(r"[-_.0-9]", name)}
            assert not (chunks & values) - query, (s["text"], k)
