"""Uso dos planos das IAs, em % e com o ritmo da semana: quanto dá para gastar sem faltar plano até a renovação.

  python -I cotas.py            tabela
  python -I cotas.py --json     para o orquestrador

Fontes (só leitura, sem imprimir segredo):
- Claude Code: arquivo que o status line do TagTeam grava (%TEMP%/tagteam/uso-claude.json).
- Codex: app-server oficial (account/rateLimits/read), pelo cliente do TagTeam.
- Gemini e "Claude and GPT" do Antigravity: `agy usage` (informa o que RESTA).
- Grok: a cada execução o CLI grava no próprio log (~/.grok/logs/unified.jsonl) a linha "billing: fetched credits
  config" com o % usado da semana (creditUsagePercent) e o fim do período. É a leitura mais recente: atualiza quando
  o Grok roda. O plano não informa janela de 5 h por ali.

Ritmo: folga_semana = (% restante da semana) - (% da semana que ainda falta passar). Positiva = dá para gastar mais
que a média; negativa = está gastando rápido demais e o plano acaba antes da renovação."""
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local  # noqa: E402

TAGTEAM = local.tagteam()
USO_CLAUDE = local.uso_claude()
SEMANA_S = 7 * 24 * 3600
LIMITE_5H = 80          # acima disto (% usado na janela de 5 h), não delegar mais para essa IA até renovar


def _quando(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).astimezone().strftime("%d/%m %H:%M") if epoch else "?"


def _linha(nome, usado5, renova5, usado7, renova7, agora):
    folga = None
    if usado7 is not None and renova7:
        falta_semana = max(0.0, min(1.0, (renova7 - agora) / SEMANA_S)) * 100
        folga = (100 - usado7) - falta_semana
    return {"ia": nome, "usado_5h": usado5, "renova_5h": renova5, "usado_7d": usado7, "renova_7d": renova7,
            "folga_semana": None if folga is None else round(folga, 1),
            "pode_delegar": (usado5 is None or usado5 < LIMITE_5H) and (usado7 is None or usado7 < 97)}


def claude(agora):
    try:
        d = json.loads(USO_CLAUDE.read_text(encoding="utf-8"))
        return _linha("claude-code", d["five_hour"]["pct"], d["five_hour"].get("renova"), d["seven_day"]["pct"],
                      d["seven_day"].get("renova"), agora)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def contas_codex(raiz=None):
    """Pastas de contas locais, com a padrão primeiro. Confere só a presença do arquivo."""
    raiz = Path.home() if raiz is None else Path(raiz)
    pastas = [raiz / ".codex", *sorted(raiz.glob(".codex-?*"), key=lambda p: p.name)]
    contas = []
    for pasta in pastas:
        try:
            if pasta.is_dir() and (pasta / "auth.json").is_file():
                contas.append((pasta.name[1:], pasta))
        except OSError:
            continue
    return contas


def codex(agora):
    if TAGTEAM is None:
        return []
    try:
        if str(TAGTEAM) not in sys.path:
            sys.path.insert(0, str(TAGTEAM))
        import codex as tt_codex
    except Exception:  # noqa: BLE001 - cota é informativa; sem ela o orquestrador segue com cautela
        return []
    linhas = []
    for conta, home in contas_codex():
        try:
            with tt_codex.Servidor(home=str(home)) as srv:
                r = srv.chamar("account/rateLimits/read", {}).get("rateLimits") or {}
            p, s = r.get("primary") or {}, r.get("secondary") or {}
            linha = _linha("codex", p.get("usedPercent"), p.get("resetsAt"), s.get("usedPercent"), s.get("resetsAt"), agora)
            # várias contas: cada uma vai até acabar (decisão do dono, 11/12/2026)
            linha["pode_delegar"] = all(u is None or u < 100 for u in (linha["usado_5h"], linha["usado_7d"]))
            linhas.append({**linha, "conta": conta, "home": str(home)})
        except Exception:  # noqa: BLE001 - uma conta indisponível não impede a leitura das demais
            continue
    return linhas


def _iso(t):
    try:
        return datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp() if t and not t.startswith("1970") else None
    except ValueError:
        return None


