from intervals import add_interval, merge, total_length


def test_merge_overlapping():
    assert merge([(1, 4), (2, 6)]) == [(1, 6)]


def test_merge_touching():
    assert merge([(1, 3), (3, 5)]) == [(1, 5)]


def test_merge_contained():
    assert merge([(1, 10), (2, 3)]) == [(1, 10)]


def test_merge_leaves_input_alone():
    data = [(5, 6), (1, 2)]
    merge(data)
    assert data == [(5, 6), (1, 2)]


def test_total_length():
    assert total_length([(1, 3), (2, 5), (10, 12)]) == 6


def test_add_interval_starts_fresh_each_time():
    assert add_interval((1, 2)) == [(1, 2)]
    assert add_interval((5, 6)) == [(5, 6)]
