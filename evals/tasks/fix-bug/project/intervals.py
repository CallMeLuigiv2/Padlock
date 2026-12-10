"""Helpers for working with closed integer intervals [start, end]."""


def merge(intervals):
    """Merge intervals that overlap or touch. [1,3] and [3,5] become [1,5].

    Returns a new sorted list. The input list is not changed.
    """
    if not intervals:
        return []
    intervals.sort()
    merged = [list(intervals[0])]
    for start, end in intervals[1:]:
        last = merged[-1]
        if start < last[1]:
            last[1] = end
        else:
            merged.append([start, end])
    return [tuple(pair) for pair in merged]


def total_length(intervals):
    """Sum of the lengths of the merged intervals. [1,3] has length 2."""
    return sum(end - start for start, end in merge(intervals))


def add_interval(new, existing=[]):
    """Return `existing` plus `new`, merged. With no `existing`, return [new]."""
    existing.append(new)
    return merge(existing)
