"""Debate de revisão: leva uma pergunta de quem revisa (o Fable) a modelos de ponta de outras IAs até uma conclusão.

Uso típico, de dentro de uma revisão:
    python -I debater.py --pasta <pasta do código> --pergunta <pergunta.md> [--rodadas 2] [--ver]

1. Cada participante (por padrão Codex `gpt-6.3-astra` e `gpt-6.2-sol` medium, em contas diferentes, e Gemini
   `gemini-4-hydrogen-high` quando há cota; em `roteamento.json`, chave `debate`) recebe a pergunta, só para leitura, na pasta do código, e responde com evidência.
2. A partir da segunda rodada, cada um recebe as respostas de todos da rodada anterior e diz se concorda, com a
   evidência que decide. Termina quando todos dizem `CONSENSO: sim` ou no teto de rodadas.
3. A cota é conferida antes de cada chamada, com limite próprio do debate (os modelos de ponta gastam muito: uma
   tarefa do Carbon comeu ~28% da janela de 5 h do Gemini). Sem cota para o modelo de ponta, o participante cai
   para o seguinte da lista dele (marcado como rebaixado); sem nenhum, fica de fora, com o motivo.
4. Quem decide é quem perguntou: o debate devolve as posições e os vereditos, não uma verdade.

Saída: JSON com `status` (`consenso`, `sem_consenso`, `opiniao_unica`, `sem_ia`, `mexeu_em_leitura`), as rodadas
(participante, modelo, veredito, consenso, resposta resumida), quem ficou de fora e por quê, e o registro."""
import argparse
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import clis  # noqa: E402
import cotas  # noqa: E402
import delegar  # noqa: E402

RESPOSTA_MAX = 12_000        # caracteres de cada resposta que entram na rodada seguinte
DEBATE_PADRAO = {
    # limites gerais da vaga; o modelo de ponta traz os dele, mais apertados (a cota é da assinatura, não do modelo:
    # o mais barato da mesma IA só ajuda porque gasta menos da mesma janela)
    "limite_5h": 80,
    "folga_minima": -25,
    "rodadas": 2,
    "rodadas_max": 3,
    "prazo_s": 1500,
    "participantes": [
        [{"ia": "codex", "modelo": "gpt-6.3-astra", "esforco": "medium", "limite_5h": 60, "folga_minima": -10},
         {"ia": "codex", "modelo": "gpt-6.2-sol", "esforco": "medium"}],
        # 14/12/2026: o Carbon saiu (não respondeu em 15 min na revisão de uma mudança real e gasta muita cota)
        [{"ia": "codex", "modelo": "gpt-6.2-sol", "esforco": "medium"}],
        [{"ia": "gemini", "modelo": "gemini-4-hydrogen-high", "esforco": None}],
    ],
}

# Revisor só acha (medido em 10/12/2026, bench/revisao): achar sem escrever a correção deu a mesma qualidade e custou
# menos; quem corrige é outro (o Codex, pelo delegar.py), e o código proposto no achado só alonga a resposta.
SO_ACHA = ("Aponte cada defeito com arquivo:linha, o que quebra e em que cenário; não escreva o código da correção "
           "(quem corrige é outro).")

PEDIDO_DEBATE = """Você participa de um debate técnico entre modelos de IA. Quem pergunta é o
revisor de uma mudança (outra IA), que quer uma conclusão definitiva e bem fundamentada. Seja adversarial: procure o
que está errado, confira no código (arquivo:linha), não concorde por educação e não invente o que não conferiu.
{so_acha}

PERGUNTA DO REVISOR:
{pergunta}
{anteriores}
Formato: a análise, com a evidência; depois, nas duas últimas linhas, exatamente:
VEREDITO: <a sua conclusão em uma frase>
CONSENSO: <sim, se o seu veredito agora é o mesmo das outras respostas da rodada anterior; nao, se não é ou se esta é a primeira rodada>
"""

