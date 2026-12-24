"""Relational-fact extraction (regression, 2026-07-04).

ELI captured the user's OWN name but nothing about the people/pets they mention, so
"what's my dog's name?" had nothing to recall even after the user had said "Biscuit (my
dog)". This locks in the extractor that closes that gap — it must catch the real forms and
NOT fire on questions, adjectives, breeds, or bare mentions.
"""
import pytest

from eli.runtime.relational_facts import extract_relational_facts as f


def _pairs(text):
    return sorted((x["relation"], x["name"]) for x in f(text))


@pytest.mark.parametrize("text, expected", [
    ("haha, i am going to explain the rules to Biscuit (my dog), next", [("dog", "Biscuit")]),
    ("my dog is Biscuit", [("dog", "Biscuit")]),
    ("my dog Biscuit loves treats", [("dog", "Biscuit")]),
    ("my dog's name is Biscuit", [("dog", "Biscuit")]),
    ("Biscuit, my dog, is asleep", [("dog", "Biscuit")]),
    ("my cat is called Luna", [("cat", "Luna")]),
    ("my wife is Jane and my son is Tom", [("son", "Tom"), ("wife", "Jane")]),
])
def test_extracts_real_relations(text, expected):
    assert _pairs(text) == sorted(expected), text


@pytest.mark.parametrize("text", [
    "what is my dog's name?",
    "my dog is happy today",
    "my dog is a Labrador",
    "i have a dog",
    "the dog ran across the road",
    "",
])
def test_ignores_non_facts(text):
    assert f(text) == [], text


def test_canonicalises_relation_synonyms():
    assert _pairs("my mum is Mary") == [("mother", "Mary")]
    assert _pairs("my puppy is Rex") == [("dog", "Rex")]


def test_last_mention_wins_per_relation():
    assert _pairs("my dog is Rex... actually my dog is Biscuit") == [("dog", "Biscuit")]


@pytest.mark.parametrize("text, expected", [
    ("my dog is Émile", [("dog", "Émile")]),
    ("my sister Łucja is visiting", [("sister", "Łucja")]),
    ("Søren, my cousin, is here", [("cousin", "Søren")]),
    ("my cat is called Ноа", [("cat", "Ноа")]),
])
def test_names_in_any_script_are_relations_too(text, expected):
    """The first letter had to be A-Z: a dog called Émile or a sister called Łucja gave nothing."""
    assert _pairs(text) == sorted(expected), text
