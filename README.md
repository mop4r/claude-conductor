<p align="center"><img src="assets/banner.svg" alt="claude-conductor: Claude Code plans and reviews, Codex, Gemini and Grok write the code" width="820"></p>

<h1 align="center">claude-conductor</h1>

<p align="center"><b>Claude Code plans and reviews. Codex, Gemini and Grok write the code.</b><br>
Spend the AI subscriptions you already pay for, by measured quality and by quota, and keep Claude for the decisions.</p>

<p align="center">
<a href="https://mop4r.github.io/claude-conductor/">Website</a> ·
<a href="README.pt-BR.md">Português</a> ·
<a href="HOW-IT-WORKS.md">How it works</a> ·
<a href="BENCHMARK.md">Benchmark</a> ·
<a href="SECURITY.md">Security</a>
</p>

---

Claude Code is the best reviewer you have and the most expensive plan to spend. Meanwhile the Codex, Gemini and Grok
subscriptions sit half used. claude-conductor is a Claude Code skill plus a small Python tool: Claude writes the request,
`delegar.py` sends it to the right AI through that AI's own CLI, and Claude reads the diff. In our benchmark, Opus
implementing a task spent about **US$ 0.79** of Claude usage; delegating it and reviewing the diff spent about
**US$ 0.07**, with the same quality from Codex `gpt-6.2-sol` at low effort.

- **Chosen by measurement, not by hype.** The routing table comes from a blind benchmark: every CLI × model × effort
  on tasks that imitate real bugs, each delivery scored by Claude Opus without knowing who wrote it.
  [The results](BENCHMARK.md) changed our defaults: higher reasoning effort did not raise any AI's score.
- **Quota-aware.** It reads every plan's usage in % (5-hour window and week) and sends the task to whoever has the most
  headroom for the rest of the week, skipping any AI near its 5-hour limit. Expensive models (Gemini Neon and Carbon,
  Grok xhigh) stay out unless Claude asks for them.
- **Several accounts of one AI.** Log in to more than one Codex account, one folder each (`~/.codex`, `~/.codex-2`…),
  all at the same time. Delegation goes to the account with the most headroom and moves on to the next when one runs
  out mid-task. When Gemini is out, the debate's second seat goes to Codex from another account, with another model.
- **Your logins, no API keys.** Each AI runs through its official CLI (`codex exec`, `agy -p`, `grok -p`) with the
  login you already use, on the plan you already pay for.
- **Safe fallbacks.** Out of quota or logged out before touching anything: the next AI takes over. Changed files and
  then failed: it stops, so two AIs never mix one delivery. One delegation per folder at a time.
- **Claude always reviews.** The skill makes delegation the default and the review mandatory: the request, the test
  command, the checkers' alerts and the diff come back to Claude before anything is committed.
- **Reviewer debate.** When Claude Fable reviews, `debater.py` takes a doubtful finding to the frontier models of the
  other subscriptions (Codex `gpt-6.2-astra`, Gemini `gemini-4-carbon-medium`), read-only, and lets them answer each
  other until they agree or hit the round cap. Each frontier model has stricter quota limits of its own and falls
  back to the cheaper model of the same AI when its window is tight; the reviewer still decides on the evidence.
- **Review ladder.** Haiku, Sonnet, Opus and Fable ask a stronger rung for a review only when the work needs it
  (`escada.py`): medium complexity goes straight to Opus; high and critical go to the debate between the frontier
  models of Codex and Gemini, and Fable only breaks a debate without consensus or does a final confirmation. Reviewers
  only point out defects; the fix goes to another AI. When the Anthropic quota is tight, Opus is replaced by a frontier
  model of another AI. Each
  Claude rung runs headless, read-only, without hooks or saved session, with depth and call caps per chain.
- **Works with what you have.** Any subset of the three CLIs is fine; a missing one is skipped.

## Install

