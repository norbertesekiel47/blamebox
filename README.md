# Blamebox

Your coding agent got worse after you changed several things at once. Which change did it?

Work in progress. The search engine and its simulated benchmark exist; the container runner does not yet.

```sh
uv sync
uv run pytest                                  # the tests
uv run python tests/check_planted_bugs.py      # shows that the important tests can fail
```
