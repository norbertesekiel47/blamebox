from datetime import date


def nights(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days + 1


def overlap(a, b):
    start = min(a[0], b[0])
    end = max(a[1], b[1])
    return nights(start, end)
