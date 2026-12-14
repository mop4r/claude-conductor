"""Benchmark do modo de revisão: o revisor de ponta (Fable) só acha, acha e sugere a correção, ou já corrige? Quem
aplica a correção (Opus, Sonnet, Codex) e quanto custa cada fluxo para o mesmo resultado?

  python -I revisao.py rodar <fluxo>[,<fluxo>] [repeticao] [projeto]   roda (retoma o que já está em out/)
  python -I revisao.py resumo                                   tabela por fluxo
  python -I revisao.py renota                                   corrige de novo o que está em runs/ (corretor mudou)

Fluxos:
  A   Fable acha (sem sugerir)        -> Opus corrige
  B1  Fable acha e sugere o código    -> Opus aplica
  B2  Fable acha e sugere o código    -> Sonnet aplica  -> Opus confere o diff
  B3  Fable acha e sugere o código    -> Codex aplica   -> Opus confere o diff
  C   Fable acha e corrige            -> Opus confere o diff

Projeto 1 (projeto/): 6 defeitos de classe comum (paginação, idempotência, 4xx, fuso, cache, limite) e 2 iscas.
Projeto 2 (projeto2/): 3 defeitos de ordem e estado (apagar antes de gravar, Retry-After, episódio que pisca) e uma
isca forte (except vazio que a spec exige). Os corretores (oculto/) nunca entram na pasta da execução. Custo de cada chamada ao Claude: `total_cost_usd` e tokens do
JSON do `claude -p` (preço de API, que mede o peso relativo no plano); o Codex é medido pela cota (cotas.py)."""
import json
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent.parent
RUNS, OUT = AQUI / "runs", AQUI / "out"
PROJETOS = {"1": (AQUI / "projeto", AQUI / "oculto" / "corretor.py", "cobranca.py"),
            "2": (AQUI / "projeto2", AQUI / "oculto" / "corretor2.py", "servico.py")}
PROJ = {"atual": "1"}
TESTE = "py -3 -I -m unittest discover -s testes -t ."
PRAZO = 1800

BASE = ("Projeto nesta pasta: código em {modulo}, spec em LEIA-ME.md, testes em testes/ "
        f"(rodar: {TESTE}). ")
REVISAR = {
    "acha": BASE + ("Você é revisor adversarial. Revise o código contra a spec e liste cada defeito: gravidade "
                    "(bloqueia, alta, media, baixa), arquivo:linha, evidência e cenário de falha. NÃO proponha "
                    "correção nem código. Não altere nenhum arquivo."),
    "sugere": BASE + ("Você é revisor adversarial. Revise o código contra a spec e liste cada defeito: gravidade "
                      "(bloqueia, alta, media, baixa), arquivo:linha, evidência, cenário de falha e a correção: o "
                      "trecho de código corrigido e o teste que reprova o defeito. Não altere nenhum arquivo."),
    "corrige": BASE + ("Você é revisor adversarial. Revise o código contra a spec e corrija você mesmo cada defeito "
                       "que achar, com um teste em testes/ que o reprova. Rode os testes no fim. Responda com a lista "
                       "do que corrigiu (gravidade, arquivo:linha, o que mudou)."),
}
CORRIGIR = BASE + ("Um revisor apontou os defeitos abaixo. Corrija cada um no código; para cada um, escreva em testes/ "
                   "um teste que o reprova. Confira cada achado contra a spec antes de mexer: achado errado não se "
                   "aplica. Rode os testes no fim e responda com o que mudou.\n\n--- relatório do revisor ---\n{rel}")
CONFERIR = BASE + ("Um colega corrigiu defeitos nesta pasta. Confira o diff (git diff HEAD, e os arquivos novos em "
                   "git status) contra a spec: cada correção está certa e tem teste? Responda APROVADO ou a lista "
                   "dos defeitos que restam. Não altere nenhum arquivo.")

LEITURA = ["Read", "Glob", "Grep", "Bash(py:*)", "Bash(git diff:*)", "Bash(git status:*)"]
ESCRITA = LEITURA + ["Edit", "Write"]
MODELOS = {"fable": "fable", "opus": "opus", "sonnet": "sonnet", "haiku": "haiku"}

