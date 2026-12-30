"""Writes a finished, stopped or running run as one static HTML page. No server and no network."""

import json
import re
from collections import Counter, defaultdict
from html import escape
from importlib.resources import files
from pathlib import Path
from string import Template
from typing import Any

import numpy as np

from blamebox.config import short
from blamebox.explanations import Kind
from blamebox.reading import Chart, Mixes, Run, chart, mixes, read_run, split_label
from blamebox.runner import Launch, save_text
from blamebox.search import (
    NEED_EACH_OTHER,
    NOTHING_MUCH,
    ONLY_HERE,
    Standing,
    blamed,
    chance,
    counted,
    likeliest,
    sentence,
)

WORDS = {
    "pass": "Passed",
    "fail": "Failed",
    "crash": "Crashed",
    "lost": "Cut off",
    "running": "Running",
}

# --- Words -------------------------------------------------------------------------------------


def _breakable(name: str) -> str:
    """A long name may wrap after a separator, before it has to break inside a word."""
    broken = re.sub(r"([/_.-])(?=\w{4})", r"\1<wbr>", escape(name))
    # A browser would leave the end of `small-2` alone on the next line.
    return re.sub(r"\w+-\w{1,3}\b", r"<span class=option>\g<0></span>", broken)


def _headline(run: Run) -> tuple[str, str]:
    """The verdict in one sentence, and what backs it up. Both say what the check found."""
    v, names = run.verdict, [f"<b>{escape(run.labels[c])}</b>" for c in run.culprits]
    if v is None:
        return "Still running" if run.live else "Not finished yet", _so_far(run)
    searched, likely = counted(run.beliefs[-1][0], "trial"), chance(v["probability"])
    likely = likely.replace(">", "more than ")
    sure = sentence(f"{likely} likely after {searched}")
    if run.nothing_worse:
        both = (f"<b>{escape(run.labels[c])}</b>" for c in v["changes"])
        needed = f" {sentence(NEED_EACH_OTHER.format(*both))}" if v["changes"] else ""
        return "Nothing got worse", f"{sure} {sentence(NOTHING_MUCH)}{needed}"
    if not names:
        said = sentence(escape(v["reason"]))
        said = said.replace("the exceptions", '<a href="#crashed">the exceptions</a>')
        advice = re.sub(r"(--\S+ [\d.]*\d)", r"<code class=option>\1</code>", escape(v["advice"]))
        suspects = sentence(escape(v["likeliest"])) if v["likeliest"] else ""
        return "Can't tell which change it was", " ".join(filter(None, [said, suspects, advice]))
    if run.about_crashes:
        return (
            f"It was the {names[0]}",
            f"{_crashed_with_it(run)} {sure} A crash is not checked again.",
        )
    title = f"{v['standing']} {blamed(Kind(v['kind']), names)}"
    new = counted(run.fresh, "new trial")
    if run.standing is Standing.OPEN:
        return title, (
            f"The search was {likely} sure after {searched}, but {new} showed no clear drop."
        )
    if run.standing is not Standing.CONFIRMED:
        found = v["confirmation_result"].partition(": ")[2]
        return title, f"The search was {likely} sure after {searched}. In {new}, {escape(found)}."
    said = {
        Kind.TOGETHER: "Neither does harm without the other. ",
        Kind.EITHER: "Each does harm alone, so undoing only one is not enough. ",
    }.get(Kind(v["kind"]), "")
    only = " to be the only cause" if v["kind"] == Kind.ONE else ""
    return title, said + sentence(f"{likely} likely{only} after {searched}, and {new} confirm it")


def _so_far(run: Run) -> str:
    done = sum(outcome is not None for _, outcome in run.log)
    open_ = len(run.log) - done
    said = f"{counted(done, 'trial')} finished so far" if done else "No trial has finished yet"
    said += f", and {open_} still running{'' if run.live else ' or cut off'}." if open_ else "."
    if run.fresh:
        said += " The search has ended, and new trials are checking its answer."
    if run.learned:
        said += f" {sentence(escape(likeliest(run.beliefs[-1][1], run.labels)))}"
    if run.live:
        return f"{said} This page renews itself. If the run stops, the same command carries on."
    again = run.about.get("command")
    if not again:
        return f"{said} If it has stopped, run the same command to carry on."
    # On the page, a line may only end between two options.
    first, *options = again.split(" --")
    parts = [escape(first), *(f"<span class=option>--{escape(o)}</span>" for o in options)]
    return (
        f"{said} If it has stopped, carry on with this:</p>"
        f"<p class=command><code>{' '.join(parts)}</code>"
    )


