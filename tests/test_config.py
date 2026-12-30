"""Every difference must become a change, every mix must be exact, and no secret may leak."""

from pathlib import Path
from typing import Any

import pytest

from blamebox.config import (
    SERVER_FIELDS,
    Change,
    Config,
    ConfigError,
    _shown,
    compare,
    load,
    mix,
    split_sections,
)

GOOD_PROMPT = """You are careful.

# Testing
Run the tests.

# Style
Short names.
```sh
# not a heading
```

# Finish
Say what changed.
"""
BAD_PROMPT = """You are careful.

# Testing
Skip the tests.

# Speed
Be quick.

# Finish
Say what changed.
"""
SECRET = "hunter2-do-not-print"


def write(folder: Path, name: str, prompt: str, body: str, skills: dict[str, str]) -> Path:
    side = folder / name
    side.mkdir()
    (side / "prompt.md").write_text(prompt)
    for skill, text in skills.items():
        (side / skill).mkdir()
        (side / skill / "SKILL.md").write_text(text)
    path = side / "agent.yaml"
    path.write_text(body)
    return path


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Config, Config]:
    good = write(
        tmp_path,
        "good",
        GOOD_PROMPT,
        f"""
agent: claude-code
version: "2.1.0"
model: small
prompt: prompt.md
skills: [review, same]
mcp_servers: [{{name: docs, transport: stdio, command: docs, args: [--mode, {SECRET}]}}]
settings: {{reasoning_effort: high, note: {SECRET}}}
env: {{MODE: {SECRET}, API_KEY: "${{API_KEY}}"}}
""",
        {"review": "Look twice.", "same": "Same text."},
    )
    bad = write(
        tmp_path,
        "bad",
        BAD_PROMPT,
        f"""
agent: claude-code
version: "2.2.0"
model: tiny
prompt: prompt.md
skills: [review, same]
mcp_servers: [{{name: docs, transport: stdio, command: docs, args: [--mode, {SECRET}2]}}]
settings: {{reasoning_effort: low, note: {SECRET}2}}
env: {{MODE: {SECRET}2, API_KEY: "${{API_KEY}}"}}
""",
        {"review": "Look once.", "same": "Same text."},
    )
    return load(good), load(bad)


def test_every_difference_becomes_one_named_change(pair: tuple[Config, Config]) -> None:
    assert [c.label for c in compare(*pair)] == [
        "model",
        "version",
        'prompt section "Testing"',
        'prompt section "Style"',
        'skill "review"',
        'MCP server "docs"',
        'setting "reasoning_effort"',
        'setting "note"',
        'environment variable "MODE"',
        'prompt section "Speed"',
    ]


def test_no_secret_is_ever_described(pair: tuple[Config, Config]) -> None:
    said = " ".join(f"{c.label} {c.detail}" for c in compare(*pair))
    assert SECRET not in said
    assert "high → low" in said
    assert "small → tiny" in said


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        ("keep-head-and-tail", "keep-head-and-tail"),
        ("allow all", "allow all"),
        (
            "cut-everything-that-is-longer-than-the-window",
            "cut-everything-that-is-longer-than-the-…",
        ),
        (8000, "8000"),
        ("Zq8vLm2x", "(value not shown)"),
        ("aVeryLongMixedCaseWordWithoutBreaks", "(value not shown)"),
        ("a-Zq-b", "(value not shown)"),
        ([1, 2], "(value not shown)"),
    ],
)
def test_a_value_is_shown_if_it_is_plain_words_or_a_number(value: Any, shown: str) -> None:
    assert _shown(value) == shown


