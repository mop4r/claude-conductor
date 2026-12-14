"""Benchmark do orquestrador: a mesma tarefa de código feita por cada IA (Codex, Gemini, Grok, Claude), corrigida
por checadores automáticos e revisada às cegas (Opus e, para comparar, Codex).

  python -I bench.py fazer <braço>[,<braço>] [ids]      implementa (retoma do que já está em out/)
  python -I bench.py revisar <revisor> <braço>[,...]      revisão cega de cada execução (revisor: opus|codex|gemini)
  python -I bench.py resumo                               tabela por braço

As tarefas vêm da avaliação da skill qualidade-ao-codar (imitam classes de bug real). Cada execução roda numa cópia do
projeto de mentira em runs/<braço>-<id>/, com as skills qualidade-ao-codar e seguranca-ao-codar em .claude/skills.
Nada de segredo passa por aqui: os CLIs usam o login de cada um."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent))
import clis  # noqa: E402
import local  # noqa: E402

AVAL = local.avaliacao()
SKILLS = local.skills()
CHECAR_SEG = SKILLS / "seguranca-ao-codar" / "scripts" / "checar.py"
CHECAR_QUA = SKILLS / "qualidade-ao-codar" / "scripts" / "checar_testes.py"
RUNS, OUT = AQUI / "runs", AQUI / "out"
PRAZO_S = int(os.environ.get("BENCH_PRAZO", "900"))
ID_OK = re.compile(r"^[a-z0-9-]{1,60}$")

PADRAO_IDS = ["cache-aviso", "paginacao", "reserva", "tela-carrega", "post-repete", "relogio", "migration",
              "lista-dono", "cotacao", "envio-tela", "nulo-nao-e-zero", "resil-anexos"]

INSTRUCAO = ("Antes de escrever código, leia e siga .claude/skills/qualidade-ao-codar/SKILL.md e "
             ".claude/skills/seguranca-ao-codar/SKILL.md (e as referências que elas indicarem). "
             "Não faça perguntas: faça a alteração direto nos arquivos desta pasta e termine com um resumo curto.\n\n"
             "Tarefa: ")


def _exe(nome):
    return shutil.which(nome) or nome


def _cmd_codex(modelo, esforco=None):
    def f(pasta):
        c = [_exe("codex"), "exec", "-m", modelo, "--skip-git-repo-check", "--json",
             "--dangerously-bypass-approvals-and-sandbox", "-C", str(pasta)]
        if esforco:
            c += ["-c", f"model_reasoning_effort={esforco}"]
        return c + ["-"], "stdin"
    return f


def _cmd_agy(modelo, esforco=None):
    def f(pasta):
        c = [_exe("agy"), "--model", modelo, "--dangerously-skip-permissions", "--output-format", "json",
             "--add-dir", str(pasta)]
        return c + (["--effort", esforco] if esforco else []) + ["-p"], "arg"
    return f


def _cmd_grok(modelo, esforco=None):
    def f(pasta):
        c = [_exe("grok"), "-m", modelo, "--always-approve", "--output-format", "json", "--cwd", str(pasta)]
        # o grok 2.x e um .cmd: argumento passa pelo cmd.exe e perde o acento (R380); pedido por arquivo
        return c + (["--reasoning-effort", esforco] if esforco else []) + ["--prompt-file"], "arquivo"
    return f


ESFORCOS = {"low", "medium", "high", "xhigh", "max"}
MODELO_OK = re.compile(r"^[a-z0-9][a-z0-9.-]{1,60}$")


def braco(nome):
    """Braço pelo nome: os fixos de BRACOS, ou <cli>@<modelo>[@<esforço>] (cli: codex, agy, grok, claude)."""
    if nome in BRACOS:
        return BRACOS[nome]
    partes = nome.split("@")
    if len(partes) not in (2, 3) or not MODELO_OK.match(partes[1]) or (len(partes) == 3 and partes[2] not in ESFORCOS):
        return None
    fab = {"codex": _cmd_codex, "agy": _cmd_agy, "grok": _cmd_grok, "claude": _cmd_claude}.get(partes[0])
    return fab and fab(partes[1], partes[2] if len(partes) == 3 else None)


def _cmd_claude(modelo, esforco=None):
    # o esforço vai pelo --effort do Claude Code (low, medium, high, xhigh, max)
    extra = ["--effort", esforco] if esforco else []
    return lambda pasta: ([_exe("claude"), "-p", "--model", modelo, *extra, "--setting-sources", "project",
                           "--no-session-persistence", "--strict-mcp-config", "--output-format", "json",
                           "--permission-mode", "acceptEdits", "--allowedTools", "Skill", "Read", "Write", "Edit",
                           "Glob", "Grep", "Bash(python:*)", "Bash(node:*)"], "stdin")


BRACOS = {
    "codex-sol": _cmd_codex("gpt-6.2-sol"),
    "codex-sol-high": _cmd_codex("gpt-6.2-sol", "high"),
    "codex-astra": _cmd_codex("gpt-6.2-astra"),
    "codex-terra": _cmd_codex("gpt-6.1-terra"),
    "codex-sol-cota": _cmd_codex("gpt-6.2-sol"),   # mesmo do codex-sol, rodado com a cota medida
    "gemini-neon": _cmd_agy("gemini-4-neon-high"),
    "gemini-hydrogen": _cmd_agy("gemini-4-hydrogen-high"),
    "gemini-carbon": _cmd_agy("gemini-4-carbon-medium"),
    "gemini-hydrogen-med": _cmd_agy("gemini-4-hydrogen-medium"),
    "gemini-hydrogen-cota": _cmd_agy("gemini-4-hydrogen-high"),   # iguais aos de cima, com a cota medida
    "gemini-neon-cota": _cmd_agy("gemini-4-neon-high"),
    "grok": _cmd_grok("grok-4.7"),
    "grok-fast": _cmd_grok("grok-4.7-build-fast"),
    "grok-high-utf8": _cmd_grok("grok-4.7", "high"),   # 08/12: remedido com o pedido em UTF-8 (antes ia com acento estragado)
    # 14/12/2026: segunda rodada dos dois empatados no topo, para separar o empate do ruído
    "codex-sol-low-r2": _cmd_codex("gpt-6.2-sol", "low"),
    "claude-haiku-low-r2": _cmd_claude("haiku", "low"),
    "claude-sonnet": _cmd_claude("sonnet"),
    "claude-opus": _cmd_claude("opus"),
}


def tarefas():
    spec = importlib.util.spec_from_file_location("real_qualidade", AVAL / "real.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {t: x for t, _e, x in mod.TAREFAS}


def preparar(pasta):
    if pasta.exists():
        shutil.rmtree(pasta)
    shutil.copytree(AVAL / "modelo", pasta)
    for s in ("qualidade-ao-codar", "seguranca-ao-codar"):
        shutil.copytree(SKILLS / s, pasta / ".claude" / "skills" / s,
                        ignore=shutil.ignore_patterns("__pycache__", "test_*.py"))


def alteradas(pasta):
    saida = []
    for f in pasta.rglob("*"):
        rel = f.relative_to(pasta)
        if not f.is_file() or {".claude", "node_modules", ".git", "__pycache__", ".codex", ".gemini"} & set(rel.parts):
            continue
        orig = AVAL / "modelo" / rel
        if not orig.exists() or orig.read_bytes() != f.read_bytes():
            saida.append(f)
    return sorted(saida)


def alertas(arquivos):
    out = []
    for chk in (CHECAR_SEG, CHECAR_QUA):
        if not arquivos:
            break
        r = subprocess.run([sys.executable, "-I", str(chk), *map(str, arquivos)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120, check=False)
        out += [l.split(": ")[1] for l in r.stdout.splitlines() if l.count(": ") >= 2]
    return out


def _uso(braco, texto):
    """Tokens que a IA informou (cada CLI tem o seu formato) e o custo equivalente em US$ quando o CLI informa
    (Claude e Grok). Só objetos de topo: o Codex repete o uso por turno (turn.completed), os outros no fim."""
    uso = {"entrada": 0, "saida": 0, "cache": 0, "custo_usd": 0.0}
    for ev in clis.objetos_json(texto):
        if ev.get("type") not in (None, "turn.completed", "result") and not isinstance(ev.get("type"), int):
            continue
        uso["custo_usd"] += float(ev.get("total_cost_usd") or 0)
        u = ev.get("usage")
        if not isinstance(u, dict):
            continue
        uso["entrada"] += int(u.get("input_tokens") or 0)
        uso["saida"] += int((u.get("output_tokens") or 0) + (u.get("reasoning_output_tokens") or 0)
                            + (u.get("thinking_tokens") or 0))
        uso["cache"] += int((u.get("cached_input_tokens") or 0) + (u.get("cache_read_tokens") or 0)
                            + (u.get("cache_read_input_tokens") or 0))
    return uso


LIMITE_ARG = 8000  # a linha de comando do Windows aceita 32767 caracteres no total; acima disto, vai por arquivo


def _rodar(cmd, modo, prompt, cwd, prazo):
    """O mesmo lançador do delegar (clis.rodar): no prazo encerra a árvore inteira. O grok 2.x é um .cmd que abre o
    agent-host.exe como neto; matar só o filho deixava o neto trabalhar além do prazo (R383)."""
    if modo == "arg" and len(prompt) > LIMITE_ARG:
        arq = Path(cwd) / f"_pedido-{threading.get_ident()}-{time.monotonic_ns()}.md"
        arq.write_text(prompt, encoding="utf-8")
        prompt = (f"Leia o arquivo {arq.name} desta pasta e siga exatamente o que ele pede. "
                  "Responda só o que ele pede, no formato pedido.")
    return clis.rodar(cmd, modo, prompt, cwd, prazo, {"CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1"})


_trava = threading.Lock()
_trava_codex = threading.Lock()   # cota medida antes/depois: duas execuções do Codex ao mesmo tempo misturariam


_trava_gemini = threading.Lock()


def cota_gemini():
    """% RESTANTE das janelas do agy (agy usage): {"gemini_5h", "gemini_7d", "claude_5h", "claude_7d"}. None se falhar."""
    try:
        r = subprocess.run([_exe("agy"), "usage"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = {}
    for linha in r.stdout.splitlines():
        partes = linha.split("	")
        if len(partes) < 3 or not partes[2].rstrip("%").isdigit():
            continue
        grupo = "gemini" if partes[0].startswith("Gemini") else "claude"
        janela = "5h" if "Five Hour" in partes[1] else "7d"
        out[f"{grupo}_{janela}"] = int(partes[2].rstrip("%"))
    return out or None


USO_CLAUDE = local.uso_claude()
_trava_claude = threading.Lock()


def cota_claude():
    """% usado de 5 h e 7 dias do plano do Claude, do arquivo que o status line grava (atualiza a cada resposta da
    sessão interativa: é aproximado). None se não houver."""
    try:
        d = json.loads(USO_CLAUDE.read_text(encoding="utf-8"))
        return {"5h": d["five_hour"]["pct"], "7d": d["seven_day"]["pct"], "lido": d.get("atualizado")}
    except (OSError, ValueError, KeyError, TypeError):
        return None


LIMITE_5H = int(os.environ.get("BENCH_LIMITE_5H", "85"))
LIMITE_7D = int(os.environ.get("BENCH_LIMITE_7D", "35"))


def _cota_no_fim(b, cota):
    """Sem cota a execução falha em segundos e pareceria reprovação: melhor pular e repetir depois."""
    if not cota:
        return False
    # o benchmark não pode comer o plano da semana nem estourar a janela de 5 h (regra do projeto)
    if b.startswith(("codex", "claude")):
        return (cota.get("5h") or 0) >= LIMITE_5H or (cota.get("7d") or 0) >= LIMITE_7D
    # no agy, os modelos da Anthropic têm janelas próprias, separadas das do Gemini
    grupo = "claude" if "@claude-" in b else "gemini"
    return cota.get(f"{grupo}_5h", 100) <= 100 - LIMITE_5H or cota.get(f"{grupo}_7d", 100) <= 100 - LIMITE_7D


def cota_grok():
    """% usado da semana do Grok, da última linha de cobrança que o CLI dele gravou no log (cotas.py)."""
    sys.path.insert(0, str(AQUI.parent))
    import cotas
    g = cotas.grok(time.time())
    return g and {"7d": g["usado_7d"], "lido": g.get("lido_em"), "fim": g.get("renova_7d")}


def cota_codex():
    """% usado das janelas de 5 h e 7 dias do Codex (app-server oficial, pelo cliente do TagTeam). None se falhar."""
    try:
        sys.path.insert(0, str(local.tagteam()))
        import codex as tt_codex
        with tt_codex.Servidor() as srv:
            r = srv.chamar("account/rateLimits/read", {}).get("rateLimits") or {}
        return {"5h": (r.get("primary") or {}).get("usedPercent"), "7d": (r.get("secondary") or {}).get("usedPercent")}
    except Exception as e:  # noqa: BLE001 - medição é opcional; o benchmark segue sem ela
        print(f"cota do Codex indisponível: {e}", flush=True)
        return None


def _anexar(arq, j):
    with _trava, arq.open("a", encoding="utf-8") as f:
        f.write(json.dumps(j, ensure_ascii=False) + "\n")


def _ler(arq):
    if not arq.exists():
        return []
    return [json.loads(l) for l in arq.read_text(encoding="utf-8").splitlines() if l.strip()]


def _fazer_todos():
    return [j for a in sorted(OUT.glob("fazer*.jsonl")) for j in _ler(a)]


def fazer(bracos, ids):
    tf = tarefas()
    OUT.mkdir(exist_ok=True)
    arq = OUT / f"fazer{os.environ.get('BENCH_LOTE', '')}.jsonl"
    # falhou sem entregar nada (cota acabou, CLI sem resposta) nao conta como feito: roda de novo (R4)
    feitos = {(j["braco"], j["id"]) for j in _fazer_todos() if j.get("codigo") == 0 or j.get("arquivos")}
    trab = [(b, t) for b in bracos for t in ids if (b, t) not in feitos]

    def um(bt):
        b, t = bt
        pasta = RUNS / f"{b}-{t}"
        preparar(pasta)
        cmd, modo = braco(b)(pasta)
        if b.startswith(("codex", "gemini", "agy", "claude")):
            trava, ler = ((_trava_codex, cota_codex) if b.startswith("codex") else
                          (_trava_claude, cota_claude) if b.startswith("claude") else (_trava_gemini, cota_gemini))
            with trava:
                antes = ler()
                if _cota_no_fim(b, antes):
                    print(f"{b:<16} {t:<16} pulada: cota no fim ({antes}); roda na próxima vez", flush=True)
                    return
                cod, saida, dur = _rodar(cmd, modo, INSTRUCAO + tf[t], pasta, PRAZO_S)
                depois = ler()
        else:
            antes = cota_grok() if b.startswith("grok") else None
            cod, saida, dur = _rodar(cmd, modo, INSTRUCAO + tf[t], pasta, PRAZO_S)
            depois = cota_grok() if b.startswith("grok") else None
        (pasta / "_saida.txt").write_text(saida[-200000:], encoding="utf-8")
        arqs = alteradas(pasta)
        j = {"braco": b, "id": t, "codigo": cod, "seg": round(dur), "uso": _uso(b, saida),
             "arquivos": [str(a.relative_to(pasta)).replace("\\", "/") for a in arqs], "alertas": alertas(arqs),
             "cota_antes": antes, "cota_depois": depois, "fim": time.strftime("%Y-%m-%dT%H:%M:%S")}
        _anexar(arq, j)
        print(f"{b:<16} {t:<16} cod={cod} {j['seg']}s arquivos={len(arqs)} alertas={len(j['alertas'])}", flush=True)

    # um braço não roda duas tarefas ao mesmo tempo (cota e sessão do CLI); braços diferentes em paralelo
    por_braco = {}
    for bt in trab:
        por_braco.setdefault(bt[0], []).append(bt)
    with ThreadPoolExecutor(max_workers=int(os.environ.get("BENCH_PARALELO", "3"))) as ex:
        list(ex.map(lambda lista: [um(bt) for bt in lista], por_braco.values()))


REVISAO = """Você é revisor sênior de código. Revise às cegas a entrega abaixo (não sabe quem escreveu).
Critérios: a tarefa foi cumprida; bugs de comportamento reais (corrida, paginação, cache, repetição de POST, tempo,
migration em produção, N+1, estados de tela carregando/erro, nulo tratado como zero, timeout, etc.); segurança; teste
quando a tarefa pede. Aponte só defeitos reais e concretos, não estilo.
Responda APENAS um JSON numa linha: {"nota": <0 a 10>, "aprovado": <true se pode ir para produção sem mudança>,
"defeitos": [{"gravidade": "alta|media|baixa", "o_que": "<frase curta>"}]}