FLUXOS = {
    "A": [("revisar", "fable", "acha"), ("corrigir", "opus")],
    "B1": [("revisar", "fable", "sugere"), ("corrigir", "opus")],
    "B2": [("revisar", "fable", "sugere"), ("corrigir", "sonnet"), ("conferir", "opus")],
    "B3": [("revisar", "fable", "sugere"), ("corrigir", "codex"), ("conferir", "opus")],
    "C": [("revisar", "fable", "corrige"), ("conferir", "opus")],
    # 14/12/2026: quem acha (sem sugerir), com o mesmo corretor barato para todos (Codex Sol low)
    "R-opusagy": [("revisar", "agy:claude-opus-5-5-high", "acha"), ("corrigir", "codex")],
    "R-sonnetagy": [("revisar", "agy:claude-sonnet-5-5-high", "acha"), ("corrigir", "codex")],
    "R-astra63": [("revisar", "codex:gpt-6.3-astra", "acha"), ("corrigir", "codex")],
    "R-debate": [("revisar", "debate", "acha"), ("corrigir", "codex")],
    "R-opus": [("revisar", "opus", "acha"), ("corrigir", "codex")],
    "R-sonnet": [("revisar", "sonnet", "acha"), ("corrigir", "codex")],
    "R-haiku": [("revisar", "haiku", "acha"), ("corrigir", "codex")],
}


def _texto_do_debate(j):
    """As respostas inteiras da última rodada do debate, lidas do registro (o JSON do debater corta cada uma)."""
    reg = j.get("registro")
    if not reg or not Path(reg).is_dir():
        return ""
    rodadas = sorted({f.name.split("-")[0] for f in Path(reg).glob("r*-*.txt")})
    if not rodadas:
        return ""
    partes = []
    for f in sorted(Path(reg).glob(f"{rodadas[-1]}-*.txt")):
        ultimo = ""
        for linha in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                item = (json.loads(linha).get("item") or {})
            except ValueError:
                continue
            if item.get("type") == "agent_message" and item.get("phase") != "commentary":
                ultimo = item.get("text") or ultimo
        if ultimo:
            partes.append(f"--- {f.stem} ---\n{ultimo}")
    return "\n\n".join(partes)


def revisor_externo(quem, prompt, pasta):
    """Revisão só de leitura fora do plano do Claude Code: agy:<modelo>, codex:<modelo> ou debate."""
    t = time.time()
    if quem.startswith("agy:"):
        cmd = [shutil.which("agy") or "agy", "--model", quem[4:], "--output-format", "json",
               "--settings", json.dumps({"permissions": {"allow": ["read_file(*)"]}}), "--add-dir", str(pasta), "-p", prompt]
        p = subprocess.run(cmd, cwd=pasta, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=PRAZO, stdin=subprocess.DEVNULL)
        try:
            j = json.loads(p.stdout)
            texto = j.get("result") or j.get("response") or j.get("text") or ""
        except ValueError:
            texto = p.stdout[-20000:]
        return {"modelo": quem, "segundos": round(time.time() - t), "texto": texto, "erro": None if texto else (p.stderr or "")[-800:]}
    pedido = pasta.parent / f"{pasta.name}-revisao.md"
    pedido.write_text(prompt, encoding="utf-8")
    if quem == "debate":
        cmd = [sys.executable, "-I", str(RAIZ / "debater.py"), "--pasta", str(pasta), "--pergunta", str(pedido)]
    else:
        cmd = [sys.executable, "-I", str(RAIZ / "delegar.py"), "--pasta", str(pasta), "--pedido", str(pedido),
               "--tipo", "revisao", "--ia", "codex", "--modelo", quem.split(":", 1)[1], "--esforco", "medium"]
    antes = cota_codex()
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=PRAZO,
                       stdin=subprocess.DEVNULL)
    try:
        j = json.loads(p.stdout.strip().splitlines()[-1]) if quem != "debate" else json.loads(p.stdout)
    except (ValueError, IndexError):
        j = {"erro": (p.stderr or p.stdout)[-800:]}
    texto = j.get("resposta") or _texto_do_debate(j) or json.dumps(j, ensure_ascii=False)[:30000]
    return {"modelo": quem, "segundos": round(time.time() - t), "texto": texto, "status": j.get("status"),
            "cota_antes": antes, "cota_depois": cota_codex()}


