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

from blamebox.engine import Belief, Settings, Trial, infer
from blamebox.explanations import Explanation, Kind, build_space
from blamebox.runner import Launch, Outcome, read_log
from blamebox.search import CRASHES

RESULT = {True: "pass", False: "fail", None: "crash"}
WORDS = {"pass": "Passed", "fail": "Failed", "crash": "Crashed", "lost": "Cut off"}


@dataclass(frozen=True)
class Run:
    """A run folder, read back."""

    name: str
    about: dict[str, Any]
    verdict: dict[str, Any] | None
    log: list[tuple[Launch, Outcome | None]]
    beliefs: list[tuple[int, Belief]]
    """After each batch of the search: how many trials there were, and what they said."""

    @property
    def labels(self) -> list[str]:
        return [c["label"] for c in self.about["changes"]]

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
        return tuple(self.verdict["changes"]) if self.verdict else ()


def read_run(folder: Path) -> Run:
    about = json.loads((folder / "run.json").read_text())
    path = folder / "verdict.json"
    verdict = json.loads(path.read_text()) if path.exists() else None
    log = read_log(folder / "results.jsonl") if (folder / "results.jsonl").exists() else []
    tasks = about["tasks"]
    settings = Settings(len(about["changes"]), len(tasks), about["settings"]["max_trials"])
    batches: dict[int, list[Trial]] = defaultdict(list)
    for launch, outcome in log:
        if launch.phase == "search" and outcome:
            task = tasks.index(launch.task)
            batches[launch.batch].append(Trial(launch.config, task, outcome.passed, 0.0))
    history: list[Trial] = []
    beliefs = [(0, infer(history, settings))]
    for number in sorted(batches):
        history = [*history, *batches[number]]
        beliefs.append((len(history), infer(history, settings)))
    return Run(folder.resolve().name, about, verdict, log, beliefs)


def _split(label: str) -> tuple[str, str]:
    """`skill "review"` is of the kind skill and called review. `model` is just the model."""
    kind, quote, name = label.partition(' "')
    return ("", kind) if not quote else (kind, name.removesuffix('"'))


# --- Words -----------------------------------------------------------------------------------


def _headline(run: Run) -> tuple[str, str]:
    """The verdict in one sentence, and what backs it up."""
    v, names = run.verdict, [f"the <b>{escape(run.labels[c])}</b>" for c in run.culprits]
    searched = run.beliefs[-1][0]
    if v is None:
        return "Not finished yet", f"{searched} trials so far. Run the same command to carry on."
    sure = f"{100 * v['probability']:.0f}% likely after {searched} trials"
    sure += f", then checked with {run.fresh} new ones." if run.fresh else "."
    if v["kind"] == Kind.NONE:
        return "Nothing got worse", f"{sure} The bad config does as well as the good one."
    if not names:
        top = int(run.beliefs[-1][1].probability.argmax())
        lead = build_space(len(run.labels)).explanations[top].describe(run.labels)
        reason = escape(v["reason"][:1].upper() + v["reason"][1:])
        return "Can't tell which change it was", (
            f"{reason}. The best lead is {escape(lead)}, at {100 * v['probability']:.0f}%."
        )
    if v["reason"] == CRASHES:
        return f"It was {names[0]}", f"With it the agent crashes instead of finishing. {sure}"
    title = {
        Kind.ONE: "It was {0}",
        Kind.TOGETHER: "It was {0} and {1}, together",
        Kind.EITHER: "It was {0}, and also {1}",
    }[Kind(v["kind"])].format(*names)
    pair = {
        Kind.TOGETHER: "Neither does harm without the other. ",
        Kind.EITHER: "Either one is enough, so undoing only one will not help. ",
    }.get(Kind(v["kind"]), "")
    return title, pair + sure


# --- Pieces of the page ------------------------------------------------------------------------


def _cost(run: Run) -> str:
    ended = [o for _, o in run.log if o]
    settings = run.about["settings"]
    tiles = [
        ("Trials", f"{len(run.log)}", f"of {settings['max_trials']} allowed"),
        ("Cost", f"${run.dollars:.2f}", f"of ${settings['max_dollars']:.2f} allowed"),
        ("Mixes tried", f"{len({x.config for x, _ in run.log})}", f"of {2 ** len(run.labels)}"),
        (
            "Agent time",
            f"{sum(o.seconds for o in ended) / 60:.0f} min",
            f"{settings['parallel']} trials at once",
        ),
    ]
    cells = "".join(
        f"<div class=tile><dt>{a}</dt><dd>{b}<small>{c}</small></dd></div>" for a, b, c in tiles
    )
    return f"<section><h2>What it cost</h2><dl>{cells}</dl></section>"


@dataclass(frozen=True)
class Mixes:
    """Every config that ran, grouped by whether it holds the culprit, each with its own name."""

    groups: list[tuple[str, list[int]]]
    names: dict[int, str]
    tally: dict[int, Counter[str]]

    def passed(self, configs: list[int]) -> tuple[int, int]:
        hits = sum(self.tally[c]["pass"] for c in configs)
        return hits, hits + sum(self.tally[c]["fail"] for c in configs)


