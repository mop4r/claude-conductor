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
- **Who writes the code (14 Dec 2026, `BENCHMARK.md`):** Codex Sol low and Claude Haiku low are in the same group
  (equal score, Haiku twice as fast, on the Claude Code plan with a 60% cap on its 5-hour window); simple tasks also go
  to Grok low and Gemini Hydrogen low. Sonnet and Opus through Antigravity are an emergency reserve (a tiny pool).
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
   Heavy and medium tasks get an automatic read-only pre-mortem with risks phrased only as questions and tests that would prove them covered. Disable it with `--sem-premortem`.
   Types: **pesado** (heavy) = new business logic, concurrency, integrations, hard bugs; **medio** (medium) = a regular
   feature, a fix with a known cause; **simples** (simple) = mechanical work with the code almost given, routine tests,
   searches, conversions; **revisao** (review) = read-only second opinion, changes no file.
   **Forcing model or effort** (measured in `BENCHMARK.md`): high effort did not raise the score of any AI and costs
   twice the quota, so low effort is the default. Gemini Neon and Carbon only for a concrete reason (a context too large
   for Hydrogen); one Carbon task used ~28% of Gemini's 5-hour window. Never Grok `xhigh` (it runs past the deadline).
   A task that came back with defects twice from a cheap AI goes to Codex Sol low before Claude does it.
