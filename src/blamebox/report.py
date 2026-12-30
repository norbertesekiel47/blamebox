"""Writes a finished or stopped run as one static HTML page. No server, no network, no build step.

Everything is worked out again from the run's own files, so the page cannot disagree with them.
"""

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from html import escape
from importlib.resources import files
from pathlib import Path
from string import Template
from typing import Any

import numpy as np

from blamebox.config import TIED, ConfigError, short
from blamebox.engine import Belief, Settings, Trial, infer
from blamebox.explanations import NO_REGRESSION, Explanation, Kind, build_space
from blamebox.runner import Launch, Outcome, read_json, read_log
from blamebox.search import (
    CRASHES,
    NEED_EACH_OTHER,
    NOTHING_MUCH,
    ONLY_HERE,
    raise_it,
    sentence,
)

RESULT = {True: "pass", False: "fail", None: "crash"}
WORDS = {"pass": "Passed", "fail": "Failed", "crash": "Crashed", "lost": "Cut off"}


@dataclass(frozen=True)
class Run:
    """A run folder, read back."""

    folder: Path
    about: dict[str, Any]
    settings: Settings
    verdict: dict[str, Any] | None
    log: list[tuple[Launch, Outcome | None]]
    beliefs: list[tuple[int, Belief]]
    """After each batch of the search: how many trials there were, and what they said."""

    @property
    def labels(self) -> list[str]:
        return [c["label"] for c in self.about["changes"]]

    @property
    def about_crashes(self) -> bool:
        """The verdict answers "what makes it crash?". Then the whole page does."""
        return bool(self.verdict and self.verdict["reason"] == CRASHES)

    @property
    def good_word(self) -> str:
        return "finished" if self.about_crashes else "passed"

    @property
    def nothing_worse(self) -> bool:
        return bool(self.verdict and self.verdict["kind"] in (Kind.NONE, Kind.SPLIT))

    @property
    def involved(self) -> list[list[float]]:
        """After each batch, the chance of each change to be part of the cause."""
        explanations = build_space(len(self.labels)).explanations
        part = np.array([[c in e.changes for e in explanations] for c in range(len(self.labels))])
        return [(part @ belief.probability).tolist() for _, belief in self.beliefs]

    @property
    def order(self) -> list[int]:
        """The changes as the page shows them everywhere: blamed first, then the likeliest."""
        final = self.involved[-1]
        rest = [c for c in range(len(self.labels)) if c not in self.culprits]
        if not self.nothing_worse:
            rest.sort(key=lambda c: -round(final[c], 2))
        return [*self.culprits, *rest]

    @property
    def fresh(self) -> int:
        """Trials run to confirm, after the search had ended."""
        return sum(launch.phase == "confirm" for launch, _ in self.log)

    @property
    def dollars(self) -> float:
        if self.verdict:
            return float(self.verdict["dollars"])
        return sum(o.cost or 0 for _, o in self.log if o)

    @property
    def culprits(self) -> tuple[int, ...]:
        named = self.verdict and self.verdict["kind"] != Kind.SPLIT
        return tuple(self.verdict["changes"]) if self.verdict and named else ()


def read_run(folder: Path) -> Run:
    if not (folder / "run.json").is_file():
        raise ConfigError(f"{folder} is not the folder of a run. It has no run.json")
    about, path = read_json(folder / "run.json"), folder / "verdict.json"
    verdict = read_json(path) if path.exists() else None
    log = read_log(folder / "results.jsonl") if (folder / "results.jsonl").exists() else []
    tasks = about["tasks"]
    settings = Settings(len(about["changes"]), len(tasks), about["settings"]["max_trials"])
    run = Run(folder, about, settings, verdict, log, [])
    batches: dict[int, list[Trial]] = defaultdict(list)
    for launch, outcome in log:
        if launch.phase == "search" and outcome:
            good = outcome.passed is not None if run.about_crashes else outcome.passed
            batches[launch.batch].append(Trial(launch.config, tasks.index(launch.task), good, 0.0))
    history: list[Trial] = []
    run.beliefs.append((0, infer(history, settings)))
    for number in sorted(batches):
        history = [*history, *batches[number]]
        run.beliefs.append((len(history), infer(history, settings)))
    return run


