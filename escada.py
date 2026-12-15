"""Escada de revisão: um modelo mais barato pede a revisão a um mais forte, subindo só o necessário.

Uso, de dentro de qualquer sessão (Haiku, Sonnet, Opus, Fable):
    py -3 -I <esta pasta>/escada.py --pasta <código> --de <haiku|sonnet|opus|fable> --complexidade <media|alta|critica>
        --pergunta <arquivo.md | ->        (com "-", a pergunta vem pela entrada padrão)

1. O degrau de destino sai da complexidade, pulando degraus quando vale: média vai direto ao Opus; alta e crítica,
   ao debate entre os modelos de ponta das outras IAs (`debater.py`), que revisa tão bem quanto o Fable sem gastar a
   cota da Anthropic (medido em 10/12/2026); quem já está no degrau sobe um. O Fable responde só em dois casos: o
   debate não chegou a consenso (desempate) ou `--confirmacao-final` (uma única rodada final em mudança crítica).
   Nunca desce.
2. Cota da Anthropic primeiro: cada degrau Claude tem o seu limite (o Fable, mais caro, o mais apertado). Sem cota, o
   Opus vira um revisor de ponta de outra IA (Codex Astra, Gemini Carbon ou Neon, conforme a cota de cada um) e o
   Fable vira o debate direto entre Gemini e Codex. Leitura de cota velha (a barra de status não roda sem tela) conta
   como desconhecida.
3. O degrau Claude roda sem tela, só leitura (lê, procura; o único comando permitido é este script, para subir mais
   um degrau se ele mesmo não tiver confiança), sem gravar a conversa e sem os ganchos do usuário.
4. Uma cadeia (ESCADA_CADEIA) atravessa todas as chamadas, com teto de profundidade e de chamadas; tudo fica em
   `registro/<cadeia>/`.

Saída: JSON com o degrau que respondeu, o veredito, a confiança, a resposta e o caminho da cadeia."""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import clis  # noqa: E402
import cotas  # noqa: E402
import debater  # noqa: E402
import delegar  # noqa: E402

NIVEIS = ("haiku", "sonnet", "opus", "fable")
RANK = {n: i for i, n in enumerate(NIVEIS)}
COMPLEXIDADES = ("media", "alta", "critica")
PERGUNTA_MAX = 60_000

ESCADA_PADRAO = {
    "complexidade": {"media": "opus", "alta": "debate", "critica": "debate"},
    # o Fable não é destino direto: só desempata o debate sem consenso ou faz a confirmação final pedida
    "fable_so_desempate": True,
    # a cota é do plano da Anthropic, uma só para os quatro; o degrau mais caro exige mais folga
    "claude": {"opus": {"limite_5h": 85, "folga_minima": -20}, "fable": {"limite_5h": 50, "folga_minima": -10}},
    "cota_velha_min": 30,
    "profundidade_max": 4,
    "chamadas_max": 6,
    "prazo_s": {"opus": 1500, "fable": 2400, "externo": 1500},
    # quem faz o papel do Opus quando falta cota da Anthropic: o primeiro com cota, de ponta primeiro
    # (14/12/2026: Carbon e Neon saíram, gastam muita cota; o Carbon não respondeu em 15 min numa mudança real)
    "externo": [
        {"ia": "codex", "modelo": "gpt-6.3-astra", "esforco": "medium", "limite_5h": 60, "folga_minima": -10},
        {"ia": "codex", "modelo": "gpt-6.2-sol", "esforco": "medium"},
        {"ia": "gemini", "modelo": "gemini-4-hydrogen-high", "esforco": None},
    ],
    # o degrau médio quando a complexidade aponta "externo_leve": achou os 4 defeitos altos de uma mudança real em
    # 98 s, onde o Opus não achou nenhum (BENCHMARK.md, 14/12/2026); sem ninguém com cota, o Opus responde
    "externo_leve": [
        {"ia": "codex", "modelo": "gpt-6.3-astra", "esforco": "low"},
        {"ia": "codex", "modelo": "gpt-6.2-sol", "esforco": "medium"},
        {"ia": "gemini", "modelo": "gemini-4-hydrogen-high", "esforco": None},
    ],
}
EXTERNOS = ("externo", "externo_leve")

