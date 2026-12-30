"""Write the results in the README and docs/results.md from the saved result files.

    uv run python bench/readme_numbers.py           # update both pages
    uv run python bench/readme_numbers.py --check   # fail if they do not match the files

So no number is typed by hand. Each block sits between `<!-- name -->` and `<!-- /name -->`. A test
runs the check.
"""

import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parent.parent
RESULTS = ROOT / "bench" / "results"
Json = dict[str, Any]

NAMES = {
    "blamebox": "**Blamebox**",
    "leave-one-out + Fisher": "Leave one out, Fisher test",
    "add-one-in + Fisher": "Add one in, Fisher test",
    "delta debugging": "Delta debugging",
    "delta debugging + recheck": "Delta debugging, then look for a second cause",
    "leave-one-out + our maths": "Leave one out, our scoring",
    "add-one-in + our maths": "Add one in, our scoring",
    "random mixes + our maths": "Random mixes, our scoring",
}


BUDGETS = {1: "smallest", 2: "middle", 4: "largest"}


def read(name: str) -> Json:
    content: Json = json.loads((RESULTS / f"{name}.json").read_text())
    return content


def table(head: list[str], rows: list[list[str]]) -> str:
    """The first column is text, the others are numbers."""
    line = ["---", *["--:"] * (len(head) - 1)]
    return "\n".join(f"| {' | '.join(cells)} |" for cells in (head, line, *rows))


def percent(share: float, digits: int = 0) -> str:
    return f"{100 * share:.{digits}f}%"


def scores(right: float, wrong: float) -> str:
    """Kept on one line in a narrow column."""
    return f"{percent(right)}\N{NO-BREAK SPACE}/\N{NO-BREAK SPACE}{percent(wrong, 1)}"


def headline() -> str:
    rows = [r for r in read("simulated")["headline"] if r["rounds"] == 4]
    ours = next(r for r in rows if r["method"] == "blamebox")
    others = [r for r in rows if r["method"] in NAMES and r is not ours]
    best = max(others, key=lambda r: float(r["net"]))
    name = NAMES[best["method"]].lower()
    return (
        f"In {ours['worlds']:,} simulated cases with a known answer, Blamebox was right in "
        f"**{percent(ours['right'])}** and wrong in **{percent(ours['mistakes'], 1)}**, with "
        f"{ours['trials']:.0f} trials on average. In the rest it said that it can't tell. The best "
        f"of seven simpler methods ({name}) was right in {percent(best['right'])} and wrong in "
        f"{percent(best['mistakes'], 1)}, with {best['trials']:.0f} trials."
    )


def simulated() -> str:
    found = {(r["method"], r["rounds"]): r for r in read("simulated")["headline"]}
    rows = []
    for method, name in NAMES.items():
        by_budget = [found[method, rounds] for rounds in BUDGETS]
        cells = [f"{scores(r['right'], r['mistakes'])}, {r['trials']:.0f}" for r in by_budget]
        rows.append([name, *cells])
    return table(["Method", "At most 120 trials", "At most 240", "At most 480"], rows)


def goals() -> str:
    checked = read("simulated")["goals"]
    lines = []
    for promise, text in (
        ("at most 5% falsely accused", "At most 5% false accusations when nothing regressed"),
        ("at least 90% of names right", "At least 90% of named culprits right"),
    ):
        rows = [g for g in checked if g["promise"] == promise]
        missed = [g for g in rows if not g["met"]]
        line = f"- **{text}:** met in {len(rows) - len(missed)} of {len(rows)} checks"
        if missed:
            line += ". Missed: " + "; ".join(
                f'"{g["case"]}" at the {BUDGETS[g["rounds"]]} budget, {g["hits"]} of {g["of"]}'
                for g in missed
            )
        else:
            extreme = (max if "most" in promise else min)(rows, key=lambda g: g["hits"] / g["of"])
            line += f'. The worst was {extreme["hits"]} of {extreme["of"]}, in "{extreme["case"]}"'
        lines.append(line + ".")
    return "\n".join(lines)