def _split(label: str) -> tuple[str, str]:
    """`skill "review"` is of the kind skill and called review. `model` is just the model."""
    if TIED in label:
        kinds, names = zip(*map(_split, label.split(TIED)), strict=True)
        return " and ".join(kind for kind in kinds if kind), " and ".join(names)
    kind, quote, name = label.partition(' "')
    return ("", kind) if not quote else (kind, name.removesuffix('"'))


# --- Words -----------------------------------------------------------------------------------


def _chance(p: float) -> str:
    """Never 0% or 100%. No number of trials makes the search that sure."""
    return ">99%" if p > 0.99 else "<1%" if p < 0.01 else f"{100 * p:.0f}%"


def _count(n: int, thing: str) -> str:
    return f"{n:,} {thing}{'' if n == 1 else 's'}"


def _breakable(name: str) -> str:
    """A long name may wrap after a separator, before it has to break inside a word."""
    return re.sub(r"([/_.-])(?=\w)", r"\1<wbr>", escape(name))


def _headline(run: Run) -> tuple[str, str]:
    """The verdict in one sentence, and what backs it up."""
    v, names = run.verdict, [f"the <b>{escape(run.labels[c])}</b>" for c in run.culprits]
    searched = run.beliefs[-1][0]
    if v is None:
        return "Not finished yet", _so_far(run)
    chance = _chance(v["probability"]).replace(">", "more than ")
    alone = " to be the only cause," if v["kind"] == Kind.ONE else ""
    sure = f"{chance} likely{alone} after {_count(searched, 'trial')}"
    sure = sure[:1].upper() + sure[1:]
    sure += f", then checked with {run.fresh} new ones." if run.fresh else "."
    if run.nothing_worse:
        both = (f"<b>{escape(run.labels[c])}</b>" for c in v["changes"])
        needed = f" {sentence(NEED_EACH_OTHER.format(*both))}" if v["changes"] else ""
        return "Nothing got worse", f"{sure} {sentence(NOTHING_MUCH)}{needed}"
    if not names:
        said = [escape(v["reason"][:1].upper() + v["reason"][1:]) + "."]
        said[0] = said[0].replace("the exceptions", '<a href="#crashed">the exceptions</a>')
        if any(o and o.passed is not None for _, o in run.log):
            said.append(_likeliest(run))
        if more := raise_it(v["reason"], run.about["settings"], len(run.about["tasks"])):
            said.append(re.sub(r"(--\S+ [\d.]*\d)", r"<code class=option>\1</code>", escape(more)))
        return "Can't tell which change it was", " ".join(said)
    if run.about_crashes:
        return f"It was {names[0]}", f"{_crashed_with_it(run)} {sure} A crash is not checked again."
    title = {
        Kind.ONE: "It was {0}",
        Kind.TOGETHER: "It was {0} and {1}, together",
        Kind.EITHER: "It was {0}, and also {1}",
    }[Kind(v["kind"])].format(*names)
    pair = {
        Kind.TOGETHER: "Neither does harm without the other. ",
        Kind.EITHER: "Each does harm alone, so undoing only one is not enough. ",
    }.get(Kind(v["kind"]), "")
    return title, pair + sure


def _so_far(run: Run) -> str:
    done = sum(outcome is not None for _, outcome in run.log)
    open_ = len(run.log) - done
    said = f"{_count(done, 'trial')} finished so far" if done else "No trial has finished yet"
    said += f", and {open_} still running or cut off." if open_ else "."
    if done:
        said += f" {_likeliest(run)}"
    again = run.about.get("command")
    return f"{said} Run the same command to carry on" + (
        f": <code>{escape(again)}</code>" if again else "."
    )


def _suspects(run: Run) -> list[int]:
    """While nothing is blamed: the changes with a fair chance to be involved, likeliest first."""
    return [c for c in run.order if run.involved[-1][c] >= 0.25]


