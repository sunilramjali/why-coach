from coach.sub_rules import OffPlayer, OnPlayer, SubFeatures, classify, shape_words


def test_double_sub_behind_going_for_it():
    v = classify(SubFeatures(57, -1, False,
                             [OffPlayer("Djetou", "MD"), OffPlayer("Inamoto", "MD")],
                             [OnPlayer("John", "FW"), OnPlayer("McBride", "FW")]))
    assert (v.reason, v.confidence, v.flavour) == ("tactical", "likely", "going for it")


def test_late_winger_off_defender_on_while_leading():
    v = classify(SubFeatures(86, 1, False, [OffPlayer("Ljungberg", "MD")], [OnPlayer("Keown", "DF")]))
    assert (v.reason, v.confidence, v.flavour) == ("tactical", "likely", "game management")


def test_like_for_like_after_60_with_drop_off_is_fatigue():
    v = classify(SubFeatures(70, 1, False, [OffPlayer("Reyes", "FW", early_per10=12, late_per10=6)],
                             [OnPlayer("Aliadiere", "FW")]))
    assert v.reason == "fatigue"


def test_made_up_injury_case_is_hedged():
    # Never happens in 3749603: fouled at 31', barely touches it after, off at 34' like-for-like.
    v = classify(SubFeatures(34, 0, False, [OffPlayer("Boa Morte", "FW", knocks_5=1, actions_5=1)],
                             [OnPlayer("Hayles", "FW")]))
    assert v.reason == "injury"
    assert any("fouled" in e for e in v.evidence)


def test_injury_without_knock_is_only_possibly():
    v = classify(SubFeatures(40, 0, False, [OffPlayer("X", "MD")], [OnPlayer("Y", "MD")]))
    assert v.reason == "injury" and v.confidence == "possibly"


def test_unknown_incoming_role_is_not_like_for_like():
    v = classify(SubFeatures(57, -1, False, [OffPlayer("Djetou", "MD")], [OnPlayer("John", None)]))
    assert not any("like-for-like" in e for e in v.evidence)


def test_shape_words():
    assert shape_words({"DF": 4, "MD": 5, "FW": 1}, {"DF": 4, "MD": 3, "FW": 3}) == "2 more strikers"
    assert shape_words({"DF": 4, "MD": 4, "FW": 2}, {"DF": 5, "MD": 3, "FW": 2}) == "back four -> back five"