PEDIDO_CLAUDE = """Você é o degrau {modelo} da escada de revisão (cadeia {cadeia}, nível {nivel}). Quem pediu: {de}.
Responda à pergunta abaixo com evidência conferida por você no código, em {pasta} (só leitura: Read, Grep, Glob).
Seja adversarial e preciso: confira antes de afirmar; não concorde por educação.
{so_acha}

Subir mais um degrau (uma vez, no máximo): só se, depois de investigar, a sua confiança não for alta E a questão for de
risco (concorrência, dado perdido ou errado, produção, segurança, dinheiro). Para subir, rode pela ferramenta Bash
(não pelo PowerShell), exatamente:
    py -3 -I escada.py --pasta "{pasta}" --de {modelo} --complexidade critica --pergunta - <<'FIM'
    <a pergunta original, o que você já conferiu (arquivo:linha) e a dúvida exata>
    FIM
e trate a resposta como evidência a conferir, não como verdade. {sobre_o_topo}

Termine com exatamente duas linhas:
VEREDITO: <a sua conclusão em uma frase>
CONFIANCA: <alta | media | baixa>

PERGUNTA:
{pergunta}
"""
SOBRE_O_TOPO = {
    "opus": "Acima de você está o Fable.",
    "fable": "Você é o último degrau Claude: acima está o debate entre os modelos de ponta do Codex e do Gemini.",
}

PEDIDO_EXTERNO = """Você está fazendo a revisão que normalmente seria do Claude Opus (a cota da Anthropic está baixa).
Responda à pergunta com evidência conferida no código (arquivo:linha). Seja adversarial e preciso.
{so_acha}
Termine com exatamente duas linhas:
VEREDITO: <a sua conclusão em uma frase>
CONFIANCA: <alta | media | baixa>

PERGUNTA:
{pergunta}
"""

VEREDITO = debater.VEREDITO
CONFIANCA = re.compile(r"^\s*\**\s*CONFIAN[CÇ]A\s*\**\s*:\s*\**\s*(alta|m[eé]dia|baixa)\b", re.IGNORECASE | re.MULTILINE)


class ErroDeUso(Exception):
    pass


@dataclass
class Ambiente:
    """O que vem de fora e o teste troca."""
    rot: dict = None
    cotas: object = cotas.todas
    idade_cota_min: object = None          # minutos desde a última leitura da cota do Claude (None = desconhecida)
    rodar_claude: object = None            # (cmd, prompt, cwd, prazo_s, env) -> (codigo, saida, segundos)
    rodar_cli: object = clis.rodar
    debate: object = debater.debater
    instalado: object = clis.instalado
    agora: object = time.time
    env: dict = None


def config(rot):
    return {**ESCADA_PADRAO, **(rot or {}).get("escada", {}), "contas_trocaveis": sorted(delegar.contas_trocaveis(rot)),
            "debate": debater.config(rot)}


def _idade_cota_claude():
    try:
        return (time.time() - os.path.getmtime(cotas.USO_CLAUDE)) / 60
    except (OSError, AttributeError):
        return None


def claude_bloqueado(modelo, estado, idade_min, cfg):
    """Motivo para não usar o degrau Claude agora, ou None. Leitura velha ou ausente: desconhecida, não bloqueia."""
    if idade_min is None or idade_min > cfg["cota_velha_min"]:
        return None
    c = next((x for x in estado if x.get("ia") == "claude-code"), None)
    lim = cfg["claude"].get(modelo, {})
    return delegar._motivo_fora(c, lim.get("limite_5h", 85), lim.get("folga_minima", -20))


def destino(de, complexidade, cfg, final=False):
    """O degrau que deve responder: o da complexidade, ou um acima de quem pediu; acima do Fable, o debate. Com
    fable_so_desempate, o Fable vira o debate, a não ser na confirmação final (final=True), que vai ao Fable."""
    if final:
        return "debate" if de == "fable" else "fable"
    nome = cfg["complexidade"][complexidade]
    if nome in EXTERNOS:
        # 14/12/2026: um revisor de ponta de outra IA sozinho achou na mudança real o que o debate achava, com um quarto
        # das chamadas (BENCHMARK.md); o debate fica para a complexidade que ainda o pede e para o achado em disputa
        return nome
    alvo = len(NIVEIS) if nome == "debate" else RANK[nome]
    if de in RANK:
        alvo = max(alvo, RANK[de] + 1)
    if alvo == RANK["fable"] and cfg.get("fable_so_desempate"):
        alvo = len(NIVEIS)
    return "debate" if alvo >= len(NIVEIS) else NIVEIS[alvo]


