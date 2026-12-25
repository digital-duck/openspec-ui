"""Grouping repos by store and resolving a link's store and repo (no Streamlit run)."""
from openspec_ui.ui.shared import resolve_link, store_groups


def repo(i, checkout, name):
    return {"value": i, "checkout": checkout, "checkout_name": name}


ONE = [repo("a", "/co/x", "x"), repo("b", "/co/x", "x")]
TWO = ONE + [repo("z", "/co/y", "y")]


def test_one_store_and_two_stores():
    assert store_groups(ONE) == {"/co/x": "x"}
    assert store_groups(TWO) == {"/co/x": "x", "/co/y": "y"}  # in list order


def test_stores_are_grouped_by_path_not_name():
    both = [repo("a", "/one/co", "co"), repo("b", "/two/co", "co")]
    assert len(store_groups(both)) == 2


def test_a_repo_only_link_finds_its_store():
    assert resolve_link(TWO, None, "z") == ("/co/y", False)


def test_a_link_with_the_right_store():
    assert resolve_link(TWO, "y", "z") == ("/co/y", False)


def test_a_link_with_the_wrong_store_is_resolved_by_the_repo():
    assert resolve_link(TWO, "x", "z") == ("/co/y", True)


def test_an_unknown_repo_has_no_store():
    assert resolve_link(TWO, "x", "nope") == (None, False)
