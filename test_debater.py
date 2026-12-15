import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import debater  # noqa: E402
import delegar  # noqa: E402

ROT = {"debate": {"limite_5h": 80, "folga_minima": -25, "rodadas": 2, "rodadas_max": 3, "prazo_s": 60,
                  "participantes": [
                      [{"ia": "codex", "modelo": "astra", "esforco": "medium", "limite_5h": 60, "folga_minima": -10},
                       {"ia": "codex", "modelo": "sol", "esforco": "medium"}],
                      [{"ia": "gemini", "modelo": "carbon", "esforco": None, "limite_5h": 55, "folga_minima": -10},
                       {"ia": "gemini", "modelo": "hydrogen", "esforco": None}]]}}


def cota(ia, u5=None, u7=None, folga=None):
    return {"ia": ia, "usado_5h": u5, "usado_7d": u7, "folga_semana": folga}


COTAS_BOAS = [cota("codex", 10, 20, 5), cota("gemini", 10, 20, 5)]


def fala(texto, veredito, consenso):
    corpo = f"{texto}\nVEREDITO: {veredito}\nCONSENSO: {consenso}"
    return json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": corpo}})


class CLIFalso:
    """Responde pelo modelo da linha de comando; cada modelo tem a sua fila de respostas (as vagas rodam em paralelo)."""

    def __init__(self, roteiro, escreve=None):
        self.roteiro = {m: list(v) for m, v in roteiro.items()}
        self.escreve = escreve
        self.chamadas = []
        self.lock = threading.Lock()

    def __call__(self, cmd, modo, prompt, cwd, prazo, env):
        modelo = next(m for m in self.roteiro if m in cmd)
        arquivo = prompt.split(".orquestrador/")[1].split(" ")[0]
        conteudo = (Path(cwd) / ".orquestrador" / arquivo).read_text(encoding="utf-8")
        with self.lock:
            self.chamadas.append({"modelo": modelo, "cmd": cmd, "instrucao": prompt, "pedido": conteudo, "env": env})
            codigo, saida = self.roteiro[modelo].pop(0)
        if self.escreve:
            (Path(cwd) / self.escreve).write_text("mexi\n", encoding="utf-8")
        return codigo, saida, 1.0