def desempatador(de, cfg, estado, idade):
    """Quem desempata um debate sem consenso (ou sem resposta): o Fable dentro da cota; sem ela, o Opus, se quem pediu
    está abaixo dele. (modelo, por quê) ou (None, por quê)."""
    if de == "fable":
        return None, "quem pediu já é o Fable"
    motivo = claude_bloqueado("fable", estado, idade, cfg)
    if not motivo:
        return "fable", "desempate do debate"
    if RANK.get(de, -1) < RANK["opus"] and not claude_bloqueado("opus", estado, idade, cfg):
        return "opus", f"desempate do debate; fable: {motivo}"
    return None, f"sem desempate: fable: {motivo}"


def rotear(de, complexidade, cfg, estado, idade, final=False):
    """(tipo, degrau Claude ou None, por quê): "claude" no degrau da complexidade, "externo" no lugar do Opus sem cota
    da Anthropic, "debate" acima do Fable ou no lugar dele sem cota (a não ser que quem pediu esteja abaixo do Opus e o
    Opus ainda tenha cota: aí o Opus responde)."""
    alvo = destino(de, complexidade, cfg, final)
    if alvo in EXTERNOS:
        # o degrau vai como None no externo de sempre e como "externo_leve" no médio (a lista que a execução usa)
        return ("externo", None if alvo == "externo" else alvo,
                f"complexidade {complexidade}, pedido de {de}: revisor externo único" +
                ("" if alvo == "externo" else " (externo_leve)"))
    if alvo == "debate":
        return "debate", None, f"complexidade {complexidade}, pedido de {de}: debate (o Fable só desempata)"
    motivo = claude_bloqueado(alvo, estado, idade, cfg)
    if not motivo:
        return "claude", alvo, ("confirmação final" if final else f"complexidade {complexidade}") + f", pedido de {de}"
    if alvo == "fable" and RANK.get(de, -1) < RANK["opus"] and not claude_bloqueado("opus", estado, idade, cfg):
        return "claude", "opus", f"fable: {motivo}; o Opus ainda tem cota"
    return ("debate" if alvo == "fable" else "externo"), None, motivo


def escolher_externo(estado, cfg, instalado, lista="externo"):
    """O revisor de outra IA que faz o papel do Opus: o primeiro da lista com cota e CLI. Devolve (candidato, fora).
    Todos segurados só pelo ritmo da semana: o primeiro deles responde como último recurso (como o delegar e o
    debater); antes, a escada ficava sem revisor e o pedido de revisão se perdia."""
    fora = []
    for cand in cfg.get(lista) or cfg["externo"]:
        if not instalado(cand["ia"]):
            fora.append({**cand, "motivo": "CLI não instalado"})
            continue
        cand, _, motivo = delegar.avaliar_candidato(cand, estado, cfg)
        if motivo is None:
            return cand, fora
        fora.append({**cand, "motivo": motivo})
    pelo_ritmo = [f for f in fora if f["motivo"].startswith("folga")]
    if pelo_ritmo:
        escolhido = {k: v for k, v in pelo_ritmo[0].items() if k != "motivo"}
        escolhido["rebaixado"] = "último recurso: " + pelo_ritmo[0]["motivo"]
        return escolhido, [f for f in fora if f is not pelo_ritmo[0]]
    return None, fora


def ler_fecho(texto):
    v = VEREDITO.findall(texto or "")
    c = CONFIANCA.findall(texto or "")
    conf = c[-1].lower().replace("é", "e") if c else None
    return (v[-1].strip() if v else None), conf


# ---------------------------------------------------------------- cadeia
class Cadeia:
    """O fio que atravessa as chamadas aninhadas: id, nível e a contagem de chamadas, em registro/<id>/."""

    def __init__(self, env, agora):
        self.id = env.get("ESCADA_CADEIA") or time.strftime("%Y%m%d-%H%M%S", time.localtime(agora())) + "-escada-" + \
            hashlib.sha256(str(agora()).encode()).hexdigest()[:6]
        if not re.fullmatch(r"[0-9A-Za-z-]{6,80}", self.id):
            raise ErroDeUso("ESCADA_CADEIA inválida")
        try:
            self.nivel = int(env.get("ESCADA_NIVEL") or 0)
        except ValueError as e:
            raise ErroDeUso("ESCADA_NIVEL inválido") from e
        self.dir = delegar.REGISTRO / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.arq = self.dir / "cadeia.json"

    def ler(self):
        try:
            return json.loads(self.arq.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"chamadas": []}

    def anotar(self, passo):
        d = self.ler()
        d["chamadas"].append(passo)
        self.arq.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        return len(d["chamadas"])

    def env_filho(self, base):
        return {**base, "ESCADA_CADEIA": self.id, "ESCADA_NIVEL": str(self.nivel + 1)}


