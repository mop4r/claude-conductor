# How claude-conductor works

Claude Code stays in charge: it writes the plan, decides who does each piece and reviews the result. The work itself
goes to the other subscriptions you already pay for (OpenAI Codex, Google Gemini through the Antigravity `agy` CLI and
xAI's Grok CLI), each called **headless through its own CLI**. Nothing here is a Claude subagent, and no API key is
needed: every call uses the CLI's normal login and counts against that plan.

## Files

| File | What it does |
|---|---|
| `delegar.py` | one delegation: picks the AI, writes the request, runs the CLI, collects the result, runs the test and the checkers |
| `debater.py` | the reviewer's debate: one question to the frontier models of the other AIs, read-only, in rounds where each sees the others' answers, until consensus or the cap; quota read before every round |
| `escada.py` | the review ladder: picks the rung by complexity and Anthropic quota, runs a read-only headless Claude rung (or another AI, or the debate), carries one chain id with depth and call caps |
| `cotas.py` | reads every plan's usage in % (5-hour window and week) and the weekly pace |
| `clis.py` | how to call each CLI headless and read its answer and token usage |
| `roteamento.json` | the routing table: per task type, groups of equivalent candidates in order; the `debate` key lists the debate slots (frontier model first, cheaper fallback of the same AI after) and their quota limits |
| `local.py` | where things live on this machine (every path has a default and an environment variable) |
| `SKILL.md` | the Claude Code skill that makes delegation the default |
| `bench/` | the benchmark that produced the routing table (`BENCHMARK.md`) |

## One delegation, step by step
1. **Choose.** The task type (`pesado`, `medio`, `simples`, `revisao`) selects a list of groups in `roteamento.json`.
   Each candidate is an AI, a model and a reasoning effort. `cotas.py` reads every plan:
   - above `limite_5h` (80%) of the 5-hour window, or with the week used up (97%): out;
   - weekly headroom = % of the week left − % of time left until renewal. Inside a group, the most headroom goes first;
     an AI spending faster than `folga_minima` (−25 points) moves to the end as a last resort;
   - no reading for an AI (CLI missing, offline): it stays a candidate.
2. **Write the request.** The request goes to `<folder>/.orquestrador/pedido-<id>.md` (kept out of git through
   `.git/info/exclude`, never `.gitignore`), with a preamble: stay inside the folder, no commit/push/merge, never touch
   credentials, read the quality and security skills before writing code (when they are installed), no questions,
   finish with a short summary. The CLI gets only a short instruction that **starts with `[orquestrador]`** and points to
   that file. [TagTeam](https://github.com/mop4r/tagteam) 0.7.5+ never mirrors chats that start with that tag, so
   delegated sessions do not flood Claude's resume list.
3. **Run.** One delegation per folder at a time (a lock file with the owner's PID: a lock whose owner no longer
   exists, such as a delegation killed from outside, is taken over at once; without a readable PID, a lock older than
   the deadline + 10 minutes is). The CLI runs with a deadline per task type; when it expires, the whole process tree is killed (the npm/`.cmd`
   launchers start the real program as a child).
4. **Fall back carefully.** If the CLI failed because of quota, login or account **and changed nothing**, the next
   candidate runs. With several Codex accounts, each account with headroom is its own candidate, from the most to the
   least 5-hour headroom, so the next account comes before the next AI. The call runs with `CODEX_HOME` set to that
   account's folder. If it changed files and then failed, it stops there: two AIs on one delivery is a mix nobody reviewed.
5. **Check.** A review task that changed a file is rejected (`mexeu_em_leitura`). Otherwise the requested test runs
   (as an argument list, never through a shell) and, if installed, the static checkers of the
   [quality and security skills](https://github.com/mop4r/claude-skills-seguranca) run on the changed files.
6. **Report.** One line of JSON on stdout: status, AI, model, effort, seconds, changed files, checker alerts, test
   result and the AI's own summary. The full CLI output and the result stay in `registro/<id>/` for later.

Claude then reads the diff. The skill requires that review before anything is committed.

## Calling each CLI headless

| AI | Command | Prompt | Read-only review |
|---|---|---|---|
| Codex | `codex exec -m <model> --json -C <folder> -c model_reasoning_effort=<e> -` | stdin | `-s read-only` |
| Gemini | `agy --model <model> --output-format json --add-dir <folder> -p <prompt>` | argument (`agy.exe` is native) | `--settings` allowing only `read_file(*)` |
| Grok | `grok -m <model> --reasoning-effort <e> --output-format json --cwd <folder> --prompt-file <file>` | UTF-8 file | `--permission-mode dontAsk` |

- Gemini's effort is part of the model name (`gemini-4-hydrogen-low`); `agy -p` without a screen denies file reads
  unless `read_file(*)` is allowed through `--settings`, and `--mode plan` makes it plan instead of answer.
- Since the Grok CLI 2.x (December 2026) `grok` is a `.cmd` launcher: an argument goes through `cmd.exe`, which replaces
  accented letters and cuts the line above 8191 characters, so the prompt goes by `--prompt-file`.
- Long prompts never go as arguments (Windows caps a command line at 32767 characters).
- Every call gets `ORQUESTRADOR=1` in its environment.

## Reading the quotas

| Plan | Source |
|---|---|
| Claude Code | the file TagTeam's status line writes on every reply (`%TEMP%/tagteam/uso-claude.json`) |
| Codex | the official app-server (`account/rateLimits/read`), through TagTeam's client: % used of 5 h and 7 days, once per account folder (`~/.codex`, `~/.codex-*` with an `auth.json`) |
| Gemini (and Antigravity's separate "Claude and GPT models" quota) | `agy usage` (it reports what is **left**) |
| Grok | the line the CLI logs on every run (`~/.grok/logs/unified.jsonl`, `creditUsagePercent` and the period end); the plan has no 5-hour window there |

Antigravity also runs Claude Opus and Sonnet on its own small quota. Measured: the review scores match Claude Code's,
but 11 reviews of ~12 thousand characters used half of that week. It is a reserve for when Claude Code is out, never for
routine reviews.

## Safety
- The working folder must be inside `CONDUCTOR_WORKSPACE` (default `~/workspace` when it exists, otherwise your
  home), and no folder named like a secrets store (`credenciais`, `credentials`, `secrets`, `.ssh`, `.gnupg`, `.aws`)
  is ever sent.
- The CLIs run with their own approval switches off (`--dangerously-bypass-approvals-and-sandbox`, `--always-approve`,
  `--dangerously-skip-permissions`) because nobody is there to approve: use a separate worktree, never your main
  checkout, and review the diff.
- Nothing is sent anywhere by this repository: each CLI talks only to its own provider, with your own login.

## Settings (`local.py`)

| Variable | Default |
|---|---|
| `CONDUCTOR_WORKSPACE` | `~/workspace` if it exists, otherwise your home |
| `CONDUCTOR_SKILLS` | `~/.claude/skills` (where `qualidade-ao-codar` and `seguranca-ao-codar` are looked for) |
| `CONDUCTOR_TAGTEAM` | TagTeam's `scripts/` inside `~/.claude/skills` (needed only for the Codex quota) |
| `CONDUCTOR_AVALIACAO` | the `avaliacao/qualidade` folder of a claude-skills-seguranca clone (benchmark only) |