You need [Claude Code](https://claude.com/claude-code), Python 3.11+ and at least one of the CLIs, logged in:
[OpenAI Codex](https://github.com/openai/codex) (`codex`), Google Antigravity's `agy` (Gemini) or xAI's Grok CLI
(`grok`). Then install the skill:

**Windows** (PowerShell):

```powershell
git clone https://github.com/mop4r/claude-conductor "$HOME\.claude\skills\claude-conductor"
```

**macOS and Linux:**

```sh
git clone https://github.com/mop4r/claude-conductor ~/.claude/skills/claude-conductor
```

Start a new Claude Code session: the skill loads by itself. Check what it sees with
`python -I ~/.claude/skills/claude-conductor/cotas.py`.

Optional, recommended:
- [TagTeam](https://github.com/mop4r/tagteam) gives the Claude Code and Codex quota readings, and from 0.7.5 keeps the
  delegated sessions (tagged `[orquestrador]`) out of your resume lists.
- [claude-skills-seguranca](https://github.com/mop4r/claude-skills-seguranca) adds the quality and security skills the
  other AIs are told to follow, and whose checkers run on every delivery.

## Using it

You mostly don't: once the skill is loaded, Claude delegates on its own. You will see it write a request and run:

```sh
python -I ~/.claude/skills/claude-conductor/delegar.py --pasta <worktree> --pedido <request.md> --tipo medio --teste "npm test"
```

| `--tipo` | For | First choice |
|---|---|---|
| `pesado` | new business logic, concurrency, integrations, hard bugs | Codex `gpt-6.2-sol`, low effort |
| `medio` | a regular feature, a fix with a known cause | Codex `gpt-6.1-terra` low / Gemini `hydrogen-low` |
| `simples` | mechanical work, routine tests, searches, conversions | Grok `grok-4.7` low / Gemini `hydrogen-low` |
| `revisao` | a read-only second opinion | Codex `gpt-6.2-sol`, medium effort |

`--ver` shows the choice and why, without running. `--ia/--modelo/--esforco` force one. The answer is a single line of
JSON (status, AI, changed files, test result, checker alerts and the AI's summary); everything else is kept in
`registro/`.

```text
$ python -I cotas.py
IA               5h usado  renova       7d usado  renova       folga sem.  delegar
claude-code           28%  08/12 13:10       65%  11/12 08:00        -6.1  sim
codex                 24%  08/12 15:14       27%  14/12 20:47       -18.5  sim
gemini                 0%  08/12 15:59       34%  14/12 20:47       -25.5  sim
grok                    -  ?                 80%  08/12 15:41        17.2  sim
```

## How it works

Claude picks the task type; `delegar.py` walks the groups in `roteamento.json`, reads the quotas, writes the request
into `<folder>/.orquestrador/` (kept out of git), runs the CLI with a short instruction that points to it, then runs
your test and the checkers on the changed files. Details, CLI flags and quota sources: [HOW-IT-WORKS.md](HOW-IT-WORKS.md).

## FAQ

**Is this a Claude subagent?**
No. The other AIs run as separate programs through their own CLIs, on their own plans. Claude only spends tokens on the
request and the review.

**Do I need all three subscriptions?**
No. A CLI that is not installed is skipped, and a plan that is out of quota is skipped until it renews.

**Isn't it risky to run AIs with approvals off?**
They need to edit files without anyone clicking "allow", so: always a separate worktree, never your main checkout, and
Claude reviews every diff before a commit. See [SECURITY.md](SECURITY.md).

**Why are names and messages in Portuguese?**
The project started in Portuguese, as *orquestrador*: the `[orquestrador]` tag, the `.orquestrador/` folder, the task types (`pesado`, `medio`, `simples`, `revisao`) and the JSON fields kept
their names; the documentation is in English and Portuguese.

**How do I re-measure when a new model comes out?**
`bench/` runs the same tasks for any `cli@model@effort` arm and stops before a plan runs out. See
[BENCHMARK.md](BENCHMARK.md#re-measuring).

## Development

```sh
python -I -m unittest discover -p "test_*.py" -v
```

The tests never call a real CLI or read a real plan. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). claude-conductor is an independent project and is not affiliated with Anthropic, OpenAI, Google or xAI.