def _mixes(run: Run) -> Mixes:
    tally: dict[int, Counter[str]] = defaultdict(Counter)
    for launch, outcome in run.log:
        tally[launch.config][RESULT[outcome.passed] if outcome else "lost"] += 1
    k, guilty = len(run.labels), sum(1 << c for c in run.culprits)
    bad = 2**k - 1
    # Most trials first, which puts the good and the bad config at the top of their groups.
    everything = sorted(tally, key=lambda c: (-tally[c].total(), c))
    groups = [("", everything)]
    names = {0: "Good config", bad: "Bad config"}
    for c in range(k):
        names.setdefault(1 << c, f"Good plus {_split(run.labels[c])[1]}")
        names.setdefault(bad ^ 1 << c, f"Bad without {_split(run.labels[c])[1]}")
    if run.verdict and run.culprits:
        kind = Kind(run.verdict["kind"])
        if len(run.culprits) == 2:
            names[guilty], names[bad ^ guilty] = "Good plus both", "Bad without both"
        broken = [c for c in everything if _broken_by(Explanation(kind, run.culprits), c)]
        without, having = {
            Kind.ONE: ("Without it", "With it"),
            Kind.TOGETHER: ("With one of the two at most", "With both"),
            Kind.EITHER: ("With neither", "With at least one"),
        }[kind]
        groups = [(without, [c for c in everything if c not in broken]), (having, broken)]
    numbered = [c for _, configs in groups for c in configs if c not in names]
    names |= {c: f"Mix {i}" for i, c in enumerate(numbered, 1)}
    return Mixes(groups, names, tally)


def _broken_by(culprit: Explanation, config: int) -> bool:
    present = [bool(config >> c & 1) for c in culprit.changes]
    return any(present) if culprit.kind is Kind.EITHER else all(present)


