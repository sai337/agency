# Operating model

## 1. One story at a time

The agency pulls work; nobody pushes it. `wip_limit: 1` means one story is in flight across the whole portfolio. The Dispatcher always finishes the in-flight story before picking another. Among backlog stories it orders by priority (P0 to P3), then tier (flagship, light, reference), then a different repo from the last one finished (rotation), then age. Rotation is what moves the team from project to project.

## 2. AILC stages and handoffs

| Stage | Owner | Exit rule (enforced in code) |
|---|---|---|
| inception | Planner | acceptance criteria and `evals/<story>.yaml` exist before any code |
| construction | Builder | PR from `agent/builder/<story>`, CI and scope-guard green |
| evaluation | Judge | score of at least 8.0 out of 10 and every must-pass check green |
| release | Release | merged; tagged or data channel published |
| operate | Keeper | smoke test on the published artifact passes |
| learn | Coach | retro line; a lesson if anything went wrong |

Only the owner of the current stage can hand off (`core.advance` raises otherwise). Every handoff is an event: `from_agent`, `to_agent`, `stage`, `message`. The dashboard draws each one as an arrow between lanes.

## 3. Eval gate and the learning loop

- The Planner writes the eval spec before the Builder starts, so the Builder can't grade its own homework.
- The Judge runs as a fresh subagent that never sees the Builder's reasoning, only the story, eval spec, diff and CI results.
- Score = weighted checks (0 to 10). Typical checks: tests and CI (must pass), every acceptance criterion, scope-guard (must pass), privacy check (must pass), docs and changelog, no regressions in repo evals.
- Fail: the Coach writes one concrete lesson into the failing agent's `playbook.md`, then the story returns to construction. After 2 retries it goes to **needs-human** with the exact question.
- Weekly, the Coach publishes a scorecard per agent: first-pass rate, average score, rework count, escalations. A falling first-pass rate is the signal to edit that agent's brief.

## 4. Release channels (how users get updates at the earliest)

Code and data ship separately, which is how an hourly agency can keep users current without spamming code releases:

- **Data channel** (InferAtlas catalogs: models, GPUs, prices, engine flags). Each gated catalog change publishes a versioned, checksummed `catalog.json` to a `catalog-latest` GitHub release. The tool checks for a newer catalog at most once a day and applies it without reinstalling. A new model can reach users within an hour of the gate passing.
- **Code train.** Flagships release weekly (Tuesday) when there are changes. Security fixes ship the same day. Releases go through CI with trusted publishing, so no agent ever holds a PyPI or registry token.

## 5. Maintenance tiers

| Tier | Repos | What the agency does |
|---|---|---|
| Flagship | InferAtlas, Webvoy, PromptVet | features from signals and issues, weekly train, issues answered within a week |
| Light | EvalQuest, Signal Desk | fixes and content when ready |
| Reference | inference-lab, openshell-eks-lab, agent-substrate-lab, agent-promotion-lab | monthly compatibility run, pin bumps only, "tested against X on date" note |
| Archive | everything else | nothing |

Rule: at most 3 flagships. A new idea goes into an existing repo when it fits (the model-intake gate goes into agent-promotion-lab, not a new repo).

## 6. Budgets and limits

- One story per hourly shift, 50 minutes at most, 40 files changed at most per PR.
- Watchers cost nothing on a public repo. On a private repo, a 5-minute cron uses about 8,600 Actions minutes a month.
- Claude scheduled tasks run hourly at most. The 5-minute layer is deterministic on purpose: it notices fast, and the agents act on the next shift.