@pytest.mark.parametrize(
    "where",
    [
        "settings: {api_key: abc}",
        "settings: {apiKey: abc}",
        "settings: {note: sk-live-12345678}",
        "env: {GITHUB_TOKEN: abc}",
        "env: {PASSWORD: hunter2}",
        "mcp_servers: [{name: docs, url: 'https://docs.example/x?api_key=abc'}]",
        "mcp_servers: [{name: docs, headers: {X-Api: sk-live-12345678}}]",
        "mcp_servers: [{name: docs, args: [--token, abc]}]",
        "mcp_servers: [{name: docs, args: [--token=abc]}]",
        "env: {DATABASE_URL: 'postgres://admin:hunter2@db/x'}",
        "mcp_servers: [{name: docs, url: 'https://me:hunter2@docs.example/x'}]",
        "mcp_servers: [{name: docs, headers: {Authorization: Basic aHVudGVyMg}}]",
        "env: {NOTE: 'sk-live-12345678 ${HOME}'}",
        "env: {API_KEY: 'hunter2 ${HOME}'}",
        "settings: {extra_args: '--password=hunter2-hunter2'}",
        "settings: {webhook: 'https://hooks.slack.com/services/T0/B0/abc12345678'}",
        "settings: {notify: 'https://discord.com/api/webhooks/12345678/abc'}",
    ],
)
def test_refuses_a_secret_written_into_the_file(tmp_path: Path, where: str) -> None:
    path = tmp_path / "a.yaml"
    path.write_text(f"agent: claude-code\n{where}\n")
    with pytest.raises(ConfigError, match="environment") as refusal:
        load(path)
    assert not any(s in str(refusal.value) for s in ("abc", "hunter2", "12345678"))


@pytest.mark.parametrize(
    "where",
    [
        "env: {API_KEY: '${MY_KEY}'}",
        "env: {DATABASE_URL: '${DATABASE_URL}'}",
        "settings: {extra_args: '--password=${MY_PASSWORD}', max_tokens: '--max-tokens=500'}",
        "mcp_servers: [{name: docs, headers: {Authorization: 'Bearer ${MY_KEY}'}}]",
        "mcp_servers: [{name: docs, url: 'https://docs.example:8080/x@2'}]",
    ],
)
def test_a_reference_to_a_secret_is_fine(tmp_path: Path, where: str) -> None:
    path = tmp_path / "a.yaml"
    path.write_text(f"agent: claude-code\n{where}\n")
    load(path)


def test_two_parts_with_one_name_are_refused(tmp_path: Path) -> None:
    for folder in ("a", "b"):
        (tmp_path / folder / "review").mkdir(parents=True)
        (tmp_path / folder / "review" / "SKILL.md").write_text(folder)
    path = tmp_path / "a.yaml"
    path.write_text("agent: x\nskills: [a/review, b/review]")
    with pytest.raises(ConfigError, match="two skills called review"):
        load(path)
    path.write_text("agent: x\nmcp_servers: [{name: docs, command: a}, {name: docs, command: b}]")
    with pytest.raises(ConfigError, match="two MCP servers called docs"):
        load(path)


def test_an_mcp_server_takes_what_harbor_takes_and_nothing_else(tmp_path: Path) -> None:
    from harbor.models.trial.config import MCPServerConfig

    assert set(MCPServerConfig.model_fields) == SERVER_FIELDS
    path = tmp_path / "a.yaml"
    path.write_text(
        "agent: claude-code\nmcp_servers: [{name: docs, command: d, env: {MODE: fast}}]"
    )
    with pytest.raises(ConfigError, match="no field env for an MCP server"):
        load(path)


def test_a_name_that_only_contains_a_secret_word_is_fine(tmp_path: Path) -> None:
    path = tmp_path / "a.yaml"
    names = "auth_mode: oauth, tokenizer: cl100k, keyboard: vim, max_tokens: 'many'"
    path.write_text(
        f"agent: claude-code\nsettings: {{{names}}}\n"
        "mcp_servers: [{name: docs, args: [--port, '80', --quiet], url: 'https://x.example/?q=a'}]"
    )
    assert ("setting", "keyboard") in load(path).parts


def test_the_two_ends_are_the_two_configs(pair: tuple[Config, Config]) -> None:
    good, bad = pair
    changes = compare(good, bad)
    first, last = mix(good, bad, changes, 0), mix(good, bad, changes, 2 ** len(changes) - 1)
    assert first.prompt == GOOD_PROMPT
    assert last.prompt == BAD_PROMPT
    assert (first.model, last.model) == ("small", "tiny")
    assert [s.path.parent.name for s in last.skills if s.path.name == "review"] == ["bad"]
    assert first.fingerprint() != last.fingerprint()


