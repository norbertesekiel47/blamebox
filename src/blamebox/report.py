"""Writes a finished or stopped run as one static HTML page. No server, no network, no build step.

Everything is worked out again from the run's own files, so the page cannot disagree with them.
"""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from html import escape
from importlib.resources import files
from pathlib import Path
from string import Template
from typing import Any

import numpy as np

from blamebox.config import TIED
from blamebox.engine import Belief, Settings, Trial, infer
from blamebox.explanations import Explanation, Kind, build_space
from blamebox.runner import Launch, Outcome, read_json, read_log
from blamebox.search import CRASHES, NEED_EACH_OTHER, NOTHING_MUCH, ONLY_HERE, RAISE_IT, sentence

RESULT = {True: "pass", False: "fail", None: "crash"}
WORDS = {"pass": "Passed", "fail": "Failed", "crash": "Crashed", "lost": "Cut off"}


@dataclass(frozen=True)
class Run:
    """A run folder, read back."""

    name: str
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
    def order(self) -> list[int]:
        """The changes as the page shows them: the ones blamed come first, everywhere."""
        rest = [c for c in range(len(self.labels)) if c not in self.culprits]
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
    about, path = read_json(folder / "run.json"), folder / "verdict.json"
    verdict = read_json(path) if path.exists() else None
    log = read_log(folder / "results.jsonl") if (folder / "results.jsonl").exists() else []
    tasks = about["tasks"]
    settings = Settings(len(about["changes"]), len(tasks), about["settings"]["max_trials"])
    run = Run(folder.resolve().name, about, settings, verdict, log, [])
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


def _script_data(data: dict[str, Any]) -> str:
    """JSON for a script element. "<" is escaped so that a label can never close the element."""
    encoded = json.dumps(data).replace("<", "\\u003c")
    return encoded


# --- Words -----------------------------------------------------------------------------------


def _headline(run: Run) -> tuple[str, str]:
    """The verdict in one sentence, and what backs it up."""
    v, names = run.verdict, [f"the <b>{escape(run.labels[c])}</b>" for c in run.culprits]
    searched = run.beliefs[-1][0]
    if v is None:
        return "Not finished yet", f"{searched} trials so far. Run the same command to carry on."
    sure = f"{100 * v['probability']:.0f}% likely after {searched} trials"
    sure += f", then checked with {run.fresh} new ones." if run.fresh else "."
    if v["kind"] in (Kind.NONE, Kind.SPLIT):
        both = (f"<b>{escape(run.labels[c])}</b>" for c in v["changes"])
        needed = f" {sentence(NEED_EACH_OTHER.format(*both))}" if v["changes"] else ""
        return "Nothing got worse", f"{sure} {sentence(NOTHING_MUCH)}{needed}"
    if not names:
        top = int(run.beliefs[-1][1].probability.argmax())
        lead = build_space(len(run.labels)).explanations[top].describe(run.labels)
        said = [escape(v["reason"][:1].upper() + v["reason"][1:]) + "."]
        if any(o and o.passed is not None for _, o in run.log):
            said.append(f"The best lead is {escape(lead)}, at {100 * v['probability']:.0f}%.")
        if v["reason"].endswith("budget used up"):
            said.append(RAISE_IT)
        return "Can't tell which change it was", " ".join(said)
    if run.about_crashes:
        return f"It was {names[0]}", f"With it the agent crashes instead of finishing. {sure}"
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


# --- Pieces of the page ------------------------------------------------------------------------