4. Read the JSON: `status` (`ok`, `teste_falhou`, `falhou`, `prazo`, `sem_ia`, `mexeu_em_leitura`), `arquivos`,
   `alertas` from the checkers, `teste`, `resposta` (the AI's summary). Details in `registro/<id>/`.
   Treat `leu fora da pasta` as a possible sign of copying and check the diff against the other folder before accepting it.
5. **Review:** `git diff` in the folder (only the listed files). Check it against the request and against what usually
   goes wrong (race conditions, clocks, provider errors, migrations, caches, screen states, tests that do not prove the
   rule). Recurring weak spots of delegated work: incomplete pagination or retry, repeated POSTs, missing error states on
   screens, tests that would pass with the bug, the same test block pasted several times (it inflates the test count:
   list duplicated test names before trusting "N passed"). A diff too large to read carefully = ask for it in parts.
6. Defect found: a new delegation to the **same AI** with the exact defect (file, line, what to expect), or fix it inline
   if it is small. Two rounds without fixing it: Claude does it.
7. Approved: commit and follow the project's normal flow.

## Debate: the reviewer asks the frontier models of the other AIs
When Fable reviews something (a review agent, or the advisor of Opus), it can take a finding, a doubt or a conclusion
with high stakes to the frontier models of the other subscriptions and let them debate it until there is a definitive
answer. It runs the other AIs' CLIs read-only, like a `revisao` delegation: it is not a Claude subagent.
```
python -I <this skill>/debater.py --pasta <code folder> --pergunta <question.md> [--rodadas 2] [--ver]
```
- **Who:** by default Codex `gpt-6.3-astra` and Gemini `gemini-4-carbon-medium` (`roteamento.json`, key `debate`).
  Round 1: each answers alone, with evidence. Round 2 and on: each sees every answer of the round before and says
  whether it agrees, with the evidence that decides. It stops at consensus (everyone says `CONSENSO: sim` after seeing
  the others) or at the cap (`rodadas`, at most `rodadas_max` = 3).
- **Quota first:** quota is read again before every round. The frontier models carry stricter limits of their own
  (Astra: 5-hour window under 60%, weekly headroom above -10; Carbon: under 55% and above -10), because they eat more
  of the same subscription window. Over that, the slot falls back to the cheaper model of the same AI (`gpt-6.2-sol`
  medium, `gemini-4-hydrogen-high`), marked `rebaixado`; a slot with nothing left sits out, with the reason in `fora`.
  Before a series of debates, run `python -I cotas.py` and say in one line how the plans look.
- **The question file:** the claim under debate, the evidence so far (file:line), what would prove it wrong, and the
  exact question. No secrets. One claim per debate: several doubts = several debates, most important first.
- **Reading the result** (`status`): `consenso` (the verdicts converged), `sem_consenso` (positions and evidence of
  each side: decide on the evidence, not on the vote), `opiniao_unica` (only one model could answer), `sem_ia`,
  `mexeu_em_leitura` (someone changed a file: discard and report). The full answers stay in `registro/<id>`.
- **The reviewer decides.** The debate is evidence, not a verdict: the reviewer checks the decisive evidence itself
  and writes in its report which findings went to debate, what each model concluded and what changed its mind.
- **When:** a finding the reviewer is not sure of, a "bloqueia"/"alta" finding before reporting it, or a conclusion
  that would change the plan. Not for every line: each debate costs up to 6 calls of the most expensive models.
- **Launching a Fable reviewer:** say in its prompt that it may use `debater.py` (path, the rule above, the quota
  check) and that it must report which findings went to debate and the outcome.

## Review ladder: cheaper models ask a stronger one only when they need it
Haiku, Sonnet, Opus and Fable keep the delivery quality of the rung above by asking it for a review only when the work
needs it, through `escada.py` (it is not a Claude subagent: it runs `claude -p` and the other AIs' CLIs):
```
py -3 -I <this skill>/escada.py --pasta <code folder> --de <haiku|sonnet|opus|fable> --complexidade <media|alta|critica> [--confirmacao-final] --pergunta <question.md | ->
```
- **Which rung:** `media` goes to gpt-6.3-astra low (the `externo_leve` list; since 14 Dec 2026 it found all 4 high
  defects of a real change in 98 s where Opus found none; with no external quota, Opus answers); `alta` goes to one external frontier reviewer (gpt-6.3-astra, the
  `externo` list: measured on 14 Dec 2026 it found on a real change what the debate found, in a quarter of the calls);
  `critica` goes straight to the debate (`debater.py`: gpt-6.3-astra and gpt-6.2-sol medium on different Codex accounts,
  plus Gemini hydrogen high when it has headroom; Carbon left on 14 Dec 2026, too much quota) (skipping rungs
  is safer than climbing one by one); a caller already at or above that rung goes one up, and from Opus the next rung
  is the debate. It never goes down.
- **Fable only breaks ties** (since 10/12/2026: on 10/12 the debate found as many real defects as Fable rounds, at no
  Claude cost, while each Fable review round used 15 to 22% of the 5-hour window): it answers only when the debate
  ends without consensus, with a single answer or with none (it gets the debate's answers to decide), or with
  `--confirmacao-final`, a single final confirmation round on a critical change. Without Fable quota, Opus breaks the
  tie if the caller is below it. `fable_so_desempate: false` in `roteamento.json` restores Fable as a direct rung.
- **Reviewers only find** (`debater.SO_ACHA`, in every reviewer prompt): each defect with file:line, what breaks and
  when, without writing the fix. Measured in `bench/revisao`: the same quality as find-and-fix, at the lowest cost;
  the fix goes to Codex Sol through `delegar.py`, and Claude reads the diff and runs the tests and mutants.
- **Anthropic quota first:** each Claude rung has its own limit (`roteamento.json`, key `escada`; Fable, the most
  expensive, the strictest: 50% of the 5-hour window). Without quota, the Opus rung becomes a frontier reviewer of another AI (Codex Astra,
  Gemini Carbon or Neon, each within its own limit, then the cheaper fallbacks) and the Fable rung becomes the debate
  straight away. A Claude quota reading older than 30 min counts as unknown (the status line does not run headless).
- **A Claude rung** runs headless on the plan (no API key), without the user's hooks (`--setting-sources project`),
  without saving the session, in `dontAsk` mode with only Read, Grep, Glob and this script allowed: it can read the
  code and climb one more rung, never write. It ends with `VEREDITO:` and `CONFIANCA:`.
- **Chain guards:** one chain id (`ESCADA_CADEIA`) through every nested call, depth cap 4, at most 6 calls per chain,
  everything in `registro/<chain>/`.
- **When to climb** (the rule in the global CLAUDE.md): before "done" on concurrency, transactions, money,
  permissions, data that can be lost or duplicated, migrations, production, or code with a past incident; when the
  root cause is uncertain; after two failed attempts at the same spot. Not for visual or text changes, or when an
  executed proof already exists.
- **The caller decides.** The answer is evidence to check, not an order; tell the user in one line that a review
  happened and by whom.
- **Rounds for risky work, without being asked (since 15 Dec 2026): panel, one fix, directed check, cap of 2.**
  Six serial rounds of a single blind reviewer did not converge on a real change; a parallel panel found 12 to 15 of
  the 22 defects that only showed up in rounds 2 to 6. Round 1 is `painel.py` (see "Review panel" below); the caller
  merges duplicates, keeps `alta`/`bloqueia` only with a failing test (no possible proof: `debater.py`), and sends all
  fixes in one delegation; round 2 is `painel.py --rodada 2`. A 3rd round only if round 2 found a new high design
  defect; after that, ask the user whether to continue, saying what is still open. Low findings are written down.
  The Stop hook `rodadas_lembrete.py` (skill `qualidade-ao-codar`) enforces it. A false claim in the spec or plan is a
  finding like any other.
- **Haiku and Sonnet on risky topics always climb once**, even when they say they are sure: measured on 10 Dec 2026,
  Haiku got a production concurrency question wrong twice (once writing "premise confirmed") and did not climb on its
  own. A `Stop` hook in the `qualidade-ao-codar` skill (`escada_lembrete.py`) hands the stop back with the ladder
  command when that is missing.

## Review panel (round 1) and directed check (round 2)

Run the panel against a clean worktree with the change committed.

```text
py -3 -I painel.py --pasta <worktree> --base <ref> --pedido <context.md> [--front] [--saida <directory>] [--ver]
py -3 -I painel.py --pasta <worktree> --base <ref> --pedido <context.md> --rodada 2 --achados <findings.md> --antes <ref-before-fixes>
```

- **Round 1.** AM (Astra medium), SM (Sol medium) and AL (Astra low) review in parallel. Add Hydrogen with
  `--front`. Reviewers only report findings. The caller reads `todos.md` and merges duplicates. Count an `alta` or
  `bloqueia` finding only with a test that fails on the defect. If no test can prove it, take the finding to `debater.py`.
- Fix the findings together in a single delegation. For each finding, add the failing test and verify that it kills
  a mutant that reintroduces the defect. Send findings marked `antigo` to a separate delivery.
- **Round 2.** Pass the consolidated findings with `--achados` and the commit before the fixes with `--antes`.
  Reviewers check that each fix covers every path, look for new defects caused by the fixes, and search the full
  change for variants of the same classes.
- Stop after two rounds. Run a third only if round 2 finds a new high-severity design defect, then ask the user
  whether to continue.

## Several Codex accounts at once
Each Codex account lives in its own folder, all logged in at the same time: `~/.codex` (the default) plus any
`~/.codex-<name>` that has an `auth.json`. The Codex CLI picks the folder from `CODEX_HOME`, and the orchestrator sets
it per call.
- **Quota:** `cotas.py` reads every account (`codex`, `codex-2`…).
- **Delegation:** `delegar.py` tries the accounts from the most to the least 5-hour headroom. An account that runs out
  in the middle (quota error, nothing changed) passes the turn to the next account, then to the next AI.
- **Debate:** when a slot has no model with quota (Gemini out, say), `debater.py` fills it with Codex from another
  account and the other model of the Codex slot (Astra ↔ Sol). Two different models think less alike than two copies.
- **Limits:** the AIs in `roteamento.json` → `contas_trocaveis` (today: Codex) go **until an account is really used up**
  (100% of the 5-hour window or of the week), not to the 80% cap of the others, and the weekly pace does not hold them
  back. Only when **every** account is full does the reason say `troque de conta`; then tell the owner in one line.
- **Add an account:** run `CODEX_HOME=~/.codex-N codex login --device-auth` in the background. Paste the link and code
  it prints in the chat. Device login uses no local port, so several can run at once. Check it with
  `CODEX_HOME=~/.codex-N codex login status`.
- **Never `codex logout`:** it drops an account another session may be using. The JSON and `registro/` name the
  account by folder (`codex-2`), never by e-mail.

## Never
- Put a secrets folder, a `.env` or a token in the request; paste a secret into it.
- Send the same folder to two AIs at once, or continue with another AI on top of a half-finished delivery.
- Skip the review because the test passed.
- Use Gemini Neon by default (it burns quota): only when the routing or Claude asks for it.

## Common errors
| Symptom | Cause | Fix |
|---|---|---|
| `escada.py --ver` said `fable` while the Anthropic quota was almost gone | before 0.4.1 the preview showed the rung by complexity, not the real route | fixed: `--ver` shows `rota` (claude, externo or debate) from the same routing the run uses |
| `sem_ia` | every AI above 80% of its 5-hour window (100% for each Codex account), or its week is used up | add a Codex account (see above), wait for the renewal (`cotas.py` says when) or do it inline |
| `teste.fim` says `comando não encontrado: mvn` (or `gradle`, `npx`) on Windows | `--teste` runs without a shell, and on Windows these tools are `.cmd` launchers | write the launcher name: `mvn.cmd`, `gradle.bat`, `npx.cmd`, `npm.cmd`; set `JAVA_HOME` (or other env) in the shell that starts `delegar.py`, it is inherited |
| `status: falhou`, no file changed, `saida-codex.txt` ends in `stream disconnected before completion` after `Reconnecting... 5/5` | provider-side error on the OpenAI stream, not the request | run the same delegation again (same request); if it repeats, wait a few minutes or let it fall to another account |
| Two parallel deliveries both built the same shared piece (schema, migration, model, a component) and collide | both requests quoted the shared contract, and each AI implemented all of it | in parallel requests, say which folder owns each shared file and list the files the other must NOT touch; review the overlap before merging |
| Grok `Cannot use this model` | the CLI changed model names | `grok-4.7` plus `--esforco`; see `grok models` |
| A delegated conversation shows up in Claude's resume list | the first request lost the `[orquestrador]` tag | `delegar.py` always starts the instruction with it; TagTeam 0.7.5+ skips those chats |
| A read-only review comes back `mexeu_em_leitura` listing a file, but `git diff` shows nothing | Claude itself committed or edited in the delegated folder while the other AI was running, so the before/after snapshot changed | while a delegation runs, do not touch its folder (no commit, no edit); commit before delegating. Check `git diff` and `git log` before blaming the AI |
| Grok receives `?` instead of accented letters | the prompt went as a command-line argument through a `.cmd` launcher | fixed: the prompt goes by `--prompt-file` (UTF-8) |
| A delivered file gained a BOM on its first line (the diff shows a change in line 1 that is not yours) | the delegated AI wrote the file through a shell with a non-UTF-8 default encoding | in the review, check the first bytes of each delivered file (`head -c3 file \| od -c`) and strip the BOM before the commit; lost accents (`?` or U+FFFD in place of a letter) already come back as an alert |
| `account/read failed … routing discovery` from Codex | stale login of one account | log that account in again: `CODEX_HOME=<its folder> codex login --device-auth` (never `codex logout` on an account another session may be using) |
| `cotas.py` shows no `codex` row although the accounts are logged in | the quota server got the account folder as a path object; the process environment only takes text (before 0.5.0) | fixed: the folder goes as text |
| Long read-only analysis (10k+ lines to read and report on) comes back `ok` but partial or empty, in under a minute | Codex `gpt-6.1-terra` low gives up on long reading (seen twice: 29 s and 61 s, "não li todos") | split the scope into ~5-10k-line parts and send them to Gemini Hydrogen (about 2 min each) or Codex Sol low (about 8 min); always check the report lists every file in scope |
| A delegated writer finishes a large task suspiciously fast, and its tests carry names from another branch or a later version | the CLI sandbox lets the AI read anything on disk; it found a sibling folder (another worktree, the main checkout) with a finished version and copied it ("reused what was already in the project") | keep benchmark copies and parallel worktrees away from folders that hold other versions of the same code; when a result looks too good, grep the diff for names that only exist elsewhere and read the CLI output for paths outside the folder |
| A security review comes back `ok` in ~25 s saying it can review controls defensively but will not look for vulnerabilities in a system in production, with no findings | `gpt-6.3-astra` (low and medium) refuses security-vulnerability review of a live system, even for the owner's own code with a defensive framing (seen 15 Dec 2026 on 21 of 21 units); `gpt-6.2-sol` medium and Gemini Hydrogen high accept the same request | send security reviews to `gpt-6.2-sol` medium, with Hydrogen high as the second family; do not reword the request to get past the refusal; treat a fast `ok` without findings as a failed review, not a clean one |
| A delivered "cannot be done" reason is false (e.g. "needs the external sync on" for an operation that never calls it), or the AI also edited entries outside its assigned list | the delegated AI guessed instead of reading the code, and a shared file let it touch neighbours | before accepting any "skipped"/"impossible" item, open the route or function it names and confirm the reason; when merging parallel deliveries of one shared file, merge per entry from the common base and, if both sides changed an entry, keep the one that actually does the work |
| `painel.py` said "nada acima de baixa" in under a minute, every reviewer answer only a few hundred bytes | the reviewers could not open a terminal (Codex sandbox setup helper failing when several start in the same second) and asked for the request to be pasted; before 15/12/2026 that counted as a clean review | fixed: every reviewer must end with `CONCLUSAO: limpo|achados`, an answer without it is `falhou` and the round prints `INCOMPLETA`; reviewers start 10 s apart (`escalonar_s`). Never accept a clean round without opening `todos.md` when the answers are tiny |
| `painel.py` prints `INCOMPLETA` again on the retry, every reviewer `falhou` in 20 to 45 s, and `saida-codex.txt` shows `orchestrator_helper_exit_nonzero: setup helper exited with status Some(1)` on every command | the Windows read-only sandbox stopped opening the terminal for the session (it can stay broken for hours; write-mode delegations keep working) | start `painel.py` (or `delegar.py --tipo revisao`) with `CONDUCTOR_LEITURA_SEM_SANDBOX=1`: the reviewer runs without the sandbox and any file it changes is reported as `mexeu_em_leitura`; turn it off once the sandbox works again |
