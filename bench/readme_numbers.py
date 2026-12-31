"""Write the results in the README and docs/results.md from the saved result files.

    uv run python bench/readme_numbers.py           # update both pages
    uv run python bench/readme_numbers.py --check   # fail if they do not match the files

So no number is typed by hand. Each block sits between `<!-- name -->` and `<!-- /name -->`. A test
runs the check.
"""

import json
import re
import sys
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable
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
SIMPLER = [m for m in NAMES if m != "blamebox"]
OUR_SCORING = [m for m in NAMES if m.endswith("our maths")]
GUESS = "blamebox, best guess"


def careful(method: str) -> str:
    """The same method with the settings that kept its mistakes under 5% on other seeds."""
    return f"{method}, careful"


def name_of(method: str) -> str:
    return "**Blamebox**" if method == GUESS else NAMES[method.removesuffix(", careful")]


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


def _best(methods: Iterable[str]) -> Json:
    """The one that did best over all cases at the largest budget, by right minus mistakes."""
    methods = set(methods)
    rows = [r for r in read("simulated")["headline"] if r["rounds"] == 4 and r["method"] in methods]
    best: Json = max(rows, key=lambda r: float(r["net"]))
    return best


def headline() -> str:
    ours, best = _best(["blamebox"]), _best(map(careful, SIMPLER))
    name = name_of(best["method"]).lower()
    return (
        f"In {ours['worlds']:,} simulated cases with a known answer, Blamebox was right in "
        f"**{percent(ours['right'])}** and wrong in **{percent(ours['mistakes'], 1)}**, with "
        f"{ours['trials']:.0f} trials on average. In the rest it said that it can't tell. The best "
        f"of seven simpler methods ({name}), set to be as careful, was right in "
        f"{percent(best['right'])} and wrong in {percent(best['mistakes'], 1)}, with "
        f"{best['trials']:.0f} trials."
    )


def kinds() -> str:
    cases = _cases()
    none = sum(case.startswith("none") for case in cases)
    worlds = read("simulated")["seeds"]["worlds"]
    return (
        f"{len(cases)} kinds of case with {worlds} worlds each. In {len(cases) - none}, one or two "
        f"changes are to blame. In {none}, nothing regressed."
    )


FISHER = [m for m in SIMPLER if m not in OUR_SCORING]


def simulated() -> str:
    """Everyone careful. Of the methods that share Blamebox's scoring, only the best one."""
    best = _best(map(careful, OUR_SCORING))["method"]
    return _all_methods(["blamebox", *map(careful, FISHER), best])


def guessing() -> str:
    """The same with settings for right minus wrong, and Blamebox naming its lead."""
    return _all_methods([GUESS, *FISHER, _best(OUR_SCORING)["method"]])


def settings() -> str:
    """How loose and how strict the settings of the simpler methods are, from the plan file."""
    methods = tomllib.loads((ROOT / "bench" / "simulated.toml").read_text())["method"]

    def between(option: str, names: Iterable[str]) -> str:
        found = [at[option] for name in names for at in methods[name]["at"].values()]
        return f"{min(found):g} to {max(found):g}"

    tuned = read("tuning")
    stay = sum(tuned[f"{careful(name)} @ 4"]["wrong"] <= 0.05 for name in FISHER) or "none"
    return (
        "Tuned for right minus wrong, the simpler methods choose loose settings: a Fisher test at "
        f"{between('alpha', FISHER)}, or a certainty of {between('sure', OUR_SCORING)}. To be "
        f"careful, those with our scoring need {between('sure', map(careful, OUR_SCORING))}. A "
        "stricter Fisher test accuses less, but it calls more real regressions "
        f'"nothing regressed". At the largest budget, {stay} of the four methods that use one '
        "stayed under 5% mistakes at any setting tried. At the middle one, delta debugging only "
        "does so by hardly ever answering. Blamebox names a culprit at 0.97, and its guess is any "
        "lead above 0.5."
    )


def our_scoring() -> str:
    return _all_methods(["blamebox", *map(careful, OUR_SCORING)])