def antigravity(agora):
    try:
        r = subprocess.run([shutil.which("agy") or "agy", "usage"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    grupos = {}
    for l in r.stdout.splitlines():
        p = l.split("\t")
        if len(p) < 3:
            continue
        g = grupos.setdefault("gemini" if p[0].startswith("Gemini") else "agy-claude-gpt", {})
        resta = int(p[2].rstrip("%")) if p[2].rstrip("%").isdigit() else None
        chave = "5h" if "Five Hour" in p[1] else "7d"
        g[chave] = (None if resta is None else 100 - resta, _iso(p[3]) if len(p) > 3 else None)
    return [_linha(n, *g.get("5h", (None, None)), *g.get("7d", (None, None)), agora) for n, g in grupos.items()]


def todas():
    agora = time.time()
    c = claude(agora)
    out = ([c] if c else []) + codex(agora) + antigravity(agora)
    g = grok(agora)
    out.append(g or {"ia": "grok", "usado_5h": None, "usado_7d": None, "folga_semana": None, "pode_delegar": True})
    return out


LOG_GROK = Path.home() / ".grok" / "logs" / "unified.jsonl"
MAX_LIDO = 4 * 1024 * 1024


def _grok_usage(agora):
    """`grok usage` (CLI 2.x): "Weekly limit: 65%" e "Next reset: December 8, 15:41" (hora local, sem ano)."""
    exe = shutil.which("grok")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "usage"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    usado = fim = None
    for linha in r.stdout.splitlines():
        chave, _, valor = linha.partition(":")
        valor = valor.strip()
        if chave.strip().lower() == "weekly limit" and valor.rstrip("%").replace(".", "", 1).isdigit():
            usado = float(valor.rstrip("%"))
        elif chave.strip().lower() == "next reset":
            fim = _data_sem_ano(valor, agora)
    return _linha("grok", None, None, usado, fim, agora) if usado is not None else None


def _data_sem_ano(texto, agora):
    """"December 8, 15:41" -> epoch no próximo ano em que essa data cai depois de agora (menos 1 dia de folga)."""
    ano = datetime.fromtimestamp(agora, timezone.utc).astimezone().year
    for a in (ano, ano + 1):
        try:
            t = datetime.strptime(f"{a} {texto.strip()}", "%Y %B %d, %H:%M").timestamp()
        except ValueError:          # formato desconhecido, ou 29/02 num ano que não é bissexto
            continue
        if t > agora - 86400:
            return t
    return None


def grok(agora):
    """Cota do Grok: `grok usage` quando o CLI tem (2.x); senão, a última leitura que ele gravou no log."""
    direto = _grok_usage(agora)
    if direto:
        return direto
    return _grok_do_log(agora)


def _grok_do_log(agora):
    """Última leitura de cota que o CLI do Grok gravou no log dele."""
    try:
        with LOG_GROK.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - MAX_LIDO))
            texto = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    for linha in reversed(texto.splitlines()):
        if "billing: fetched credits config" not in linha:
            continue
        try:
            cfg = json.loads(linha)["ctx"]["config"]
            fim = _iso(cfg["currentPeriod"]["end"])
            r = _linha("grok", None, None, float(cfg["creditUsagePercent"]), fim, agora)
            r["lido_em"] = json.loads(linha).get("ts")
            return r
        except (ValueError, KeyError, TypeError):
            continue
    return None


def main(argv):
    dados = todas()
    if "--json" in argv:
        print(json.dumps(dados, ensure_ascii=False))
        return 0
    print(f"{'IA':<16}{'5h usado':>9}  {'renova':<12}{'7d usado':>9}  {'renova':<12}{'folga sem.':>11}  delegar")
    for d in dados:
        f = lambda v: "-" if v is None else f"{v:.0f}%"
        print(f"{d.get('conta', d['ia']):<16}{f(d['usado_5h']):>9}  {_quando(d.get('renova_5h')):<12}{f(d['usado_7d']):>9}  "
              f"{_quando(d.get('renova_7d')):<12}{'-' if d['folga_semana'] is None else d['folga_semana']:>11}  "
              f"{'sim' if d['pode_delegar'] else 'NAO'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