def _switches(run: Run, config: int) -> str:
    """A config as a row of small switches. On means: taken from the bad config."""
    cells = "".join(
        f'<i class="{"on" if config >> c & 1 else "off"}{" guilty" if c in run.culprits else ""}">'
        "</i>"
        for c in range(len(run.labels))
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
    short, _, meaning = run.verdict["confirmation_summary"].partition(": ")
    more = f" {escape(meaning[:1].upper() + meaning[1:])}." if meaning else ""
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
    left, right, top, bottom = 44, 14, 14, 34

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
      <text x="{left + 6}" y="{limit + 16:.1f}">sure at 97%</text>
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
    names = [explanations[i].describe(run.labels) for i in shown]
    percent = [[f"{100 * float(b.probability[i]):.0f}%" for i in shown] for _, b in run.beliefs]
    keys = [names[0], names[1], f"{len(others) - 1} others that came closest"][: len(shown)]
    legend = "".join(
        f'<li><i class="stroke s{k}"></i>{escape(name)}</li>' for k, name in enumerate(keys)
    )
    rows = "".join(
        f"<tr><td>{n}</td>" + "".join(f"<td>{p}</td>" for p in ps) + "</tr>"
        for n, ps in zip(xs, percent, strict=True)
    )
    heads = "".join(f"<th scope=col>{escape(name)}</th>" for name in names)
    # "<" is escaped so that a label can never close the script element.
    data = {"names": names, "trials": xs, "p": percent}
    encoded = json.dumps(data).replace("<", "\\u003c")
    opening = 2 * len(run.about["tasks"])
    return f"""
<section>
  <h2>How it made up its mind</h2>
  <p class=lead>How likely each explanation was as the search went on. The first {opening} trials
  only compare good with bad, so nothing can stand out before that.</p>
  <ul class=legend>{legend}</ul>
  <figure class=chart tabindex=0 aria-label="Probability of each explanation by trial">
    {_plot(run, shown, "wide", 760, 300)}{_plot(run, shown, "narrow", 360, 260)}
    <figcaption>Search trials</figcaption>
    <div class=tooltip hidden></div>
    <script type="application/json">{encoded}</script>
  </figure>
  <details><summary>The same as a table</summary>
    <div class=scroll><table class=numbers><thead><tr><th scope=col>Trials</th>{heads}</tr></thead>
    <tbody>{rows}</tbody></table></div></details>
</section>"""


def _matrix(run: Run, mixes: Mixes) -> str:
    """Every mix as a row of switches, next to what happened on each task."""
    cells: dict[tuple[int, str], list[tuple[Launch, Outcome | None]]] = defaultdict(list)
    for launch, outcome in run.log:
        cells[launch.config, launch.task].append((launch, outcome))

    def mark(launch: Launch, outcome: Outcome | None) -> str:
        kind = RESULT[outcome.passed] if outcome else "lost"
        says = f"{WORDS[kind]}: {mixes.names[launch.config]}, {launch.task}"
        if outcome and outcome.exceptions:
            says += f", {', '.join(outcome.exceptions)}"
        return (
            f'<a class="mark {kind}" href="trials/{escape(launch.id)}/" title="{escape(says)}" '
            f'aria-label="{escape(says)}"></a>'
        )

    def row(config: int) -> str:
        marks = "".join(
            f"<td><div class=marks>{''.join(mark(*x) for x in cells[config, task])}</div></td>"
            for task in run.about["tasks"]
        )
        hits, total = mixes.passed([config])
        return (
            f"<tr><th scope=row><div class=mix><span class=name>{escape(mixes.names[config])}"
            f"</span>{_switches(run, config)}</div></th>"
            f"<td class=score>{hits} of {total}</td>{marks}</tr>"
        )

    body = ""
    for title, configs in mixes.groups:
        if title and configs:
            hits, total = mixes.passed(configs)
            share = f"{100 * hits / total:.0f}% passed" if total else "none finished"
            body += (
                f"<tr class=group><th scope=rowgroup colspan={2 + len(run.about['tasks'])}>"
                f"<span><strong>{title}</strong>{share}</span></th></tr>"
            )
        body += "".join(map(row, configs))
    heads = "".join(
        f'<span class="tilt{" guilty" if c in run.culprits else ""}" title="{escape(label)}">'
        f"{escape(_split(label)[1])}</span>"
        for c, label in enumerate(run.labels)
    )
    tasks = "".join(
        f"<th scope=col><span class=tilt>{escape(t)}</span></th>" for t in run.about["tasks"]
    )
    return f"""
<section>
  <h2>Every trial</h2>
  <p class=lead>A row is one mix of the two configs: a switch that is on takes that change from the
  bad one. A mark is one trial on one task, and opens its files.</p>
  <ul class=legend>
    <li><i class="mark pass"></i>Passed</li><li><i class="mark fail"></i>Failed</li>
    <li><i class="mark crash"></i>Crashed or cut off, not counted</li>
  </ul>
  <div class=scroll><table class=matrix>
    <thead><tr><th scope=col><div class=mix><span class=name>Mix</span>
    <span class=switches>{heads}</span></div></th><th scope=col class=score>Passed</th>{tasks}</tr>
    </thead>
    <tbody>{body}</tbody>
  </table></div>
</section>"""


def _bank(run: Run) -> str:
    """Every change as a switch, with the culprit's on, and the chance that each plays a part."""
    space, final = build_space(len(run.labels)), run.beliefs[-1][1].probability
    items = ""
    for i, change in enumerate(run.about["changes"]):
        part = sum(
            float(p) for e, p in zip(space.explanations, final, strict=True) if i in e.changes
        )
        kind, name = _split(change["label"])
        guilty = i in run.culprits
        items += (
            f'<li class="{"guilty" if guilty else ""}"><i class="{"on" if guilty else "off"}"></i>'
            f"<b>{100 * part:.0f}%<small>likely involved</small></b>"
            f"<div><span>{escape(kind)}</span><strong>{escape(name)}</strong>"
            f"<span class=detail>{escape(change['detail'])}</span></div></li>"
        )
    k = len(run.labels)
    wide = k if k <= 6 else (k + 1) // 2
    middle = wide if wide <= 4 else (wide + 1) // 2
    return (
        f'<ul class=bank style="--wide:{wide};--middle:{middle}" '
        f'aria-label="All {k} changes">{items}</ul>'
    )


def _failures(run: Run, mixes: Mixes) -> str:
    """Failed and crashed trials, crashes first, each with a link to its folder."""
    bad = [(x, o) for x, o in run.log if o is None or not o.passed]
    bad.sort(key=lambda pair: pair[1] is not None and pair[1].passed is not None)
    exceptions = Counter(e for _, o in run.log if o for e in o.exceptions)
    note = head = ""
    if exceptions:
        kinds = ", ".join(f"{escape(name)} ({n})" for name, n in exceptions.most_common())
        note = f"<p class=lead>Exceptions recorded: {kinds}.</p>"
        head = "<th scope=col>Exception</th>"
    rows = ""
    for launch, outcome in bad:
        raised = escape(", ".join(outcome.exceptions)) if outcome else ""
        rows += (
            f"<tr><td>{WORDS[RESULT[outcome.passed] if outcome else 'lost']}</td>"
            f"<td>{escape(launch.task)}</td><td>{escape(mixes.names[launch.config])}</td>"
            + (f"<td>{raised}</td>" if exceptions else "")
            + f'<td><a href="trials/{escape(launch.id)}/">{escape(launch.id)}</a></td></tr>'
        )
    return f"""
<section>
  <h2>Trials that did not pass</h2>{note}
  <details><summary>All {len(bad)}, with links to their files</summary>
  <div class=scroll><table class=numbers><thead><tr><th scope=col>Result</th>
  <th scope=col>Task</th><th scope=col>Mix</th>{head}<th scope=col>Files</th></tr></thead>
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
        bank=_bank(run),
        body=_confirmation(run, mixes)
        + _matrix(run, mixes)
        + _chart(run)
        + _failures(run, mixes)
        + _cost(run),
        versions=escape(versions),
    )
    out = folder / "report.html"
    out.write_text(page)
    return out