class Debate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name) / "proj"
        self.pasta.mkdir()
        (self.pasta / "a.py").write_text("x = 1\n", encoding="utf-8")
        self.reg_antigo = delegar.REGISTRO
        delegar.REGISTRO = Path(self.tmp.name) / "registro"
        delegar.REGISTRO.mkdir()

    def tearDown(self):
        delegar.REGISTRO = self.reg_antigo
        self.tmp.cleanup()

    def rodar(self, roteiro, cotas=None, rodadas=None, escreve=None, instalado=lambda _ia: True, rot=ROT):
        cli = CLIFalso(roteiro, escreve)
        estado = cotas if callable(cotas) else (lambda: cotas if cotas is not None else COTAS_BOAS)
        amb = debater.Ambiente(rot=rot, cotas=estado, rodar=cli, agora=lambda: 1796700000.0, instalado=instalado)
        return debater.debater(self.pasta, "A trava X é segura?", rodadas, amb), cli

    def test_consenso_na_segunda_rodada_e_cada_um_ve_a_resposta_do_outro(self):
        res, cli = self.rodar({
            "astra": [(0, fala("analise A", "segura", "nao")), (0, fala("revi", "segura", "sim"))],
            "carbon": [(0, fala("analise C", "insegura: linha 10", "nao")), (0, fala("o A tem razão", "segura", "sim"))],
        })
        self.assertEqual(res["status"], "consenso")
        self.assertEqual(len(res["rodadas"]), 2)
        segunda = [c for c in cli.chamadas if "RODADA ANTERIOR" in c["pedido"]]
        self.assertEqual(len(segunda), 2)
        for c in segunda:
            self.assertIn("analise A", c["pedido"])
            self.assertIn("insegura: linha 10", c["pedido"])
        self.assertEqual({r["veredito"] for r in res["rodadas"][-1]["respostas"]}, {"segura"})

    def test_sem_consenso_ate_o_teto_de_rodadas(self):
        res, cli = self.rodar({
            "astra": [(0, fala("a", "segura", "nao"))] * 3,
            "carbon": [(0, fala("c", "insegura", "nao"))] * 3,
        }, rodadas=9)
        self.assertEqual(res["status"], "sem_consenso")
        self.assertEqual(len(res["rodadas"]), 3, "rodadas acima do teto são cortadas no rodadas_max")
        self.assertEqual(len(cli.chamadas), 6)

    def test_consenso_na_primeira_rodada_nao_conta_e_o_debate_segue(self):
        # na primeira rodada ninguém viu o outro: "sim" ali não é consenso
        res, _ = self.rodar({
            "astra": [(0, fala("a", "segura", "sim")), (0, fala("a2", "segura", "sim"))],
            "carbon": [(0, fala("c", "segura", "sim")), (0, fala("c2", "segura", "sim"))],
        })
        self.assertEqual(len(res["rodadas"]), 2)
        self.assertEqual(res["status"], "consenso")

    def test_modelo_de_ponta_sem_janela_cai_para_o_seguinte_e_fica_marcado(self):
        res, cli = self.rodar({
            "astra": [(0, fala("a", "v", "nao")), (0, fala("a", "v", "sim"))],
            "hydrogen": [(0, fala("h", "v", "nao")), (0, fala("h", "v", "sim"))],
        }, cotas=[cota("codex", 10, 20, 5), cota("gemini", 61, 30, 5)])
        self.assertEqual(res["status"], "consenso")
        gem = [r for rd in res["rodadas"] for r in rd["respostas"] if r["ia"] == "gemini"]
        self.assertTrue(all(r["modelo"] == "hydrogen" for r in gem))
        self.assertIn("carbon", gem[0]["rebaixado"])
        self.assertTrue(any(f["modelo"] == "carbon" and "5 h" in f["motivo"] for f in res["fora"]))
        self.assertNotIn("carbon", [c["modelo"] for c in cli.chamadas])

    def test_cota_relida_a_cada_rodada(self):
        leituras = iter([COTAS_BOAS, [cota("codex", 10, 20, 5), cota("gemini", 90, 30, 5)]])
        res, cli = self.rodar({
            "astra": [(0, fala("a", "v", "nao")), (0, fala("a", "v", "nao"))],
            "carbon": [(0, fala("c", "w", "nao"))],
        }, cotas=lambda: next(leituras))
        modelos_r2 = [r["modelo"] for r in res["rodadas"][1]["respostas"]]
        self.assertEqual(modelos_r2, ["astra"], "na segunda rodada o Gemini já estava sem janela: fica de fora")

    def test_semana_baixa_em_toda_a_vaga_usa_so_o_mais_barato_como_ultimo_recurso(self):
        res, cli = self.rodar({
            "sol": [(0, fala("s", "v", "nao")), (0, fala("s", "v", "sim"))],
            "carbon": [(0, fala("c", "v", "nao")), (0, fala("c", "v", "sim"))],
        }, cotas=[cota("codex", 10, 70, -32), cota("gemini", 10, 20, 5)])
        cod = [r for rd in res["rodadas"] for r in rd["respostas"] if r["ia"] == "codex"]
        self.assertTrue(all(r["modelo"] == "sol" for r in cod), "o de ponta nunca roda com a folga da semana baixa")
        self.assertIn("último recurso", cod[0]["rebaixado"])

    def test_vaga_sem_nenhum_modelo_com_janela_e_opiniao_unica(self):
        res, cli = self.rodar({"carbon": [(0, fala("c", "v", "nao"))]},
                              cotas=[cota("codex", 95, 20, 5), cota("gemini", 10, 20, 5)])
        self.assertEqual(res["status"], "opiniao_unica")
        self.assertEqual(len(cli.chamadas), 1)

    def test_ninguem_com_cota(self):
        res, cli = self.rodar({}, cotas=[cota("codex", 95, 20, 5), cota("gemini", 99, 20, 5)])
        self.assertEqual(res["status"], "sem_ia")
        self.assertEqual(cli.chamadas, [])

    def test_substituta_usando_outra_conta_e_outro_modelo(self):
        homes = {nome: str(self.pasta / f".{nome}") for nome in ("codex", "codex-2")}
        estado = [{**cota("codex", 10, 20, 5), "conta": "codex", "home": homes["codex"]},
                  {**cota("codex", 20, 30, 5), "conta": "codex-2", "home": homes["codex-2"]},
                  cota("gemini", 90, 20, 5)]
        res, cli = self.rodar({"astra": [(0, fala("a", "v", "nao"))],
                               "sol": [(0, fala("s", "v", "nao"))]}, cotas=estado, rodadas=1)
        titular, substituta = debater.resumo(res)["rodadas"][0]["respostas"]
        self.assertEqual((titular["modelo"], titular["conta"]), ("astra", "codex"))
        self.assertEqual((substituta["modelo"], substituta["conta"], substituta["substituta"]),
                         ("sol", "codex-2", "gemini"))
        self.assertEqual({c["modelo"]: c["env"]["CODEX_HOME"] for c in cli.chamadas},
                         {"astra": homes["codex"], "sol": homes["codex-2"]})
        self.assertEqual(len({c["instrucao"] for c in cli.chamadas}), 2)
        self.assertEqual(len(list(Path(res["registro"]).glob("r1-*.txt"))), 2)

    def test_substituta_usa_a_mesma_conta_quando_so_ela_tem_folga(self):
        estado = [{**cota("codex", 10, 20, 5), "conta": "codex"},
                  {**cota("codex", 90, 20, 5), "conta": "codex-2"}, cota("gemini", 90, 20, 5)]
        vagas = debater.escolher_vagas(estado, debater.config(ROT), lambda _: True)
        self.assertEqual([(v.escolhido["modelo"], v.escolhido["conta"]) for v in vagas],
                         [("astra", "codex"), ("sol", "codex")])

    def test_duas_vagas_do_codex_vao_em_contas_diferentes_e_sem_modelo_repetido(self):
        rot = {"debate": {**ROT["debate"], "participantes": [
            [{"ia": "codex", "modelo": "astra", "esforco": "medium"}, {"ia": "codex", "modelo": "sol", "esforco": "medium"}],
            [{"ia": "codex", "modelo": "sol", "esforco": "medium"}],
            [{"ia": "gemini", "modelo": "hydrogen", "esforco": None}]]}}
        estado = [{**cota("codex", 10, 20, 5), "conta": "codex"},
                  {**cota("codex", 20, 20, 5), "conta": "codex-2"}, cota("gemini", 95, 20, 5)]
        vagas = debater.escolher_vagas(estado, debater.config(rot), lambda _: True)
        escolhidos = [v.escolhido and (v.escolhido["modelo"], v.escolhido.get("conta")) for v in vagas]
        self.assertEqual(escolhidos, [("astra", "codex"), ("sol", "codex-2"), None],
                         "a terceira vaga sem Gemini não repete o Sol")
        vagas = debater.escolher_vagas(estado[:2] + [cota("gemini", 10, 20, 5)], debater.config(rot), lambda _: True)
        self.assertEqual([v.escolhido["modelo"] for v in vagas], ["astra", "sol", "hydrogen"])

    def test_substituta_nao_roda_sem_folga_para_o_outro_modelo(self):
        estado = [{**cota("codex", 65, 20, 5), "conta": "codex"}, cota("gemini", 90, 20, 5)]
        vagas = debater.escolher_vagas(estado, debater.config(ROT), lambda _: True)
        self.assertEqual(vagas[0].escolhido["modelo"], "sol")
        self.assertIsNone(vagas[1].escolhido)

    def test_quem_mexe_em_arquivo_encerra_o_debate(self):
        res, cli = self.rodar({
            "astra": [(0, fala("a", "v", "nao"))] * 2,
            "carbon": [(0, fala("c", "v", "nao"))] * 2,
        }, escreve="b.py")
        self.assertEqual(res["status"], "mexeu_em_leitura")
        self.assertEqual(len(res["rodadas"]), 1)

    def test_chamada_e_so_leitura_com_a_marca_e_sem_sobra_na_pasta(self):
        res, cli = self.rodar({
            "astra": [(0, fala("a", "v", "nao")), (0, fala("a", "v", "sim"))],
            "carbon": [(0, fala("c", "v", "nao")), (0, fala("c", "v", "sim"))],
        })
        for c in cli.chamadas:
            self.assertTrue(c["instrucao"].startswith("[orquestrador]"))
            self.assertIn("NÃO altere nenhum arquivo", c["pedido"])
        codex = next(c for c in cli.chamadas if c["modelo"] == "astra")
        self.assertIn("read-only", codex["cmd"])
        sobras = [p.name for p in (self.pasta / ".orquestrador").iterdir() if p.name != "trava"]
        self.assertEqual(sobras, [], "os pedidos do debate saem da pasta")
        self.assertFalse((self.pasta / ".orquestrador" / "trava").exists())

    def test_cli_sem_resposta_nao_e_veredito(self):
        res, _ = self.rodar({
            "astra": [(1, "erro qualquer")],
            "carbon": [(0, fala("c", "v", "nao"))],
        }, rodadas=1)
        self.assertEqual(res["status"], "opiniao_unica", "só um respondeu de verdade")
        ast = res["rodadas"][0]["respostas"][0]
        self.assertEqual(ast["status"], "falhou")
        self.assertIsNone(ast["veredito"])

    def test_registro_tem_uma_linha_por_debate(self):
        self.rodar({
            "astra": [(0, fala("a", "v", "nao")), (0, fala("a", "v", "sim"))],
            "carbon": [(0, fala("c", "v", "nao")), (0, fala("c", "v", "sim"))],
        })
        linhas = (delegar.REGISTRO / "delegacoes.jsonl").read_text(encoding="utf-8").splitlines()
        reg = json.loads(linhas[-1])
        self.assertEqual(reg["tipo"], "debate")
        self.assertEqual(reg["chamadas"], 4)


class Veredito(unittest.TestCase):
    def test_le_as_linhas_finais_com_negrito_e_acento(self):
        self.assertEqual(debater.ler_veredito("x\n**VEREDITO:** segura\n**CONSENSO:** sim"), ("segura", True))
        self.assertEqual(debater.ler_veredito("VEREDITO: insegura\nCONSENSO: não"), ("insegura", False))
        self.assertEqual(debater.ler_veredito("sem formato"), (None, False))

    def test_vale_a_ultima_ocorrencia(self):
        texto = "VEREDITO: a\nCONSENSO: nao\n...\nVEREDITO: b\nCONSENSO: sim"
        self.assertEqual(debater.ler_veredito(texto), ("b", True))


if __name__ == "__main__":
    unittest.main()
