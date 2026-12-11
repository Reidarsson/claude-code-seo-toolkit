# Automation starter: CLAUDE.md rules, folder layout, cost gate

From **AI SEO In Detail, Episode 48: Automate the Whole Analysis With Claude Code** (youtube.com/@AISEOInDetail)

Automate the collecting, gate the spending, keep the decisions human. Everything that collects, stores, joins and flags
data can be automated. Everything that decides stays with a person: approving paid calls, choosing what to act on,
shipping changes, reading verdicts.

## What's in the folder

```
automation-starter/
  CLAUDE.md                               the rules that must never be broken, a starting list from this series
  .claude/skills/weekly-analysis/SKILL.md the weekly procedure, step by step; it implements nothing
  scripts/
    cost_gate.py                          estimate + balance check + stop until GO (included)
    pull_gsc.py                           bring your own: one script, one job
    pull_ga4.py                           bring your own: hostname filter always on
    index_sample.py                       bring your own: with a control site
    serp_snapshot.py                      bring your own: paid, behind the gate
    build_report.py                       bring your own
  cache/                                  raw API JSON per date
  data/analysis.db                        created by your scripts
  reports/                                dated reports you read on Monday
```

Only `cost_gate.py` is included in `scripts/`. The five others are named because `CLAUDE.md` and the skill refer to them:
use the scripts from the series and adapt the names:

| Name here | Use |
|---|---|
| `pull_gsc.py` | Episode 4 `gsc_pull.py`, then Episode 5 `load_gsc.py` to put it in the shared database (copy the whole Episode 5 folder: the scripts use its other files) |
| `pull_ga4.py` | Episode 5 `ga4_pull.py` |
| `index_sample.py` | Episode 17 `index_sample.py` |
| `serp_snapshot.py` | Episode 27 `serp_snapshot.py fetch ... --live` (it has its own cost gate too) |
| `build_report.py` | your own: ask Claude Code for it, with the report template from Episode 45 |

 Keep this order in each of them: raw
response to `cache/` first, database second. You never pay twice for the same data, and when a number looks strange you
can go back to exactly what the API said that day.

This is the workspace from episode 6. That template's database is called `data/seo.db`; rename one or the other, it is
the same file. Keys stay outside the folder, in environment files the scripts read at runtime.

## `cost_gate.py`

**Cost: $0.** It makes one free call, the DataForSEO balance check, and only with credentials set. It never calls a paid
endpoint. Exit code 0 means the paid step may run, 3 means it may not.

```bash
export DATAFORSEO_LOGIN="your-api-login"        # environment variables only; never in the file
export DATAFORSEO_PASSWORD="your-api-password"

python3 scripts/cost_gate.py selftest            # offline, stub API, no key needed
python3 scripts/cost_gate.py plan --serp 120 --depth 10 --volume-tasks 1
```

```
Planned: 120 live SERP calls (depth 10) + 1 search volume task. Cached, not paid for: 0.
Estimated: ~$0.57
Balance: $25.00
Waiting for GO. Type GO to continue:
```

(The balance above is an illustration. 120 calls at $0.004 plus one task at $0.09 is $0.57.)

- Only the exact word `GO` counts, and only typed in a real terminal. A scheduled job or an agent has no terminal, so it
  stops. Piped input is refused. That is how the agent is kept from approving its own spending.
- Unknown balance, or a balance below the estimate: it stops. It fails closed.
- `--cached` subtracts results-page calls you already hold. Check the cache first.
- Unit prices are at the top of the file, as of Dec 2026. Check current pricing and edit them there.

Three habits keep costs low: check the cache before calling, use the smallest depth that answers the question, and run
the small validation task before any big volume run.

## Scheduling

Free parts only: a daily pull, a weekly index sample, a weekly report. Paid calls never run on a schedule. How you run
Claude Code from a scheduled job changes between versions, so check its current documentation rather than copying a
command from here. Keep the set of things a scheduled run may do small.

Two pitfalls. Do every step by hand at least once before you automate it, or you will not notice when the automated
version is wrong. And keep the report short, with changes and alerts at the top: a report nobody opens is worse than
none, because it feels like monitoring.

## What was checked and what was not

- `selftest` passes, offline. The live balance call was not run for this kit. Endpoint and the field
  `tasks[0].result[0].money.balance` are the ones used in the episode 3 script.
- The "under half the median of the last four weeks" alert in the skill is a rule of thumb of this kit; the episode says
  "far fewer than usual".
- The location and format of `CLAUDE.md` and `.claude/skills/<name>/SKILL.md` follow Claude Code's conventions. They can
  change: check the current documentation.

---
All names are made up; example-shop.test is a demo domain. No keys included. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