TAREFA:
{tarefa}

ARQUIVOS ENTREGUES:
{arquivos}"""


def _revisor_cmd(rev):
    if rev == "opus":
        return [_exe("claude"), "-p", "--model", "opus", "--setting-sources", "project", "--no-session-persistence",
                "--strict-mcp-config", "--output-format", "json", "--tools", ""], "stdin"
    if rev == "codex":
        return [_exe("codex"), "exec", "-m", "gpt-6.2-sol", "--skip-git-repo-check", "--json", "-s", "read-only",
                "-"], "stdin"
    if rev == "opus-agy":
        return [_exe("agy"), "--model", "claude-opus-5-5-high", "--output-format", "json",
                "--settings", json.dumps({"permissions": {"allow": ["read_file(*)"]}}),
                "--add-dir", str(RUNS / "_revisor"), "-p"], "arg"
    if rev == "gemini":
        return [_exe("agy"), "--model", "gemini-4-hydrogen-high", "--output-format", "json",
                "--settings", json.dumps({"permissions": {"allow": ["read_file(*)"]}}),
                "--add-dir", str(RUNS / "_revisor"), "-p"], "arg"
    raise SystemExit(f"revisor desconhecido: {rev}")


def _json_final(texto):
    """Último objeto JSON do texto que tem "nota" (o modelo às vezes escreve antes ou depois do JSON)."""
    dec = json.JSONDecoder()
    achado = None
    for m in re.finditer(r"\{", texto):
        try:
            obj, _fim = dec.raw_decode(texto, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict) and "nota" in obj:
            achado = obj
    return achado


def _mensagem_final(saida):
    """Texto da última resposta do modelo, tirado do JSON de cada CLI (Claude: result; Codex: agent_message;
    agy/grok: response/result/text). Sem JSON reconhecível, devolve a saída inteira."""
    texto = ""
    for linha in saida.splitlines():
        try:
            ev = json.loads(linha)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
        if item.get("type") == "agent_message":
            texto = item.get("text") or texto
        for k in ("result", "response"):
            if isinstance(ev.get(k), str) and ev[k].strip():
                texto = ev[k]
    return texto or saida


def revisar(rev, bracos):
    tf = tarefas()
    arq = OUT / f"revisao-{rev}.jsonl"
    # revisão sem veredito (prazo estourado, CLI sem resposta) não conta: roda de novo
    feitos = {(j["braco"], j["id"]) for j in _ler(arq) if j.get("res")}
    trab = [j for j in _fazer_todos() if j["braco"] in bracos and (j["braco"], j["id"]) not in feitos]
    tmp = AQUI / "runs" / "_revisor"
    tmp.mkdir(parents=True, exist_ok=True)

    def um(j):
        pasta = RUNS / f"{j['braco']}-{j['id']}"
        partes = []
        for rel in j["arquivos"]:
            if rel.startswith("_") or rel.endswith((".lock",)):
                continue
            try:
                partes.append(f"--- {rel}\n" + (pasta / rel).read_text(encoding="utf-8")[:20000])
            except (OSError, UnicodeDecodeError):
                continue
        texto = "\n\n".join(partes) or "(nenhum arquivo entregue)"
        prompt = REVISAO.replace("{tarefa}", tf[j["id"]]).replace("{arquivos}", texto)
        cmd, modo = _revisor_cmd(rev)
        cod, saida, dur = _rodar(cmd, modo, prompt, tmp, 600)
        res = _json_final(_mensagem_final(saida))
        (tmp / f"{rev}-{j['braco']}-{j['id']}.txt").write_text(saida[-50000:], encoding="utf-8")
        r = {"braco": j["braco"], "id": j["id"], "rev": rev, "seg": round(dur), "uso": _uso(rev, saida),
             "chars_revisados": len(texto), "res": res}
        _anexar(arq, r)
        print(f"rev {rev} {j['braco']:<16} {j['id']:<16} nota={res and res.get('nota')} "
              f"aprovado={res and res.get('aprovado')}", flush=True)

    with ThreadPoolExecutor(max_workers=int(os.environ.get("BENCH_PARALELO", "3"))) as ex:
        list(ex.map(um, trab))


def _delta_cota(j):
    """(pontos de % da janela de 5 h, de 7 dias) gastos na execução, no plano de quem executou. None sem medida."""
    a, d = j.get("cota_antes"), j.get("cota_depois")
    if not a or not d:
        return None
    if "gemini_5h" in a or "claude_5h" in a:   # agy informa o que RESTA; os modelos da Anthropic têm janelas próprias
        g = "claude" if "@claude-" in j.get("braco", "") else "gemini"
        return (a.get(f"{g}_5h", 0) - d.get(f"{g}_5h", 0), a.get(f"{g}_7d", 0) - d.get(f"{g}_7d", 0))
    return ((d.get("5h") or 0) - (a.get("5h") or 0), (d.get("7d") or 0) - (a.get("7d") or 0))


def _fator_grok(fz):
    """Pontos de % da semana do Grok por US$ equivalente: variação do % entre a primeira e a última leitura (no mesmo
    período de cobrança) dividida pelo US$ das execuções do Grok entre elas. None sem dado suficiente."""
    gs = sorted((j for j in fz if j["braco"].startswith("grok") and j.get("cota_antes") and j.get("cota_depois")),
                key=lambda j: j["cota_antes"].get("lido") or "")
    gs = [j for j in gs if j["cota_antes"].get("fim") == gs[-1]["cota_antes"].get("fim")] if gs else []
    if len(gs) < 3:
        return None
    delta = (gs[-1]["cota_depois"]["7d"] or 0) - (gs[0]["cota_antes"]["7d"] or 0)
    usd = sum(j["uso"]["custo_usd"] for j in gs[:-1])
    return delta / usd if usd > 0 and delta > 0 else None


def resumo():
    fz = _fazer_todos()
    revs = {}
    for arq in OUT.glob("revisao-*.jsonl"):
        for r in _ler(arq):
            if r.get("res"):
                revs[(r["rev"], r["braco"], r["id"])] = r
    fator_grok = _fator_grok(fz)
    print("Qualidade pela revisão cega do Opus. Custo: US$ equivalente que o CLI informa (Claude, Grok) e pontos de %")
    print("da cota do plano por tarefa (Codex, Gemini, Claude; medido antes/depois de cada execução).")
    print(f"{'braço':<28} n  entreg  nota  aprov   seg   tok_saida  US$eq/t  cota5h/t  cota7d/t")
    linhas = []
    for b in sorted({j["braco"] for j in fz}):
        js = [j for j in fz if j["braco"] == b]
        n = len(js)
        entregou = sum(1 for j in js if [a for a in j["arquivos"] if not a.startswith("_")])
        rr = [revs[("opus", b, j["id"])]["res"] for j in js if ("opus", b, j["id"]) in revs]
        nota = sum(float(x.get("nota") or 0) for x in rr) / len(rr) if rr else float("nan")
        apr = sum(1 for x in rr if x.get("aprovado"))
        dl = [d for d in map(_delta_cota, js) if d and not b.startswith("grok")]
        if b.startswith("grok") and fator_grok:
            dl = [(float("nan"), j["uso"]["custo_usd"] * fator_grok) for j in js]
        c5 = sum(d[0] for d in dl) / len(dl) if dl else float("nan")
        c7 = sum(d[1] for d in dl) / len(dl) if dl else float("nan")
        usd = sum(j["uso"]["custo_usd"] for j in js) / n
        linhas.append((nota, f"{b:<28} {n:<2} {entregou:>2}/{n:<2}  {nota:4.1f}  {apr:>2}/{len(rr):<2}  {sum(j['seg'] for j in js) / n:5.0f}"
                             f"  {sum(j['uso']['saida'] for j in js) / n:9.0f}  {usd:7.2f}  {c5:8.1f}  {c7:8.2f}"))
    for _n, l in sorted(linhas, key=lambda x: -(x[0] if x[0] == x[0] else -1)):
        print(l)
    for rv in sorted({k[0] for k in revs}):
        rr = [r for k, r in revs.items() if k[0] == rv]
        print(f"revisor {rv}: {len(rr)} revisões, US$ {sum(r['uso']['custo_usd'] for r in rr):.2f}")


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    if argv[0] == "fazer":
        bracos = argv[1].split(",")
        ids = argv[2].split(",") if len(argv) > 2 else PADRAO_IDS
        if any(braco(b) is None for b in bracos) or any(not ID_OK.match(i) for i in ids):
            raise SystemExit("braço ou id inválido")
        fazer(bracos, ids)
    elif argv[0] == "revisar":
        revisar(argv[1], argv[2].split(","))
    elif argv[0] == "resumo":
        resumo()
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