# ---------------------------------------------------------------- degraus
def comando_claude(modelo, pasta):
    """Só leitura: ler e procurar no código; o único comando é esta escada, para subir mais um degrau."""
    exe = shutil.which("claude") or "claude"
    return [exe, "-p", "--model", modelo, "--setting-sources", "project", "--no-session-persistence",
            "--output-format", "json", "--permission-mode", "dontAsk",
            "--allowedTools", "Read", "Grep", "Glob", "Bash(py -3 -I escada.py:*)",
            "--add-dir", str(pasta), "--"]
    # o "--" fecha as opções: --add-dir e --allowedTools aceitam vários valores e engoliriam o pedido que vem depois
    # (medido em 10/12/2026: a sessão abria sem pergunta e falhava em 1 s)


def _rodar_claude_padrao(cmd, prompt, cwd, prazo_s, env):
    return clis.rodar(cmd, "arg", prompt, cwd, prazo_s, env)


def degrau_claude(amb, cad, modelo, de, pasta, pergunta, cfg):
    n = len(cad.ler()["chamadas"]) + 1
    pedido = cad.dir / f"pedido-{n}-{modelo}.md"
    pedido.write_text(PEDIDO_CLAUDE.format(modelo=modelo, cadeia=cad.id, nivel=cad.nivel, de=de, pasta=pasta,
                                           sobre_o_topo=SOBRE_O_TOPO.get(modelo, ""), pergunta=pergunta,
                                           so_acha=debater.SO_ACHA),
                      encoding="utf-8")
    instrucao = f"Leia o arquivo {pedido.as_posix()} e faça exatamente o que ele pede."
    rodar = amb.rodar_claude or _rodar_claude_padrao
    codigo, saida, seg = rodar(comando_claude(modelo, pasta), instrucao, AQUI, cfg["prazo_s"].get(modelo, 1500),
                               cad.env_filho(amb.env if amb.env is not None else dict(os.environ)))
    (cad.dir / f"saida-{n}-{modelo}.json").write_text(saida, encoding="utf-8")
    texto = ""
    for ev in clis.objetos_json(saida):
        if isinstance(ev.get("result"), str):
            texto = ev["result"]
    veredito, conf = ler_fecho(texto)
    status = "ok" if codigo == 0 and texto.strip() else ("prazo" if codigo == -9 else "falhou")
    return {"degrau": modelo, "ia": "claude", "modelo": modelo, "status": status, "segundos": round(seg), "veredito": veredito,
            "confianca": conf, "resposta": texto}


def degrau_externo(amb, cad, pasta, pergunta, cfg, estado, lista="externo"):
    cand, fora = escolher_externo(estado, cfg, amb.instalado, lista)
    if cand is None:
        return {"degrau": "externo", "status": "sem_ia", "fora": fora}
    n = len(cad.ler()["chamadas"]) + 1
    with delegar.Trava(pasta, cfg["prazo_s"]["externo"]):
        nome = f"escada-{cad.id}-{n}.md"
        arq = pasta / ".orquestrador" / nome
        arq.write_text(delegar.PREAMBULO.format(pasta=pasta, skills=delegar.SKILLS.as_posix(), modo=delegar.MODO_LEITURA)
                       + PEDIDO_EXTERNO.format(pergunta=pergunta, so_acha=debater.SO_ACHA), encoding="utf-8")
        try:
            antes = delegar.fotografia(pasta)
            cmd, modo = clis.comando(cand["ia"], cand["modelo"], cand.get("esforco"), pasta, so_leitura=True)
            codigo, saida, seg = amb.rodar_cli(cmd, modo, f"{clis.MARCA} Leia o arquivo .orquestrador/{nome} desta "
                                               "pasta e faça exatamente o que ele pede.", pasta, cfg["prazo_s"]["externo"],
                                               delegar.ambiente_cli(cand))
            mexidos = delegar.mudados(antes, delegar.fotografia(pasta))
        finally:
            arq.unlink(missing_ok=True)
    (cad.dir / f"saida-{n}-{cand['ia']}.txt").write_text(saida, encoding="utf-8")
    texto, uso = clis.ler_resposta(saida)
    veredito, conf = ler_fecho(texto)
    status = "mexeu_em_leitura" if mexidos else ("ok" if codigo == 0 and texto.strip() else "falhou")
    return {"degrau": "externo", "ia": cand["ia"], "modelo": cand["modelo"], "status": status, "segundos": round(seg),
            "veredito": veredito, "confianca": conf, "resposta": texto, "fora": fora, "uso": uso,
            **({"conta": cand["conta"]} if "conta" in cand else {})}