def _likeliest(run: Run) -> str:
    """The suspects in words, with the numbers that the list of changes shows."""
    final = run.involved[-1]
    named = [f"{escape(run.labels[c])} ({_chance(final[c])})" for c in _suspects(run)[:3]]
    if not named:
        return "No change stands out."
    listed = " and ".join(filter(None, [", ".join(named[:-1]), named[-1]]))
    return f"The likeliest to be involved: {listed}."


def _crashed_with_it(run: Run) -> str:
    """How many trials with the culprit crashed, and with what."""
    having = [o for x, o in run.log if x.config >> run.culprits[0] & 1]
    crashed = [o for o in having if o is None or o.passed is None]
    kinds = Counter(", ".join(o.exceptions) for o in crashed if o and o.exceptions)
    most = f" with {escape(kinds.most_common(1)[0][0])}" if kinds else ""
    return (
        f"With it the agent crashes instead of finishing: {len(crashed)} of "
        f'{_count(len(having), "trial")} <a href="#crashed">crashed{most}</a>.'
    )


# --- Pieces of the page ------------------------------------------------------------------------


def _cost(run: Run) -> str:
    settings, mixes = run.about["settings"], len({x.config for x, _ in run.log})
    minutes = sum(o.seconds for _, o in run.log if o) / 60
    unknown = sum(o is None or o.cost is None for _, o in run.log)
    guess = (
        f" That is partly an estimate: {_count(unknown, 'trial')} reported no cost, and each "
        f"counts as about ${settings['dollars_per_trial']:.2f}."
        if unknown
        else ""
    )
    over = (
        ", passed because trials that were already running cost more than expected"
        if run.dollars > settings["max_dollars"]
        else ""
    )
    time = _count(round(minutes), "minute") if minutes >= 1 else "Less than a minute"
    return f"""
  <p class=cost><strong>{_count(len(run.log), "trial")}</strong> of at most
  {settings["max_trials"]}, in {mixes} of the {2 ** len(run.labels):,} possible mixes.
  <strong>${run.dollars:.2f}</strong> of at most ${settings["max_dollars"]:.2f}{over}.
  <strong>{time}</strong> of agent time, with {settings["parallel"]} trials at once.{guess}</p>"""


@dataclass(frozen=True)
class Mixes:
    """Every config that ran, grouped by whether it holds the culprit, each with its own name."""

    groups: list[tuple[str, list[int]]]
    names: dict[int, str]
    tally: dict[tuple[int, str], Counter[str]]
    """What happened to a config in the search and in the check afterwards."""
    good: tuple[str, ...]
    counted: tuple[str, ...]
    """Which results are good, and which count at all. A crash counts only if it is the question."""

    def count(self, configs: list[int], phase: str = "") -> tuple[int, int]:
        """Good results and all that count, in one phase or in both."""
        phases = [phase] if phase else ["search", "confirm"]
        counts = [self.tally[c, p] for c in configs for p in phases]
        return (
            sum(count[result] for count in counts for result in self.good),
            sum(count[result] for count in counts for result in self.counted),
        )


def _mixes(run: Run) -> Mixes:
    tally: dict[tuple[int, str], Counter[str]] = defaultdict(Counter)
    trials: Counter[int] = Counter()
    for launch, outcome in run.log:
        tally[launch.config, launch.phase][RESULT[outcome.passed] if outcome else "lost"] += 1
        trials[launch.config] += 1
    k, guilty = len(run.labels), sum(1 << c for c in run.culprits)
    bad = 2**k - 1
    # Most trials first, which puts the good and the bad config at the top of their groups.
    everything = sorted(trials, key=lambda c: (-trials[c], c))
    groups = [("", everything)]
    names = {0: "Good config", bad: "Bad config"}
    for c in range(k):
        names.setdefault(1 << c, f"Good plus {_split(run.labels[c])[1]}")
        names.setdefault(bad ^ 1 << c, f"Bad without {_split(run.labels[c])[1]}")
    if run.verdict and run.culprits:
        kind = Kind(run.verdict["kind"])
        if len(run.culprits) == 2:
            names[guilty], names[bad ^ guilty] = "Good plus both", "Bad without both"
        broken = [c for c in everything if Explanation(kind, run.culprits).breaks(c)]
        without, having = {
            Kind.ONE: ("Without it", "With it"),
            Kind.TOGETHER: ("With one or neither", "With both"),
            Kind.EITHER: ("With neither", "With at least one"),
        }[kind]
        groups = [(without, [c for c in everything if c not in broken]), (having, broken)]
    for c in everything:
        on = c.bit_count()
        near = f"Good plus {on} changes" if 2 * on <= k else f"Bad without {k - on} changes"
        names.setdefault(c, near)
    if run.about_crashes:
        return Mixes(groups, names, tally, ("pass", "fail"), ("pass", "fail", "crash", "lost"))
    return Mixes(groups, names, tally, ("pass",), ("pass", "fail"))


