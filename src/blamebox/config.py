"""Turn two agent configs into named changes, and build any mix of them.

A config is a YAML file:

    agent: claude-code            # or  import_path: my_agent:MyAgent
    version: "2.1.0"
    model: anthropic/claude-haiku-5-5
    prompt: prompt.md             # split into sections at its headings
    skills: [skills/review]       # folders, named by their last part
    mcp_servers: [{name: docs, transport: stdio, command: docs-server}]
    settings: {reasoning_effort: low}
    env: {API_KEY: "${API_KEY}"}

Each config is flattened into parts, such as the model, or one prompt section. A change is a part
that differs, and a mix takes each part from the good or the bad side. That is the whole idea.

Nothing here prints a value that could be a secret: environment values, headers and server
arguments are only ever described by name.
"""

import hashlib
import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import yaml

from blamebox.explanations import MAX_CHANGES

Part = tuple[str, str]
"""(kind, name), for example ("prompt section", "Testing"). Kinds with one member have no name."""

FIELDS = ("agent", "import_path", "version", "model", "prompt", "skills", "mcp_servers")
SERVER_FIELDS = frozenset(("name", "transport", "url", "command", "args", "headers"))
INTRO = "introduction"
INSTRUCTION = "{{ instruction }}"
_SECRET_WORDS = frozenset(
    (
        "key",
        "apikey",
        "token",
        "secret",
        "password",
        "passwd",
        "credential",
        "credentials",
        "cookie",
        "authorization",
    )
)
_SECRET_VALUE = re.compile(
    r"\b(?:sk|pk|rk)[-_][\w-]{8,}|\bgh[a-z]_\w{10,}|\bgithub_pat_\w+|\bxox[a-z]-\S+"
    r"|\bAKIA[0-9A-Z]{12,}|\beyJ[\w-]{10,}\.|\bBearer\s+\S+|://[^/\s:@]*:[^/\s@]+@"
    r"|(?i:password|passwd|token|secret|api[-_]?key)=[^\s&]+"
    r"|hooks\.slack\.com/\w+/\w|/api/webhooks/\d|webhook\.office\.com/\w"
)
_SCHEMES = ("", "bearer", "basic", "token")
"""What may stand next to a reference in a value with a secret name: "Bearer ${MY_TOKEN}"."""
_REFERENCE = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}")


class ConfigError(ValueError):
    """The config cannot be used. The message says what to change."""


@dataclass(frozen=True)
class Config:
    """One side, as parts. Section order is kept apart because it is not a value of any part."""

    parts: Mapping[Part, Any]
    sections: tuple[str, ...]


@dataclass(frozen=True)
class Change:
    """One difference between good and bad. Usually one part, sometimes several that move as one."""

    label: str
    detail: str
    parts: tuple[Part, ...]


# --- Reading ---------------------------------------------------------------------------------


def split_sections(text: str) -> dict[str, str]:
    """Markdown split at its headings, outside code fences. Repeated headings get a number.

    Blank lines around a section are dropped. They depend on what follows it, so adding a section
    would otherwise look like a change to the one before.
    """
    sections: dict[str, str] = {}
    name, lines, fenced = INTRO, list[str](), False

    def close() -> None:
        body = "".join(lines).rstrip().lstrip("\n")
        if not body:
            return
        unique, count = name, 2
        while unique in sections:
            unique, count = f"{name} ({count})", count + 1
        sections[unique] = body

    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        heading = None if fenced else re.match(r"#{1,6}\s+(.+?)\s*#*\s*$", line)
        if heading:
            close()
            name, lines = heading[1], []
        lines.append(line)
    close()
    return sections


def folder_hash(folder: Path) -> str:
    """Hash of every file name and content under a folder. Ignores caches and system files."""
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if path.is_file() and not {"__pycache__", ".DS_Store"} & set(relative.parts):
            mode = "x" if path.stat().st_mode & 0o100 else "-"
            digest.update(f"{relative.as_posix()}\0{mode}\0".encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


@dataclass(frozen=True)
class Skill:
    path: Path
    content: str
    """Hash of the folder. Two skills are the same if this is, wherever they live."""

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Skill) and self.content == other.content

    def __hash__(self) -> int:
        return hash(self.content)