def _crashed_with_it(run: Run) -> str:
    """How many trials with the culprit crashed, and with what."""
    having = [o for x, o in run.log if x.config >> run.culprits[0] & 1]
    crashed = [o for o in having if o is None or o.passed is None]
    kinds = Counter(", ".join(o.exceptions) for o in crashed if o and o.exceptions)
    most = f" with {escape(kinds.most_common(1)[0][0])}" if kinds else ""
    return (
        f"With it the agent crashes instead of finishing: {len(crashed)} of "
        f'{counted(len(having), "trial")} <a href="#crashed">crashed{most}</a>.'
    )


# --- Pieces of the page ------------------------------------------------------------------------


def _cost(run: Run) -> str:
    settings, mixes = run.about["settings"], len({x.config for x, _ in run.log})
    minutes = sum(o.seconds for _, o in run.log if o) / 60
    unknown = sum(o.cost is None if o else not run.live for _, o in run.log)
    guess = (
        f" That is partly an estimate: {counted(unknown, 'trial')} reported no cost, and each "
        f"counts as about ${settings['dollars_per_trial']:.2f}."
        if unknown
        else ""
    )
    over = (
        ", passed because trials that were already running cost more than expected"
        if run.dollars > settings["max_dollars"]
        else ""
    )
    time = counted(round(minutes), "minute") if minutes >= 1 else "Less than a minute"
    return f"""
  <p class=cost><strong>{counted(len(run.log), "trial")}</strong> of at most
  {settings["max_trials"]}, in {mixes} of the {2 ** len(run.labels):,} possible mixes.
  <strong>${run.dollars:.2f}</strong> of at most ${settings["max_dollars"]:.2f}{over}.
  <strong>{time}</strong> of agent time, with {settings["parallel"]} trials at once.{guess}</p>"""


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


def _comparison(run: Run, ran: Mixes, c: dict[str, Any], healthy: int, harmed: int) -> str:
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
            f"<span class=name>{_breakable(ran.names[config])}</span>"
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


def _confirmation(run: Run, ran: Mixes) -> str:
    c = run.verdict and run.verdict["confirmation"]
    if not run.verdict or not c:
        return ""
    result = run.verdict["confirmation_result"].partition(": ")[0]
    said = [sentence(run.verdict["confirmation_cut_short"] or "")[:-1]]
    if run.verdict["narrow"]:
        said.append(ONLY_HERE.format(" and ".join(run.verdict["narrow"])))
    more = "".join(f" {escape(s)}" for s in said if s)
    rounds = run.about["settings"]["confirm_repeats"]
    how = "to check it"
    if rounds > 1:
        how = (
            f"in at most {rounds} rounds, until the answer was clear. The intervals allow for that"
        )
    bad, guilty = 2 ** len(run.labels) - 1, sum(1 << c for c in run.culprits)
    duels = _comparison(run, ran, c["adding"], 0, guilty)
    rest = ""
    if guilty != bad:  # with every change blamed, both comparisons are the same
        duels += _comparison(run, ran, c["removing"], bad ^ guilty, bad)
        drop, least, most = (100 * x for x in c["leftover"]["drop"])
        size = f"{drop:.0f} points lower" if least > 0 else "no clear drop"
        so = "Something else is broken too." if least > 0 else "No sign of anything else broken."
        rest = (
            f"<p class=rest>Good config against {ran.names[bad ^ guilty].lower()}: {size}, "
            f"between {least:.0f} and {most:.0f}. {so}</p>"
        )
    return f"""
<section class=proof>
  <h2>{escape(result.capitalize())}, on trials the search never saw</h2>
  <p class=lead>The search picks whatever looks worst, so its own trials overstate the drop.
  These {run.fresh} were run afterwards, {how}.{more}</p>
  <div class=duels>{duels}</div>{rest}
</section>"""


def _changes(run: Run) -> str:
    """Every change with its chance to be involved, the blamed or likeliest first."""
    final, rated = run.chances[-1], run.learned and not run.nothing_worse
    suspects = [c for c in run.order[:2] if final[c] >= 0.25] if rated and not run.culprits else []
    items = ""
    for c in run.order:
        kind, name = split_label(run.labels[c])
        look = "guilty" if c in run.culprits else "suspect" if c in suspects else ""
        about = [f"No. {c + 1}", kind, run.about["changes"][c]["detail"]]
        number = (
            f"<b>{chance(final[c])}</b>"
            f'<span class=bar><i style="width:{100 * final[c]:.1f}%"></i></span>'
            if rated
            else ""
        )
        items += (
            f'<li class="{look}"><i class=switch></i>'
            f'<span class=what title="{escape(run.labels[c])}"><strong>{_breakable(name)}</strong>'
            f"<span>{_breakable(' · '.join(filter(None, about)))}</span></span>{number}</li>"
        )
    many = "many" if len(run.labels) > 8 else ""
    pairs = ", alone or with another" if len(run.labels) > 1 else ""
    note = f"<span>Chance it is involved{pairs}</span>" if rated else ""
    return f"""
  <div class=changes>
    <h2>{counted(len(run.labels), "change")}{note}</h2>
    <ol class="{many}">{items}</ol>
  </div>"""


