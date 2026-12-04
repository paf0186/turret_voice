from turret_voice.commands import CommandTable, Phrase, Tracker, normalize


def table(*specs):
    return CommandTable([Phrase(c, l, t, normalize(t)) for c, l, t in specs])


def test_normalize_strips_accents_case_punctuation():
    assert normalize("À Gauche !") == ("a", "gauche")


def test_longest_match_and_extra_words():
    t = table(("left", "fr", "gauche"), ("left", "fr", "à gauche"), ("up", "fr", "haut"))
    assert t.match("euh à gauche puis haut", final=True) == (["left", "up"], 2)


def test_prefix_phrase_waits_until_final():
    t = table(("fire", "en", "fire"), ("volley", "en", "fire all"))
    assert t.parse("fire", final=False) == []
    assert t.parse("fire", final=True) == ["fire"]
    assert t.parse("fire all", final=False) == ["volley"]


def test_tracker_emits_each_command_once_across_languages():
    tr = Tracker()
    assert tr.update(["left"]) == ["left"]   # heard by English
    assert tr.update(["left"]) == []         # French hears the same
    assert tr.update(["left", "fire"]) == ["fire"]


def test_shipped_table_loads():
    t = CommandTable.load()
    assert set(t.commands) == {"fire", "left", "right", "up", "down"}