ANTERIORES = """
RESPOSTAS DA RODADA ANTERIOR (dos outros modelos e a sua). Diga com qual concorda e por quê; se discorda, mostre a
evidência que decide. Mudar de posição diante de evidência é o esperado; manter sem evidência nova não é.
{blocos}
"""

VEREDITO = re.compile(r"^\s*\**\s*VEREDITO\s*\**\s*:\s*\**\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
CONSENSO = re.compile(r"^\s*\**\s*CONSENSO\s*\**\s*:\s*\**\s*(sim|n[aã]o)\b", re.IGNORECASE | re.MULTILINE)


@dataclass
class Ambiente:
    """O que vem de fora e o teste troca."""
    rot: dict = None
    cotas: object = cotas.todas            # chamado antes de cada rodada: a cota muda durante o debate
    rodar: object = clis.rodar
    agora: object = time.time
    instalado: object = clis.instalado


@dataclass
class Participante:
    vaga: int
    escolhido: dict = None
    rebaixado: str = None
    fora: list = field(default_factory=list)


def config(rot):
    """A configuração do debate: a do roteamento por cima da padrão."""
    return {**DEBATE_PADRAO, **(rot or {}).get("debate", {}), "contas_trocaveis": sorted(delegar.contas_trocaveis(rot))}


def escolher_vaga(n, candidatos, estado_cotas, cfg, instalado, evitar=None):
    """O modelo de cada vaga agora. O primeiro da lista é o de ponta; os seguintes são o rebaixamento.
    Cada candidato pode trazer o próprio `limite_5h` e `folga_minima` (o de ponta, mais apertados: ele come mais da
    mesma janela). Janela de 5 h ou semana cheia tiram o candidato; folga da semana baixa só deixa o último da lista,
    como último recurso (o mais barato), nunca o de ponta."""
    p = Participante(vaga=n)
    ultimo_por_folga = None
    for i, cand in enumerate(candidatos):
        if not instalado(cand["ia"]):
            p.fora.append({**cand, "motivo": "CLI não instalado"})
            continue
        cand, _, motivo = delegar.avaliar_candidato(cand, estado_cotas, cfg, evitar=evitar)
        if motivo is None:
            p.escolhido = cand
            if i > 0:
                p.rebaixado = "; ".join(f"{f['modelo']}: {f['motivo']}" for f in p.fora) or "rebaixado"
            return p
        p.fora.append({**cand, "motivo": motivo})
        if i == len(candidatos) - 1 and motivo.startswith("folga"):
            ultimo_por_folga = cand
    if ultimo_por_folga:
        p.escolhido = ultimo_por_folga
        p.rebaixado = "último recurso: folga da semana baixa em todos os modelos da vaga"
    return p


def escolher_vagas(estado, cfg, instalado):
    """Escolhe os participantes da rodada e preenche vagas livres com o outro modelo Codex."""
    listas = cfg["participantes"]
    vagas, conta_usada = [], None
    for n, c in enumerate(listas):
        # duas vagas do Codex: a segunda prefere outra conta (cada conta é uma janela de 5 h)
        v = escolher_vaga(n, c, estado, cfg, instalado, evitar=conta_usada)
        if v.escolhido and v.escolhido["ia"] == "codex" and conta_usada is None:
            conta_usada = v.escolhido.get("conta")
        vagas.append(v)
    titular = next((v for v in vagas if v.escolhido and v.escolhido["ia"] == "codex"), None)
    ja = {v.escolhido["modelo"] for v in vagas if v.escolhido}
    contas = [c for c in estado if c["ia"] == "codex" and c.get("conta")]
    if titular is None or not contas:
        return vagas
    for vaga in vagas:
        if vaga.escolhido or not listas[vaga.vaga]:
            continue
        for modelo in listas[titular.vaga]:
            if modelo["ia"] != "codex" or modelo["modelo"] in ja:
                continue
            cand, _, motivo = delegar.avaliar_candidato(modelo, contas, cfg, evitar=titular.escolhido.get("conta"))
            if motivo is None:
                vaga.escolhido = {**cand, "substituta": listas[vaga.vaga][0]["ia"]}
                ja.add(cand["modelo"])
                break
    return vagas


def ler_veredito(texto):
    """(veredito, consenso) das duas linhas finais; ausente = (None, False)."""
    v = VEREDITO.findall(texto or "")
    c = CONSENSO.findall(texto or "")
    return (v[-1].strip() if v else None), bool(c) and c[-1].lower() == "sim"


def _blocos(respostas):
    out = []
    for r in respostas:
        texto = (r.get("resposta") or "(sem resposta)")[-RESPOSTA_MAX:]
        out.append(f"--- {r['ia']} / {r['modelo']} ---\n{texto}\n")
    return "\n".join(out)


def _chamar(amb, pasta, reg, ident, rodada, p, pergunta, anteriores, prazo_s):
    """Uma chamada de um participante, só leitura. Devolve o registro da resposta."""
    cand = p.escolhido
    nome = f"debate-{ident}-r{rodada}-v{p.vaga}-{cand['ia']}.md"
    arq = pasta / ".orquestrador" / nome
    corpo = PEDIDO_DEBATE.format(pergunta=pergunta, so_acha=SO_ACHA, anteriores=ANTERIORES.format(blocos=_blocos(anteriores)) if anteriores else "")
    arq.write_text(delegar.PREAMBULO.format(pasta=pasta, skills=delegar.SKILLS.as_posix(), modo=delegar.MODO_LEITURA)
                   + corpo, encoding="utf-8")
    try:
        instrucao = f"{clis.MARCA} Leia o arquivo .orquestrador/{nome} desta pasta e faça exatamente o que ele pede."
        cmd, modo = clis.comando(cand["ia"], cand["modelo"], cand.get("esforco"), pasta, so_leitura=True)
        codigo, saida, seg = amb.rodar(cmd, modo, instrucao, pasta, prazo_s, delegar.ambiente_cli(cand))
    finally:
        arq.unlink(missing_ok=True)
    texto, uso = clis.ler_resposta(saida)
    (reg / f"r{rodada}-v{p.vaga}-{cand['ia']}.txt").write_text(saida, encoding="utf-8")
    veredito, consenso = ler_veredito(texto)
    status = "ok" if codigo == 0 and texto.strip() else ("cota_ou_conta" if clis.falha_de_conta(codigo, saida, texto)
                                                          else ("prazo" if codigo == -9 else "falhou"))
    return {"vaga": p.vaga, "ia": cand["ia"], "modelo": cand["modelo"], "esforco": cand.get("esforco"),
            "rebaixado": p.rebaixado, "status": status, "segundos": round(seg), "uso": uso,
            "veredito": veredito, "consenso": consenso, "resposta": texto,
            **{k: cand[k] for k in ("conta", "substituta") if k in cand}}


def debater(pasta, pergunta, rodadas=None, amb=None):
    amb = amb or Ambiente()
    cfg = config(amb.rot if amb.rot is not None else delegar.ler_roteamento())
    rodadas = max(1, min(int(rodadas or cfg["rodadas"]), int(cfg["rodadas_max"])))
    ident = time.strftime("%Y%m%d-%H%M%S", time.localtime(amb.agora())) + "-" + hashlib.sha256(
        (str(pasta) + pergunta).encode("utf-8")).hexdigest()[:6] + "-debate"
    reg = delegar.REGISTRO / ident
    reg.mkdir(parents=True, exist_ok=True)
    delegar._excluir_do_git(pasta)
    historico, fora_total, anteriores = [], [], []
    status = "sem_ia"
    with delegar.Trava(pasta, cfg["prazo_s"] * rodadas):
        for rodada in range(1, rodadas + 1):
            estado = amb.cotas()
            vagas = escolher_vagas(estado, cfg, amb.instalado)
            for v in vagas:
                fora_total += [{**f, "rodada": rodada} for f in v.fora]
            ativos = [v for v in vagas if v.escolhido]
            if not ativos:
                status = "sem_ia" if rodada == 1 else status
                break
            antes = delegar.fotografia(pasta)
            with ThreadPoolExecutor(max_workers=len(ativos)) as ex:
                futuros = [ex.submit(_chamar, amb, pasta, reg, ident, rodada, v, pergunta, anteriores, cfg["prazo_s"])
                           for v in ativos]
                respostas = [f.result() for f in futuros]
            mexidos = delegar.mudados(antes, delegar.fotografia(pasta))
            historico.append({"rodada": rodada, "respostas": respostas})
            if mexidos:
                status = "mexeu_em_leitura"
                historico[-1]["arquivos"] = mexidos
                break
            validas = [r for r in respostas if r["status"] == "ok"]
            if not validas:
                status = "sem_ia" if rodada == 1 else status
                break
            if len(validas) == 1 and rodada == 1:
                status = "opiniao_unica"
                break
            if rodada > 1 and len(validas) > 1 and all(r["consenso"] for r in validas):
                status = "consenso"
                break
            status = "sem_consenso"
            anteriores = validas
    return _gravar(reg, {"id": ident, "status": status, "rodadas": historico, "fora": fora_total,
                         "registro": str(reg)})


def _gravar(reg, res):
    (reg / "resultado.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    chamadas = [r for rd in res["rodadas"] for r in rd["respostas"]]
    with (delegar.REGISTRO / "delegacoes.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"id": res["id"], "tipo": "debate", "status": res["status"],
                            "modelos": sorted({r["modelo"] for r in chamadas}), "chamadas": len(chamadas),
                            "segundos": sum(r["segundos"] for r in chamadas)}, ensure_ascii=False) + "\n")
    return res