def _areas(drawn: Chart) -> str:
    """The bands as shapes in a box of 1000 by 1000, each on top of the one before."""
    last, areas = len(drawn.bands[0].share) - 1, ""
    base = np.zeros(last + 1)
    for band in drawn.bands:
        top = base + np.array(band.share)
        edge, floor = (
            [f"{1000 * i / last:.1f},{1000 * (1 - y):.1f}" for i, y in enumerate(line)]
            for line in (top, base)
        )
        areas += f'<polygon class={band.look} points="{" ".join(edge + floor[::-1])}"/>'
        base = top
    return areas


def _legend(drawn: Chart) -> str:
    rows = ""
    for band in drawn.bands:
        final, peak = band.share[-1], max(band.share[1:])
        was = ""
        if band.look in ("r1", "r2") and final < 0.01 <= peak:
            was = f" <small>({chance(peak)} at its peak)</small>"
        rows += (
            f"<li><i class={band.look}></i><b>{chance(final)}</b>"
            f"<span><span class=cause>{escape(band.name)}</span>{was}</span></li>"
        )
    return rows


def _replay(run: Run) -> str:
    """The search from the first trial to the last: a stacked chart, a slider, and the changes."""
    if not run.learned:  # nothing to say about any change yet
        return f"\n<section class=replay>{_changes(run)}\n</section>"
    drawn, trials = chart(run), [n for n, _ in run.beliefs]
    last, opening = len(trials) - 1, 2 * len(run.about["tasks"])
    lead = drawn.leader(last)
    now = f"<b>{chance(lead[1])}</b> {escape(lead[0])}" if lead else "Nothing stands out yet"
    # Until every task has seen the good and the bad config twice, the search runs nothing else.
    start = next((i for i, n in enumerate(trials) if n >= opening), last)
    at = 100 * start / last
    middle = (
        f'<span style="left:{at:.1f}%">{trials[start]}: mixes start</span>' if 20 < at < 75 else ""
    )
    divider = f'<i class=opening style="width:{at:.1f}%"></i>' if start < last else ""
    limit = (
        f'<p class=limit style="top:{100 * (1 - drawn.limit):.0f}%">'
        f"<span>{100 * drawn.limit:.0f}%: {drawn.meaning}</span></p>"
        if drawn.limit
        else ""
    )
    rows = "".join(
        f"<tr><td>{n}</td>"
        + "".join(f"<td>{chance(band.share[i])}</td>" for band in drawn.bands)
        + "</tr>"
        for i, n in enumerate(trials)
    )
    heads = "".join(f"<th scope=col>{escape(band.name)}</th>" for band in drawn.bands)
    # Only numbers. A label in here could close the script element.
    data = json.dumps(
        {
            "trials": trials,
            "start": start if start < last else 0,
            "bands": [[round(p, 4) for p in band.share] for band in drawn.bands],
            "changes": [[round(row[c], 4) for row in run.chances] for c in run.order],
        }
    )
    note = (
        f"<p class=note>The first {opening} trials only compare good with bad, so no change can "
        "stand out before that.</p>"
        if len(run.labels) > 1
        else ""
    )
    heading = "How it made up its mind" if run.culprits or run.nothing_worse else "How far it got"
    heading = "What it thinks so far" if run.live else heading
    return f"""
<section class=replay>
  <div class=story>
    <h2>{heading}<button type=button>Replay</button></h2>
    <p class=now><span>After <b>{trials[-1]}</b> trials</span><strong>{now}</strong></p>
    <div class=plot>
      <svg viewBox="0 0 1000 1000" preserveAspectRatio=none aria-hidden=true>{_areas(drawn)}</svg>
      {divider}{limit}
      <i class=cursor></i>
      <span class=y style="top:0">100%</span><span class=y style="top:50%">50%</span>
      <span class=y style="top:100%">0%</span>
    </div>
    <input type=range min=0 max={last} value={last} aria-label="Replay the search">
    <p class=axis><span style="left:0">0</span>{middle}
    <span style="left:100%">{trials[-1]}</span></p>
    {note}
  </div>{_changes(run)}
  <div class=names>
    <ul class=bands>{_legend(drawn)}</ul>
    <details><summary>As a table</summary>
      <div class=scroll><table class=numbers>
      <thead><tr><th scope=col>Trials</th>{heads}</tr></thead>
      <tbody>{rows}</tbody></table></div></details>
  </div>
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


def _matrix(run: Run, ran: Mixes) -> str:
    """Every mix as a row of switches, next to what happened on each task."""
    if not any(outcome for _, outcome in run.log):
        return ""
    cells: dict[tuple[int, str, str], str] = defaultdict(str)
    seen: set[str] = set()
    searched = {x.batch for x, outcome in run.log if outcome and x.phase == "search"}
    steps = {batch: i for i, batch in enumerate(sorted(searched), 1)}
    for launch, outcome in run.log:
        kind = run.result(outcome)
        seen.add(kind)
        says = f"{WORDS[kind]}: {ran.names[launch.config]}, {launch.task}"
        says += ", in the check" if launch.phase == "confirm" else ", in the search"
        if outcome and outcome.exceptions:
            says += f", {', '.join(outcome.exceptions)}"
        at = steps.get(launch.batch, 0) if launch.phase == "search" else len(run.beliefs)
        cells[launch.config, launch.task, launch.phase] += _mark(run, launch.id, kind, says, at)
    phases = [("search", run.good_word.capitalize())]
    if run.fresh:
        phases = [("search", "Search"), ("confirm", "Check")]

    def row(config: int) -> str:
        marks = "".join(
            f"<td><div class=marks><span>{cells[config, task, 'search']}</span>"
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
            hits, total = ran.count([config], phase)
            score = f"{hits} of {total}" if total else ""
            scores += f'<span class=score data-of="{title}">{score}</span>'
        return (
            f"<tr><th scope=row><div class=mix>"
            f"<span class=name>{escape(short(ran.names[config], 24))}</span>"
            f"{_switches(run, config)}{scores}</div></th>{marks}</tr>"
        )

    body = ""
    for title, configs in ran.groups:
        if title and configs:
            hits, total = ran.count(configs)
            share = f"{hits} of {total} {run.good_word}" if total else "none finished"
            body += (
                f"<tr class=group><th scope=rowgroup colspan={1 + len(run.about['tasks'])}>"
                f"<span><strong>{title}</strong>{share}</span></th></tr>"
            )
        body += "".join(map(row, configs))
    names = "".join(
        f'<span class="tilt{" guilty" if c in run.culprits else ""}" '
        f'title="{escape(run.labels[c])}">{escape(short(split_label(run.labels[c])[1], 18))}</span>'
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
            "<li><i class='mark running'></i>Running</li>" if "running" in seen else "",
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
<section class=trials>
  <h2>Every trial</h2>
  <p class=lead>A row is one mix of the two configs: a switch that is on takes that change from the
  bad one, in the order of the list above. A mark is one trial on one task{opens}.</p>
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


def _exceptions(run: Run, ran: Mixes) -> str:
    """Trials that crashed or raised something, by exception. Plain failures are marks above."""
    groups: dict[str, list[Launch]] = defaultdict(list)
    for launch, outcome in run.log:
        if outcome is None:
            if not run.live:
                groups["Cut off, so there is no result"].append(launch)
        elif outcome.exceptions:
            groups[", ".join(outcome.exceptions)].append(launch)
        elif outcome.passed is None:
            groups["Crashed without naming an exception"].append(launch)
    if not groups:
        return ""

    def trial(launch: Launch) -> str:
        link, name = _files(run, launch.id), escape(launch.task)
        named = f'<a href="{escape(link)}">{name}</a>' if link else name
        return f"{named} ({escape(ran.names[launch.config].lower())})"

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


def write_report(folder: Path, live: bool = False) -> Path:
    """Writes `report.html`. A live page belongs to a run that is going, and renews itself."""
    run = read_run(folder, live)
    ran = mixes(run)
    title, support = _headline(run)
    versions = ", ".join(f"{k} {v}" for k, v in run.about["versions"].items())
    page = Template(files("blamebox").joinpath("report.html").read_text()).substitute(
        name=escape(folder.resolve().name),
        state="doubt" if run.standing is Standing.OPEN else "live" if live else "",
        title=title,
        support=support,
        body=_replay(run) + _confirmation(run, ran) + _matrix(run, ran) + _exceptions(run, ran),
        cost=_cost(run),
        versions=escape(versions),
    )
    out = folder / "report.html"
    save_text(out, page)
    return out