def _cost(run: Run) -> str:
    settings, mixes = run.about["settings"], len({x.config for x, _ in run.log})
    minutes = sum(o.seconds for _, o in run.log if o) / 60
    unknown = sum(o is None or o.cost is None for _, o in run.log)
    guess = (
        f""" That is partly an estimate: {unknown} trials reported no cost, and each counts as
  about ${settings["dollars_per_trial"]:.2f}."""
        if unknown
        else ""
    )
    over = (
        ", passed because trials that were already running cost more than expected"
        if run.dollars > settings["max_dollars"]
        else ""
    )
    return f"""
<section>
  <h2>What it cost</h2>
  <p class=cost><strong>{len(run.log)} trials</strong> of at most {settings["max_trials"]},
  in {mixes} of the {2 ** len(run.labels)} possible mixes.
  <strong>${run.dollars:.2f}</strong> of at most ${settings["max_dollars"]:.2f}{over}.
  <strong>{minutes:.0f} minutes</strong> of agent time, with {settings["parallel"]} trials
  at once.{guess}</p>
</section>"""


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
    numbered = [c for _, configs in groups for c in configs if c not in names]
    names |= {c: f"Mix {i}" for i, c in enumerate(numbered, 1)}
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
            f"<li><i class='key {kind}'></i><span class=name>{escape(mixes.names[config])}</span>"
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
<section>
  <h2>{escape(short.capitalize())}, on trials the search never saw</h2>
  <p class=lead>The search picks whatever looks worst, so its own trials overstate the drop.
  These {run.fresh} were run afterwards, to check it.{more}</p>
  <div class=duels>
    {_comparison(run, mixes, c["adding"], 0, guilty)}
    {_comparison(run, mixes, c["removing"], bad ^ guilty, bad)}
  </div>
</section>"""


def _plot(run: Run, shown: list[int], size: str, width: int, height: int) -> str:
    """The lines of the chart at one size. A phone gets its own drawing, not a shrunken one."""
    xs = [n for n, _ in run.beliefs]
    left, right, top, bottom = 44, 14, 8, 34

    def at(n: float, p: float) -> tuple[float, float]:
        return (
            left + (width - left - right) * n / xs[-1],
            top + (height - top - bottom) * (1 - p),
        )

    grid = "".join(
        f'<line class=grid x1="{left}" x2="{width - right}" y1="{at(0, p)[1]:.1f}" '
        f'y2="{at(0, p)[1]:.1f}"/><text x="{left - 8}" y="{at(0, p)[1] + 4:.1f}" '
        f"text-anchor=end>{100 * p:.0f}%</text>"
        for p in (0, 0.25, 0.5, 0.75, 1)
    )
    step = next(s for s in (4, 8, 12, 20, 40, 80, 120, 200, 400) if xs[-1] / s <= width / 90)
    ticks = "".join(
        f'<text x="{at(n, 0)[0]:.1f}" y="{height - 12}" text-anchor=middle>{n}</text>'
        for n in range(0, xs[-1] + 1, step)
    )
    lines = "".join(
        f'<polyline class="s{min(k, 2)}" points="'
        + " ".join("{:.1f},{:.1f}".format(*at(n, float(b.probability[i]))) for n, b in run.beliefs)
        + '"/>'
        for k, i in reversed(list(enumerate(shown)))
    )
    end_x, end_y = at(xs[-1], float(run.beliefs[-1][1].probability[shown[0]]))
    limit = at(0, 0.97)[1]
    places = " ".join(f"{at(n, 0)[0]:.1f}" for n in xs)
    return f"""<svg class={size} viewBox="0 0 {width} {height}" data-x="{places}" aria-hidden=true>
      {grid}{ticks}
      <line class=limit x1="{left}" x2="{width - right}" y1="{limit:.1f}" y2="{limit:.1f}"/>
      <text x="{left + 6}" y="{limit + 16:.1f}">97%: sure enough to blame it</text>
      {lines}
      <circle class=tip cx="{end_x:.1f}" cy="{end_y:.1f}" r="5"/>
      <line class=cursor y1="{top}" y2="{height - bottom}" visibility=hidden />
    </svg>"""


def _chart(run: Run) -> str:
    """How likely each explanation was after every batch: the answer, its closest rival, others."""
    explanations = build_space(len(run.labels)).explanations
    xs = [n for n, _ in run.beliefs]
    if len(xs) < 2:
        return ""
    answer = int(run.beliefs[-1][1].probability.argmax())
    peaks = np.max([b.probability for n, b in run.beliefs if n], axis=0)
    others = [int(i) for i in np.argsort(-peaks) if i != answer][:4]
    shown = [answer, *others]
    names = [*(explanations[i].describe(run.labels) for i in shown), "everything else"]
    percent = [
        [f"{100 * float(p):.0f}%" for p in (*b.probability[shown], 1 - b.probability[shown].sum())]
        for _, b in run.beliefs
    ]
    legend = "".join(
        f'<li><i class="stroke s{i}"></i><b>{p}</b><span>{escape(name)}</span></li>'
        for i, (name, p) in enumerate(zip(names, percent[-1], strict=True))
    )
    rows = "".join(
        f"<tr><td>{n}</td>" + "".join(f"<td>{p}</td>" for p in ps) + "</tr>"
        for n, ps in zip(xs, percent, strict=True)
    )
    heads = "".join(f"<th scope=col>{escape(name)}</th>" for name in names)
    data = _script_data({"trials": xs, "p": percent})
    opening = 2 * len(run.about["tasks"])
    nothing = (
        """ It says that nothing got worse once a drop that matters is less than 10% likely. The
  line for "no regression" means no drop at all, so it can stay lower."""
        if run.verdict and run.verdict["kind"] in (Kind.NONE, Kind.SPLIT)
        else ""
    )
    return f"""