def _switches(run: Run, config: int) -> str:
    """A config as a row of small switches. On means: taken from the bad config."""
    cells = "".join(
        f'<i class="{"on" if config >> c & 1 else "off"}{" guilty" if c in run.culprits else ""}">'
        "</i>"
        for c in run.order
    )
    on = [label for c, label in enumerate(run.labels) if config >> c & 1]
    says = f"On: {', '.join(on)}" if on else "All off"
    return f'<span class=switches role=img aria-label="{escape(says)}">{cells}</span>'


def _comparison(run: Run, mixes: Mixes, c: dict[str, Any], healthy: int, harmed: int) -> str:
    """Two pass rates and the interval of the drop between them, on one 0 to 100 line."""
    (hits, total), (hits_bad, total_bad) = c["healthy"], c["harmed"]
    if not total or not total_bad:
        return "<p>Not enough of these trials finished to compare.</p>"
    high, low = 100 * hits / total, 100 * hits_bad / total_bad
    drop, least, most = (100 * x for x in c["drop"])
    says = (
        f"<strong>{drop:.0f} points lower.</strong> With 95% confidence, "
        f"between {least:.0f} and {most:.0f}."
        if least > 0
        else "<strong>No clear drop.</strong> With 95% confidence, "
        f"between {least:.0f} and {most:.0f} points."
    )

    def arm(config: int, kind: str, passed: int, of: int) -> str:
        return (
            f"<li><i class='key {kind}'></i>"
            f"<span class=name>{_breakable(mixes.names[config])}</span>"
            f"{_switches(run, config)}<b>{passed} of {of} passed</b></li>"
        )

    return f"""
<div class=duel>
  <ul>{arm(healthy, "good", hits, total)}{arm(harmed, "bad", hits_bad, total_bad)}</ul>
  <div class=rail aria-hidden=true>
    <i class=span style="left:{min(low, high):.1f}%;width:{abs(high - low):.1f}%"></i>
    <i class="end good" style="left:{high:.1f}%"></i><i class="end bad" style="left:{low:.1f}%"></i>
  </div>
  <div class=scale aria-hidden=true><span>0% pass</span><span>100%</span></div>
  <p>{says}</p>
</div>"""


def _confirmation(run: Run, mixes: Mixes) -> str:
    c = run.verdict and run.verdict["confirmation"]
    if not run.verdict or not c:
        return ""
    short, _, meaning = run.verdict["confirmation_result"].partition(": ")
    said = [sentence(s) for s in (meaning, run.verdict["confirmation_cut_short"]) if s]
    if run.verdict["narrow"]:
        said.append(ONLY_HERE.format(" and ".join(run.verdict["narrow"])))
    more = "".join(f" {escape(s)}" for s in said)
    bad, guilty = 2 ** len(run.labels) - 1, sum(1 << c for c in run.culprits)
    return f"""
<section class=proof>
  <h2>{escape(short.capitalize())}, on trials the search never saw</h2>
  <p class=lead>The search picks whatever looks worst, so its own trials overstate the drop.
  These {run.fresh} were run afterwards, to check it.{more}</p>
  <div class=duels>
    {_comparison(run, mixes, c["adding"], 0, guilty)}
    {_comparison(run, mixes, c["removing"], bad ^ guilty, bad)}
  </div>
</section>"""


@dataclass(frozen=True)
class Band:
    """One explanation, or a group of them, and how likely it was after every batch."""

    name: str
    look: str
    share: list[float]


