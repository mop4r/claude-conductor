# Contributing

Thanks for helping. claude-conductor runs other AIs with their approval prompts switched off, on your code, against your
paid plans, so the bar is: **never touch a folder it was not given, never let two AIs mix one delivery, never burn a
plan past its week.**

## Setup

Python 3.11+. No dependencies.

```sh
git clone https://github.com/mop4r/claude-conductor
cd claude-conductor
python -I -m unittest discover -p "test_*.py" -v
```

To try a change for real, point Claude Code at your clone (`~/.claude/skills/claude-conductor` can be the clone itself)
and run `python -I delegar.py --ver --pasta <folder> --pedido <file.md>` first: it shows the choice without running
anything.

## Rules for changes

- **Tests first** for any change in behaviour. Tests never call a real CLI or read a real plan: `delegar.Ambiente`
  takes the routing, the quotas, the runner, the clock and the "is this CLI installed" check, so tests inject fakes.
- External commands are argument lists with a time limit; no `shell=True`. A prompt never goes as a command-line
  argument to a `.cmd`/`.bat` launcher (Windows `cmd.exe` mangles accents and cuts long lines): stdin or a file.
- A delegation that already changed files never falls back to another AI.
- New CLI or model: add it to `clis.py`, measure it with `bench/` and only then put it in `roteamento.json`, with the
  numbers in `BENCHMARK.md`.
- Paths that differ between machines go through `local.py` (default + environment variable), never a fixed path.

Internal names, comments and the messages sent to the other AIs are in Portuguese, the language the project started
in. New code may follow either, but keep a file consistent.

## Releases

1. Update `BENCHMARK.md` if the routing changed.
2. Tag `vX.Y.Z` on `main` and publish the release with the notes: `gh release create vX.Y.Z --title "vX.Y.Z — …" --notes-file notes.md`.