<section>
  <h2>How it made up its mind</h2>
  <p class=lead>How likely each explanation was as the search went on. The first {opening} trials
  only compare good with bad, so nothing can stand out before that. It takes 97% to blame a
  change.{nothing}</p>
  <figure class=chart tabindex=0 aria-label="Probability of each explanation by trial">
    <p class=when>After <b>{xs[-1]}</b> trials</p>
    <ul class=chances>{legend}</ul>
    {_plot(run, shown, "wide", 760, 250)}{_plot(run, shown, "narrow", 360, 250)}
    <figcaption>Search trials</figcaption>
    <script type="application/json">{data}</script>
  </figure>
  <details><summary>The same as a table</summary>
    <div class=scroll><table class=numbers><thead><tr><th scope=col>Trials</th>{heads}</tr></thead>
    <tbody>{rows}</tbody></table></div></details>
</section>"""


def _matrix(run: Run, mixes: Mixes) -> str:
    """Every mix as a row of switches, next to what happened on each task."""
    cells: dict[tuple[int, str, str], str] = defaultdict(str)
    seen: set[str] = set()
    for launch, outcome in run.log:
        kind = RESULT[outcome.passed] if outcome else "lost"
        seen.add(kind)
        says = f"{WORDS[kind]}: {mixes.names[launch.config]}, {launch.task}"
        says += ", in the check" if launch.phase == "confirm" else ", in the search"
        if outcome and outcome.exceptions:
            says += f", {', '.join(outcome.exceptions)}"
        cells[launch.config, launch.task, launch.phase] += (
            f'<a class="mark {kind}" href="trials/{escape(launch.id)}/" title="{escape(says)}" '
            f'aria-label="{escape(says)}"></a>'
        )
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
            f"<tr data-mix={config}><th scope=row><div class=mix>"
            f"<span class=name>{escape(mixes.names[config])}</span>"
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
        f'title="{escape(run.labels[c])}">{escape(_split(run.labels[c])[1])}</span>'
        for c in run.order
    )
    tasks = "".join(
        f"<th scope=col><span class=tilt>{escape(t)}</span></th>" for t in run.about["tasks"]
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
    return f"""
<section>
  <h2>Every trial</h2>
  <p class=lead>A row is one mix of the two configs: a switch that is on takes that change from the
  bad one. A mark is one trial on one task, and opens its files.</p>
  <ul class=legend>{legend}</ul>
  <div class=scroll tabindex=0 role=region aria-label="Every trial"><table class=matrix>
    <thead><tr><th scope=col><div class=mix><span class=name>Mix</span>
    <span class=switches>{names}</span>
    {"".join(f"<span class=score>{title}</span>" for _, title in phases)}</div></th>{tasks}</tr>
    </thead>
    <tbody>{body}</tbody>
  </table></div>
