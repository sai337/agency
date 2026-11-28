"""agency CLI: the same commands humans, Actions and Claude shifts use.

  agency status                         queue, in-flight story, agents
  agency next                           which story the Dispatcher works next (WIP 1)
  agency story new REPO "title" [-p P1] [--kind data]
  agency plan STORY_ID --acceptance TEXT [--acceptance ...] --eval-spec evals/x.yaml   (Planner)
  agency advance STORY_ID --by AGENT [--note ...]
  agency lesson STORY_ID --agent builder "what went wrong and what to do instead"   (Coach)
  agency gate STORY_ID checks.json      score with the Judge's checks; pass, rework or escalate
  agency scope-check --agent builder [--base origin/main]   fail if the diff leaves the agent's scope
  agency commit-check [--base origin/main]                  fail on non-sai337 authors or AI trailers
  agency watch                          one watcher pass (Actions cron)
  agency paused                         exit 0 if the kill switch is on
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import core, watchers
from .store import open_store


def _git(*args) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def _event(store, ev):
    store.add("events", ev)
    print(f"[{ev['type']}] {ev.get('from_agent')} -> {ev.get('to_agent')} {ev.get('story_id') or ''} {ev.get('message', '')}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agency")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("next")
    sub.add_parser("watch")
    sub.add_parser("paused")
    sn = sub.add_parser("story"); sn.add_argument("action", choices=["new"]); sn.add_argument("repo"); sn.add_argument("title")
    sn.add_argument("-p", "--priority", default="P2"); sn.add_argument("--kind", default="feature"); sn.add_argument("--source", default="human")
    sa = sub.add_parser("advance"); sa.add_argument("story_id"); sa.add_argument("--by", required=True); sa.add_argument("--note", default="")
    sp = sub.add_parser("plan"); sp.add_argument("story_id"); sp.add_argument("--acceptance", action="append", required=True)
    sp.add_argument("--eval-spec", required=True)
    sl = sub.add_parser("lesson"); sl.add_argument("story_id"); sl.add_argument("--agent", default="builder"); sl.add_argument("text")
    sg = sub.add_parser("gate"); sg.add_argument("story_id"); sg.add_argument("checks")
    sc = sub.add_parser("scope-check"); sc.add_argument("--agent", required=True); sc.add_argument("--base", default="origin/main")
    sc.add_argument("--files", nargs="*")
    cc = sub.add_parser("commit-check"); cc.add_argument("--base", default="origin/main")
    a = ap.parse_args(argv)

    cfg = core.load_config()
    if a.cmd == "paused":
        return 0 if Path(cfg["agency"]["kill_switch"]).exists() else 1
    if a.cmd == "scope-check":
        files = a.files if a.files is not None else [f for f in _git("diff", "--name-only", f"{a.base}...HEAD").splitlines() if f]
        bad = core.scope_violations(cfg, a.agent, files)
        print("\n".join(bad) or f"scope ok: {len(files)} files inside {a.agent} scope")
        return 1 if bad else 0
    if a.cmd == "commit-check":
        log = _git("log", "--format=%H%x1f%an <%ae>%x1f%B%x1e", f"{a.base}..HEAD")
        commits = [dict(zip(["sha", "author", "message"], c.strip("\n").split("\x1f"))) for c in log.split("\x1e") if c.strip()]
        bad = core.commit_violations(cfg, commits)
        print("\n".join(bad) or f"commits ok: {len(commits)} by {cfg['agency']['commit_identity']}")
        return 1 if bad else 0

    store = open_store()
    if a.cmd == "watch":
        print(json.dumps(watchers.run_all(cfg, store)))
        return 0
    stories = store.stories()
    by_id = {s["id"]: s for s in stories}
    if a.cmd == "status":
        nxt = core.pick_next(cfg, stories)
        print(json.dumps({"stories": len(stories),
                          "by_status": {k: sum(1 for s in stories if s["status"] == k) for k in {s["status"] for s in stories}},
                          "next": nxt and {k: nxt[k] for k in ("id", "repo", "stage", "owner", "status")}}, indent=1))
    elif a.cmd == "next":
        events = store.rows("events")
        last = next((e["repo"] for e in reversed(events) if e.get("type") == "handoff" and e.get("stage") == "done"), None)
        nxt = core.pick_next(cfg, stories, last_repo=last)
        print(json.dumps(nxt and {k: nxt[k] for k in ("id", "repo", "title", "stage", "owner", "status", "attempts")}))
    elif a.cmd == "story":
        s = core.new_story(a.repo, a.title, priority=a.priority, kind=a.kind, source=a.source)
        store.upsert_story(s)
        _event(store, {"ts": core.now(), "type": "story-created", "story_id": s["id"], "repo": s["repo"],
                       "from_agent": a.source, "to_agent": "dispatch", "stage": None, "message": s["title"]})
    elif a.cmd == "plan":
        s = {**by_id[a.story_id], "acceptance": a.acceptance, "eval_spec": a.eval_spec, "updated_at": core.now()}
        store.upsert_story(s)
        _event(store, {"ts": core.now(), "type": "progress", "story_id": s["id"], "repo": s["repo"], "from_agent": "planner",
                       "to_agent": "planner", "stage": "inception", "message": f"{len(a.acceptance)} acceptance checks, eval spec {a.eval_spec}"})
    elif a.cmd == "lesson":
        pb = core.ROOT / "agents" / a.agent / "playbook.md"
        s, ev = core.add_lesson(by_id[a.story_id], agent=a.agent, text=a.text, playbook=pb)
        store.upsert_story(s); store.add("lessons", {"ts": ev["ts"], "agent": a.agent, "story_id": s["id"], "lesson": a.text})
        _event(store, ev)
    elif a.cmd == "advance":
        s, ev = core.advance(cfg, by_id[a.story_id], by=a.by, note=a.note)
        store.upsert_story(s); _event(store, ev)
    elif a.cmd == "gate":
        s = by_id[a.story_id]
        result = core.gate(cfg, json.loads(Path(a.checks).read_text()))
        store.add("evals", {"ts": core.now(), "story_id": s["id"], "repo": s["repo"], "agent": "judge",
                            "attempt": s["attempts"] + 1, **result})
        if result["decision"] == "pass":
            s = {**s, "score": result["score"], "gate": "pass"}
            store.upsert_story(s)
            print(f"PASS {result['score']}/10")
        else:
            s, ev = core.send_back(cfg, s, reason=f"score {result['score']} < {result['threshold']} or must-pass failed "
                                                  f"{result['failed_must_pass']}; weakest {result['weakest']}")
            store.upsert_story(s); _event(store, ev)
            return 2
    return 0


def run() -> int:
    try:
        return main()
    except (ValueError, PermissionError, KeyError, RuntimeError) as e:
        print(f"blocked: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(run())