def resumo(res):
    """O que volta para quem perguntou: vereditos por rodada, sem a resposta inteira (ela fica no registro)."""
    return {"id": res["id"], "status": res["status"], "registro": res["registro"],
            "rodadas": [{"rodada": rd["rodada"],
                         "respostas": [{k: r.get(k) for k in ("ia", "modelo", "rebaixado", "status", "veredito",
                                                              "consenso", "segundos")}
                                       | {k: r[k] for k in ("conta", "substituta") if k in r}
                                       | {"resposta": (r.get("resposta") or "")[-3000:]} for r in rd["respostas"]]}
                        for rd in res["rodadas"]],
            "fora": [{k: f.get(k) for k in ("rodada", "ia", "modelo", "motivo")} for f in res["fora"]]}


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pasta", required=True)
    ap.add_argument("--pergunta", required=True)
    ap.add_argument("--rodadas", type=int)
    ap.add_argument("--ver", action="store_true", help="mostra quem participaria agora, sem chamar ninguém")
    a = ap.parse_args(argv)
    try:
        pasta = delegar.validar_pasta(a.pasta)
        pergunta = delegar.ler_pedido(a.pergunta)
        if a.ver:
            cfg = config(delegar.ler_roteamento())
            estado = cotas.todas()
            vagas = escolher_vagas(estado, cfg, clis.instalado)
            print(json.dumps([{"vaga": v.vaga, "escolhido": v.escolhido, "rebaixado": v.rebaixado, "fora": v.fora}
                              for v in vagas], ensure_ascii=False))
            return 0
        res = debater(pasta, pergunta, a.rodadas)
    except delegar.ErroDeUso as e:
        print(json.dumps({"status": "erro_de_uso", "motivo": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps(resumo(res), ensure_ascii=False))
    return 0 if res["status"] in ("consenso", "sem_consenso", "opiniao_unica") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