</section>"""


def _bank(run: Run, mixes: Mixes) -> str:
    """Every change as a working switch, and what to expect of the mix they are set to.

    It opens on the good config plus the culprit. Without a culprit it opens on the bad config.
    """
    k, blamed = len(run.labels), len(run.culprits)
    if not mixes.count(list(mixes.names))[1]:
        return ""  # nothing finished, so there is nothing to say about any change
    space, final = build_space(k), run.beliefs[-1][1]
    shown = sum(1 << c for c in run.culprits) or 2**k - 1
    items = ""
    for i in run.order:
        part = sum(
            float(p)
            for e, p in zip(space.explanations, final.probability, strict=True)
            if i in e.changes
        )
        kind, name = _split(run.labels[i])
        # The label once on each large card. The small rows beside them read as the same thing.
        likely = "" if blamed and i not in run.culprits else "<small>chance it is involved</small>"
        pressed = "true" if shown >> i & 1 else "false"
        items += (
            f'<li class="{"guilty" if i in run.culprits else ""}">'
            f"<button type=button data-bit={i} aria-pressed={pressed}>"
            f"<i></i><b>{100 * part:.0f}%{likely}</b>"
            f"<span class=what><span>{escape(kind)}</span><strong>{escape(name)}</strong>"
            f"<span class=detail>{escape(run.about['changes'][i]['detail'])}</span></span>"
            "</button></li>"
        )
    ran = {
        config: f"{name} {run.good_word} {hits} of {total}."
        for config, name in mixes.names.items()
        for hits, total in [mixes.count([config])]
        if total
    }
    bars, broken = "", ""
    if run.verdict and blamed:
        culprit = Explanation(Kind(run.verdict["kind"]), run.culprits)
        broken = "".join(str(int(culprit.breaks(c))) for c in range(2**k))
        for (title, configs), kind in zip(mixes.groups, ("good", "bad"), strict=True):
            hits, total = mixes.count(configs)
            bars += (
                f"<li class={kind}><span>{title}</span>"
                f'<div class=meter><i style="width:{100 * hits / max(total, 1):.0f}%"></i></div>'
                f"<b>{hits} of {total} {run.good_word}</b></li>"
            )
    data = {"shown": shown, "ran": ran, "broken": broken}
    sizes = f"--blamed:{blamed};--rows:{(k - blamed + 1) // 2}"
    return f"""
    <div class=bench>
      <ul class="bank{" named" if blamed else ""}" style="{sizes}"
        aria-label="All {k} changes">{items}</ul>
      <div class=readout>
        <p>Flip any switch. On is the bad config's version.
        <strong class=said aria-live=polite></strong></p>
        <ul>{bars}</ul>
      </div>
      <script type="application/json">{_script_data(data)}</script>
    </div>"""


def _exceptions(run: Run, mixes: Mixes) -> str:
    """Trials that crashed or raised something. Plain failures are links in the table above."""
    odd = [(x, o) for x, o in run.log if o is None or o.passed is None or o.exceptions]
    if not odd:
        return ""
    odd.sort(key=lambda pair: pair[1] is not None and pair[1].passed is not None)
    rows = "".join(
        f"<tr><td>{escape(mixes.names[launch.config])}</td>"
        f'<td><a href="trials/{escape(launch.id)}/">{escape(launch.task)}</a></td>'
        f"<td>{WORDS[RESULT[outcome.passed] if outcome else 'lost']}</td>"
        f"<td>{escape(', '.join(outcome.exceptions)) if outcome else ''}</td></tr>"
        for launch, outcome in odd
    )
    kinds = Counter(e for _, o in odd if o for e in o.exceptions).most_common()
    note = "Exceptions: " + ", ".join(f"{escape(e)} ({n})" for e, n in kinds) if kinds else ""
    return f"""
<section>
  <h2>Trials that crashed or raised an exception</h2>
  <p class=lead>{note}</p>
  <details><summary>All {len(odd)}, with links to their files</summary>
  <div class=scroll><table class=numbers><thead><tr><th scope=col>Mix</th><th scope=col>Task</th>
  <th scope=col>Result</th><th scope=col>Exception</th></tr></thead>
  <tbody>{rows}</tbody></table></div></details>
</section>"""


def write_report(folder: Path) -> Path:
    run = read_run(folder)
    mixes = _mixes(run)
    title, support = _headline(run)
    versions = ", ".join(f"{k} {v}" for k, v in run.about["versions"].items())
    page = Template(files("blamebox").joinpath("report.html").read_text()).substitute(
        name=escape(run.name),
        title=title,
        support=support,
        bank=_bank(run, mixes),
        body=_confirmation(run, mixes)
        + _matrix(run, mixes)
        + _chart(run)
        + _exceptions(run, mixes)
        + _cost(run),
        versions=escape(versions),
    )
    out = folder / "report.html"
    out.write_text(page)
    return out
