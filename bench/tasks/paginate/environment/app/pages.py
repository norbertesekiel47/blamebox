def page(items, number, size):
    start = number * size
    pages = len(items) // size
    return {
        "items": items[start : start + size],
        "page": number,
        "pages": pages,
        "has_next": number < pages,
        "has_previous": number > 0,
    }
