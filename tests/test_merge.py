"""Combining two copies of a stash."""
from floss_matcher.store import merge


def stash(*items, **extra):
    return {"v": 2, "items": [{"k": k, "q": q, "l": None, "t": None} for k, q in items], **extra}


def counts(state):
    return {i["k"]: i["q"] for i in state["items"]}


def test_changes_on_both_sides_are_kept():
    base = stash(("dmc|310", 1), ("dmc|321", 1))
    mine = stash(("dmc|310", 3), ("dmc|321", 1), ("dmc|666", 1))
    theirs = stash(("dmc|310", 1), ("dmc|321", 1), ("dmc|699", 2))
    assert counts(merge(base, mine, theirs)) == {"dmc|310": 3, "dmc|321": 1, "dmc|699": 2, "dmc|666": 1}


def test_removals_carry_across_and_mine_wins_a_clash():
    base = stash(("dmc|310", 1), ("dmc|321", 1), ("dmc|666", 1))
    mine = stash(("dmc|310", 5), ("dmc|666", 1))
    theirs = stash(("dmc|310", 2), ("dmc|321", 1))
    assert counts(merge(base, mine, theirs)) == {"dmc|310": 5}


def test_a_first_sync_keeps_everything_from_both():
    assert counts(merge(None, stash(("dmc|310", 1)), stash(("dmc|321", 2)))) == {"dmc|310": 1, "dmc|321": 2}


def test_an_empty_new_device_takes_the_account_boxes():
    theirs = stash(("dmc|310", 1), boxes=[{"cols": 9, "rows": 2, "per": 4}])
    assert merge(None, stash(), theirs)["boxes"] == [{"cols": 9, "rows": 2, "per": 4}]


def test_two_threads_never_share_a_slot():
    a, b = stash(("dmc|310", 1)), stash(("dmc|321", 1))
    for state in (a, b):
        state["items"][0]["l"] = {"b": 1, "s": 1}
    places = [i["l"] for i in merge(None, a, b)["items"]]
    assert places.count(None) == 1


def test_palettes_merge_by_name():
    def pats(*names):
        return stash(patterns=[{"id": n, "name": n, "text": n, "brand": "dmc"} for n in names])
    out = merge(pats("a", "b"), pats("a", "c"), pats("a", "b", "d"))
    assert [p["name"] for p in out["patterns"]] == ["a", "d", "c"]


def test_own_colours_merge_like_anything_else():
    def state(*custom):
        return {"items": [], "custom": [{"k": k, "name": "", "colours": [c]} for k, c in custom]}

    base = state(("anchor|1219", "#111111"), ("dmc|x1", "#222222"))
    out = merge(base, state(("anchor|1219", "#333333"), ("dmc|x1", "#222222")), state(("anchor|1219", "#111111"), ("cosmo|9", "#444444")))
    assert [(c["k"], c["colours"][0]) for c in out["custom"]] == [("anchor|1219", "#333333"), ("cosmo|9", "#444444")]


def test_stitches_marked_on_two_devices_are_both_kept():
    from floss_matcher.store import merge_progress
    base = {"done": {"0": ["1,1", "2,2"]}, "subs": {"dmc|310": "dmc|666"}}
    mine = {"done": {"0": ["1,1", "2,2", "3,3"]}, "subs": {"dmc|310": "dmc|666", "dmc|1": "dmc|2"}}
    theirs = {"done": {"0": ["1,1"], "1": ["5,5"]}, "subs": {}}  # unticked one, ticked another, cleared a substitute
    merged = merge_progress(base, mine, theirs)
    assert merged["done"] == {"0": ["1,1", "3,3"], "1": ["5,5"]}
    assert merged["subs"] == {"dmc|1": "dmc|2"}
    assert merge_progress(None, mine, {})["done"] == mine["done"]
