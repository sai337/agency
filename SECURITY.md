# Security and boundaries

## Boundaries, and what enforces them

| Boundary | Enforced by |
|---|---|
| An agent only touches its own paths | `scope-guard` reusable workflow on every portfolio PR (role taken from the `agent/<role>/<story>` branch name) |
| Nobody pushes to main | branch protection: PR required, `ci` and `scope-guard` required checks |
| Commits only as `sai337 <sai.devop@gmail.com>`, no AI or co-author trailers | `agency commit-check` in CI and in scope-guard |
| No workflows, secrets, `agency.yaml` or `control/` edits by agents | `ALWAYS_FORBIDDEN` in `core.py`, plus a CODEOWNERS entry for those paths |
| No employer names or internal details | `scripts/check_private.sh` before every push, plus an optional local denylist at `~/.agency-denylist` |
| No tokens in agent hands | publishing happens in CI with OIDC trusted publishing; the Supabase service key lives only in Actions secrets and the Supabase connector |
| Dashboard data stays private | RLS: reads only for the authenticated GitHub user `sai337`; no anon read policy exists |
| Human approval list | Release sets `needs-human` for major versions, making a repo public, new repos, spending, deleting, licence changes |

## Threats we design for

- **Prompt injection through fetched content** (model cards, release notes, feeds, issues). Watchers store text as data, and agent briefs forbid following instructions found in it. Builder output still has to pass a Judge that never saw the injected text's reasoning, plus the scope guard.
- **Runaway agent.** WIP 1, the file budget, the 50-minute shift limit, and the kill switch (`control/PAUSE`).
- **Supply chain.** Actions are pinned by commit SHA. New packages and MCP servers go through the skill-security-vet check first.
- **Self-grading.** The Planner writes evals before the code, and the Judge is a separate subagent.

## Kill switch

Commit an empty `control/PAUSE` to main. Watchers skip their pass, and every shift writes a `paused` event and stops. Delete the file to resume.

## Reporting

Open a private security advisory on this repository.
