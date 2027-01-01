"""The two symptom vocabularies, merged without being flattened.

The rules know around forty symptoms and can reason about them; the classifier knows 132 columns
and can read those. The interesting cases are all at the join: a name both know, a name only one
knows, and a name neither knows.
"""

import pytest

from app.ml.artifacts import symptom_columns
from app.services.symptom_vocabulary import get_vocabulary, vocabulary_of
from app.services.triage_rules import get_ruleset


@pytest.fixture(scope="module")
def terms():
    return get_vocabulary()


def test_both_vocabularies_are_in_it(terms):
    rules = get_ruleset()
    columns = symptom_columns()

    assert set(rules.symptoms) <= set(terms.terms)
    assert set(columns) <= set(terms.terms)
    assert len(terms.terms) < len(rules.symptoms) + len(columns), "the overlap is merged, not duplicated"


def test_a_symptom_the_rules_know_can_be_asked_about(terms):
    chest_pain = terms.terms["chest_pain"]

    assert chest_pain.in_rules
    assert chest_pain.can_be_asked
    assert chest_pain.question == get_ruleset().symptoms["chest_pain"].question


def test_a_symptom_only_the_dataset_knows_is_recorded_and_never_asked(terms):
    """No rule is waiting on it, so there is nothing an answer could change. Asking anyway would
    be asking a question nobody wrote, about a threshold nobody set."""
    itching = terms.terms["itching"]

    assert not itching.in_rules
    assert not itching.can_be_asked
    assert itching.dataset_column == "itching"


def test_a_red_flag_the_dataset_never_asks_about_reaches_the_rules_only(terms):
    rash = terms.terms["non_blanching_rash"]

    assert rash.in_rules and rash.can_be_asked
    assert rash.dataset_column is None
    assert terms.columns_for(["non_blanching_rash"]).columns == ()


def test_only_the_classifier_s_own_column_names_are_passed_to_it(terms):
    """An untranslated name would not error — it would quietly become a column of zeros."""
    mapped = terms.columns_for(["chest_pain", "itching", "non_blanching_rash", "not_a_symptom"])

    assert mapped.columns == ("chest_pain", "itching")
    assert mapped.unmapped == ("non_blanching_rash", "not_a_symptom")
    assert set(mapped.columns).isdisjoint(mapped.unmapped)


def test_a_rule_symptom_is_translated_through_its_declared_column():
    """The rule file's `dataset_column` is the only tie between the two vocabularies."""
    rules = get_ruleset()
    named = {
        name: spec.dataset_column
        for name, spec in rules.symptoms.items()
        if spec.dataset_column and spec.dataset_column != name
    }
    if not named:
        pytest.skip("no symptom is currently named differently in the dataset")
    terms = vocabulary_of(rules, symptom_columns())

    for name, column in named.items():
        assert terms.columns_for([name]).columns == (column,)


def test_names_are_tidied_but_never_guessed_at(terms):
    known, unknown = terms.known(["Chest Pain", "nodal skin eruptions", "skin-rash", "crushing_chest_pressure", " "])

    assert known == {"chest_pain", "nodal_skin_eruptions", "skin_rash"}
    assert unknown == {"crushing_chest_pressure"}


def test_every_term_has_a_label_somebody_could_read(terms):
    assert all(term.label and term.label[0].isupper() for term in terms.terms.values())
    # The published dataset's own typos and stray spaces are kept as column names, because the
    # column name is the model's feature name, and given a readable label here instead.
    assert terms.terms["dischromic _patches"].label == "Discoloured patches of skin"


def test_the_merge_is_a_pure_function_of_its_two_inputs():
    rules = get_ruleset()

    first = vocabulary_of(rules, ("itching", "made_up_column"))

    assert set(first.terms) == set(rules.symptoms) | {"itching", "made_up_column"}
    assert first.ruleset_version == rules.version
