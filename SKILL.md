---
name: claude-conductor
description: Required before writing, changing, testing or researching code yourself in any repository - delegate the work to Codex, Gemini (agy) or Grok through their CLIs with delegar.py, then review the diff yourself. Use whenever a task, plan increment, bug fix, test, refactor, search across files, log collection or code review could be done by another AI, to save Claude tokens while keeping quality. Also use when the user mentions the orchestrator, claude-conductor, orquestrador, delegar, subscription quotas (Codex, Gemini, Grok, Claude), usage limits, or which AI/model/effort to use.
---

# claude-conductor: Claude plans and reviews, Codex / Gemini / Grok write the code

## Why
Claude Code is the most expensive plan to spend. Measured in December 2026 (see `BENCHMARK.md`): Opus implementing a
task costs about US$ 0.79 of Claude usage; delegating it and only reviewing the diff costs about US$ 0.07 (90% less),
with similar quality when the work goes to Codex `gpt-6.2-sol` at low effort. The other subscriptions (Codex, Gemini,
Grok) are paid for anyway: the orchestrator spends them first, without letting any of them run out before the week ends.

## Rules
- **Default: delegate.** Implementing a plan step, a fix, a test, a refactor, a search across many files, collecting
  logs, a conversion: send it to another AI with `delegar.py`. This is not a Claude subagent: it runs the other AI's CLI.
- **Not worth delegating:** anything smaller than writing the request (a one- or two-line fix, a config tweak, a
  question). Do it inline.
- **Stays with Claude:** spec, plan, architecture decisions, the review, anything that needs Claude's own MCP servers or
  connectors, and anything that touches credentials.
- **Every delegated delivery is reviewed by Claude** (read the diff) before it is committed. Tests passing is not a
  review.
- **Quota is part of the decision:** every plan must last the whole week and no 5-hour window should run out.
  `delegar.py` already picks by quota (`cotas.py`); before a large batch, run `python -I cotas.py` and tell the user in
  one line how the plans look.

## How to delegate
1. Work in a separate folder (a git worktree or branch folder), never the main checkout. One delegation per folder at a
   time (`delegar.py` locks it); for parallel work, one folder per task.
2. Write the request in a `.md` file outside the project: goal, files, acceptance criteria, test command, what NOT to
   do, and the context the other AI does not have (project rules that matter for this task). No secrets.
3. Run it (in the background when it may take more than ~2 minutes):
   ```
   python -I <this skill>/delegar.py --pasta <folder> --pedido <request.md> --tipo <pesado|medio|simples|revisao> --teste "<command>"
   ```
   `--teste` runs without a shell: no `&&`, `|`, `;` or redirection, except a leading `cd <subfolder> && <command>`
   (kept inside the folder), e.g. `--teste "cd frontend && npm.cmd test"`.
   `--ver` shows the choice without running; `--ia/--modelo/--esforco` force a choice (only with a reason).
   Types: **pesado** (heavy) = new business logic, concurrency, integrations, hard bugs; **medio** (medium) = a regular
   feature, a fix with a known cause; **simples** (simple) = mechanical work with the code almost given, routine tests,
   searches, conversions; **revisao** (review) = read-only second opinion, changes no file.
   **Forcing model or effort** (measured in `BENCHMARK.md`): high effort did not raise the score of any AI and costs
   twice the quota, so low effort is the default. Gemini Neon and Carbon only for a concrete reason (a context too large
   for Hydrogen); one Carbon task used ~28% of Gemini's 5-hour window. Never Grok `xhigh` (it runs past the deadline).
   A task that came back with defects twice from a cheap AI goes to Codex Sol low before Claude does it.
4. Read the JSON: `status` (`ok`, `teste_falhou`, `falhou`, `prazo`, `sem_ia`, `mexeu_em_leitura`), `arquivos`,
   `alertas` from the checkers, `teste`, `resposta` (the AI's summary). Details in `registro/<id>/`.
5. **Review:** `git diff` in the folder (only the listed files). Check it against the request and against what usually
   goes wrong (race conditions, clocks, provider errors, migrations, caches, screen states, tests that do not prove the
   rule). Recurring weak spots of delegated work: incomplete pagination or retry, repeated POSTs, missing error states on
   screens, tests that would pass with the bug, the same test block pasted several times (it inflates the test count:
   list duplicated test names before trusting "N passed"). A diff too large to read carefully = ask for it in parts.
6. Defect found: a new delegation to the **same AI** with the exact defect (file, line, what to expect), or fix it inline
   if it is small. Two rounds without fixing it: Claude does it.
7. Approved: commit and follow the project's normal flow.

## Never
- Put a secrets folder, a `.env` or a token in the request; paste a secret into it.
- Send the same folder to two AIs at once, or continue with another AI on top of a half-finished delivery.
- Skip the review because the test passed.
- Use Gemini Neon by default (it burns quota): only when the routing or Claude asks for it.

## Common errors
| Symptom | Cause | Fix |
|---|---|---|
| `sem_ia` | every AI above 80% of its 5-hour window, or its week is used up | wait for the renewal (`cotas.py` says when) or do it inline |
| Two parallel deliveries both built the same shared piece (schema, migration, model, a component) and collide | both requests quoted the shared contract, and each AI implemented all of it | in parallel requests, say which folder owns each shared file and list the files the other must NOT touch; review the overlap before merging |
| Grok `Cannot use this model` | the CLI changed model names | `grok-4.7` plus `--esforco`; see `grok models` |
| A delegated conversation shows up in Claude's resume list | the first request lost the `[orquestrador]` tag | `delegar.py` always starts the instruction with it; TagTeam 0.7.5+ skips those chats |
| Grok receives `?` instead of accented letters | the prompt went as a command-line argument through a `.cmd` launcher | fixed: the prompt goes by `--prompt-file` (UTF-8) |
| A delivered file gained a BOM on its first line (the diff shows a change in line 1 that is not yours) | the delegated AI wrote the file through a shell with a non-UTF-8 default encoding | in the review, check the first bytes of each delivered file (`head -c3 file \| od -c`) and strip the BOM before the commit; lost accents (`?` or U+FFFD in place of a letter) already come back as an alert |
| `account/read failed … routing discovery` from Codex | stale login | `codex logout; codex login` |
| Long read-only analysis (10k+ lines to read and report on) comes back `ok` but partial or empty, in under a minute | Codex `gpt-6.1-terra` low gives up on long reading (seen twice: 29 s and 61 s, "não li todos") | split the scope into ~5-10k-line parts and send them to Gemini Hydrogen (about 2 min each) or Codex Sol low (about 8 min); always check the report lists every file in scope |