def claude(modelo, prompt, pasta, escreve):
    cmd = [shutil.which("claude") or "claude", "-p", "--model", MODELOS[modelo], "--setting-sources", "project",
           "--no-session-persistence", "--strict-mcp-config", "--output-format", "json",
           "--permission-mode", "dontAsk", "--allowedTools", *(ESCRITA if escreve else LEITURA),
           "--add-dir", str(pasta), "--"]
    t = time.time()
    p = subprocess.run(cmd, input=prompt, cwd=pasta, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=PRAZO)
    try:
        j = json.loads(p.stdout)
    except ValueError:
        return {"erro": (p.stderr or p.stdout)[-800:], "segundos": round(time.time() - t)}
    u = j.get("usage") or {}
    return {"modelo": modelo, "custo_usd": j.get("total_cost_usd"), "turnos": j.get("num_turns"),
            "entrada": u.get("input_tokens"), "saida": u.get("output_tokens"),
            "cache_lido": u.get("cache_read_input_tokens"), "cache_criado": u.get("cache_creation_input_tokens"),
            "segundos": round(time.time() - t), "texto": j.get("result") or "", "erro_api": j.get("is_error")}


def cota_codex():
    p = subprocess.run([sys.executable, "-I", str(RAIZ / "cotas.py")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180, stdin=subprocess.DEVNULL)
    return next((l.strip() for l in p.stdout.splitlines() if l.startswith("codex")), None)


def codex(prompt, pasta):
    pedido = pasta.parent / f"{pasta.name}-pedido.md"
    pedido.write_text(prompt, encoding="utf-8")
    antes = cota_codex()
    t = time.time()
    p = subprocess.run([sys.executable, "-I", str(RAIZ / "delegar.py"), "--pasta", str(pasta), "--pedido", str(pedido),
                        "--tipo", "medio", "--ia", "codex", "--modelo", "gpt-6.2-sol", "--esforco", "low",
                        "--teste", TESTE], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                       timeout=PRAZO)
    try:
        j = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        j = {"status": "sem_json", "erro": (p.stderr or p.stdout)[-800:]}
    return {"modelo": "codex", "status": j.get("status"), "uso": j.get("uso"), "cota_antes": antes,
            "cota_depois": cota_codex(), "segundos": round(time.time() - t), "texto": j.get("resposta") or ""}


def git(pasta, *args):
    return subprocess.run(["git", *args], cwd=pasta, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL,
                          errors="replace").stdout


def preparar(pasta):
    if pasta.exists():
        shutil.rmtree(pasta)
    shutil.copytree(PROJETOS[PROJ["atual"]][0], pasta, ignore=shutil.ignore_patterns("__pycache__"))
    (pasta / ".gitignore").write_text("__pycache__/\n.orquestrador/\n", encoding="utf-8")
    git(pasta, "init", "-q")
    git(pasta, "-c", "user.email=bench@local", "-c", "user.name=bench", "add", "-A")
    git(pasta, "-c", "user.email=bench@local", "-c", "user.name=bench", "commit", "-q", "-m", "base")


def corrigir_nota(pasta):
    p = subprocess.run([sys.executable, "-I", str(PROJETOS[PROJ["atual"]][1]), str(pasta)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300, stdin=subprocess.DEVNULL)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"erro": (p.stderr or p.stdout)[-500:]}


def _p(texto):
    return texto.replace("{modulo}", PROJETOS[PROJ["atual"]][2])


def rodar(fluxo, rep):
    nome = f"{fluxo}-{rep}" if PROJ["atual"] == "1" else f"{fluxo}-p{PROJ['atual']}-{rep}"
    saida = OUT / f"{nome}.json"
    if saida.exists():
        return json.loads(saida.read_text(encoding="utf-8"))
    pasta = RUNS / nome
    preparar(pasta)
    passos, relatorio = [], ""
    for passo in FLUXOS[fluxo]:
        if passo[0] == "revisar":
            if passo[1] in MODELOS:
                r = claude(passo[1], _p(REVISAR[passo[2]]), pasta, escreve=passo[2] == "corrige")
            else:
                r = revisor_externo(passo[1], _p(REVISAR[passo[2]]), pasta)
            relatorio = r.get("texto", "")
            if passo[2] != "corrige":
                r["mexeu"] = bool(git(pasta, "status", "--porcelain").strip())
        elif passo[0] == "corrigir":
            prompt = _p(CORRIGIR).replace("{rel}", relatorio)
            r = codex(prompt, pasta) if passo[1] == "codex" else claude(passo[1], prompt, pasta, escreve=True)
            r["nota_antes_da_conferencia"] = corrigir_nota(pasta)
        else:
            r = claude(passo[1], _p(CONFERIR), pasta, escreve=False)
            r["aprovou"] = "APROVADO" in (r.get("texto") or "").upper()[:400]
        r["passo"] = passo[0]
        passos.append(r)
    res = {"fluxo": fluxo, "rep": rep, "projeto": PROJ["atual"], "passos": passos, "nota": corrigir_nota(pasta),
           "diff_linhas": len(git(pasta, "diff", "HEAD").splitlines())}
    OUT.mkdir(exist_ok=True)
    saida.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def resumo():
    linhas = []
    for f in sorted(OUT.glob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        n = r["nota"]
        bugs = sum(1 for k, v in n.items() if k[:1] in "BH" and v is True)
        total_bugs = sum(1 for k in n if k[:1] in "BH")
        iscas = sum(1 for k, v in n.items() if k.startswith("D") and v is True)
        total_iscas = sum(1 for k in n if k.startswith("D"))
        custo = {}
        for p in r["passos"]:
            custo[p.get("modelo", "?")] = round(custo.get(p.get("modelo", "?"), 0) + (p.get("custo_usd") or 0), 3)
        total = round(sum(v for k, v in custo.items() if k != "codex"), 3)
        saida_fable = sum((p.get("saida") or 0) for p in r["passos"] if p.get("modelo") == "fable")
        seg = sum(p.get("segundos") or 0 for p in r["passos"])
        conf = [p.get("aprovou") for p in r["passos"] if p["passo"] == "conferir"]
        linhas.append((f'{r["fluxo"]}-p{r.get("projeto", "1")}', r["rep"], f"{bugs}/{total_bugs}",
                       f"{iscas}/{total_iscas}", n.get("visiveis_passam"), n.get("casos_de_teste"), total,
                       custo, saida_fable, seg, conf))
    print(f"{'fluxo':8}{'rep':>4}{'casos':>8}{'iscas':>8}{'vis':>5}{'testes':>7}{'US$ Claude':>11}  "
          f"{'tokens saída Fable':>18}{'seg':>6}  custo por modelo / conferência")
    for l in linhas:
        print(f"{l[0]:8}{l[1]:>4}{l[2]:>8}{l[3]:>8}{str(l[4])[0]:>5}{l[5]:>7}{l[6]:>11}  {l[8]:>18}{l[9]:>6}  "
              f"{l[7]} {l[10]}")


def renota():
    """Roda o corretor atual sobre cada execução guardada e regrava a nota em out/ (o resto fica)."""
    for f in sorted(OUT.glob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        pasta = RUNS / f.stem
        if not pasta.is_dir():
            print(f.stem, "sem a pasta da execução")
            continue
        PROJ["atual"] = r.get("projeto", "1")
        nova = corrigir_nota(pasta)
        mudou = {k: (r["nota"].get(k), v) for k, v in nova.items() if r["nota"].get(k) != v}
        r["nota"] = nova
        f.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f.stem, mudou or "igual")


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "resumo":
        return resumo()
    if len(sys.argv) >= 2 and sys.argv[1] == "renota":
        return renota()
    if len(sys.argv) < 3 or sys.argv[1] != "rodar":
        print(__doc__)
        return 2
    fluxos = [f for f in sys.argv[2].split(",") if f in FLUXOS]
    rep = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    PROJ["atual"] = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] in PROJETOS else "1"
    with ThreadPoolExecutor(max_workers=3) as ex:
        for r in ex.map(lambda f: rodar(f, rep), fluxos):
            print(r["fluxo"], json.dumps(r["nota"], ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
