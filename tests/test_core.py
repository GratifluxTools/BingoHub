import pytest

from core import Bingo, parse_numbers


def test_parse_numbers_handles_fullwidth_and_separators():
    assert parse_numbers("1, 2、３ 4") == [1, 2, 3, 4]
    assert parse_numbers("") == []


def test_draw_never_repeats_and_stays_in_range():
    g = Bingo(1, 10)
    got = [g.draw() for _ in range(10)]
    assert sorted(got) == list(range(1, 11))
    assert g.draw() is None


def test_accept_rejects_out_of_range_and_duplicates():
    g = Bingo(1, 75)
    assert g.accept(5) is True
    assert g.accept(5) is False
    assert g.accept(76) is False


def test_preload_skips_invalid_numbers():
    g = Bingo(1, 75)
    assert g.preload([3, 3, 99, 40]) == 2
    assert g.drawn == [3, 40]


def test_sequence_is_used_before_random_and_skips_used():
    g = Bingo(1, 75)
    g.accept(7)
    g.sequence = [7, 8, 9]
    assert g.draw() == 8
    assert g.draw() == 9


def test_undo_and_reset():
    g = Bingo(1, 75)
    g.preload([1, 2])
    assert g.undo() == 2
    g.reset()
    assert g.drawn == []


def test_invalid_range_raises():
    with pytest.raises(ValueError):
        Bingo(10, 10)


def test_sources_follow_draw_undo_and_preload():
    g = Bingo(1, 75)
    g.preload([10])
    g.accept(20)
    g.sequence = [30]
    assert g.draw() == 30
    assert g.sources == ["preload", "manual", "auto"]
    g.undo()
    assert g.sources == ["preload", "manual"]
    g.reset()
    assert g.sources == []


def test_state_contains_layout_and_last_source():
    g = Bingo(1, 75)
    g.accept(5, "manual")
    st = g.state({"bg": "#000"}, "board", {"size": [1920, 1080], "footer": {"source": True, "time": True}})
    assert st["last"] == 5 and st["last_source"] == "manual" and st["size"] == [1920, 1080]
