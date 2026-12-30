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
    sure = f"{100 * v['probability']:.0f}% likely after {searched} trials."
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
        Kind.TOGETHER: " Neither does harm without the other.",
        Kind.EITHER: " Either one is enough, so undoing only one will not help.",
    }.get(Kind(v["kind"]), "")
    return title, sure + pair


# --- Pieces of the page ------------------------------------------------------------------------


def _tiles(run: Run) -> str:
    ended = [o for _, o in run.log if o]
    settings = run.about["settings"]
    spent = run.verdict["dollars"] if run.verdict else sum(o.cost or 0 for o in ended)
    tiles = [
        ("Trials", f"{len(run.log)}", f"of {settings['max_trials']} allowed"),
        ("Cost", f"${spent:.2f}", f"of ${settings['max_dollars']:.2f} allowed"),
        ("Mixes tried", f"{len({x.config for x, _ in run.log})}", f"of {2 ** len(run.labels)}"),
        (
            "Agent time",
            f"{sum(o.seconds for o in ended) / 60:.0f} min",
            f"{settings['parallel']} trials at once",
        ),
    ]
    return "".join(
        f"<div class=tile><dt>{a}</dt><dd>{b}<small>{c}</small></dd></div>" for a, b, c in tiles
    )


def _comparison(c: dict[str, Any], before: str, after: str) -> str:
    """Two pass rates and the interval of the drop between them, on one 0 to 100 line."""
    (hits, total), (hits_bad, total_bad) = c["healthy"], c["harmed"]
    if not total or not total_bad:
        return f"<p>{before} and {after}: not enough trials finished.</p>"
    high, low = 100 * hits / total, 100 * hits_bad / total_bad
    drop, least, most = (100 * x for x in c["drop"])
    says = (
        f"<strong>{drop:.0f} points lower</strong>, and between {least:.0f} and {most:.0f} "
        "with 95% confidence"
        if least > 0
        else "<strong>No clear drop.</strong> "
        f"Between {least:.0f} and {most:.0f} points with 95% confidence"
    )
    left, width = min(low, high), abs(high - low)
    return f"""
<div class=duel>
  <div class=rail aria-hidden=true>
    <i class=span style="left:{left:.1f}%;width:{width:.1f}%"></i>
    <i class="end good" style="left:{high:.1f}%"></i><i class="end bad" style="left:{low:.1f}%"></i>
  </div>
  <div class=ends>
    <span><i class="key good"></i>{before}: {hits} of {total} passed</span>
    <span><i class="key bad"></i>{after}: {hits_bad} of {total_bad} passed</span>
  </div>
  <p>{says}.</p>
</div>"""


def _confirmation(run: Run) -> str:
    c = run.verdict and run.verdict["confirmation"]
    if not run.verdict or not c:
        return ""
    summary = run.verdict["confirmation_summary"]
    fresh = sum(1 for launch, _ in run.log if launch.phase == "confirm")
    them = "them" if len(run.culprits) > 1 else "it"
    return f"""
<section>
  <h2>{escape(summary[:1].upper() + summary[1:])}</h2>
  <p class=lead>{fresh} new trials, run after the search had named its culprit. The search picked
  the change that looked worst, so its own trials would overstate the drop. These do not.</p>
  <div class=duels>
    {_comparison(c["adding"], "Good config", f"Good plus {them}")}
    {_comparison(c["removing"], f"Bad without {them}", "Bad config")}
  </div>
</section>"""


