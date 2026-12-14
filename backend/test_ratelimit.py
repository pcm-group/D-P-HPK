from app import ratelimit as r


def test_window():
    assert [r.hit("k", 3, 100, now=t) for t in (1, 2, 3, 4)] == [True, True, True, False]
    assert r.hit("k", 3, 100, now=102)  # ältester Versuch ist aus dem Fenster
    r.reset("k"); assert r.count("k", 100, now=5) == 0