def our_scoring_guessing() -> str:
    return _all_methods([GUESS, *OUR_SCORING])


def _all_methods(methods: list[str]) -> str:
    found = {(r["method"], r["rounds"]): r for r in read("simulated")["headline"]}
    rows = []
    for method in methods:
        name = name_of(method)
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


def _declining() -> list[str]:
    """The cases where the cause is outside what Blamebox names, so that declining is right."""
    supported = _cases()
    return list(
        dict.fromkeys(r["case"] for r in read("simulated")["rows"] if r["case"] not in supported)
    )


def _ours(case: str, rounds: int) -> Json:
    rows = read("simulated")["rows"]
    row: Json = next(
        r for r in rows if (r["case"], r["method"], r["rounds"]) == (case, "blamebox", rounds)
    )
    return row


def declined() -> str:
    rows = []
    for case in _declining():
        cells = [case]
        for rounds in BUDGETS:
            r = _ours(case, rounds)
            named = r["half"] + r["wrong"] + r["accused"]
            cells.append(" / ".join(percent(n / r["worlds"], 1) for n in (named, r["cleared"])))
        rows.append(cells)
    return table(["Case", *(b.capitalize() + " budget" for b in BUDGETS.values())], rows)


def weak_spots() -> str:
    def share(case: str, grade: str) -> str:
        found = [_ours(case, rounds) for rounds in BUDGETS]
        return "{}, {} and {}".format(*(percent(r[grade] / r["worlds"]) for r in found))

    return (
        "Two kinds of regression are easy to get wrong. When two culprits hurt different tasks, "
        f"Blamebox named only one of them in {share('either, on different tasks', 'half')} of "
        "those cases at the three budgets. When a single task of 12 breaks, it said that nothing "
        f"regressed in {share('one, breaks a single task', 'cleared')}."
    )


def three_changes() -> str:
    cases = [case for case in _declining() if case.startswith("three")]
    said = []
    for rounds in BUDGETS:
        rows = [_ours(case, rounds) for case in cases]
        named = sum(r["half"] + r["wrong"] + r["accused"] for r in rows)
        said.append(percent(named / sum(r["worlds"] for r in rows), 1))
    return (
        "Causes of three or more changes are declined, not found. In the benchmark, Blamebox named "
        f"something anyway in {said[0]}, {said[1]} and {said[2]} of such cases at the three "
        "budgets."
    )


def checking() -> str:
    found = read("simulated")["checks"]
    openings = ("It was", "Part of it was", "It was probably", "It may have been")
    rows = []
    for name in ("right", "wrong"):
        total = sum(found[name].get(opening, 0) for opening in openings)
        shares = [percent(found[name].get(opening, 0) / total) for opening in openings]
        rows.append([f"{total:,} {name} names", *shares, f"{found[name]['average trials']:.0f}"])
    return table(["Headline", *(f'"{o}"' for o in openings), "Trials"], rows)


def confirmed_wrong() -> str:
    found = read("confirmed_wrong")
    names, helps, repairs = (
        found[k] for k in ("names", "undoing_it_helps", "undoing_it_repairs_all")
    )
    assert names == read("simulated")["checks"]["wrong"]["It was"]
    helped = "all of them" if helps == names else str(helps)
    return (
        "The check asks whether undoing the named changes repairs the agent. That is what you need "
        "to know, but it isn't proof that the name is exact. Of the "
        f'{names} wrong names under "It was", undoing them helps in {helped} and brings the agent '
        f"all the way back in {repairs}. Those {repairs} have one change too many, leave out a "
        "third one, or are wrong about how two changes work together. The wrong names include "
        "those for causes of three changes, where it should have declined."
    )