def nothing_regressed() -> str:
    rows = [r for r in read("simulated")["rows"] if r["case"].startswith("none")]

    def share(method: str) -> str:
        by_budget = [
            [r for r in rows if (r["method"], r["rounds"]) == (method, n)] for n in (1, 2, 4)
        ]
        found = [sum(r["right"] for r in b) / sum(r["worlds"] for r in b) for b in by_budget]
        return "{}, {} and {}".format(*(percent(x) for x in found))

    return (
        "**When nothing regressed, delta debugging says so sooner.** At the three budgets it "
        f'settles on "no regression" in {share("delta debugging")} of those cases, and Blamebox in '
        f"{share('blamebox')}. It can stop right after comparing good with bad."
    )


def blatant() -> str:
    """The rehearsal's cases with one culprit, where the pass rate falls from 95% to 20%."""
    saved = read("container_rehearsal")
    rows = [r for r in saved["rows"] if r["case"].startswith("one,")]

    def trials(method: str) -> str:
        found = [r["trials"] for r in rows if r["method"] == method]
        return f"{sum(found) / len(found):.0f}"

    worst = min(r.get("right", 0) for r in rows) / saved["seeds"]
    return (
        "**On a blatant regression with one culprit, any method will do.** When the pass rate "
        f"falls from 95% to 20%, all four methods in the table above are right at least "
        f"{percent(worst, 1)} of the time. Blamebox only saves trials: {trials('blamebox')} on "
        f"average, against {trials('delta debugging + recheck')} for delta debugging and "
        f"{trials('add-one-in + Fisher')} for the fixed designs."
    )


def _net(rows: list[Json]) -> float:
    """Right minus mistakes, as a share. Saying "can't tell" counts as zero."""
    wrong = sum(r["half"] + r["wrong"] + r["accused"] + r["cleared"] for r in rows)
    return float(sum(r["right"] for r in rows) - wrong) / sum(r["worlds"] for r in rows)


def _against(cases: list[str], rounds: int) -> tuple[Json, Json]:
    """Blamebox and the best simpler method on some cases together, by right minus mistakes."""
    found = []
    for method in NAMES:
        rows = [
            r
            for r in read("simulated")["rows"]
            if r["case"] in cases and (r["method"], r["rounds"]) == (method, rounds)
        ]
        worlds = sum(r["worlds"] for r in rows)
        right = sum(r["right"] for r in rows) / worlds
        net = _net(rows)
        found.append({"method": method, "right": right, "wrong": right - net, "net": net})
    return found[0], max(found[1:], key=lambda f: float(f["net"]))


def _cases(cause: str = "") -> list[str]:
    checked = dict.fromkeys(g["case"] for g in read("simulated")["goals"])
    order = dict.fromkeys(r["case"] for r in read("simulated")["rows"])
    return [c for c in order if c in checked and c.startswith(cause)]


def by_cause() -> str:
    rows = []
    for cause, title in (
        ("one", "One change"),
        ("together", "Two changes, only together"),
        ("either", "Two changes, either one"),
        ("none", "Nothing regressed"),
    ):
        for rounds, budget in BUDGETS.items():
            ours, best = _against(_cases(cause), rounds)
            shown = [scores(m["right"], m["wrong"]) for m in (ours, best)]
            ahead = "Blamebox" if ours["net"] >= best["net"] else NAMES[best["method"]]
            rows.append([title, budget, *shown, ahead])
    head = ["What happened", "Budget", "Blamebox", "Best simpler method", "Ahead"]
    return table(head, rows).replace("--:", "---", 1)


def behind() -> str:
    """Every single case where a simpler method did better, most of all at the largest budget."""
    said = []
    for rounds, budget in BUDGETS.items():
        pairs = [(case, *_against([case], rounds)) for case in _cases()]
        lost = [(case, best) for case, ours, best in pairs if best["net"] > ours["net"]]
        single = sum(case.startswith("one") for case, _ in lost)
        none = sum(case.startswith("none") for case, _ in lost)
        said.append(
            f"{len(lost)} of {len(pairs)} at the {budget} budget ({single} with one culprit, "
            f"{none} with none, {len(lost) - single - none} with a pair)"
        )
    return (
        "**Case by case, some simpler method is often ahead.** Taking the best of the seven for "
        f"each kind of case, which nobody could know beforehand: {'; '.join(said)}. "
        "[docs/results.md](docs/results.md) has every case."
    )