def degrau_debate(amb, cad, pasta, pergunta):
    res = amb.debate(pasta, pergunta, None, debater.Ambiente(rot=amb.rot, cotas=amb.cotas, rodar=amb.rodar_cli,
                                                             agora=amb.agora, instalado=amb.instalado))
    ultima = res["rodadas"][-1]["respostas"] if res.get("rodadas") else []
    vereditos = [f"{r['modelo']}: {r.get('veredito')}" for r in ultima if r.get("status") == "ok"]
    texto = "\n\n".join(f"--- {r.get('conta', r['ia'])} / {r['modelo']} ---\n{(r.get('resposta') or '')[-4000:]}"
                        for r in ultima)
    return {"degrau": "debate", "status": res["status"], "veredito": " | ".join(vereditos) or None,
            "confianca": "alta" if res["status"] == "consenso" else "media", "resposta": texto,
            "registro": res.get("registro"), "fora": res.get("fora")}


# ---------------------------------------------------------------- escada
def _anotar(cad, r, de):
    return cad.anotar({k: r.get(k) for k in ("degrau", "ia", "modelo", "status", "segundos", "veredito", "confianca",
                                             "por_que")} | {"de": de, "nivel": cad.nivel})


PEDIDO_DESEMPATE = """{pergunta}

O DEBATE ENTRE AS OUTRAS IAS ({status}) respondeu assim. Confira no código e decida; não concorde por educação.
{respostas}
"""


def escada(pasta, pergunta, de, complexidade, amb=None, final=False):
    amb = amb or Ambiente()
    cfg = config(amb.rot if amb.rot is not None else delegar.ler_roteamento())
    env = amb.env if amb.env is not None else dict(os.environ)
    cad = Cadeia(env, amb.agora)
    if cad.nivel >= cfg["profundidade_max"]:
        return {"status": "teto", "motivo": f"profundidade {cad.nivel} no teto de {cfg['profundidade_max']}",
                "cadeia": cad.id}
    feitas = len(cad.ler()["chamadas"])
    if feitas >= cfg["chamadas_max"]:
        return {"status": "teto", "motivo": f"{feitas} chamadas na cadeia, teto de {cfg['chamadas_max']}",
                "cadeia": cad.id}
    estado = amb.cotas()
    idade = amb.idade_cota_min() if callable(amb.idade_cota_min) else _idade_cota_claude()
    tipo, alvo, por_que = rotear(de, complexidade, cfg, estado, idade, final)
    if tipo == "debate":
        r = degrau_debate(amb, cad, pasta, pergunta)
    elif tipo == "externo":
        r = degrau_externo(amb, cad, pasta, pergunta, cfg, estado, alvo or "externo")
        if (r["status"] == "sem_ia" and alvo == "externo_leve" and RANK.get(de, -1) < RANK["opus"]
                and not claude_bloqueado("opus", estado, idade, cfg)):
            por_que += "; nenhum revisor do externo_leve com cota: o Opus responde"
            r = degrau_claude(amb, cad, "opus", de, pasta, pergunta, cfg)
    else:
        r = degrau_claude(amb, cad, alvo, de, pasta, pergunta, cfg)
    r["por_que"] = por_que
    total = _anotar(cad, r, de)
    if tipo == "debate" and r["status"] in ("sem_consenso", "opiniao_unica", "sem_ia"):
        quem, por_que2 = desempatador(de, cfg, estado, idade)
        if quem and total < cfg["chamadas_max"]:
            debate = {k: r.get(k) for k in ("status", "veredito", "registro")}
            r = degrau_claude(amb, cad, quem, de, pasta, PEDIDO_DESEMPATE.format(
                pergunta=pergunta, status=r["status"], respostas=(r.get("resposta") or "(nenhuma)")[-12000:]), cfg)
            r["por_que"], r["debate"] = f"debate {debate['status']}: {por_que2}", debate
            total = _anotar(cad, r, de)
        else:
            r["por_que"] += f"; {por_que2 if not quem else 'sem desempate: teto de chamadas da cadeia'}"
    with (delegar.REGISTRO / "delegacoes.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"id": cad.id, "tipo": "escada", "de": de, "degrau": r.get("degrau"), "modelo": r.get("modelo"),
                            "status": r.get("status"), "segundos": r.get("segundos")}, ensure_ascii=False) + "\n")
    return {"status": r["status"], "cadeia": cad.id, "nivel": cad.nivel, "chamadas_na_cadeia": total, **r,
            "caminho": cad.ler()["chamadas"]}


