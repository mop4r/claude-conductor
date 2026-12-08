# Security

## What claude-conductor does, and what it does not

claude-conductor runs the Codex, Gemini (`agy`) and Grok CLIs headless, with their approval prompts switched off, inside a
folder you give it. Treat a delegation like letting another developer work unattended on that folder.

What the tool does about it:

- **Only the folder you name.** It must be inside `CONDUCTOR_WORKSPACE` (default `~/workspace`, otherwise your
  home), and folders named like a secrets store (`credenciais`, `credentials`, `secrets`, `.ssh`, `.gnupg`, `.aws`) are
  refused. The request tells the AI to stay in the folder, never read credentials and never commit, push or merge.
- **Review-only tasks are checked.** A `revisao` task that changed any file is reported as `mexeu_em_leitura`.
- **No mixing.** One delegation per folder at a time, and a delivery that already changed files never falls back to a
  second AI.
- **No shell.** CLIs and test commands run as argument lists with deadlines; when a deadline expires the whole process
  tree is killed.
- **No keys, no server, no telemetry.** Each CLI uses its own login and talks only to its own provider. This repository
  sends nothing anywhere.

What it does **not** do:

- It does not sandbox the AIs. With approvals off they can run commands with your user's rights. Use a separate
  worktree, never your main checkout, and review every diff before it is committed.
- It does not scan requests for secrets. Never paste a token or a password into a request.
- What you send in a request goes to that AI's provider under its own terms.

## Reporting a vulnerability

Please open a [private security advisory](https://github.com/mop4r/claude-conductor/security/advisories/new) on GitHub
instead of a public issue. Include your system, the CLI versions and the steps to reproduce.
