"""The localedit eval (D-owner-2026-12-04-localedit.6): can a small local model turn players' requests into the
right edits?

Each case in cases.jsonl is a request, the selected character and what it should do: commands with the tables'
names, or "ask" (a question or an edit the app cannot make). Both the model's commands and the expected ones
go through the same resolver on the same sandbox Save folder, and the resulting pd2save ops are compared, so
"shako" and "Harlequin Crest" count as the same answer and only what would be written matters.

Grades:  pass     the same ops (or an ask where one was expected)
         asked    the model asked instead of making a change it should have made (safe: nothing proposed)
         wrong    the model proposed a change that is not the one asked for (the player would have to say no)

Needs the full game tables (--tables, the install's set; the repo's test fixture lacks names) and a running
llama-server (--url). `--check-cases` needs no model: it resolves every expected answer and applies it to a
fresh sandbox, which proves the cases and the resolver.

    python3 -m localedit.evals.run --tables DIR --url http://127.0.0.1:18570 --label qwen3.5-4b
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from pd2save.ops import Refused, SaveManager
from pd2save.tables import load_tables

from localedit import engine, llm
from localedit.rehearse import rehearse
from localedit.resolve import Resolver

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SAVES = ("PaladinHammerdi.d2s", "Phasinghydravid.d2s", "pd2_shared.stash")
MADE = (("Bonelord", "Necromancer", 80), ("Whirly", "Barbarian", 90))
DEFAULT_SEL = "PaladinHammerdi"


def sandbox(tables, dest: Path) -> SaveManager:
    """A Save folder of its own: two eval saves, a made Necromancer and Barbarian, the shared stash."""
    (dest / "Save").mkdir(parents=True)
    (dest / "data" / "templates").mkdir(parents=True)
    for f in SAVES:
        shutil.copy2(ROOT / "evals" / "saves" / f, dest / "Save" / f)
    shutil.copy2(ROOT / "deploy" / "bisburg" / "templates" / "level1.d2s", dest / "data" / "templates")
    mgr = SaveManager(dest / "Save", None, dest / "data", tables=tables, game_running=lambda: False)
    for name, cls, lvl in MADE:
        mgr.run("new_character", {"name": name, "char_class": cls, "level": lvl})
    return mgr


def load_cases(only: str | None = None, name: str = "cases") -> list[dict]:
    cases = [json.loads(x) for x in (HERE / f"{name}.jsonl").read_text().splitlines() if x.strip()]
    return [c for c in cases if not only or c["id"].startswith(only)]


def grade(res, exp_keys) -> str:
    keys = sorted(s.key() for s in res.steps)
    if exp_keys == "ask":
        return "pass" if not res.steps else "wrong"
    if res.asks and not res.steps:
        return "asked"
    if res.asks or keys != exp_keys:
        return "wrong"
    return "pass"


def check_cases(tables, cases) -> int:
    bad = 0
    for c in cases:
        if c["expect"] == "ask":
            continue
        with tempfile.TemporaryDirectory() as d:
            mgr = sandbox(tables, Path(d))
            res = rehearse(Resolver(mgr), c["expect"], c.get("sel", DEFAULT_SEL), c["q"], strict=False)
            if res.asks or not res.steps:
                bad += 1
                print(f"BAD   {c['id']}: {[a.question for a in res.asks]}")
                continue
            for s, why in res.refused:
                print(f"REFUSED {c['id']}: {s.line} -> {why}")
            if not res.refused:
                print(f"ok    {c['id']}: " + " | ".join(s.line for s in res.steps))
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", required=True)
    ap.add_argument("--url", default=llm.DEFAULT_URL)
    ap.add_argument("--label", default="model")
    ap.add_argument("--only", help="case id prefix")
    ap.add_argument("--out", help="results folder (default localedit/evals/results)")
    ap.add_argument("--check-cases", action="store_true")
    ap.add_argument("--raw", action="store_true", help="the model alone, no grounding pass")
    ap.add_argument("--set", default="cases", help="cases, holdout, final or fresh (see the decisions)")
    a = ap.parse_args(argv)
    tables = load_tables(a.tables)
    cases = load_cases(a.only, a.set)
    if a.check_cases:
        return check_cases(tables, cases)
    work = Path(tempfile.mkdtemp(prefix="localedit-eval-"))
    try:
        mgr = sandbox(tables, work)
        rv = Resolver(mgr)
        chars = rv.characters()
        rows, tally, secs = [], Counter(), []
        for c in cases:
            sel = c.get("sel", DEFAULT_SEL)
            if c["expect"] == "ask":
                exp_keys = "ask"
            else:
                er = rehearse(rv, c["expect"], sel, c["q"], strict=False)
                if er.asks:
                    print(f"BADCASE {c['id']}: {[x.question for x in er.asks]}", file=sys.stderr)
                    continue
                exp_keys = sorted(s.key() for s in er.steps)
            u = engine.understand(rv, c["q"], sel, a.url, strict=False) if not a.raw else None
            if a.raw:   # the model alone, without the grounding pass (to measure what grounding adds)
                try:
                    cmds, info = llm.ask(c["q"], chars, sel, a.url)
                except llm.ModelError as e:
                    cmds, info = [], {"seconds": 0, "error": str(e)}
                u = engine.Understood(rehearse(rv, cmds, sel, c["q"], strict=False), cmds, cmds, [],
                                      info.get("seconds", 0),
                                      info.get("error"))
            res = u.result
            g = grade(res, exp_keys)
            tally[g] += 1
            secs.append(u.seconds)
            row = {"id": c["id"], "q": c["q"], "grade": g, "commands": u.commands, "grounded": u.grounded,
                   "notes": u.notes, "seconds": u.seconds, "steps": [s.line for s in res.steps],
                   "asks": [x.question for x in res.asks]}
            rows.append(row)
            mark = {"pass": "  ", "asked": "? ", "wrong": "X "}[g]
            print(f"{mark}{c['id']:18} {u.seconds:5.2f}s {json.dumps(u.commands)[:120]} | {'; '.join(u.notes)[:120]}")
        n = len(rows)
        summary = {"label": a.label, "cases": n, **{k: tally[k] for k in ("pass", "asked", "wrong")},
                   "pass_rate": round(100 * tally["pass"] / n, 1) if n else 0,
                   "median_seconds": statistics.median(secs) if secs else 0,
                   "time": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())}
        print(json.dumps(summary))
        out = Path(a.out) if a.out else HERE / "results"
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{time.strftime('%Y%m%d-%H%M%S')}-{a.label}.json").write_text(
            json.dumps({"summary": summary, "rows": rows}, indent=1))
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
