# Benchmark: which AI, model and effort for which task

Measured on 7–8 December 2026 with `bench/`. The routing table in `roteamento.json` comes from these numbers.

## Method
- **Tasks:** the realistic bug-class tasks from the evaluation suite of
  [claude-skills-seguranca](https://github.com/mop4r/claude-skills-seguranca) (`avaliacao/qualidade/real.py`): small
  fake projects where the obvious change ships a real-world bug (pagination that stops early, a POST repeated on retry,
  a cache that serves a stale warning, a screen stuck on "loading", null treated as zero…).
- **Arms:** each CLI × model × reasoning effort, plus Claude Sonnet and Claude Opus as the reference.
- **Blind review:** every delivery was reviewed by Claude Opus without knowing who wrote it: a score from 0 to 10 and
  "could ship as is" yes/no.
- **Cost at the source:** each plan's usage (in % of its 5-hour window and of its week) was read before and after every
  run (`cotas.py`), so the cost is what each subscription actually spent, not a token estimate.
- One run per task: a difference of up to ~0.5 in the score is noise.

## Results on the 6 hardest tasks (same yardstick for all)

| Arm | Score | Approved | s/task | 5-h window/task | week/task |
|---|---|---|---|---|---|
| Codex gpt-6.2-sol **low** | **8.0** | 3/6 | 94 | 1.2 pt | 0.33 pt |
| Claude Sonnet (reference) | 7.9 | 3/6 | 44 | Claude plan | |
| Codex gpt-6.2-sol high | 7.8 | 2/6 | 219 | 2.3 pt | 0.33 pt |
| Codex gpt-6.2-sol medium | 7.8 | 4/6 | 159 | ~1.8 pt | ~0.25 pt |
| Claude Opus (reference) | 7.7 | 5/6 | 118 | Claude plan | |
| Codex gpt-6.1-terra low/high/xhigh | 7.3 | 2/6 | 60–128 | 0.7–1.2 pt | 0.17 pt |
| Gemini hydrogen **low** | 7.2 | 2/6 | **42** | **0.5 pt** | ~0 |
| Gemini hydrogen medium | 6.3 | 3/6 | 86 | 1.3 pt | 0.33 pt |
| Grok 4.7 high | 6.3 ¹ | 3/6 | 760 | – | ~1.0 pt |
| Grok 4.7 low | 5.8 | 3/6 | 177 | – | ~0.5 pt |
| Gemini neon (high) | 5.8 | 1/6 | 365 | ~3.3 pt | ~0.7 pt |
| Gemini hydrogen high | 5.7 | 2/6 | 200 | ~2.0 pt | ~1.3 pt |
| Grok 4.7 xhigh | – | – | 2700–3500 (past the deadline) | – | – |
| Gemini carbon | 8.0 (1 task) | 1/1 | 621 | **28 pt** | 7 pt |

On the 11 tasks (all but `migration`, whose review hangs): Sonnet 8.0, Opus 8.0, Codex sol 7.9, Codex terra 7.3,
Grok high 7.0 ¹, Gemini hydrogen medium 7.0, Neon 6.7.

¹ Part of the Grok high runs received the prompt with broken accents (the Grok CLI 2.x is launched through a `.cmd`, and
the prompt went as a command-line argument through `cmd.exe`), and the deadline did not stop the real process, so some
ran past 900 s. Both are fixed; the re-measurement below scored lower, not higher.

### Grok high re-measurement (8 Dec 2026)
Same 11 tasks, prompt by `--prompt-file` (UTF-8), the 900 s deadline killing the whole process tree, same blind Opus
review:

| Run | 6 tasks | 11 tasks | Approved (11) | Seconds/task | Past the deadline |
|---|---|---|---|---|---|
| Before the fixes | 6.3 | 7.0 | 6/11 | 728 | runs not cut |
| Re-measured | 4.5 | 6.0 | 5/11 | 634 | 3 of 11 cut at 900 s |

The broken accents were not what held Grok back: with a clean prompt and a real deadline it still misses the hard
tasks (`paginacao` and `resil-anexos` scored 0, cut at the deadline). Its place in the routing does not change: simple
tasks at low effort, last resort for the others.

### gpt-reserve (14 Dec 2026)
A hidden Codex model ("Fast and affordable agentic coding model") that showed up in the catalogue on 14 Dec. Same 6
tasks, low effort, against Sol low in the same run (alternated, so each run has its own quota reading), same blind Opus
review:

| Arm | Score | Approved | s/task | 5-h window/task | week/task |
|---|---|---|---|---|---|
| Codex gpt-6.2-sol low | 8.2 | 5/6 | 131 | 1.5 pt | 0.17 pt |
| Codex gpt-reserve low | 6.0 | 1/6 | 97 | 0.7 pt | 0.17 pt |

Half the 5-hour window and a bit faster, but it misses the hard cases (paginacao, cache-aviso, post-repete: 5).
Not added to the routing: Sol low stays the default for code.

### Anthropic models through Claude Code and Antigravity, and the reviewers (14 Dec 2026)
Same 6 hard tasks and blind Opus review; cost read before and after each run (Claude Code: the status-line file;
Antigravity: `agy usage`, which has its own "Claude and GPT models" windows, separate from Gemini).

| Arm | Score | Approved | s/task | Cost/task |
|---|---|---|---|---|
| Codex gpt-6.2-sol low | 8.2 | 5/6 | 131 | 1.5 pt of a Codex 5-h window |
| **Claude Haiku low (Claude Code)** | **8.0** | 4/6 | **70** | **~0.2 pt of the Claude Code 5-h window** |
| Claude Haiku high | 7.4 | 4/6 | 170 | ~0.8 pt |
| Claude Haiku medium | 7.3 | 4/6 | 132 | ~0.7 pt |
| Claude Sonnet low/medium/high (Antigravity) | 3 to 8 (6 runs) | 1/6 | 25-340 | ~16 pt of the agy Claude 5-h window and ~8 pt of its week |

Easy tasks (`reserva`, `relogio`, `envio-tela`, `nulo-nao-e-zero`; `lista-dono` review does not finish for anyone):
Sol low 8.75 (4/4, 105 s), Haiku low 8.5 (3/4, 55 s), Grok 4.7 low 8.25 (3/4, 136 s).

Reviewers, find-only, same fixer (Codex Sol low): on the seeded projects (`bench/revisao`) Haiku, Sonnet, Opus, Codex
gpt-6.3-astra alone and the debate all found every defect (7/7 and 10/10) and no bait, so that test no longer
separates them. On a real, hard change (the first version of a 1 400-line feature with concurrency defects, whose
first debate round found 4 high and 8 medium defects): Haiku found 2 of them, Sonnet 3, **gpt-6.3-astra alone 9**
(all 4 high) plus 6 real ones the debate only found in later rounds, in one call of 181 s, against the debate's 4
frontier calls.

Decisions:
1. Haiku low joins Codex Sol low in the same group for heavy and medium code (whichever has more weekly headroom goes
   first), with a 60% limit on the Claude Code 5-hour window so the interactive session is never starved.
2. Simple tasks: Haiku low, Grok 4.7 low and Gemini Hydrogen low in one group.
3. Review ladder: `alta` goes to one external frontier reviewer (gpt-6.3-astra); the debate stays for `critica` and
   for disputed findings. Read-only second opinions (`--tipo revisao`) also go to gpt-6.3-astra.
4. Sonnet and Opus through Antigravity are an emergency reserve only: the pool there lasts about a dozen tasks a week.
5. Higher effort still does not buy quality (Haiku high/medium below low), so low stays the default.

### Overnight round: repeats, more writers, every reviewer on the same real change (14 Dec 2026)

**Repeat runs (noise).** Codex Sol low and Claude Haiku low ran the 6 hard tasks a second time, same blind Opus
review: Sol 8.2 → 7.4 (5/6 → 2/6), Haiku 8.0 → 7.7 (4/6 → 3/6). Averages: Sol 7.8 (7/12), Haiku 7.85 (7/12). The
same arm moves up to 0.8 between runs, so **differences under ~0.8 on 6 tasks are noise**; Sol and Haiku are tied.

**More writers (hard tasks, one run each):**

| Arm | Score | Approved | s/task | 5-h window/task |
|---|---|---|---|---|
| Codex gpt-6.3-astra low | 7.6 | 3/6 | 96 | 1.2 pt |
| Gemini hydrogen medium | 7.3 | 3/6 | 75 | 1.2 pt |

Neither beats Sol low or Haiku low; hydrogen medium equals hydrogen low (7.2) at more quota. Easy tasks: Grok 4.7
`low-fast` 8.2 (2/4, 82 s) against Grok 4.7 low 8.2 (3/4, 136 s): same score, faster.

**Java on a real codebase** (two small tasks cut from real commits, hidden tests written beforehand): Haiku low and Sol
low both passed every hidden test (11/11 and 6/6). Haiku took 69 s and 74 s, Sol 159 s and 319 s. An external
reviewer found nothing above low in three of the four deliveries and one medium in Haiku's.

**Every reviewer on the same real change** (the first version of the 1 400-line feature above; yardstick: the first
debate round's consolidated list, 4 high and 9 medium defects, all confirmed and later fixed):

| Reviewer | High found | Medium found | Extra findings (unchecked) | Time | Cost |
|---|---|---|---|---|---|
| Codex gpt-6.3-astra medium | 4/4 | 5/9 | 6 | 181 s | Codex quota |
| Codex gpt-6.2-sol medium | 4/4 | 4/9 | 1 | 251 s | Codex quota |
| Codex gpt-6.3-astra low | 4/4 | 1/9 | 3 | 98 s | Codex quota |
| Gemini hydrogen high | 1/4 (as medium) | 3/9 | 2 | 375 s | Gemini quota |
| Gemini hydrogen medium | 0/4 | 1/9 (as low) | 1 | 202 s | Gemini quota |
| Claude Opus (headless) | 0/4 (1 seen, rated low) | 1/9 | 2 | 383 s | US$ 3.69 |
| Claude Fable | 2/4 (rated low) | – | – | – | US$ 3.33 |
| Claude Sonnet | 3 in total | | | | US$ 1.60 |
| Claude Haiku | 2 in total | | | | US$ 0.49 |
| Gemini carbon medium | no answer in the 15-min deadline | | | 900 s | Gemini quota (the most expensive model) |

Opus also wrote that the role filter "works", which was one of the four high defects. **Judging is a different
skill:** asked to sort 11 findings into "fix now" or not, Opus got 4/4 right, Fable 3/4, Sonnet 3/4.

Decisions (proposed, waiting for the owner):
1. Writing code: no change. Haiku low and Sol low stay in the same group; hydrogen stays at low; Astra low adds
   nothing as a writer.
2. Review: no change to the `revisao` route (Astra medium, then Sol medium, then hydrogen high), now with data.
3. Ladder: the `media` rung goes to Astra low (all high defects in 98 s, no Claude quota) instead of Opus; Opus keeps
   judging the findings and the final word.
4. Debate: Carbon leaves (no answer in time, heavy quota); the debate becomes Astra medium + Sol medium, with
   hydrogen high as a third voice when Gemini has headroom.
5. Simple tasks: Grok `low-fast` instead of Grok low (same score, 40% faster).

## Conclusions
1. **More effort did not buy quality on these tasks.** Sol low = medium = high (7.8–8.0) at half the 5-hour window of
   high; Terra scores 7.3 at low, high and xhigh; on Gemini, hydrogen low (7.2) beat medium (6.3) and high (5.7). Higher
   effort thinks longer and makes the same mistakes. **Low effort by default**; raise it only for a stated reason.
2. **Codex Sol low is the best outside Claude** and ties Sonnet and Opus: it gets the heavy work.
3. **Terra low and Hydrogen low are the "good and cheap" pair** (7.2–7.3, 40–60 s, under 1 pt of the window per task):
   medium tasks.
4. **Neon and Carbon stay out of automatic routing.** Neon: lower score, 2–4× the time and quota. Carbon: one task ate
   28% of Gemini's 5-hour window. Only with an explicit `--modelo`.
5. **Grok** is the weakest on the hard tasks and slow at high effort, but has the most quota to spare: simple tasks (low)
   and last resort for the others (high). `xhigh`: never.
6. **Pre-reviewer:** Codex almost never approves what Opus rejects (1 in 62); Gemini 2 in 10. Delegated reviews go to
   Codex; the final review stays with Claude.
7. **No AI makes the review optional:** approval rates stay between 1/3 and 2/3 on the hard tasks. The saving is Claude
   reviewing (cheap) instead of writing (expensive).

## Plan cost (to last the week)
- Codex: the 46 matrix runs plus reviews used ~23% of the week; Sol low ≈ 0.33 pt per task → ~200 heavy tasks per week.
- Gemini: hydrogen low costs ≈ 0 of the week; what runs out is the 5-hour window (~0.5 pt per task).
- Grok: ~0.5–1 pt of the week per task.
- Claude: a blind Opus review ≈ 0.3 pt of the 5-hour window.
- Claude doing the task itself ≈ US$ 0.79 of usage per task; delegating and reviewing ≈ US$ 0.07.

## Routing in force (`roteamento.json`)

| Type | 1st | 2nd | 3rd |
|---|---|---|---|
| pesado (heavy) | Codex sol low | Codex terra low / Gemini hydrogen low | Grok high |
| medio (medium) | Codex terra low / Gemini hydrogen low | Codex sol low | Grok high |
| simples (simple) | Grok low / Gemini hydrogen low | Codex terra low | – |
| revisao (review) | Codex sol medium | Gemini hydrogen high | Grok high |

Within a group the candidates are equivalent: the one with the most weekly headroom goes first. An AI above 80% of its
5-hour window is skipped; one spending more than 25 points ahead of the linear pace goes last.

## Review mode: who finds, who fixes (10 Dec 2026, `bench/revisao`)

The question: should the top reviewer (Fable) only find the defects, find them and suggest the code, or fix them
itself? And who should apply the fix?

**Setup**
- Two small projects, each with a spec, visible tests, and a hidden grader that never enters the run folder.
- **Project 1:** 6 common-class defects (pagination, idempotency, 4xx handling, time zone, cache, limit) and 2 baits.
- **Project 2:** 3 order-and-state defects (deleting before saving, `Retry-After`, an alert episode that flickers) and
  one strong bait, an empty `except` that the spec requires.
- **Cost:** `total_cost_usd` of each `claude -p` call (API price, which measures the relative weight on the plan).
  Codex is measured by its quota.

| Flow | Who finds | Who fixes | Who checks | Cases | Baits kept | Claude US$ per run | Fable output tokens |
|---|---|---|---|---|---|---|---|
| A | Fable, finds only | Opus | – | all | all | **1.53–1.56** | **4.4–4.8k** |
| B1 | Fable, finds + suggests code | Opus | – | all | all | 1.60–1.78 | 6.1–9.5k |
| B2 | Fable, finds + suggests code | Sonnet | Opus reads the diff | all | all | 1.83–1.92 | 7.3–9.1k |
| B3 | Fable, finds + suggests code | Codex Sol low | Opus reads the diff | all | all | 1.54–1.66 | 7.8–9.2k |
| C | Fable, finds and fixes | Fable | Opus reads the diff | all | all | 1.65–1.73 | 7.7–9.2k |

Each flow ran twice on project 1 and once on project 2. The scores are 7/7 and 10/10 hidden cases, with every bait
kept, and the visible tests pass.

**Conclusions**
1. **Quality was the same in every flow.** The difference is cost.
2. **The reviewer should only find.** A suggested or written fix raised Fable's output by 1.4 to 2 times (the most expensive tokens)
   without catching anything more.
3. **The fix goes to Codex** and Claude only reads the diff. In B3, Opus spent US$ 0.43–0.50 on the check, against
   US$ 0.58–0.62 when it wrote the fix itself.
4. **Combined (what the review ladder uses now):** the reviewer only finds, Codex fixes, and Claude reads the diff
   and runs the tests and mutants. The rounds themselves go to the debate between the other AIs (`escada.py`), and
   Fable only breaks ties.

**Grader fix (11 Dec).** Case H3b of project 2 failed in all five flows at first. The spec reads two ways when the
routine that opened the episode runs again but is still the most late one. Either the episode closes and reopens on the
same check, (1, 1, 0, 0) alerts, or it closes there and reopens on the next one, (1, 0, 1, 0). The grader accepted
only the second. It now accepts both, and still rejects the defect it was written for, (1, 0, 0, 0): the episode never
closes. `python -I bench/revisao/revisao.py renota` re-grades the stored runs. The table above is after re-grading.

```
python -I bench/revisao/revisao.py rodar A,B1,B2,B3,C [repetition] [1|2]
python -I bench/revisao/revisao.py resumo
```

## Re-measuring
When a new model comes out: `bash bench/madrugada.sh <codex|gemini|grok>` (waits for the 5-hour window, runs the
matrix in priority order and stops when the quota is low), then `python -I bench/bench.py revisar <reviewer> <arms>` and
`python -I bench/comparar.py`.
