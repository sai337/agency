import json
from pathlib import Path

import pytest

from agency import core, watchers
from agency.store import LocalStore

FX = Path(__file__).parent / "fixtures"


@pytest.fixture
def cfg():
    return core.load_config()


def full_story(cfg):
    s = core.new_story("sai337/InferAtlas", "Add Qwen4 32B to catalog", priority="P1", kind="data")
    return s


# ---------- config

def test_config_is_valid_and_every_stage_has_an_owner(cfg):
    assert [s["stage"] for s in cfg["ailc"]] == core.STAGES
    for s in cfg["ailc"]:
        assert s["owner"] in cfg["agents"]


def test_config_rejects_missing_owner(cfg):
    bad = json.loads(json.dumps(cfg))
    bad["ailc"][1]["owner"] = "ghost"
    with pytest.raises(ValueError):
        core.validate_config(bad)


# ---------- AILC state machine and handoffs

def test_full_lifecycle_with_handoffs(cfg):
    s = full_story(cfg)
    s, ev = core.advance(cfg, s, by="dispatch")
    assert (s["stage"], s["owner"], ev["to_agent"]) == ("inception", "planner", "planner")
    with pytest.raises(ValueError):  # no evals yet -> cannot leave inception
        core.advance(cfg, s, by="planner")
    s = {**s, "acceptance": ["catalog entry validates"], "eval_spec": "evals/x.yaml"}
    s, _ = core.advance(cfg, s, by="planner")
    assert s["owner"] == "builder"
    s, _ = core.advance(cfg, s, by="builder")
    assert s["owner"] == "judge"
    with pytest.raises(ValueError):  # judge cannot pass without a passing gate
        core.advance(cfg, s, by="judge")
    s = {**s, "score": 9.1, "gate": "pass"}
    for owner in ["judge", "release", "keeper", "coach"]:
        assert s["owner"] == owner
        s, ev = core.advance(cfg, s, by=owner)
    assert s["status"] == "done" and ev["to_agent"] == "done"
    assert [h["from_agent"] for h in s["history"]] == ["dispatch", "planner", "builder", "judge", "release", "keeper", "coach"]


def test_only_stage_owner_can_hand_off(cfg):
    s, _ = core.advance(cfg, full_story(cfg), by="dispatch")
    with pytest.raises(PermissionError):
        core.advance(cfg, s, by="builder")


def test_rework_needs_a_coach_lesson_first(cfg, tmp_path):
    s = {**full_story(cfg), "stage": "evaluation", "owner": "judge", "status": "in-progress"}
    s, _ = core.send_back(cfg, s, reason="tests failed")
    with pytest.raises(ValueError):
        core.advance(cfg, s, by="builder")
    with pytest.raises(ValueError):
        core.add_lesson(s, agent="builder", text="be better")
    pb = tmp_path / "playbook.md"
    s, ev = core.add_lesson(s, agent="builder", text="Run the full test suite locally before opening the PR, not only the new test.", playbook=pb)
    assert "full test suite" in pb.read_text() and ev["to_agent"] == "builder"
    s, ev = core.advance(cfg, s, by="builder")
    assert s["owner"] == "judge"


def test_failed_gate_reworks_then_escalates(cfg):
    s = {**full_story(cfg), "stage": "evaluation", "owner": "judge", "status": "in-progress"}
    s, ev = core.send_back(cfg, s, reason="low score")
    assert (s["stage"], s["owner"], s["attempts"], s["needs_lesson"]) == ("construction", "builder", 1, True)
    s, _ = core.send_back(cfg, s, reason="low again")
    s, ev = core.send_back(cfg, s, reason="still low")
    assert s["status"] == "needs-human" and ev["type"] == "escalate"


# ---------- queue: WIP 1, priority, tier, rotation

def test_wip_one_finishes_in_flight_first(cfg):
    a = core.new_story("sai337/webvoy", "P0 bug", priority="P0")
    b = {**core.new_story("sai337/promptvet", "in flight", priority="P3"), "status": "in-progress"}
    assert core.pick_next(cfg, [a, b])["id"] == b["id"]


def test_priority_then_tier_then_rotation(cfg):
    ref = core.new_story("sai337/inference-lab", "pin bump", priority="P1")
    flag = core.new_story("sai337/webvoy", "feature", priority="P1")
    assert core.pick_next(cfg, [ref, flag])["id"] == flag["id"]
    other = core.new_story("sai337/promptvet", "feature b", priority="P1")
    assert core.pick_next(cfg, [flag, other], last_repo="sai337/webvoy")["id"] == other["id"]


def test_paused_agency_picks_nothing(cfg):
    cfg["agency"]["paused"] = True
    assert core.pick_next(cfg, [core.new_story("sai337/webvoy", "x")]) is None


# ---------- scope guard and commit identity

def test_builder_inside_scope(cfg):
    assert core.scope_violations(cfg, "builder", ["src/inferatlas/sizing.py", "tests/test_sizing.py"]) == []


def test_builder_cannot_touch_workflows_or_evals(cfg):
    bad = core.scope_violations(cfg, "builder", [".github/workflows/ci.yml", "evals/story.yaml"])
    assert len(bad) == 2


def test_judge_and_dispatch_cannot_change_files(cfg):
    assert core.scope_violations(cfg, "judge", ["src/a.py"])
    assert core.scope_violations(cfg, "dispatch", ["README.md"])


