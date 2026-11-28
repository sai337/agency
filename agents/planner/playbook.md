# planner playbook

Lessons the Coach added after failed gates. Read this before every stage you own. Newest first.

<!-- lessons -->
- 2026-11-28 (webvoy-changelog-wording-ssrf-and-container-fix-lines): In eval-spec `how:` commands that count removed diff lines, filter with `grep -E '^-' | grep -vE '^---'`, not `grep '^-[^-]'`, which skips removed Markdown bullets (their diff line starts with `--`). Dry-run every counting command against the expected diff before handing off.