def ler_pergunta(arg):
    texto = sys.stdin.read() if arg == "-" else Path(arg).read_text(encoding="utf-8")
    texto = (texto or "").strip()
    if not texto or len(texto) > PERGUNTA_MAX:
        raise ErroDeUso(f"pergunta vazia ou maior que {PERGUNTA_MAX} caracteres")
    return texto


def previa(de, complexidade, cfg, estado, idade, instalado, final=False):
    """O que a escada faria agora, pela mesma rota da execução (rotear), não só pela complexidade: com a cota da
    Anthropic acabando, o degrau pela complexidade pode ser o Fable e a rota real, o debate."""
    tipo, degrau, por_que = rotear(de, complexidade, cfg, estado, idade, final)
    out = {"rota": tipo, "degrau": degrau, "por_que": por_que,
           "pela_complexidade": destino(de, complexidade, cfg, final),
           "idade_cota_claude_min": None if idade is None else round(idade, 1)}
    if tipo == "debate":
        out["desempate"] = desempatador(de, cfg, estado, idade)[0]
        out["participantes"] = [v.escolhido for v in debater.escolher_vagas(estado, cfg["debate"], instalado)
                                if v.escolhido]
    if tipo == "externo":
        cand, fora = escolher_externo(estado, cfg, instalado, degrau or "externo")
        out["externo"] = cand and {k: cand[k] for k in ("ia", "modelo", "conta") if k in cand}
        out["externo_fora"] = [{"ia": f["ia"], "modelo": f.get("modelo"), "motivo": f["motivo"]} for f in fora]
    return out


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pasta", required=True)
    ap.add_argument("--pergunta", required=True, help='arquivo .md, ou "-" para ler da entrada padrão')
    ap.add_argument("--de", required=True, choices=NIVEIS + ("externo",))
    ap.add_argument("--complexidade", required=True, choices=COMPLEXIDADES)
    ap.add_argument("--confirmacao-final", action="store_true",
                    help="uma única rodada final de confirmação pelo Fable (mudança crítica); sem cota, o debate")
    ap.add_argument("--ver", action="store_true", help="mostra o degrau que responderia agora, sem chamar ninguém")
    a = ap.parse_args(argv)
    try:
        pasta = delegar.validar_pasta(a.pasta)
        cfg = config(delegar.ler_roteamento())
        if a.ver:
            print(json.dumps(previa(a.de, a.complexidade, cfg, cotas.todas(), _idade_cota_claude(), clis.instalado,
                                    a.confirmacao_final),
                             ensure_ascii=False))
            return 0
        res = escada(pasta, ler_pergunta(a.pergunta), a.de, a.complexidade, final=a.confirmacao_final)
    except (ErroDeUso, delegar.ErroDeUso, OSError) as e:
        print(json.dumps({"status": "erro_de_uso", "motivo": str(e)}, ensure_ascii=False))
        return 2
    curto = {k: res.get(k) for k in ("status", "cadeia", "nivel", "degrau", "ia", "modelo", "veredito", "confianca",
                                     "por_que", "motivo", "registro", "debate", "conta")}
    curto["resposta"] = (res.get("resposta") or "")[-6000:]
    curto["caminho"] = res.get("caminho")
    print(json.dumps(curto, ensure_ascii=False))
    return 0 if res.get("status") in ("ok", "consenso", "sem_consenso", "opiniao_unica") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
