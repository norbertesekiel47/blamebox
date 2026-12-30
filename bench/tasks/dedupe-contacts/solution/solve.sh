#!/bin/bash
set -e
cat > /app/dedupe.py <<'PY'
def dedupe(contacts):
    parent = list(range(len(contacts)))

    def find(i):
        while parent[i] != i:
            i = parent[i]
        return i

    seen = {}
    for i, contact in enumerate(contacts):
        email = contact["email"].lower()
        phone = "".join(c for c in contact["phone"] if c.isdigit())
        for key in (("e", email), ("p", phone)):
            if not key[1]:
                continue
            if key in seen:
                a, b = sorted((find(i), find(seen[key])))
                parent[b] = a
            else:
                seen[key] = i
    people = {}
    for i, contact in enumerate(contacts):
        person = people.setdefault(find(i), {"name": "", "email": "", "phone": ""})
        for field in person:
            person[field] = person[field] or contact[field]
    return [people[i] for i in sorted(people)]
PY
