"""Saved data follows the app through its rename."""
from floss_matcher.store import adopt_old_data


def folders(tmp_path):
    return tmp_path / "Floss Matcher" / "Data", tmp_path / "Stitcharr" / "Data"


def test_data_saved_under_the_old_name_is_copied(tmp_path):
    old, new = folders(tmp_path)
    (old / "patterns" / "a").mkdir(parents=True)
    (old / "collection.json").write_text("old")
    (old / "patterns" / "a" / "meta.json").write_text("m")
    adopt_old_data(new)
    assert (new / "collection.json").read_text() == "old"
    assert (new / "patterns" / "a" / "meta.json").read_text() == "m"
    assert (old / "collection.json").read_text() == "old", "the original is kept"


def test_newer_data_is_never_overwritten(tmp_path):
    old, new = folders(tmp_path)
    for folder, text in ((old, "old"), (new, "new")):
        folder.mkdir(parents=True)
        (folder / "collection.json").write_text(text)
    adopt_old_data(new)
    assert (new / "collection.json").read_text() == "new"


def test_a_first_install_is_left_alone(tmp_path):
    new = folders(tmp_path)[1]
    adopt_old_data(new)
    assert not new.exists()
