"""Where stories, events, evals and signals live.

LocalStore: JSON files under .agency/ (tests, laptop, dry runs).
SupabaseStore: Postgres over the REST API, used by watchers in Actions and by the live dashboard.
Both expose the same five methods, so agents never care which one they write to.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path


class LocalStore:
    def __init__(self, root: str | Path = ".agency"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _read(self, name, default):
        p = self.root / name
        return json.loads(p.read_text()) if p.exists() else default

    def _write(self, name, data):
        (self.root / name).write_text(json.dumps(data, indent=1))

    def stories(self) -> list[dict]:
        return self._read("stories.json", [])

    def upsert_story(self, story: dict) -> None:
        rows = [s for s in self.stories() if s["id"] != story["id"]] + [story]
        self._write("stories.json", rows)

    def add(self, table: str, row: dict) -> None:
        with open(self.root / f"{table}.jsonl", "a") as f:
            f.write(json.dumps(row) + "\n")
        return 1

    def rows(self, table: str) -> list[dict]:
        p = self.root / f"{table}.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def seen(self, key: str) -> bool:
        return key in set(self._read("seen.json", []))

    def mark_seen(self, key: str) -> None:
        s = self._read("seen.json", [])
        if key not in s:
            self._write("seen.json", (s + [key])[-5000:])


class SupabaseStore:
    """Writes with the service key (Actions secret or the shift's Supabase connector); never in a browser."""

    def __init__(self, url: str | None = None, key: str | None = None):
        self.url = (url or os.environ["SUPABASE_URL"]).rstrip("/") + "/rest/v1"
        self.key = (key or os.environ["SUPABASE_SERVICE_KEY"]).strip().strip('"').strip("'")

    P = "agency_"  # tables are prefixed so the store can share a Supabase project

    def _req(self, method, path, body=None, prefer=None):
        req = urllib.request.Request(self.url + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        req.add_header("apikey", self.key)
        if not self.key.startswith("sb_"):  # legacy JWT keys also go as Bearer; new sb_secret_ keys must not
            req.add_header("Authorization", f"Bearer {self.key}")
        req.add_header("Content-Type", "application/json")
        if prefer:
            req.add_header("Prefer", prefer)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            hint = " (check SUPABASE_SERVICE_KEY: use the service_role or sb_secret_ key, not the anon/publishable key)" if e.code in (401, 403) else ""
            raise RuntimeError(f"Supabase {method} {path.split('?')[0]} -> HTTP {e.code}{hint}") from None

    def stories(self):
        return [r["doc"] for r in self._req("GET", f"/{self.P}stories?select=doc")]

    def upsert_story(self, story):
        self._req("POST", f"/{self.P}stories", {"id": story["id"], "repo": story["repo"], "status": story["status"],
                                       "stage": story["stage"], "owner": story["owner"], "doc": story},
                  prefer="resolution=merge-duplicates")

    def add(self, table, row):
        if table == "signals":  # unique key: duplicates are dropped server-side, only new rows come back
            got = self._req("POST", f"/{self.P}signals?on_conflict=key", row,
                            prefer="resolution=ignore-duplicates,return=representation")
            return len(got or [])
        self._req("POST", f"/{self.P}{table}", row)
        return 1

    def rows(self, table):
        return self._req("GET", f"/{self.P}{table}?select=*&order=ts.desc&limit=200")

    def seen(self, key):
        return False  # dedupe happens in add() via the unique key

    def mark_seen(self, key):
        pass  # the signals row itself is the dedupe record (unique key)


def open_store():
    if os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_SERVICE_KEY"):
        return SupabaseStore()
    return LocalStore(os.environ.get("AGENCY_STORE", ".agency"))
