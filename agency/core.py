"""Agency core: config, stories and the AILC state machine, queue, scope guard, eval gate.

Pure functions over plain dicts so every rule is unit-testable and the same code runs
in GitHub Actions, in a Claude shift, or on a laptop.
"""
from __future__ import annotations

import fnmatch
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
STAGES = ["inception", "construction", "evaluation", "release", "operate", "learn"]
OPEN = {"backlog"}
CLOSED = {"done", "needs-human", "blocked", "cancelled"}
PRIORITY = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
TIER = {"flagship": 0, "light": 1, "reference": 2, "archive": 3}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_config(path: str | Path | None = None) -> dict:
    cfg = yaml.safe_load(Path(path or ROOT / "agency.yaml").read_text())
    validate_config(cfg)
    return cfg


def validate_config(cfg: dict) -> None:
    agents = cfg["agents"]
    owners = [s["owner"] for s in cfg["ailc"]]
    missing = [o for o in owners if o not in agents]
    if missing:
        raise ValueError(f"AILC stage owners not defined as agents: {missing}")
    if [s["stage"] for s in cfg["ailc"]] != STAGES:
        raise ValueError("AILC stages must be exactly " + " > ".join(STAGES))
    if cfg["agency"]["wip_limit"] < 1:
        raise ValueError("wip_limit must be >= 1")
    for a, spec in agents.items():
        if "write_code" in spec.get("can", []) and "write_code" in spec.get("cannot", []):
            raise ValueError(f"agent {a} both can and cannot write_code")


def stage_owner(cfg: dict, stage: str) -> str:
    return next(s["owner"] for s in cfg["ailc"] if s["stage"] == stage)


# ---------------------------------------------------------------- stories

def new_story(repo: str, title: str, *, priority: str = "P2", kind: str = "feature",
              source: str = "human", sid: str | None = None) -> dict:
    if priority not in PRIORITY:
        raise ValueError(f"priority must be one of {list(PRIORITY)}")
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40]
    return {
        "id": sid or f"{repo.split('/')[-1].lower()}-{slug}",
        "repo": repo, "title": title, "priority": priority, "kind": kind, "source": source,
        "status": "backlog", "stage": None, "owner": None, "attempts": 0,
        "acceptance": [], "eval_spec": None, "pr": None, "score": None,
        "created_at": now(), "updated_at": now(), "history": [],
    }


def advance(cfg: dict, story: dict, *, by: str, note: str = "") -> tuple[dict, dict]:
    """Move a story to its next AILC stage. Returns (story, handoff_event).

    Only the current stage owner may hand off; inception cannot finish without an eval spec,
    evaluation cannot finish without a passing score.
    """
    cur = story["stage"]
    if story["status"] in CLOSED:
        raise ValueError(f"{story['id']} is {story['status']}")
    if cur is None:
        if by != "dispatch":
            raise PermissionError("only dispatch starts a story")
        nxt = "inception"
    else:
        if by != stage_owner(cfg, cur):
            raise PermissionError(f"{by} does not own stage {cur}")
        if story.get("needs_lesson"):
            raise ValueError("a Coach lesson is required before this rework can move on (agency lesson ...)")
        if cur == "inception" and (not story.get("acceptance") or not story.get("eval_spec")):
            raise ValueError("inception needs acceptance criteria and an eval spec before construction")
        if cur == "evaluation" and not (story.get("score") is not None and story.get("gate") == "pass"):
            raise ValueError("evaluation can only hand off after a passing gate")
        i = STAGES.index(cur)
        nxt = STAGES[i + 1] if i + 1 < len(STAGES) else None
    to = stage_owner(cfg, nxt) if nxt else None
    event = {"ts": now(), "type": "handoff", "story_id": story["id"], "repo": story["repo"],
             "from_agent": by, "to_agent": to or "done", "stage": nxt or "done", "message": note}
    story = {**story, "stage": nxt, "owner": to,
             "status": "in-progress" if nxt else "done", "updated_at": now(),
             "history": story["history"] + [event]}
    return story, event


def send_back(cfg: dict, story: dict, *, reason: str) -> tuple[dict, dict]:
    """Failed gate: back to construction with a Coach lesson, or escalate after max_retries."""
    attempts = story["attempts"] + 1
    if attempts > cfg["agency"]["max_retries"]:
        ev = {"ts": now(), "type": "escalate", "story_id": story["id"], "repo": story["repo"],
              "from_agent": "judge", "to_agent": "human", "stage": story["stage"], "message": reason}
        return {**story, "attempts": attempts, "status": "needs-human", "owner": "human",
                "updated_at": now(), "history": story["history"] + [ev]}, ev
    ev = {"ts": now(), "type": "rework", "story_id": story["id"], "repo": story["repo"],
          "from_agent": "judge", "to_agent": "builder", "stage": "construction",
          "message": f"attempt {attempts}: {reason} (coach lesson required before retry)"}
    return {**story, "attempts": attempts, "stage": "construction", "owner": "builder",
            "gate": None, "score": None, "needs_lesson": True, "updated_at": now(),
            "history": story["history"] + [ev]}, ev


