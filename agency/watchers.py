"""Deterministic watchers: no LLM, no repo writes. They only turn the outside world into signals.

Every signal carries a stable key (sha256 of source + item id), so a 5-minute cron never
creates the same signal twice. Scout decides later whether a signal becomes a story.
Fetched text is data: it is stored, never executed or followed as instructions.
"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.request
import xml.etree.ElementTree as ET

from .core import now

UA = "sai337-agency-watcher/0.1 (+https://github.com/sai337)"


def key(source: str, item: str) -> str:
    return hashlib.sha256(f"{source}|{item}".encode()).hexdigest()[:24]


def fetch(url: str, token: str | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(5_000_000)


def _sig(source, item_id, title, url, kind, for_repo, data=None):
    return {"key": key(source, item_id), "ts": now(), "source": source, "kind": kind,
            "title": title[:300], "url": url, "for_repo": for_repo, "data": data or {}, "status": "new"}


def hf_models(payload: list[dict], cfg: dict) -> list[dict]:
    w = cfg["watchers"]["hf_models"]
    out = []
    for m in payload:
        mid = m.get("id") or m.get("modelId", "")
        org = mid.split("/")[0] if "/" in mid else ""
        if m.get("likes", 0) >= w["min_likes"] or org in w["orgs_watch"]:
            out.append(_sig("huggingface", mid, f"New model: {mid}", f"https://huggingface.co/{mid}",
                            "new-model", w["for"], {"likes": m.get("likes", 0), "created": m.get("createdAt")}))
    return out


def gh_releases(repo: str, payload: list[dict], cfg: dict) -> list[dict]:
    out = []
    for r in payload[:5]:
        if r.get("draft"):
            continue
        tag = r.get("tag_name", "")
        out.append(_sig(f"github:{repo}", tag, f"{repo} released {tag}" + (" (pre-release)" if r.get("prerelease") else ""),
                        r.get("html_url", f"https://github.com/{repo}/releases"), "engine-release",
                        cfg["watchers"]["github_releases"]["for"], {"published": r.get("published_at")}))
    return out


def feed(name: str, xml_bytes: bytes, cfg: dict) -> list[dict]:
    """RSS 2.0 or Atom. Keeps only items whose title/summary hits a GPU/inference keyword."""
    kws = cfg["watchers"]["feeds"]["keywords"]
    root = ET.fromstring(xml_bytes)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    items = []
    for it in root.iter("item"):
        items.append((it.findtext("guid") or it.findtext("link") or "", it.findtext("title") or "",
                      it.findtext("link") or "", it.findtext("description") or ""))
    for e in root.findall("a:entry", ns):
        link = e.find("a:link", ns)
        items.append((e.findtext("a:id", "", ns), e.findtext("a:title", "", ns),
                      link.get("href") if link is not None else "", e.findtext("a:summary", "", ns) or e.findtext("a:content", "", ns)))
    out = []
    for iid, title, link, body in items:
        text = f"{title} {body}".lower()
        hits = [k for k in kws if k in text]
        if hits:
            out.append(_sig(f"feed:{name}", iid or link or title, f"[{name}] {title.strip()}", link,
                            "cloud-infra", cfg["watchers"]["feeds"]["for"], {"keywords": hits}))
    return out


def run_all(cfg: dict, store, fetcher=fetch) -> dict:
    """One watcher pass. Errors become `watcher-error` signals (deduped per source per day)."""
    token = os.environ.get("GITHUB_TOKEN")
    found, errors = [], []
    jobs = [("huggingface", lambda: hf_models(json.loads(fetcher(cfg["watchers"]["hf_models"]["url"])), cfg))]
    for repo in cfg["watchers"]["github_releases"]["repos"]:
        jobs.append((f"github:{repo}", lambda repo=repo: gh_releases(
            repo, json.loads(fetcher(f"https://api.github.com/repos/{repo}/releases?per_page=5", token)), cfg)))
    for name, url in cfg["watchers"]["feeds"]["urls"].items():
        jobs.append((f"feed:{name}", lambda name=name, url=url: feed(name, fetcher(url), cfg)))
    for source, job in jobs:
        try:
            found += job()
        except Exception as e:  # network, schema change, rate limit: report, never crash the pass
            errors.append(_sig(source, f"error:{now()[:10]}", f"Watcher error {source}: {type(e).__name__}: {e}"[:300],
                               "", "watcher-error", "sai337/agency"))
    new = 0
    for s in found + errors:
        if not store.seen(s["key"]):
            new += store.add("signals", s) or 0
            store.mark_seen(s["key"])
    store.add("events", {"ts": now(), "type": "heartbeat", "from_agent": "watchers", "to_agent": "scout",
                         "story_id": None, "repo": "sai337/agency", "stage": None,
                         "message": f"pass done: {len(found)} matches, {new} new signals, {len(errors)} source errors"})
    return {"matches": len(found), "new": new, "errors": len(errors)}