def _chart(run: Run) -> str:
    """How likely each explanation was after every batch. The answer in color, the rest in gray."""
    explanations = build_space(len(run.labels)).explanations
    xs = [n for n, _ in run.beliefs]
    if len(xs) < 2:
        return ""
    final = run.beliefs[-1][1].probability
    answer = int(final.argmax())
    peaks = {
        i: max(float(b.probability[i]) for n, b in run.beliefs if n)
        for i in range(len(explanations))
    }
    others = [i for i in sorted(peaks, key=lambda i: -peaks[i]) if i != answer][:3]
    width, height, left, right, top, bottom = 760, 300, 44, 14, 14, 34

    def at(n: float, p: float) -> tuple[float, float]:
        return (
            left + (width - left - right) * n / xs[-1],
            top + (height - top - bottom) * (1 - p),
        )

    def line(i: int, name: str) -> str:
        points = " ".join("{:.1f},{:.1f}".format(*at(n, b.probability[i])) for n, b in run.beliefs)
        return f'<polyline class="{name}" points="{points}"/>'

    grid = "".join(
        f'<line class=grid x1="{left}" x2="{width - right}" y1="{at(0, p)[1]:.1f}" '
        f'y2="{at(0, p)[1]:.1f}"/><text x="{left - 8}" y="{at(0, p)[1] + 4:.1f}" '
        f"text-anchor=end>{100 * p:.0f}%</text>"
        for p in (0, 0.25, 0.5, 0.75, 1)
    )
    step = next(s for s in (5, 10, 20, 25, 50, 100, 200, 500) if xs[-1] / s <= 8)
    ticks = "".join(
        f'<text x="{at(n, 0)[0]:.1f}" y="{height - 12}" text-anchor=middle>{n}</text>'
        for n in range(0, xs[-1] + 1, step)
    )
    end_x, end_y = at(xs[-1], float(final[answer]))
    shown = [answer, *others]
    names = [explanations[i].describe(run.labels) for i in shown]
    percent = [[round(100 * float(b.probability[i]), 1) for i in shown] for _, b in run.beliefs]
    data = {
        "names": names,
        "trials": xs,
        "x": [round(at(n, 0)[0], 1) for n in xs],
        "p": percent,
    }
    legend = "".join(
        f'<li><i class="stroke s{k}"></i>{escape(name)}</li>' for k, name in enumerate(names)
    )
    rows = "".join(
        f"<tr><td>{n}</td>" + "".join(f"<td>{p:.0f}%</td>" for p in ps) + "</tr>"
        for n, ps in zip(xs, percent, strict=True)
    )
    heads = "".join(f"<th>{escape(name)}</th>" for name in names)
    # "<" is escaped so that a label can never close the script element.
    encoded = json.dumps(data).replace("<", "\\u003c")
    return f"""
<section>
  <h2>How it made up its mind</h2>
  <p class=lead>How likely each explanation was as the search trials came in. A culprit is only
  named above 97%.</p>
  <ul class=legend>{legend}</ul>
  <figure class=chart tabindex=0 aria-label="Probability of each explanation by trial">
    <svg viewBox="0 0 {width} {height}" role=img aria-hidden=true>
      {grid}{ticks}
      <line class=limit x1="{left}" x2="{width - right}" y1="{at(0, 0.97)[1]:.1f}"
        y2="{at(0, 0.97)[1]:.1f}"/>
      {"".join(line(i, f"s{k + 1}") for k, i in enumerate(others))}
      {line(answer, "s0")}
      <circle class=tip cx="{end_x:.1f}" cy="{end_y:.1f}" r="5"/>
      <line class=cursor y1="{top}" y2="{height - bottom}" visibility=hidden />
    </svg>
    <figcaption>Search trials</figcaption>
    <div class=tooltip hidden></div>
    <script type="application/json">{encoded}</script>
  </figure>
  <details><summary>The same as a table</summary>
    <div class=scroll><table class=numbers><thead><tr><th>Trials</th>{heads}</tr></thead>
    <tbody>{rows}</tbody></table></div></details>
</section>"""


def _mix_name(config: int, run: Run) -> str:
    """Good, bad, or how it differs from the nearer of the two."""
    k = len(run.labels)
    on = [c for c in range(k) if config >> c & 1]
    off = [c for c in range(k) if not config >> c & 1]
    if not on or not off:
        return "Bad config" if on else "Good config"
    if len(on) == 1:
        return f"Good, with {run.labels[on[0]]}"
    if len(off) == 1:
        return f"Bad, without {run.labels[off[0]]}"
    return f"Mix of {len(on)} changes"


def _broken_by(culprit: Explanation, config: int) -> bool:
    present = [bool(config >> c & 1) for c in culprit.changes]
    return any(present) if culprit.kind is Kind.EITHER else all(present)


