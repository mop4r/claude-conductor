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

## Re-measuring
When a new model comes out: `bash bench/madrugada.sh <codex|gemini|grok>` (waits for the 5-hour window, runs the
matrix in priority order and stops when the quota is low), then `python -I bench/bench.py revisar <reviewer> <arms>` and
`python -I bench/comparar.py`.