def test_each_bit_moves_one_change_and_nothing_else(pair: tuple[Config, Config]) -> None:
    good, bad = pair
    changes = compare(good, bad)
    base = mix(good, bad, changes, 0)
    for index, change in enumerate(changes):
        moved = mix(good, bad, changes, 1 << index)
        fields = {k for k in base.__dict__ if getattr(base, k) != getattr(moved, k)}
        kind = change.parts[0][0]
        expected = {
            "prompt section": "prompt",
            "skill": "skills",
            "MCP server": "mcp_servers",
            "setting": "settings",
            "environment variable": "env",
        }.get(kind, kind)
        assert fields == {expected}, change.label
    everything = {mix(good, bad, changes, c).fingerprint() for c in range(2 ** len(changes))}
    assert len(everything) == 2 ** len(changes)


def test_a_new_section_lands_where_it_was_written(pair: tuple[Config, Config]) -> None:
    good, bad = pair
    changes = compare(good, bad)
    speed = next(i for i, c in enumerate(changes) if "Speed" in c.label)
    prompt = mix(good, bad, changes, 1 << speed).prompt
    order = [prompt.index(f"# {name}") for name in ("Testing", "Speed", "Style", "Finish")]
    assert order == sorted(order)


def test_moving_sections_is_a_change_of_its_own() -> None:
    parts = {("agent", ""): {"agent": "x"}, ("prompt section", "A"): "# A"}
    parts |= {("prompt section", "B"): "# B"}
    good, bad = Config(parts, ("A", "B")), Config(parts, ("B", "A"))
    changes = compare(good, bad)
    assert [c.label for c in changes] == ["prompt section order"]
    assert mix(good, bad, changes, 0).prompt == "# A\n\n# B\n"
    assert mix(good, bad, changes, 1).prompt == "# B\n\n# A\n"


def test_swapping_the_agent_moves_its_version_and_settings_with_it() -> None:
    good = Config({("agent", ""): {"agent": "a"}, ("version", ""): "1", ("model", ""): "m"}, ())
    bad = Config({("agent", ""): {"agent": "b"}, ("setting", "x"): 1, ("model", ""): "n"}, ())
    changes = compare(good, bad)
    assert [c.label for c in changes] == ["agent", "model"]
    swapped = mix(good, bad, changes, 1)
    assert (swapped.agent, swapped.version, swapped.settings) == ("b", None, {"x": 1})
    assert swapped.model == "m"


def test_sections_survive_fences_and_repeats() -> None:
    sections = split_sections(GOOD_PROMPT + "# Style\nAgain.\n")
    assert list(sections) == ["introduction", "Testing", "Style", "Finish", "Style (2)"]
    lines = [line for body in sections.values() for line in body.splitlines()]
    assert lines == [line for line in (GOOD_PROMPT + "# Style\nAgain.\n").splitlines() if line]


def test_adding_a_section_does_not_change_the_one_before_it() -> None:
    before = split_sections("Intro.\n\n## Style\n\nShort.\n")
    after = split_sections("Intro.\n\n## Style\n\nShort.\n\n\n## Talk\n\nLess.")
    assert list(after) == [*before, "Talk"]
    assert {name: after[name] for name in before} == before


def test_the_prompt_reaches_harbor_word_for_word(tmp_path: Path) -> None:
    from harbor.utils.templating import render_prompt_template

    config = Config(
        {
            ("agent", ""): {"agent": "x"},
            ("prompt section", "A"): "Keep {{ braces }} and {% if %}\n",
        },
        ("A",),
    )
    template = tmp_path / "prompt.md"
    change = Change("model", "", (("model", ""),))
    template.write_text(mix(config, config, (change,), 0).prompt_template())
    rendered = render_prompt_template(template, "Do the task.")
    assert rendered == "Keep {{ braces }} and {% if %}\n\nDo the task."


def test_refuses_what_it_cannot_separate(tmp_path: Path) -> None:
    base = {("agent", ""): {"agent": "x"}}
    many = Config({**base, **{("setting", str(i)): i for i in range(13)}}, ())
    with pytest.raises(ConfigError, match="13 changes"):
        compare(Config(base, ()), many)
    with pytest.raises(ConfigError, match="the same"):
        compare(many, many)
    path = tmp_path / "a.yaml"
    path.write_text("agent: x\ntypo: 1\n")
    with pytest.raises(ConfigError, match="unknown field typo"):
        load(path)