def cost() -> str:
    saved = read("simulated")
    search = _best(["blamebox"])["trials"]
    return (
        "A run costs what its trials cost. In the simulations below, a search took "
        f"{search:.0f} trials on average, and checking a right answer took "
        f"{saved['checks']['right']['average trials']:.0f} more. `plan` shows the most that your "
        "limits allow. In the study on a real agent, with a cheap model and small tasks, both "
        f"together cost ${_search_cost():.2f} on average."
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


PLANTED = {
    "old-money-section": "An outdated prompt section on amounts and dates",
    "old-exports-skill": "An outdated skill for CSV exports",
    "old-handbook-server": "An MCP server with an outdated handbook",
    "too-few-turns": "A limit of 2 turns",
    "asks-first": "A prompt section that makes it ask for approval",
    "log-format-lost": "The log format gone from the prompt and from a skill, where one is enough",
    "two-ways-to-stop": "The turn limit and the approval section, each enough to do harm",
    "nothing-regressed": "Nothing, only seven changes that should not matter",
}
"""What each case of the real-agent study breaks."""


def _measured(name: str) -> dict[str, list[float]]:
    """Per config of a study file: the drop and its interval, in points."""
    return {row["config"]: [100 * x + 0.0 for x in row["drop"]] for row in read(name)["configs"]}


def interval(drop: list[float]) -> str:
    return "{:.0f} [{:.0f}, {:.0f}]".format(*(round(x) + 0.0 for x in drop))


def _drops() -> dict[str, tuple[str, str]]:
    """Per case, the drop of the plant alone, and of the whole bad config."""
    alone, company = _measured("study_truth"), _measured("study_followup")
    plan = tomllib.loads((ROOT / "bench" / "study" / "study.toml").read_text())
    found = {}
    for case in plan["case"]:
        culprits = case["culprit"]
        if case["kind"] == "none":  # the only config of more than two changes
            whole = interval(alone[max(alone, key=lambda name: name.count(" + "))])
            found[case["name"]] = ("", whole)
            continue
        planted = [" + ".join(culprits)] if case["kind"] == "together" else culprits
        found[case["name"]] = (
            " and ".join(interval(alone[f"good + {name}"]) for name in planted),
            interval(company[f"{case['name']}, bad"]),
        )
    return found


def _searches() -> tuple[list[Json], list[Json]]:
    """The searches whose plant is real, and those where nothing had regressed."""
    real = read("study_truth")["cases"]
    counted = [s for s in read("study_search")["searches"] if real[s["case"]]]
    return (
        [s for s in counted if s["case"] != "nothing-regressed"],
        [s for s in counted if s["case"] == "nothing-regressed"],
    )


GRADES = {"cleared": "missed", "undecided": "can't tell"}


def study() -> str:
    assert all(read("study_truth")["cases"].values()), "a plant did not work: say so in the table"
    searches = read("study_search")["searches"]
    drops, rows = _drops(), []
    for case, text in PLANTED.items():
        mine = [s for s in searches if s["case"] == case]
        grades = Counter(GRADES.get(s["grade"], s["grade"]) for s in mine)
        rows.append(
            [
                text,
                *drops[case],
                ", ".join(f"{n} {grade}" for grade, n in grades.most_common()),
                f"{sum(s['trials'] for s in mine) / len(mine):.0f}",
            ]
        )
    return table(["What was planted", "Drop alone", "Drop in company", "Answers", "Trials"], rows)


def study_headline() -> str:
    broken, fine = _searches()
    grades = Counter(s["grade"] for s in broken)
    assert set(grades) == {"right", "half", "cleared"}
    assert all(s["grade"] == "right" for s in fine), "an accusation: say so"
    return (
        f"On a real agent, Claude Code with Claude Haiku 5.5, it searched {len(broken)} times for "
        f"a planted regression. It named exactly what was planted in {grades['right']}, one of two "
        f"culprits in {grades['half']}, and nothing in {grades['cleared']}, where a later run "
        f"found no drop to explain. In {len(fine)} more, where nothing had regressed, it blamed "
        "nothing. [The details](#a-real-agent)."
    )


def _search_cost() -> float:
    searches = read("study_search")["searches"]
    return float(sum(s["dollars"] for s in searches) / len(searches))


def study_misses() -> str:
    """What the follow-up says about the two cases that were not graded right."""
    follow = read("study_followup")
    assert [c for c, real in follow["cases"].items() if not real] == [
        "asks-first",
        "two-ways-to-stop",
    ]
    passed = {row["config"]: f"{row['passed']} of {row['trials']}" for row in follow["configs"]}
    drop, pair = _measured("study_followup"), "two-ways-to-stop, bad without"
    team = drop[f'{pair} setting "max_turns"']
    turns = drop[f'{pair} prompt section "Working with the team"']
    return (
        "**By its plan, the study missed the second goal, and the fault may lie in the plan.** All "
        "answers that weren't right involve the prompt section that makes the agent ask for "
        "approval. I had measured its harm alone and assumed that it does the same harm among "
        "other changes. That isn't so. Where it was the only culprit, the whole bad config passed "
        f"{passed['asks-first, bad']} trials, and the good one {passed['good']}. There was no drop "
        'to find, and Blamebox said "no regression". Where the turn limit was planted too, taking '
        f"that limit out of the bad config leaves a drop of {interval(team)} points, which could "
        f"be chance. Taking the approval section out leaves {interval(turns)}. Blamebox named only "
        "the turn limit. I found this out after the results, so the grades stay as planned."
    )


def study_summary() -> str:
    broken, fine = _searches()
    named = [s for s in broken if s["grade"] in ("right", "half", "wrong")]
    right = sum(s["grade"] == "right" for s in named)
    accused = sum(s["grade"] == "accused" for s in fine)
    confirmed = sum(s["headline"] == "It was" for s in named)
    saved = [*broken, *fine]
    parts = [read(name)["dollars"] for name in ("study_pilot", "study_truth", "study_followup")]
    dollars = sum(parts) + sum(s["dollars"] for s in saved)
    share = right / len(named)
    return (
        f"- **No accusation when nothing regressed:** {'met' if not accused else 'missed'}, "
        f"{accused} in {len(fine)} searches.\n"
        f"- **At least 90% of named culprits right:** {'met' if share >= 0.9 else 'missed'}, "
        f"{right} of {len(named)}, or {percent(share)}. The check confirmed {confirmed} of "
        f"them, the {sum(s['grade'] == 'half' for s in named)} half answers included.\n\n"
        f"A search took {sum(s['trials'] for s in saved) / len(saved):.0f} trials and "
        f"${_search_cost():.2f} on average, checking included. "
        f"The whole study cost ${dollars:.2f}."
    )


def sources() -> str:
    rows = []
    for title, name in (
        ("Simulated benchmark", "simulated"),
        ("Wrong names that the check confirmed", "confirmed_wrong"),
        ("Container benchmark", "container"),
        ("The same without Docker, 200 seeds", "container_rehearsal"),
        ("Real agent, pilot", "study_pilot"),
        ("Real agent, each planted change alone", "study_truth"),
        ("Real agent, the searches", "study_search"),
        ("Real agent, the whole bad configs", "study_followup"),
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
    "cost": cost,
    "kinds": kinds,
    "simulated": simulated,
    "guessing": guessing,
    "settings": settings,
    "goals": goals,
    "by-cause": by_cause,
    "checking": checking,
    "confirmed-wrong": confirmed_wrong,
    "behind": behind,
    "nothing-regressed": nothing_regressed,
    "blatant": blatant,
    "containers": containers,
    "study-headline": study_headline,
    "study": study,
    "study-summary": study_summary,
    "study-misses": study_misses,
    "weak-spots": weak_spots,
    "three-changes": three_changes,
    "sources": sources,
}
RESULTS_PAGE: Blocks = {
    "every-case": every_case,
    "our-scoring": our_scoring,
    "our-scoring-guessing": our_scoring_guessing,
    "declined": declined,
}
PAGES = {"README.md": README, "docs/results.md": RESULTS_PAGE}


def fill(page: str, text: str) -> str:
    for name, write in PAGES[page].items():
        block = re.compile(rf"(<!-- {name} -->\n).*?(<!-- /{name} -->)", re.DOTALL)
        parts = block.split(text)
        if len(parts) != 4:
            raise SystemExit(f"{page} should have one block called {name}")
        text = "".join([parts[0], parts[1], write() + "\n", parts[2], parts[3]])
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