def _matrix(run: Run) -> str:
    """Every mix as a bank of switches, next to what happened on each task."""
    cells: dict[int, dict[str, list[tuple[Launch, Outcome | None]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    tally: dict[int, Counter[str]] = defaultdict(Counter)
    for launch, outcome in run.log:
        cells[launch.config][launch.task].append((launch, outcome))
        tally[launch.config][RESULT[outcome.passed] if outcome else "lost"] += 1

    def passed(configs: list[int]) -> tuple[int, int]:
        hits = sum(tally[c]["pass"] for c in configs)
        return hits, hits + sum(tally[c]["fail"] for c in configs)

    def order(config: int) -> tuple[int, int]:
        return -passed([config])[1], config

    everything = sorted(cells, key=order)
    v = run.verdict
    groups = [("", everything)]
    if v and run.culprits:
        culprit = Explanation(Kind(v["kind"]), run.culprits)
        broken = [c for c in everything if _broken_by(culprit, c)]
        healthy = [c for c in everything if c not in broken]
        without, having = {
            Kind.ONE: ("Without it", "With it"),
            Kind.TOGETHER: ("With one of the two at most", "With both"),
            Kind.EITHER: ("With neither", "With at least one"),
        }[culprit.kind]
        groups = [(without, healthy), (having, broken)]

    def mark(launch: Launch, outcome: Outcome | None) -> str:
        kind = RESULT[outcome.passed] if outcome else "lost"
        says = f"{WORDS[kind]}: {_mix_name(launch.config, run)}, {launch.task}"
        if outcome and outcome.exceptions:
            says += f", {', '.join(outcome.exceptions)}"
        return (
            f'<a class="mark {kind}" href="trials/{escape(launch.id)}/" title="{escape(says)}">'
            f"<span>{escape(says)}</span></a>"
        )

    def row(config: int) -> str:
        switches = "".join(
            f'<td class="switch{" guilty" if c in run.culprits else ""}">'
            f'<i class="{"on" if config >> c & 1 else "off"}">'
            f"<span>{'on' if config >> c & 1 else 'off'}</span></i></td>"
            for c in range(len(run.labels))
        )
        marks = "".join(
            f"<td><div class=marks>{''.join(mark(*x) for x in cells[config][task])}</div></td>"
            for task in run.about["tasks"]
        )
        hits, total = passed([config])
        name = _mix_name(config, run)
        plain = " class=plain" if name.startswith("Mix") else ""
        return (
            f"<tr><th scope=row{plain}>{escape(name)}</th>{switches}"
            f"<td class=score>{hits} of {total}</td>{marks}</tr>"
        )

    columns = 2 + len(run.labels) + len(run.about["tasks"])
    body = ""
    for title, configs in groups:
        if title and configs:
            hits, total = passed(configs)
            share = f"{100 * hits / total:.0f}% passed" if total else "none finished"
            body += (
                f"<tr class=group><th colspan={columns} scope=rowgroup>{title}"
                f"<em>{share}</em></th></tr>"
            )
        body += "".join(map(row, configs))
    heads = "".join(
        f'<th scope=col class="tilt{" guilty" if c in run.culprits else ""}">'
        f'<div title="{escape(label)}">{escape(_split(label)[1])}</div></th>'
        for c, label in enumerate(run.labels)
    )
    tasks = "".join(
        f"<th scope=col class=tilt><div>{escape(t)}</div></th>" for t in run.about["tasks"]
    )
    return f"""
<section>
  <h2>What ran</h2>
  <p class=lead>Each row is one mix of the two configs. A switch that is on takes that change from
  the bad config. Every mark is one trial on one task and links to its files.</p>
  <ul class=legend>
    <li><i class="mark pass"></i>Passed</li><li><i class="mark fail"></i>Failed</li>
    <li><i class="mark crash"></i>Crashed or cut off, not counted</li>
  </ul>
  <div class=scroll><table class=matrix>
    <thead><tr><th scope=col>Mix</th>{heads}<th scope=col class=score>Passed</th>{tasks}</tr>
    </thead>
    <tbody>{body}</tbody>
  </table></div>
</section>"""


def _bank(run: Run) -> str:
    """Every change as a switch, the guilty ones thrown, with the chance that each plays a part."""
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
            f"<div><span>{escape(kind)}</span><strong>{escape(name)}</strong>"
            f"<span>{escape(change['detail'])}</span></div><b>{100 * part:.0f}%</b></li>"
        )
    return f"<ul class=bank aria-label='All changes, and how likely each is involved'>{items}</ul>"


def _failures(run: Run) -> str:
    """Failed and crashed trials, crashes first, each with a link to its folder."""
    bad = [(x, o) for x, o in run.log if o is None or not o.passed]
    bad.sort(key=lambda pair: pair[1] is not None and pair[1].passed is not None)
    exceptions = Counter(e for _, o in run.log if o for e in o.exceptions)
    note = ""
    if exceptions:
        kinds = ", ".join(f"{escape(name)} ({n})" for name, n in exceptions.most_common())
        note = f"<p class=lead>Exceptions recorded: {kinds}.</p>"
    rows = "".join(
        f"<tr><td>{WORDS[RESULT[o.passed] if o else 'lost']}</td><td>{escape(x.task)}</td>"
        f"<td>{escape(_mix_name(x.config, run))}</td>"
        f"<td>{escape(', '.join(o.exceptions)) if o else ''}</td>"
        f'<td><a href="trials/{escape(x.id)}/">{escape(x.id)}</a></td></tr>'
        for x, o in bad
    )
    return f"""
<section>
  <h2>Trials that did not pass</h2>{note}
  <details><summary>All {len(bad)}, with links to their files</summary>
  <div class=scroll><table class=numbers><thead><tr><th>Result</th><th>Task</th><th>Config</th>
  <th>Exception</th><th>Folder</th></tr></thead><tbody>{rows}</tbody></table></div></details>
</section>"""


def write_report(folder: Path) -> Path:
    run = read_run(folder)
    title, support = _headline(run)
    versions = ", ".join(f"{k} {v}" for k, v in run.about["versions"].items())
    page = Template(files("blamebox").joinpath("report.html").read_text()).substitute(
        name=escape(run.name),
        title=title,
        support=support,
        bank=_bank(run),
        tiles=_tiles(run),
        body=_confirmation(run) + _matrix(run) + _chart(run) + _failures(run),
        versions=escape(versions),
    )
    out = folder / "report.html"
    out.write_text(page)
    return out