def test_scribe_docs_only(cfg):
    assert core.scope_violations(cfg, "scribe", ["CHANGELOG.md", "docs/a.md"]) == []
    assert core.scope_violations(cfg, "scribe", ["src/a.py"])


def test_commit_identity_and_trailers(cfg):
    good = {"sha": "a" * 40, "author": "sai337 <sai.devop@gmail.com>", "message": "Add catalog entry"}
    bot = {"sha": "b" * 40, "author": "promptvet-bot <x@y>", "message": "nightly"}
    trailer = {**good, "sha": "c" * 40, "message": "Fix\n\nCo-Authored-By: Someone <x@y>"}
    assert core.commit_violations(cfg, [good]) == []
    assert len(core.commit_violations(cfg, [bot, trailer])) == 2


# ---------- eval gate

def test_gate_pass_and_must_pass(cfg):
    checks = [{"id": "tests", "weight": 3, "passed": True, "must_pass": True},
              {"id": "acceptance", "weight": 3, "score": 1.0},
              {"id": "docs", "weight": 1, "score": 0.5}]
    r = core.gate(cfg, checks)
    assert r["decision"] == "pass" and r["score"] == pytest.approx(9.29, 0.01)
    checks[0]["passed"] = False
    r = core.gate(cfg, checks)
    assert r["decision"] == "fail" and r["failed_must_pass"] == ["tests"]


# ---------- watchers

def test_hf_filter_by_org_or_likes(cfg):
    sigs = watchers.hf_models(json.loads((FX / "hf.json").read_text()), cfg)
    assert {s["title"] for s in sigs} == {"New model: Qwen/Qwen4-32B-Instruct", "New model: community/viral-7b"}


def test_releases_skip_drafts(cfg):
    sigs = watchers.gh_releases("vllm-project/vllm", json.loads((FX / "releases.json").read_text()), "sai337/InferAtlas")
    assert len(sigs) == 2 and "pre-release" in sigs[1]["title"] and sigs[0]["for_repo"] == "sai337/InferAtlas"


def test_rss_and_atom_keyword_filter(cfg):
    cloud = cfg["watchers"]["feeds"]["cloud"]
    assert [s["url"] for s in watchers.feed("aws", (FX / "rss.xml").read_bytes(), cloud)] == ["https://example.com/a1"]
    assert [s["url"] for s in watchers.feed("gcp", (FX / "atom.xml").read_bytes(), cloud)] == ["https://example.com/g1"]


def test_every_flagship_has_a_watcher(cfg):
    watched = set(cfg["watchers"]["github_releases"]) | {g["for"] for g in cfg["watchers"]["feeds"].values()}
    flagships = {p["repo"] for p in cfg["portfolio"] if p["tier"] == "flagship"}
    assert flagships <= watched, f"flagships with nothing watching them: {flagships - watched}"


def test_chrome_security_feed_routes_to_webvoy(cfg):
    xml = b'''<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>c1</id><title>Stable Channel Update for Desktop</title><link href="https://example.com/c1"/><summary>8 security fixes, 2 High</summary></entry>
<entry><id>c2</id><title>Chrome for iOS Update</title><link href="https://example.com/c2"/><summary>UI tweaks</summary></entry></feed>'''
    group = {"kind": "browser-news", **cfg["watchers"]["feeds"]["browser"]}
    sigs = watchers.feed("chrome", xml, group)
    assert [s["for_repo"] for s in sigs] == ["sai337/webvoy"] and sigs[0]["kind"] == "browser-news"


def test_run_all_dedupes_and_reports_errors(cfg, tmp_path):
    def fake(url, token=None):
        if "huggingface" in url:
            return (FX / "hf.json").read_bytes()
        if "api.github.com" in url:
            if "kserve" in url:
                raise TimeoutError("slow")
            if "modelcontextprotocol/modelcontextprotocol/releases" in url:
                return b"[]"
            if "/tags" in url:
                return b'[{"name": "2026-11-25"}]'
            return (FX / "releases.json").read_bytes()
        return (FX / "rss.xml").read_bytes()
    store = LocalStore(tmp_path)
    first = watchers.run_all(cfg, store, fetcher=fake)
    second = watchers.run_all(cfg, store, fetcher=fake)
    assert first["errors"] == 1 and first["new"] > 0
    titles = [r["title"] for r in store.rows("signals")]
    assert any("modelcontextprotocol/modelcontextprotocol released 2026-11-25" in t for t in titles), "tag fallback"
    assert {r["for_repo"] for r in store.rows("signals")} >= {"sai337/InferAtlas", "sai337/webvoy", "sai337/promptvet"}
    assert second["new"] == 0, "a second pass must not create duplicate signals"
    assert store.rows("events")[-1]["type"] == "heartbeat"


def test_supabase_headers_for_new_and_legacy_keys(monkeypatch):
    from agency import store as st
    seen = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self): return b"[]"

    def fake_urlopen(req, timeout=20):
        seen.update({k.lower(): v for k, v in req.header_items()})
        return R()
    monkeypatch.setattr(st.urllib.request, "urlopen", fake_urlopen)
    st.SupabaseStore("https://x.supabase.co", ' "sb_secret_abc" \n').stories()
    assert seen["apikey"] == "sb_secret_abc" and "authorization" not in seen
    seen.clear()
    st.SupabaseStore("https://x.supabase.co", "eyJhbGciOi.legacy.jwt").stories()
    assert seen["authorization"] == "Bearer eyJhbGciOi.legacy.jwt"
