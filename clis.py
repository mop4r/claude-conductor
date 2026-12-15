"""Como chamar cada CLI sem tela (Codex, Gemini pelo agy, Grok) e ler o que ele respondeu.

Cada IA recebe o pedido por arquivo dentro da pasta de trabalho (a linha de comando do Windows tem limite) e uma
instrução curta que começa com a marca [orquestrador] (o TagTeam não espelha essas conversas)."""
import contextlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time

MARCA = "[orquestrador]"
IAS = ("codex", "gemini", "grok", "claude")
ESFORCOS = ("low", "medium", "high", "xhigh", "max")
SAIDA_MAX = 400_000          # caracteres guardados da saída do CLI
KILL_WIN = ["taskkill", "/T", "/F", "/PID"]


def _skills_claude():
    """As skills que o pedido manda ler (qualidade-ao-codar, seguranca-ao-codar), para o Claude delegado poder abri-las."""
    try:
        import local
        return local.skills()
    except Exception:  # noqa: BLE001 - sem o local.py, as skills ficam na pasta padrão
        from pathlib import Path
        return Path.home() / ".claude" / "skills"


SKILLS_CLAUDE = _skills_claude()


EXE = {"codex": "codex", "gemini": "agy", "grok": "grok", "claude": "claude"}


def instalado(ia):
    """O CLI da IA está no PATH (quem não tem um dos três usa os outros)."""
    return shutil.which(EXE[ia]) is not None


def _exe(nome):
    return shutil.which(nome) or nome


def comando(ia, modelo, esforco, pasta, so_leitura=False):
    """Lista de argumentos e como o prompt entra ("stdin" ou "arg")."""
    if ia == "codex":
        c = [_exe("codex"), "exec", "-m", modelo, "--skip-git-repo-check", "--json", "-C", str(pasta)]
        # CONDUCTOR_LEITURA_SEM_SANDBOX=1: o sandbox de leitura do Windows parou de abrir o terminal em sessões novas
        # (15/12/2026, "setup helper exited with status 1"); a revisão roda como a escrita, e o delegar.py continua
        # acusando qualquer arquivo mexido (mexeu_em_leitura). Só ligar enquanto o sandbox estiver quebrado.
        sem_sandbox = so_leitura and os.environ.get("CONDUCTOR_LEITURA_SEM_SANDBOX") == "1"
        c += ["-s", "read-only"] if so_leitura and not sem_sandbox else ["--dangerously-bypass-approvals-and-sandbox"]
        if esforco:
            c += ["-c", f"model_reasoning_effort={esforco}"]
        return c + ["-"], "stdin"
    if ia == "gemini":
        c = [_exe("agy"), "--model", modelo, "--output-format", "json", "--add-dir", str(pasta)]
        if so_leitura:
            c += ["--settings", json.dumps({"permissions": {"allow": ["read_file(*)"]}})]
        else:
            c += ["--dangerously-skip-permissions"]
        if esforco:
            c += ["--effort", esforco]
        return c + ["-p"], "arg"
    if ia == "grok":
        c = [_exe("grok"), "-m", modelo, "--output-format", "json", "--cwd", str(pasta)]
        c += ["--permission-mode", "dontAsk"] if so_leitura else ["--always-approve"]
        if esforco:
            c += ["--reasoning-effort", esforco]
        # grok e um .cmd (o 2.x): o cmd.exe troca o acento do argumento por "?" e corta acima de 8191 caracteres
        return c + ["--prompt-file"], "arquivo"
    if ia == "claude":
        # 14/12/2026: Haiku low empatou com o Codex Sol low no benchmark (BENCHMARK.md) e gasta o plano do Claude Code.
        # Sem as configurações do usuário (ganchos e memória dele não entram), sem salvar a sessão, sem MCP.
        c = [_exe("claude"), "-p", "--model", modelo, "--setting-sources", "project", "--no-session-persistence",
             "--strict-mcp-config", "--output-format", "json", "--add-dir", str(pasta), "--add-dir", str(SKILLS_CLAUDE)]
        if esforco:
            c += ["--effort", esforco]
        if so_leitura:
            c += ["--permission-mode", "dontAsk", "--allowedTools", "Read", "Glob", "Grep",
                  "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)", "Bash(git status:*)"]
        else:
            c += ["--dangerously-skip-permissions"]
        return c, "stdin"
    raise ValueError(f"IA desconhecida: {ia}")