def add_lesson(story: dict, *, agent: str, text: str, playbook: Path | None = None) -> tuple[dict, dict]:
    """Coach writes one concrete lesson; it lands in the agent's playbook and unblocks the rework."""
    if len(text.strip()) < 20:
        raise ValueError("a lesson must be concrete (20+ characters): what went wrong and what to do instead")
    line = f"- {now()[:10]} ({story['id']}): {text.strip()}"
    if playbook is not None:
        body = playbook.read_text() if playbook.exists() else f"# {agent} playbook\n\n<!-- lessons -->\n"
        playbook.write_text(body.replace("<!-- lessons -->", "<!-- lessons -->\n" + line, 1))
    ev = {"ts": now(), "type": "lesson", "story_id": story["id"], "repo": story["repo"], "from_agent": "coach",
          "to_agent": agent, "stage": story["stage"], "message": text.strip()}
    return {**story, "needs_lesson": False, "updated_at": now(), "history": story["history"] + [ev]}, ev


# ---------------------------------------------------------------- queue

def tier_of(cfg: dict, repo: str) -> str:
    for p in cfg["portfolio"]:
        if p["repo"].lower() == repo.lower():
            return p["tier"]
    return "archive"


def pick_next(cfg: dict, stories: list[dict], last_repo: str | None = None) -> dict | None:
    """WIP-limited pull: finish what is in flight first, otherwise the best backlog item.

    Order: priority, then tier, then a different repo from the last one worked (rotation), then age.
    """
    if (cfg["agency"].get("paused")):
        return None
    in_flight = [s for s in stories if s["status"] == "in-progress"]
    if in_flight:
        return sorted(in_flight, key=lambda s: s["updated_at"])[0]
    backlog = [s for s in stories if s["status"] in OPEN]
    if not backlog:
        return None
    return sorted(backlog, key=lambda s: (
        PRIORITY[s["priority"]], TIER[tier_of(cfg, s["repo"])],
        1 if last_repo and s["repo"] == last_repo else 0, s["created_at"]))[0]


# ---------------------------------------------------------------- scope guard

ALWAYS_FORBIDDEN = [".github/workflows/*", ".github/workflows/**", "agency.yaml", "control/*"]
BAD_TRAILERS = re.compile(r"co-authored-by|claude-session|generated with|🤖|anthropic\.com", re.I)


def _match(path: str, globs: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, g) for g in globs)


def scope_violations(cfg: dict, agent: str, files: list[str]) -> list[str]:
    spec = cfg["agents"].get(agent)
    if spec is None:
        return [f"unknown agent {agent}"]
    out = []
    for f in files:
        if _match(f, ALWAYS_FORBIDDEN):
            out.append(f"{f}: forbidden for every agent")
        elif "write_code" in spec.get("cannot", []) and "paths" not in spec:
            out.append(f"{f}: {agent} may not change files")
        elif "paths" in spec and not _match(f, spec["paths"]):
            out.append(f"{f}: outside {agent} scope {spec['paths']}")
    if len(files) > cfg["agency"]["budgets"]["max_files_changed"]:
        out.append(f"{len(files)} files changed > budget {cfg['agency']['budgets']['max_files_changed']}")
    return out


def commit_violations(cfg: dict, commits: list[dict]) -> list[str]:
    """commits: [{sha, author, message}] — author as 'Name <email>'."""
    want = cfg["agency"]["commit_identity"]
    out = []
    for c in commits:
        if c["author"].strip() != want:
            out.append(f"{c['sha'][:8]}: author {c['author']!r} is not {want!r}")
        if BAD_TRAILERS.search(c["message"]):
            out.append(f"{c['sha'][:8]}: attribution or AI trailer in message")
    return out


# ---------------------------------------------------------------- eval gate

def score(checks: list[dict]) -> float:
    """checks: [{id, weight, score 0..1 | passed bool, must_pass}] -> 0..10"""
    tw = sum(c.get("weight", 1) for c in checks) or 1
    got = sum(c.get("weight", 1) * (c["score"] if "score" in c else float(bool(c.get("passed")))) for c in checks)
    return round(10 * got / tw, 2)


def gate(cfg: dict, checks: list[dict]) -> dict:
    s = score(checks)
    failed_must = [c["id"] for c in checks if c.get("must_pass") and not (c.get("passed") or c.get("score", 0) >= 1)]
    ok = s >= cfg["agency"]["pass_score"] and not failed_must
    weakest = sorted(checks, key=lambda c: c["score"] if "score" in c else float(bool(c.get("passed"))))[:3]
    return {"score": s, "decision": "pass" if ok else "fail", "failed_must_pass": failed_must,
            "weakest": [c["id"] for c in weakest], "threshold": cfg["agency"]["pass_score"]}
