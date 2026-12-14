"""Modelos novos nas CLIs: o que cada uma oferece hoje contra o que já foi visto.

  python -I modelos.py checar          lista os modelos de cada CLI e marca os novos como pendentes
  python -I modelos.py aviso           texto do aviso dos pendentes (sem rede); vazio quando não há
  python -I modelos.py visto <nome>    tira um pendente do aviso (ou --todos)

Fontes: Codex (o models_cache.json de cada conta ~/.codex*), Antigravity (`agy models`), Grok/Cursor (`grok models`) e
Claude Code (os nomes que o próprio executável conhece, os mesmos que o /model mostra; a CLI não tem comando que liste). Na primeira checagem tudo o que existe vira conhecido, sem
aviso. O estado fica em ~/.claude/claude-conductor-modelos.json (um por PC; a decisão sobre o modelo é do dono).
"""
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ESTADO = Path.home() / ".claude" / "claude-conductor-modelos.json"
NOME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,80}$")
INTERVALO_S = 12 * 3600


def _rodar(cmd, prazo=60):
    exe = shutil.which(cmd[0])
    if not exe:
        return ""
    try:
        p = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=prazo, stdin=subprocess.DEVNULL)
        return p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def modelos_codex(home=Path.home()):
    nomes = set()
    for cache in sorted(home.glob(".codex*/models_cache.json")):
        try:
            d = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for m in d.get("models") or d.get("data") or []:
            nome = m.get("slug") or m.get("id") if isinstance(m, dict) else None
            if isinstance(nome, str) and NOME_OK.match(nome):
                nomes.add(nome)
    return nomes


def modelos_agy(texto=None):
    texto = _rodar(["agy", "models"]) if texto is None else texto
    nomes = set()
    for linha in texto.splitlines():
        primeiro = linha.split("\t")[0].strip()
        if NOME_OK.match(primeiro) and "-" in primeiro:
            nomes.add(primeiro)
    return nomes


def modelos_grok(texto=None):
    texto = _rodar(["grok", "models"]) if texto is None else texto
    nomes = set()
    for linha in texto.splitlines():
        m = re.match(r"^\s*[-*]\s+([A-Za-z0-9][A-Za-z0-9._-]+)", linha)
        if m and m.group(1) != "default" and NOME_OK.match(m.group(1)):
            nomes.add(m.group(1))
    return nomes


CLAUDE_ID = re.compile(rb"claude-(opus|sonnet|haiku|fable)-(\d{1,2})(?:-(\d{1,2}))?(?![0-9])")


def modelos_claude(dados=None):
    """Os nomes de modelo que o executável do Claude Code conhece (família e versão, sem data nem sufixo)."""
    if dados is None:
        exe = shutil.which("claude")
        try:
            dados = Path(exe).read_bytes() if exe else b""
        except OSError:
            dados = b""
    nomes = set()
    for m in CLAUDE_ID.finditer(dados):
        familia, maior, menor = m.group(1).decode(), m.group(2).decode(), m.group(3)
        nomes.add(f"claude-{familia}-{maior}" + (f"-{menor.decode()}" if menor else ""))
    return nomes


FONTES = {"codex": modelos_codex, "agy": modelos_agy, "grok": modelos_grok, "claude": modelos_claude}


def ler_estado(caminho=ESTADO):
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"conhecidos": {}, "pendentes": [], "checado": 0}


def gravar_estado(estado, caminho=ESTADO):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(".tmp")
    tmp.write_text(json.dumps(estado, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(caminho)


def checar(estado, listas, agora):
    """Junta as listas de hoje ao estado. Fonte que voltou vazia (CLI ausente ou fora do ar) não apaga nem avisa."""
    for fonte, nomes in listas.items():
        if not nomes:
            continue
        antes = set(estado["conhecidos"].get(fonte, []))
        if antes:
            for nome in sorted(nomes - antes):
                item = {"fonte": fonte, "modelo": nome, "visto_em": time.strftime("%Y-%m-%d %H:%M", time.localtime(agora))}
                if not any(p["fonte"] == fonte and p["modelo"] == nome for p in estado["pendentes"]):
                    estado["pendentes"].append(item)
        estado["conhecidos"][fonte] = sorted(antes | nomes)
    estado["checado"] = agora
    return estado


def aviso(estado):
    if not estado.get("pendentes"):
        return ""
    lista = ", ".join(f"{p['modelo']} ({p['fonte']}, visto em {p['visto_em']})" for p in estado["pendentes"])
    return (f"Modelo novo nas CLIs: {lista}. Conte ao Pedro em uma linha, no começo da resposta, e pergunte se ele quer "
            "rodar os benchmarks do claude-conductor com ele (bench.py nas 6 tarefas difíceis e nas fáceis, e a revisão "
            "cega da versão real; BENCHMARK.md) para decidir se ele toma alguma posição no roteamento. Depois da resposta "
            "dele: python -I modelos.py visto <nome>.")


def main(argv):
    if not argv or argv[0] not in ("checar", "aviso", "visto"):
        print(__doc__)
        return 2
    estado = ler_estado()
    if argv[0] == "checar":
        listas = {fonte: f() for fonte, f in FONTES.items()}
        gravar_estado(checar(estado, listas, time.time()))
        print(json.dumps({k: len(v) for k, v in listas.items()} | {"pendentes": len(estado["pendentes"])}))
    elif argv[0] == "aviso":
        print(aviso(estado))
    else:
        if len(argv) < 2:
            return 2
        alvo = argv[1]
        estado["pendentes"] = [] if alvo == "--todos" else [p for p in estado["pendentes"] if p["modelo"] != alvo]
        gravar_estado(estado)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