def _matar_arvore(proc):
    if os.name == "nt":
        subprocess.run(KILL_WIN + [str(proc.pid)], capture_output=True, timeout=30, check=False)
    else:
        os.killpg(proc.pid, signal.SIGKILL)


def rodar(cmd, modo, prompt, cwd, prazo_s, env_extra=None):
    """Roda o CLI. Devolve (código, saída, segundos). Estourou o prazo: encerra a árvore inteira (o .CMD do npm sobe o
    node como filho, e matar só o pai deixaria a IA trabalhando sozinha) e devolve código -9.
    modo "arquivo": o prompt vai num arquivo UTF-8 fora da pasta de trabalho (o delegar lista o que mudou nela),
    apagado no fim."""
    if modo == "arquivo":
        fd, caminho = tempfile.mkstemp(prefix="orquestrador-", suffix=".md")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(prompt)
            return rodar(cmd + [caminho], "nenhum", prompt, cwd, prazo_s, env_extra)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.remove(caminho)
    args = cmd + ([prompt] if modo == "arg" else [])
    t0 = time.monotonic()
    extra = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    # o orquestrador roda em Python 3.12+; as regras de compatibilidade com 3.5 não se aplicam
    # nosemgrep: python36-compatibility-Popen1, python36-compatibility-Popen2
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", cwd=str(cwd),
                            env={**os.environ, **(env_extra or {})}, **extra)
    try:
        out, err = proc.communicate(input=prompt if modo == "stdin" else None, timeout=prazo_s)
        codigo = proc.returncode
    except subprocess.TimeoutExpired:
        _matar_arvore(proc)
        try:
            out, err = proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            out, err = "", ""
        codigo = -9
    saida = ((out or "") + "\n" + (err or "")[-8000:])[-SAIDA_MAX:]
    return codigo, saida, time.monotonic() - t0


def objetos_json(texto):
    """Todos os objetos JSON do texto, em uma linha (Codex) ou em várias (Grok, agy)."""
    dec = json.JSONDecoder()
    i, n = 0, len(texto)
    while i < n:
        i = texto.find("{", i)
        if i < 0:
            return
        try:
            obj, fim = dec.raw_decode(texto, i)
        except ValueError:
            i += 1
            continue
        if isinstance(obj, dict):
            yield obj
        i = fim


def _texto_do_evento(ev):
    """Texto final da IA neste evento, ou None. Codex: item agent_message; agy e Grok: o objeto final com usage."""
    item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
    if item.get("type") == "agent_message" and item.get("text"):
        return item["text"]
    if "usage" in ev:
        for k in ("result", "response", "text"):
            if isinstance(ev.get(k), str) and ev[k].strip():
                return ev[k]
    return None


def _n(u, *chaves):
    return sum(int(u.get(k) or 0) for k in chaves)


def _somar_uso(uso, ev):
    """Só os objetos de topo contam (o Codex repete o uso por turno em turn.completed; os outros dão no fim)."""
    if ev.get("type") not in (None, "turn.completed", "result") and not isinstance(ev.get("type"), int):
        return
    uso["custo_usd"] += float(ev.get("total_cost_usd") or 0)
    u = ev.get("usage")
    if isinstance(u, dict):
        uso["entrada"] += _n(u, "input_tokens")
        uso["saida"] += _n(u, "output_tokens", "reasoning_output_tokens", "thinking_tokens")
        uso["cache"] += _n(u, "cached_input_tokens", "cache_read_tokens", "cache_read_input_tokens")


def ler_resposta(saida):
    """(texto final da IA, uso) a partir da saída JSON do CLI. Uso: tokens e US$ equivalente quando o CLI informa."""
    texto = ""
    uso = {"entrada": 0, "saida": 0, "cache": 0, "custo_usd": 0.0}
    for ev in objetos_json(saida):
        texto = _texto_do_evento(ev) or texto
        _somar_uso(uso, ev)
    return texto, uso


SINAIS_DE_COTA = ("usage limit", "rate limit", "rate_limit", "quota", "429", "limit reached", "too many requests",
                  "exceeded your", "insufficient credits", "out of credits")
SINAIS_DE_CONTA = ("not signed in", "not authenticated", "account/read failed")


def falha_de_conta(codigo, saida, texto, *, sinais=SINAIS_DE_COTA + SINAIS_DE_CONTA):
    """Reconhece falhas de cota, login ou conta na saída do CLI."""
    if codigo == 0 and texto.strip():
        return False
    baixo = saida[-6000:].lower()
    return any(s in baixo for s in sinais)