def _bands(run: Run) -> tuple[list[Band], float, str]:
    """What the chart stacks, from the bottom up. They always add up to 100%.

    With it, how high the lowest one has to reach before the search stops, and what that means.
    """
    history = np.array([b.probability for _, b in run.beliefs])
    if run.nothing_worse:
        fine = [b.nothing_much for _, b in run.beliefs]
        bands = [
            Band("nothing got worse, or by too little to matter", "fine", fine),
            Band("something got worse", "rest", [1 - p for p in fine]),
        ]
        return bands, Settings.sure_nothing, "enough to say so"
    explanations = build_space(len(run.labels)).explanations
    answer, nothing = int(history[-1].argmax()), explanations.index(NO_REGRESSION)
    peaks = history[1:].max(axis=0)
    rivals = [int(i) for i in np.argsort(-peaks) if i not in (answer, nothing)][:2]
    shown = [
        (answer, "answer" if run.culprits else "suspect"),
        *zip(rivals, ("r1", "r2"), strict=True),
    ]
    bands = [
        Band(explanations[i].describe(run.labels), look, history[:, i].tolist())
        for i, look in shown
        if i != nothing
    ]
    clear = "no change makes it crash" if run.about_crashes else "nothing got worse"
    top = Band(clear, "fine", history[:, nothing].tolist())
    rest = 1 - np.sum([b.share for b in (*bands, top)], axis=0)
    bands += [Band("something else", "rest", np.clip(rest, 0, 1).tolist()), top]
    return bands, Settings.sure, "enough to blame it"


def _changes(run: Run) -> str:
    """Every change with its chance to be involved, the blamed or likeliest first."""
    final, blamed = run.involved[-1], bool(run.culprits)
    suspects = _suspects(run)[:2] if not blamed and not run.nothing_worse else []
    items = ""
    for c in run.order:
        kind, name = _split(run.labels[c])
        look = "guilty" if c in run.culprits else "suspect" if c in suspects else ""
        about = " · ".join(filter(None, [kind, run.about["changes"][c]["detail"]]))
        chance = (
            ""
            if run.nothing_worse
            else f"<b>{_chance(final[c])}</b>"
            f'<span class=bar><i style="width:{100 * final[c]:.1f}%"></i></span>'
        )
        items += (
            f'<li class="{look}"><i class=switch></i>'
            f'<span class=what title="{escape(run.labels[c])}"><strong>{_breakable(name)}</strong>'
            f"<span>{_breakable(about)}</span></span>{chance}</li>"
        )
    many = " many" if len(run.labels) > 8 else ""
    note = "" if run.nothing_worse else "<span>Chance it is involved</span>"
    return f"""
    <div class=changes>
      <h2>{_count(len(run.labels), "change").capitalize()}{note}</h2>
      <ol class="{many.strip()}">{items}</ol>
    </div>"""


