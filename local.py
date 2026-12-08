"""Onde ficam as coisas nesta máquina. Tudo tem um padrão e pode ser trocado por variável de ambiente.

CONDUCTOR_WORKSPACE  pasta dentro da qual uma delegação pode trabalhar (padrão: ~/workspace se existir, senão a home)
CONDUCTOR_SKILLS     pasta com as skills qualidade-ao-codar e seguranca-ao-codar (padrão: ~/.claude/skills)
CONDUCTOR_TAGTEAM    pasta scripts/ do TagTeam, que lê a cota do Codex pelo app-server (padrão: a skill instalada)
CONDUCTOR_AVALIACAO  tarefas do benchmark: avaliacao/qualidade do repo claude-skills-seguranca
"""
import os
import tempfile
from pathlib import Path

CASA = Path.home()


def _env(nome):
    v = os.environ.get(nome, "").strip()
    return Path(v).expanduser() if v else None


def _primeiro(*caminhos):
    return next((p for p in caminhos if p is not None and p.exists()), None)


def workspace():
    ws = CASA / "workspace"
    return _env("CONDUCTOR_WORKSPACE") or (ws if ws.is_dir() else CASA)


def skills():
    return _env("CONDUCTOR_SKILLS") or CASA / ".claude" / "skills"


def tagteam():
    """Scripts do TagTeam (o nome da pasta da skill varia conforme a instalação). None se não houver."""
    base = CASA / ".claude" / "skills"
    return _env("CONDUCTOR_TAGTEAM") or _primeiro(base / "tagteam" / "scripts", base / "antigravity" / "scripts")


def uso_claude():
    """Arquivo com o uso do Claude Code (5 h e 7 dias) que o status line do TagTeam grava."""
    tmp = Path(tempfile.gettempdir())
    nomes = [tmp / "tagteam" / "uso-claude.json", tmp / "conversas-antigravity" / "uso-claude.json"]
    return _primeiro(*nomes) or nomes[0]


def avaliacao():
    ws = workspace()
    nomes = [ws / "repos" / "skills-seguranca" / "avaliacao" / "qualidade",
             ws / "claude-skills-seguranca" / "avaliacao" / "qualidade",
             CASA / "claude-skills-seguranca" / "avaliacao" / "qualidade"]
    return _env("CONDUCTOR_AVALIACAO") or _primeiro(*nomes) or nomes[0]