def _refuse_secrets(where: str, values: Iterable[tuple[str, Any]]) -> None:
    """Refuse a value that has the name or the look of a secret. Harbor saves configs to disk."""
    for name, value in values:
        if not isinstance(value, str) or not value:
            continue
        written = _REFERENCE.sub("", value).strip()
        words = {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", str(name))}
        named = words & _SECRET_WORDS and written.lower() not in _SCHEMES
        if named or _SECRET_VALUE.search(written):
            raise ConfigError(
                f"{where}.{name} looks like a secret written into the file. "
                "Put the whole value in your environment and refer to it, like ${MY_TOKEN}"
            )


def _server_values(server: Mapping[str, Any]) -> Iterator[tuple[str, Any]]:
    """Everything in an MCP server that could hold a secret, under the name it goes by."""
    yield from (server.get("headers") or {}).items()
    url = str(server.get("url") or "")
    yield "url", url
    yield from parse_qsl(urlsplit(url).query)
    args = [str(arg) for arg in server.get("args") or []]
    for arg, following in pairwise([*args, ""]):
        name, _, value = arg.partition("=")
        yield "args", arg
        if name.startswith("-"):
            yield name, value or ("" if following.startswith("-") else following)


def _read(path: Path) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(path.read_text())
    except (yaml.YAMLError, UnicodeDecodeError) as error:
        place = getattr(error, "problem_mark", None)
        where = f" near line {place.line + 1}" if place else ""
        raise ConfigError(f"{path} is not valid YAML{where}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} should be a YAML mapping")
    unknown = sorted(str(name) for name in set(raw) - {*FIELDS, "settings", "env"})
    if unknown:
        raise ConfigError(f"{path}: unknown field {', '.join(unknown)}")
    if bool(raw.get("agent")) == bool(raw.get("import_path")):
        raise ConfigError(f"{path}: give either agent or import_path")
    for names, kind, called in (
        (("agent", "import_path", "prompt"), str, "text"),
        (("skills", "mcp_servers"), list, "a list"),
        (("settings", "env"), dict, "a mapping"),
    ):
        for name in names:
            if raw.get(name) is not None and not isinstance(raw[name], kind):
                raise ConfigError(f"{path}: {name} should be {called}")
    return raw


def _add_once(path: Path, parts: dict[Part, Any], part: Part, value: Any) -> None:
    if part in parts:
        raise ConfigError(f"{path}: there are two {part[0]}s called {part[1]}. Rename one")
    parts[part] = value


def load(path: Path) -> Config:
    raw = _read(path)
    settings, env = dict(raw.get("settings") or {}), dict(raw.get("env") or {})
    _refuse_secrets("settings", settings.items())
    _refuse_secrets("env", env.items())

    parts: dict[Part, Any] = {
        ("agent", ""): {k: raw[k] for k in ("agent", "import_path") if raw.get(k)}
    }
    for field in ("model", "version"):
        value = raw.get(field)
        if value is None:
            continue
        if not isinstance(value, str):  # YAML reads 2.10 as 2.1, and 010 as 8
            raise ConfigError(f'{path}: put the {field} in quotes, like {field}: "2.10"')
        parts[field, ""] = value
    sections: dict[str, str] = {}
    if raw.get("prompt"):
        sections = split_sections((path.parent / raw["prompt"]).read_text())
    for name, body in sections.items():
        parts["prompt section", name] = body
    for entry in raw.get("skills") or []:
        if not isinstance(entry, str):
            raise ConfigError(f"{path}: skills should be a list of folders")
        folder = (path.parent / entry).resolve()
        if not (folder / "SKILL.md").is_file():
            raise ConfigError(f"{path}: {entry} has no SKILL.md")
        _add_once(path, parts, ("skill", folder.name), Skill(folder, folder_hash(folder)))
    for server in raw.get("mcp_servers") or []:
        if not isinstance(server, dict) or not server.get("name"):
            raise ConfigError(f"{path}: every MCP server needs a name")
        ignored = sorted(str(field) for field in set(server) - SERVER_FIELDS)
        if ignored:  # Harbor would drop it without a word, and a change to it would do nothing
            raise ConfigError(
                f"{path}: Harbor has no field {', '.join(ignored)} for an MCP server. It takes "
                f"{', '.join(sorted(SERVER_FIELDS))}"
            )
        for field, kind in (("headers", dict), ("args", list)):
            if not isinstance(server.get(field) or kind(), kind):
                raise ConfigError(f"{path}: {field} of {server['name']} has the wrong form")
        _refuse_secrets(f"mcp_servers.{server['name']}", _server_values(server))
        _add_once(path, parts, ("MCP server", str(server["name"])), server)
    for name, value in settings.items():
        parts["setting", str(name)] = value
    for name, value in env.items():
        parts["environment variable", str(name)] = str(value)
    return Config(parts, tuple(sections))


# --- Comparing -------------------------------------------------------------------------------


def _merged_order(first: tuple[str, ...], second: tuple[str, ...]) -> tuple[str, ...]:
    """All sections: `first` in its order, with extras from `second` after what they followed."""
    order = list(first)
    for index, name in enumerate(second):
        if name not in order:
            before = next((s for s in reversed(second[:index]) if s in order), None)
            order.insert(order.index(before) + 1 if before else 0, name)
    return tuple(order)


def mix_name(config: int, changes: int) -> str:
    """A mixed config by the numbers that `plan` gives the changes, from the nearer end."""
    on = [n + 1 for n in range(changes) if config >> n & 1]
    if len(on) in (0, changes):
        return "bad" if on else "good"
    if 2 * len(on) <= changes:
        return f"good plus {', '.join(map(str, on))}"
    return f"bad without {', '.join(str(n) for n in range(1, changes + 1) if n not in on)}"


def short(text: str, most: int) -> str:
    return text if len(text) <= most else text[: most - 1].rstrip() + "…"


def _shown(value: Any) -> str:
    """A setting's value, if it does not look like a secret: a number, a flag or plain words."""
    if value is None or isinstance(value, bool | int | float):
        return str(value)
    if isinstance(value, str) and re.fullmatch(
        r"[A-Za-z]{1,16}|[a-z]{1,16}([-_ ][a-z]{1,16})+", value
    ):
        return short(value, 40)
    return "(value not shown)"


def _describe(part: Part, good: Any, bad: Any) -> str:
    kind, _ = part
    if good is None or bad is None:
        verb = "added" if good is None else "removed"
        shown = good if bad is None else bad
        return f"{verb}: {shown}" if kind in ("model", "version") else verb
    if kind in ("model", "version"):
        return f"{good} → {bad}"
    if kind == "agent":
        return f"{next(iter(good.values()))} → {next(iter(bad.values()))}"
    if kind == "setting":
        return f"{_shown(good)} → {_shown(bad)}"
    if kind == "MCP server":
        fields = sorted(k for k in {*good, *bad} if good.get(k) != bad.get(k))
        return "changed: " + ", ".join(fields)
    if kind == "prompt section":
        return f"reworded, {len(good.split())} → {len(bad.split())} words"
    return "changed"


TIED = " tied to "


def _kind(label: str) -> str:
    return label.partition(' "')[0]


def tie(changes: tuple[Change, ...], groups: Iterable[Sequence[int]]) -> tuple[Change, ...]:
    """Make each group of changes one change. For parts that only work together, such as a skill
    and the server it calls. Groups hold the numbers that `plan` shows, from 1."""
    first: dict[int, list[Change]] = {n: [change] for n, change in enumerate(changes, 1)}
    for group in groups:
        if len(set(group)) < 2 or not set(group) <= set(first):
            raise ConfigError(
                f"cannot tie {', '.join(map(str, group))}. Give two or more numbers from the list "
                "that plan shows, and each number once. To tie three, give --tie 1,3,6"
            )
        lead, *rest = sorted(set(group))
        first[lead] += [change for n in rest for change in first.pop(n)]
    return tuple(
        Change(
            TIED.join(c.label for c in tied),
            "; ".join(f"{_kind(c.label)} {c.detail}" if len(tied) > 1 else c.detail for c in tied),
            tuple(part for c in tied for part in c.parts),
        )
        for tied in first.values()
    )


def compare(good: Config, bad: Config) -> tuple[Change, ...]:
    """Every difference, as a change that can be switched on by itself."""
    differing = [
        part
        for part in dict.fromkeys([*good.parts, *bad.parts])
        if good.parts.get(part) != bad.parts.get(part)
    ]
    changes = []
    if ("agent", "") in differing:
        # A version number or a setting only means something to the agent it was written for.
        moves = [p for p in differing if p[0] in ("agent", "version", "setting")]
        differing = [p for p in differing if p not in moves]
        detail = _describe(("agent", ""), good.parts["agent", ""], bad.parts["agent", ""])
        if len(moves) > 1:
            detail += f", with its {len(moves) - 1} version and settings"
        changes.append(Change("agent", detail, tuple(moves)))
    for part in differing:
        label = part[0] + (f' "{part[1]}"' if part[1] else "")
        detail = _describe(part, good.parts.get(part), bad.parts.get(part))
        changes.append(Change(label, detail, (part,)))
    shared = [s for s in good.sections if s in bad.sections]
    if shared != [s for s in bad.sections if s in good.sections]:
        changes.append(Change("prompt section order", "moved", (("section order", ""),)))
    if not changes:
        raise ConfigError("the two configs are the same")
    if len(changes) > MAX_CHANGES:
        raise ConfigError(
            f"{len(changes)} changes, and the most this can separate is {MAX_CHANGES}. "
            "Copy the ones you trust into both configs."
        )
    return tuple(changes)


# --- Mixing ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Mix:
    """A config that can be run: some changes from the bad side, the rest from the good."""

    agent: str | None
    import_path: str | None
    version: str | None
    model: str | None
    prompt: str
    skills: tuple[Skill, ...]
    mcp_servers: tuple[dict[str, Any], ...]
    settings: dict[str, Any]
    env: dict[str, str]

    def fingerprint(self) -> str:
        """Same fingerprint, same config. Uses skill contents, not where the folder is."""
        content = {**self.__dict__, "skills": sorted((s.path.name, s.content) for s in self.skills)}
        return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()

    def prompt_template(self) -> str:
        """The prompt as a Harbor template: the text as written, then the task's instruction."""
        if not self.prompt.strip():
            return INSTRUCTION
        pieces = self.prompt.split(INSTRUCTION)
        if len(pieces) == 1:
            pieces.append("")
            pieces[0] = pieces[0].rstrip() + "\n\n"
        return INSTRUCTION.join(f"{{% raw %}}{p}{{% endraw %}}" if p else "" for p in pieces)


def mix(good: Config, bad: Config, changes: tuple[Change, ...], config: int) -> Mix:
    """Bit i of `config` takes change i from the bad side."""
    if not 0 <= config < 2 ** len(changes):
        raise ValueError(f"config {config} does not fit {len(changes)} changes")
    parts = dict(good.parts)
    reordered = False
    for index, change in enumerate(changes):
        if not config >> index & 1:
            continue
        for part in change.parts:
            reordered |= part[0] == "section order"
            if part in bad.parts:
                parts[part] = bad.parts[part]
            else:
                parts.pop(part, None)
    first, second = (bad, good) if reordered else (good, bad)
    order = _merged_order(first.sections, second.sections)

    def named(kind: str) -> Iterable[tuple[str, Any]]:
        return ((name, value) for (k, name), value in parts.items() if k == kind)

    bodies = [parts["prompt section", s] for s in order if ("prompt section", s) in parts]
    return Mix(
        agent=parts["agent", ""].get("agent"),
        import_path=parts["agent", ""].get("import_path"),
        version=parts.get(("version", "")),
        model=parts.get(("model", "")),
        prompt="\n\n".join(bodies) + "\n" if bodies else "",
        skills=tuple(value for _, value in named("skill")),
        mcp_servers=tuple(value for _, value in named("MCP server")),
        settings=dict(named("setting")),
        env=dict(named("environment variable")),
    )
