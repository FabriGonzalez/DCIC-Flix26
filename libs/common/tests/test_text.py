import re

from dcicflix_common import text


def test_non_ascii_becomes_the_lost_character():
    assert text.as_stored("  Amélie  ") == "Amèlie"
    assert text.as_stored("Ñandú") == "èandè"


def test_contains_escapes_and_ignores_case():
    condition = text.contains("(500) Days")
    assert condition == {"$regex": r"\(500\)\ Days", "$options": "i"}
    assert re.search(condition["$regex"], "(500) Days of Summer")


def test_blank_query_has_no_condition():
    assert text.contains("   ") is None