def _replay(run: Run) -> str:
    """The search from the first trial to the last: a stacked chart, a slider, and the changes."""
    if not any(o and (o.passed is not None or run.about_crashes) for _, o in run.log):
        return ""  # nothing was learned, so there is nothing to say about any change
    last = len(run.beliefs) - 1
    if last < 1:
        return ""
    bands, limit, meaning = _bands(run)
    xs = [n for n, _ in run.beliefs]
    base, areas = np.zeros(len(xs)), ""
    for band in bands:
        top = base + np.array(band.share)
        edge = [f"{1000 * i / last:.1f},{1000 * (1 - y):.1f}" for i, y in enumerate(top)]
        floor = [f"{1000 * i / last:.1f},{1000 * (1 - y):.1f}" for i, y in enumerate(base)]
        areas += f'<polygon class={band.look} points="{" ".join(edge + floor[::-1])}"/>'
        base = top
    legend = "".join(
        f"<li><i class={b.look}></i><b>{_chance(b.share[-1])}</b><span>{escape(b.name)}</span></li>"
        for b in bands
    )
    rows = "".join(
        f"<tr><td>{n}</td>" + "".join(f"<td>{_chance(b.share[i])}</td>" for b in bands) + "</tr>"
        for i, n in enumerate(xs)
    )
    heads = "".join(f"<th scope=col>{escape(b.name)}</th>" for b in bands)
    # Only numbers. A label in here could close the script element.
    data = json.dumps(
        {
            "trials": xs,
            "bands": [[round(p, 4) for p in b.share] for b in bands],
            "changes": [[round(row[c], 4) for row in run.involved] for c in run.order],
        }
    )
    opening = 2 * len(run.about["tasks"])
    return f"""
<section class=replay>
  <div class=story>
    <h2>How it made up its mind</h2>
    <div class=plot>
      <svg viewBox="0 0 1000 1000" preserveAspectRatio=none aria-hidden=true>{areas}</svg>
      <p class=limit style="top:{100 * (1 - limit):.0f}%">{100 * limit:.0f}%: {meaning}</p>
      <i class=cursor></i>
      <span class=y style="top:0">100%</span><span class=y style="top:50%">50%</span>
      <span class=y style="top:100%">0%</span>
    </div>
    <input type=range min=0 max={last} value={last} aria-label="Replay the search">
    <div class=time>
      <button type=button>Replay</button>
      <p>After <b>{xs[-1]}</b> of {xs[-1]} search trials</p>
    </div>
    <ul class=bands>{legend}</ul>
    <details><summary>As a table</summary>
      <p>The first {opening} trials only compare good with bad, so no change can stand out before
      that.</p>
      <div class=scroll><table class=numbers>
      <thead><tr><th scope=col>Trials</th>{heads}</tr></thead>
      <tbody>{rows}</tbody></table></div></details>
  </div>
  {_changes(run)}
  <script type="application/json">{data}</script>
</section>"""


def _files(run: Run, trial: str) -> str | None:
    """What to open for a trial: why it ended as it did if that was saved, else its folder."""
    folder = run.folder / "trials" / trial
    for name in ("exception.txt", "verifier/test-stdout.txt", ""):
        if (folder / name).exists():
            return f"trials/{trial}/{name}"
    return None


def _mark(run: Run, trial: str, look: str, says: str, step: int) -> str:
    """One trial. `step` is where on the slider it happened."""
    link = _files(run, trial)
    tag, target = ("a", f'href="{escape(link)}"') if link else ("span", "role=img")
    words = f'title="{escape(says)}" aria-label="{escape(says)}"'
    return f'<{tag} class="mark {look}" {target} {words} data-at={step}></{tag}>'


