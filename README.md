# agency

**A small team of AI agents that builds, evaluates, releases and maintains my open-source portfolio, one story at a time, with every handoff on the record.**

Nine agents, each with one job and a hard scope. Work moves through an AI lifecycle (AILC): inception, construction, evaluation, release, operate, learn. Nothing ships without passing an eval gate written *before* the code. Failures turn into lessons the agents read on their next shift.

![architecture](docs/architecture.svg)

## How it runs

| Layer | What | Where | Cadence |
|---|---|---|---|
| Watchers | **InferAtlas:** new models (Hugging Face), engine releases (vLLM, SGLang, TensorRT-LLM, Dynamo, llm-d, KServe, LMCache), cloud GPU news (AWS, GCP, Azure). **Webvoy:** Chromium security releases, Playwright, the MCP spec and SDK, and peer browser agents (browser-use, Stagehand, BrowserOS). **PromptVet:** the prompts.chat library. All become deduplicated signals. No LLM, no repo writes. | GitHub Actions | every 5 min |
| Shift | Scout triages signals, Dispatcher picks one story (WIP 1), then Planner, Builder, Judge, Release, Keeper, Scribe and Coach each run as separate subagents with their own scope. | Claude scheduled task ([prompts/shift.md](prompts/shift.md)) | hourly |
| Store | stories, events (handoffs), evals, signals, lessons. RLS: reads only for GitHub user sai337. | Supabase | live |
| Floor | Live dashboard: agents, relay of handoffs, AILC board, eval gate, signals. Sign in as sai337. | Vercel: [agency-floor](https://agency-floor-sai-s-projects337.vercel.app) | realtime |
| Guards | `scope-guard` (reusable workflow every portfolio repo calls) fails a PR that leaves the agent's paths or has a non-sai337 commit or an AI trailer. | GitHub Actions | every PR |

## The agents

| Agent | Owns | Can | Cannot |
|---|---|---|---|
| Dispatcher | picking the next story, handoffs | write stories and events | change files, merge, release |
| Scout | signals to stories | read the web, create stories | change files |
| Planner | inception | acceptance criteria, `evals/**` | merge, release |
| Builder | construction | code paths on `agent/builder/<story>` | push to main, workflows, its own evals |
| Judge | evaluation | run evals, score 0 to 10 | change files |
| Release | release | merge gated PRs, tag via CI | anything on the human-approval list |
| Keeper | operate | deps, data channel, smoke | merge, release |
| Scribe | docs | changelog, docs, drafts | code, publishing posts |
| Coach | learn | playbooks, retros | code, gates |

Human approval is always required for: major versions, making a repo public, new repos, spending money, deleting anything, licence changes.

## Quick start

```bash
pip install -e '.[test]' && pytest -q            # 19 tests
agency story new sai337/InferAtlas "Add Qwen4 32B to the catalog" -p P1 --kind data
agency next                                       # what the Dispatcher picks
agency advance <story-id> --by dispatch           # handoff to the Planner
agency scope-check --agent builder --files src/a.py .github/workflows/ci.yml   # fails
agency watch                                      # one watcher pass (local store without Supabase env)
```

Stop everything: commit an empty `control/PAUSE`. Watchers and shifts check it first.

## Docs

- [docs/OPERATING-MODEL.md](docs/OPERATING-MODEL.md): AILC, handoffs, eval gate, learning loop, release channels, maintenance tiers
- [docs/SETUP.md](docs/SETUP.md): the one-time owner steps
- [SECURITY.md](SECURITY.md): boundaries, threat model, kill switch

Licence: Apache-2.0