def every_case() -> str:
    rows = []
    for case in _cases():
        cells = [case]
        for rounds in BUDGETS:
            ours, best = _against([case], rounds)
            mine = scores(ours["right"], ours["wrong"])
            other = scores(best["right"], best["wrong"])
            win = ours["net"] >= best["net"]
            cells += [f"**{mine}**" if win else mine, other if win else f"**{other}**"]
        rows.append(cells)
    head = [
        "Case",
        *(f"{who}, {b}" for b in BUDGETS.values() for who in ("Blamebox", "best other")),
    ]
    return table(head, rows)


def checking() -> str:
    found = read("simulated")["checks"]
    parts = []
    for name in ("right", "wrong"):
        said = found[name]
        total = sum(said.values())
        fully, partly = (percent(said[k] / total) for k in ("confirmed", "partly confirmed"))
        parts.append(f"{total:,} {name} names, it confirmed {fully} fully and {partly} in part")
    return (
        "After naming a culprit, Blamebox checks it with new trials: 96 with 12 tasks, at the "
        f"defaults. They are not in the table. Of {parts[0]}. Of {parts[1]}. Its job is to "
        "measure the drop. It doesn't catch every wrong name."
    )


def containers() -> str:
    """One real run per case, next to how often the same is right without Docker."""
    real, rehearsed = read("container"), read("container_rehearsal")
    methods = list(dict.fromkeys(r["method"] for r in real["rows"]))
    share = {
        (r["case"], r["method"]): r.get("right", 0) / rehearsed["seeds"] for r in rehearsed["rows"]
    }
    rows = []
    for case in dict.fromkeys(r["case"] for r in real["rows"]):
        cells = [case[0].upper() + case[1:]]
        for method in methods:
            r = next(r for r in real["rows"] if (r["case"], r["method"]) == (case, method))
            grade = {"undecided": "can't tell"}.get(r["grade"], r["grade"])
            cells.append(f"{grade}, {r['trials']} ({percent(share[case, method])})")
        rows.append(cells)
    return table(["Planted cause", *(NAMES[m].replace("**", "") for m in methods)], rows)


def sources() -> str:
    rows = []
    for title, name in (
        ("Simulated benchmark", "simulated"),
        ("Container benchmark", "container"),
        ("The same without Docker, 200 seeds", "container_rehearsal"),
    ):
        content = read(name)
        assert not content["uncommitted_changes"], f"{name} was made with uncommitted changes"
        rows.append(
            [
                f"[{title}](bench/results/{name}.json)",
                f"`{content['command']}`",
                f"`{content['commit'][:7]}`",
            ]
        )
    return table(["Result", "Command", "Commit"], rows).replace("--:", "---")


Blocks = dict[str, Callable[[], str]]
README: Blocks = {
    "headline": headline,
    "simulated": simulated,
    "goals": goals,
    "by-cause": by_cause,
    "checking": checking,
    "behind": behind,
    "nothing-regressed": nothing_regressed,
    "blatant": blatant,
    "containers": containers,
    "sources": sources,
}
PAGES: dict[str, Blocks] = {"README.md": README, "docs/results.md": {"every-case": every_case}}


def fill(page: str, text: str) -> str:
    for name, write in PAGES[page].items():
        block = re.compile(rf"(<!-- {name} -->\n).*?(\n<!-- /{name} -->)", re.DOTALL)
        parts = block.split(text)
        if len(parts) != 4:
            raise SystemExit(f"{page} should have one block called {name}")
        text = "".join([parts[0], parts[1], write(), parts[2], parts[3]])
    return text


def main() -> None:
    for page in PAGES:
        path = ROOT / page
        before = path.read_text()
        after = fill(page, before)
        if "--check" not in sys.argv[1:]:
            path.write_text(after)
        elif before != after:
            raise SystemExit(f"{page} does not match bench/results. Run bench/readme_numbers.py")


if __name__ == "__main__":
    main()