def _matrix(run: Run, mixes: Mixes) -> str:
    """Every mix as a row of switches, next to what happened on each task."""
    if not any(outcome for _, outcome in run.log):
        return ""
    cells: dict[tuple[int, str, str], str] = defaultdict(str)
    seen: set[str] = set()
    searched = {x.batch for x, outcome in run.log if outcome and x.phase == "search"}
    steps = {batch: i for i, batch in enumerate(sorted(searched), 1)}
    for launch, outcome in run.log:
        kind = RESULT[outcome.passed] if outcome else "lost"
        seen.add(kind)
        says = f"{WORDS[kind]}: {mixes.names[launch.config]}, {launch.task}"
        says += ", in the check" if launch.phase == "confirm" else ", in the search"
        if outcome and outcome.exceptions:
            says += f", {', '.join(outcome.exceptions)}"
        at = steps.get(launch.batch, 0) if launch.phase == "search" else len(run.beliefs)
        cells[launch.config, launch.task, launch.phase] += _mark(run, launch.id, kind, says, at)
    phases = [("search", "Search"), ("confirm", "Check")][: 2 if run.fresh else 1]

    def row(config: int) -> str:
        marks = "".join(
            f"<td><div class=marks>{cells[config, task, 'search']}"
            + (
                f"<span class=check>{check}</span>"
                if (check := cells[config, task, "confirm"])
                else ""
            )
            + "</div></td>"
            for task in run.about["tasks"]
        )
        scores = ""
        for phase, title in phases:
            hits, total = mixes.count([config], phase)
            score = f"{hits} of {total}" if total else ""
            scores += f'<span class=score data-of="{title}">{score}</span>'
        return (
            f"<tr><th scope=row><div class=mix>"
            f"<span class=name>{escape(short(mixes.names[config], 24))}</span>"
            f"{_switches(run, config)}{scores}</div></th>{marks}</tr>"
        )

    body = ""
    for title, configs in mixes.groups:
        if title and configs:
            hits, total = mixes.count(configs)
            share = f"{hits} of {total} {run.good_word}" if total else "none finished"
            body += (
                f"<tr class=group><th scope=rowgroup colspan={1 + len(run.about['tasks'])}>"
                f"<span><strong>{title}</strong>{share}</span></th></tr>"
            )
        body += "".join(map(row, configs))
    names = "".join(
        f'<span class="tilt{" guilty" if c in run.culprits else ""}" '
        f'title="{escape(run.labels[c])}">{escape(short(_split(run.labels[c])[1], 18))}</span>'
        for c in run.order
    )
    tasks = "".join(
        f'<th scope=col><span class=tilt title="{escape(t)}">{escape(short(t, 18))}</span></th>'
        for t in run.about["tasks"]
    )
    switch = "<li><span class=switches><i class='{}'></i></span>{}</li>"
    legend = "".join(
        [
            "<li><i class='mark pass'></i>Passed</li><li><i class='mark fail'></i>Failed</li>",
            "<li><i class='mark crash'></i>Crashed or cut off"
            + ("</li>" if run.about_crashes else ", not counted</li>")
            if seen & {"crash", "lost"}
            else "",
            "<li><span class=check><i class='mark pass'></i></span>Run later, as the check</li>"
            if run.fresh
            else "",
            switch.format("on guilty", "On, and blamed") if run.culprits else "",
            switch.format("on", "On") + switch.format("off", "Off"),
        ]
    )
    linked = any(_files(run, launch.id) for launch, _ in run.log)
    opens = ", and opens what its tests printed" if linked else ""
    return f"""
<section>
  <h2>Every trial</h2>
  <p class=lead>A row is one mix of the two configs: a switch that is on takes that change from the
  bad one. A mark is one trial on one task{opens}.</p>
  <ul class=legend>{legend}</ul>
  <div class=scroll tabindex=0 role=region aria-label="Every trial"><table
    class="matrix{" many" if len(run.labels) > 8 else ""}">
    <thead><tr><th scope=col><div class=mix><span class=name>Mix</span>
    <span class=switches>{names}</span>
    {"".join(f"<span class=score>{title}</span>" for _, title in phases)}</div></th>{tasks}</tr>
    </thead>
    <tbody>{body}</tbody>
  </table></div>
</section>"""


def _exceptions(run: Run) -> str:
    """Trials that crashed or raised something, by exception. Plain failures are marks above."""
    groups: dict[str, list[Launch]] = defaultdict(list)
    for launch, outcome in run.log:
        if outcome is None:
            groups["Cut off, so there is no result"].append(launch)
        elif outcome.exceptions:
            groups[", ".join(outcome.exceptions)].append(launch)
        elif outcome.passed is None:
            groups["Crashed without naming an exception"].append(launch)
    if not groups:
        return ""

    def trial(launch: Launch) -> str:
        link, name = _files(run, launch.id), escape(launch.task)
        return f'<a href="{escape(link)}">{name}</a>' if link else name

    kinds = "".join(
        f"<li><b>{len(launches)}</b><div><strong>{_breakable(what)}</strong>"
        f"<p>{', '.join(map(trial, launches))}</p></div></li>"
        for what, launches in sorted(groups.items(), key=lambda pair: -len(pair[1]))
    )
    return f"""
<section id=crashed>
  <h2>Trials that crashed or raised an exception</h2>
  <ul class=kinds>{kinds}</ul>
</section>"""


def write_report(folder: Path) -> Path:
    run = read_run(folder)
    mixes = _mixes(run)
    title, support = _headline(run)
    versions = ", ".join(f"{k} {v}" for k, v in run.about["versions"].items())
    page = Template(files("blamebox").joinpath("report.html").read_text()).substitute(
        name=escape(folder.resolve().name),
        title=title,
        support=support,
        body=_replay(run) + _confirmation(run, mixes) + _matrix(run, mixes) + _exceptions(run),
        cost=_cost(run),
        versions=escape(versions),
    )
    out = folder / "report.html"
    out.write_text(page)
    return out
