import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import delegar  # noqa: E402
import escada  # noqa: E402

ROT = {"escada": {"chamadas_max": 6, "profundidade_max": 4, "cota_velha_min": 30,
                  "prazo_s": {"opus": 60, "fable": 60, "externo": 60},
                  "externo": [{"ia": "codex", "modelo": "astra", "esforco": "medium", "limite_5h": 60, "folga_minima": -10},
                              {"ia": "gemini", "modelo": "carbon", "esforco": None, "limite_5h": 55, "folga_minima": -10},
                              {"ia": "codex", "modelo": "sol", "esforco": "medium"}]},
       "debate": {"participantes": [], "rodadas": 1, "rodadas_max": 1, "prazo_s": 60, "limite_5h": 80, "folga_minima": -25}}
ROT_LEVE = {**ROT, "escada": {**ROT["escada"], "complexidade": {"media": "externo_leve", "alta": "externo",
                                                                "critica": "debate"},
                              "externo_leve": [{"ia": "codex", "modelo": "astra", "esforco": "low"},
                                               {"ia": "gemini", "modelo": "hydrogen", "esforco": None}]}}


def cota(ia, u5=None, u7=None, folga=None):
    return {"ia": ia, "usado_5h": u5, "usado_7d": u7, "folga_semana": folga}


CLAUDE_BOM = cota("claude-code", 20, 30, 10)
OUTRAS_BOAS = [cota("codex", 10, 20, 5), cota("gemini", 10, 20, 5)]


def resposta_claude(texto):
    return json.dumps({"type": "result", "result": texto, "is_error": False})


def resposta_codex(texto):
    return json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": texto}})


class Falsos:
    """Degraus falsos: guardam quem foi chamado, com que modelo e que ambiente."""

    def __init__(self, claude_txt="análise\nVEREDITO: seguro\nCONFIANCA: alta",
                 externo_txt="análise externa\nVEREDITO: inseguro\nCONFIANCA: media", debate_status="consenso"):
        self.debate_status = debate_status
        self.claude = []
        self.externo = []
        self.debates = []
        self.claude_txt = claude_txt
        self.externo_txt = externo_txt

    def rodar_claude(self, cmd, prompt, cwd, prazo, env):
        modelo = cmd[cmd.index("--model") + 1]
        pedido = Path(prompt.split("Leia o arquivo ")[1].split(" e faça")[0]).read_text(encoding="utf-8")
        self.claude.append({"modelo": modelo, "cmd": cmd, "env": env, "pedido": pedido})
        return 0, resposta_claude(self.claude_txt), 1.0

    def rodar_cli(self, cmd, modo, prompt, cwd, prazo, env):
        nome = prompt.split("Leia o arquivo ")[1].split(" desta pasta")[0]
        self.externo.append({"cmd": cmd, "pedido": (Path(cwd) / nome).read_text(encoding="utf-8")})
        return 0, resposta_codex(self.externo_txt), 1.0

    def debate(self, pasta, pergunta, rodadas, amb):
        self.debates.append(pergunta)
        return {"status": self.debate_status, "registro": "x", "fora": [],
                "rodadas": [{"rodada": 2, "respostas": [
                    {"ia": "codex", "modelo": "astra", "status": "ok", "veredito": "inseguro", "resposta": "a"},
                    {"ia": "gemini", "modelo": "carbon", "status": "ok", "veredito": "inseguro", "resposta": "c"}]}]}


class Escada(unittest.TestCase):
    def test_previa_do_debate_mostra_a_conta_da_substituta_e_o_desempate(self):
        rot = delegar.ler_roteamento()
        estado = [CLAUDE_BOM, {**cota("codex", 10, 20, 5), "conta": "codex"},
                  {**cota("codex", 20, 20, 5), "conta": "codex-2"}, cota("gemini", 90, 20, 5)]
        previa = escada.previa("haiku", "critica", escada.config(rot), estado, 1, lambda _: True)
        self.assertEqual((previa["rota"], previa["desempate"]), ("debate", "fable"))
        self.assertEqual([(p["modelo"], p["conta"]) for p in previa["participantes"]],
                         [("gpt-6.3-astra", "codex"), ("gpt-6.2-sol", "codex-2")])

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

    def rodar(self, de, complexidade, claude=CLAUDE_BOM, outras=None, idade=1.0, env=None, falsos=None, final=False,
              rot=None):
        f = falsos or Falsos()
        estado = ([claude] if claude else []) + (outras if outras is not None else OUTRAS_BOAS)
        amb = escada.Ambiente(rot=rot or ROT, cotas=lambda: estado, idade_cota_min=lambda: idade, rodar_claude=f.rodar_claude,
                              rodar_cli=f.rodar_cli, debate=f.debate, instalado=lambda _ia: True,
                              agora=lambda: 1796700000.0, env=env if env is not None else {})
        return escada.escada(self.pasta, "A trava é segura?", de, complexidade, amb, final=final), f

    # ---------------------------------------------------------------- roteamento
    def test_haiku_media_pula_o_sonnet_e_vai_direto_ao_opus(self):
        res, f = self.rodar("haiku", "media")
        self.assertEqual(res["degrau"], "opus")
        self.assertEqual([c["modelo"] for c in f.claude], ["opus"])
        self.assertEqual(res["veredito"], "seguro")
        self.assertEqual(res["confianca"], "alta")

    def test_alta_e_critica_vao_ao_debate_e_com_consenso_o_fable_nao_e_chamado(self):
        for compl in ("alta", "critica"):
            res, f = self.rodar("haiku", compl)
            self.assertEqual(res["degrau"], "debate", compl)
            self.assertEqual(f.claude, [], "consenso no debate: nenhuma chamada à cota da Anthropic")

    def test_opus_sobe_direto_ao_debate_pulando_o_fable(self):
        res, f = self.rodar("opus", "media")
        self.assertEqual(res["degrau"], "debate", "o Fable não é destino direto, só desempate ou confirmação final")
        self.assertEqual(f.claude, [])
        res2, f2 = self.rodar("fable", "critica")
        self.assertEqual(res2["degrau"], "debate")
        self.assertEqual(f2.claude, [])
        self.assertEqual(res2["status"], "consenso")

    # ---------------------------------------------------------------- degrau médio externo (14/12/2026)
    def test_media_vai_ao_externo_leve_sem_gastar_o_claude(self):
        res, f = self.rodar("haiku", "media", rot=ROT_LEVE)
        self.assertEqual((res["degrau"], res["modelo"]), ("externo", "astra"))
        self.assertEqual(f.claude, [], "o degrau médio não gasta a cota da Anthropic")
        self.assertIn("model_reasoning_effort=low", f.externo[0]["cmd"])
        self.assertIn("read-only", f.externo[0]["cmd"])

    def test_media_vale_tambem_para_quem_ja_e_opus(self):
        res, f = self.rodar("opus", "media", rot=ROT_LEVE)
        self.assertEqual((res["degrau"], res["modelo"], f.claude), ("externo", "astra", []))

    def test_media_sem_nenhum_externo_com_cota_cai_no_opus(self):
        res, f = self.rodar("haiku", "media", rot=ROT_LEVE,
                            outras=[cota("codex", 99, 30, 5), cota("gemini", 99, 20, 5)])
        self.assertEqual(res["degrau"], "opus")
        self.assertEqual([c["modelo"] for c in f.claude], ["opus"])
        self.assertIn("externo_leve", res["por_que"])

    def test_media_sem_externo_e_sem_cota_do_opus_fica_sem_ia(self):
        res, f = self.rodar("haiku", "media", rot=ROT_LEVE, claude=cota("claude-code", 95, 40, 10),
                            outras=[cota("codex", 99, 30, 5), cota("gemini", 99, 20, 5)])
        self.assertEqual((res["status"], f.claude), ("sem_ia", []))

    def test_nunca_desce(self):
        res, f = self.rodar("fable", "media")
        self.assertEqual(res["degrau"], "debate")

    # ---------------------------------------------------------------- cota da Anthropic
    def test_sem_cota_da_anthropic_o_opus_vira_o_modelo_de_ponta_de_outra_ia(self):
        res, f = self.rodar("haiku", "media", claude=cota("claude-code", 90, 40, 10))
        self.assertEqual(res["degrau"], "externo")
        self.assertEqual(res["modelo"], "astra")
        self.assertEqual(f.claude, [])
        self.assertIn("5 h", res["por_que"])
        self.assertIn("read-only", f.externo[0]["cmd"])

    def test_confirmacao_final_vai_ao_fable(self):
        res, f = self.rodar("opus", "critica", final=True)
        self.assertEqual(res["degrau"], "fable")
        self.assertIn("confirmação final", res["por_que"])

    def test_confirmacao_final_sem_cota_do_fable_vira_o_debate(self):
        # Claude em 55%: o Fable (limite 50) não cabe, e quem pediu já é o Opus: vai ao debate entre as outras IAs
        res, f = self.rodar("opus", "critica", claude=cota("claude-code", 55, 40, 10), final=True)
        self.assertEqual(res["degrau"], "debate")
        self.assertEqual(f.claude, [])

    def test_fable_sem_cota_mas_opus_com_cota_e_quem_pediu_e_o_haiku_vai_ao_opus(self):
        res, f = self.rodar("haiku", "critica", claude=cota("claude-code", 55, 40, 10), final=True)
        self.assertEqual(res["degrau"], "opus")
        self.assertIn("o Opus ainda tem cota", res["por_que"])

    def test_externo_respeita_a_cota_de_cada_ia_e_cai_para_o_seguinte(self):
        res, f = self.rodar("haiku", "media", claude=cota("claude-code", 95, 40, 10),
                            outras=[cota("codex", 70, 30, 5), cota("gemini", 10, 20, 5)])
        self.assertEqual(res["modelo"], "carbon", "Codex acima do limite do Astra; o Carbon tem cota")

    def test_leitura_de_cota_velha_nao_bloqueia_o_claude(self):
        res, f = self.rodar("haiku", "media", claude=cota("claude-code", 99, 99, -90), idade=240)
        self.assertEqual(res["degrau"], "opus", "cota lida há 4 h é desconhecida, não 'cheia'")

    # ---------------------------------------------------------------- cadeia e tetos
    def test_cadeia_e_nivel_passam_para_o_degrau_seguinte(self):
        res, f = self.rodar("haiku", "media", env={"ESCADA_CADEIA": "cadeia-teste-1", "ESCADA_NIVEL": "1"})
        env = f.claude[0]["env"]
        self.assertEqual(env["ESCADA_CADEIA"], "cadeia-teste-1")
        self.assertEqual(env["ESCADA_NIVEL"], "2")
        self.assertEqual(res["cadeia"], "cadeia-teste-1")

    def test_profundidade_no_teto_recusa_sem_chamar_ninguem(self):
        res, f = self.rodar("haiku", "media", env={"ESCADA_CADEIA": "cadeia-teste-2", "ESCADA_NIVEL": "4"})
        self.assertEqual(res["status"], "teto")
        self.assertEqual(f.claude, [])

    def test_teto_de_chamadas_por_cadeia(self):
        env = {"ESCADA_CADEIA": "cadeia-teste-3", "ESCADA_NIVEL": "0"}
        for _ in range(6):
            res, _f = self.rodar("haiku", "media", env=env)
            self.assertEqual(res["status"], "ok")
        res, f = self.rodar("haiku", "media", env=env)
        self.assertEqual(res["status"], "teto")
        self.assertEqual(f.claude, [])

    def test_cadeia_invalida_e_recusada(self):
        with self.assertRaises(escada.ErroDeUso):
            self.rodar("haiku", "media", env={"ESCADA_CADEIA": "../../fora"})

    # ---------------------------------------------------------------- degrau Claude
    def test_degrau_claude_e_so_leitura_sem_ganchos_sem_persistencia(self):
        res, f = self.rodar("haiku", "media")
        cmd = f.claude[0]["cmd"]
        for flag in ("--no-session-persistence", "--setting-sources", "dontAsk"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[-1], "--", "o pedido entra depois do --: --add-dir aceita vários valores e o engoliria")
        permitidas = cmd[cmd.index("--allowedTools") + 1:cmd.index("--add-dir")]
        self.assertEqual(permitidas, ["Read", "Grep", "Glob", "Bash(py -3 -I escada.py:*)"])
        self.assertNotIn("Write", " ".join(cmd))
        self.assertIn("A trava é segura?", f.claude[0]["pedido"])
        self.assertIn("--de opus", f.claude[0]["pedido"], "o degrau sabe como subir, com o nome dele")

    def test_caminho_da_cadeia_fica_registrado(self):
        env = {"ESCADA_CADEIA": "cadeia-teste-4", "ESCADA_NIVEL": "0"}
        self.rodar("haiku", "media", env=env)
        res, _ = self.rodar("opus", "critica", env={**env, "ESCADA_NIVEL": "1"}, final=True)
        self.assertEqual([p["degrau"] for p in res["caminho"]], ["opus", "fable"])
        linhas = (delegar.REGISTRO / "delegacoes.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertTrue(all(json.loads(x)["tipo"] == "escada" for x in linhas))

    def test_previa_mostra_a_rota_real_com_a_cota_acabando(self):
        cfg = escada.config(delegar.ler_roteamento())
        estado = [{"ia": "claude-code", "usado_5h": 96, "usado_7d": 61, "folga_semana": 29}]
        p = escada.previa("opus", "critica", cfg, estado, 0.5, lambda ia: True, final=True)
        self.assertEqual(p["pela_complexidade"], "fable")
        self.assertEqual(p["rota"], "debate", "com 96% da janela, o Fable não responde: a prévia não pode dizer fable")
        self.assertIn("96", p["por_que"])
        estado[0]["usado_5h"] = 40
        self.assertEqual(escada.previa("opus", "critica", cfg, estado, 0.5, lambda ia: True, final=True)["degrau"],
                         "fable")
        p = escada.previa("haiku", "critica", cfg, estado, 0.5, lambda ia: True)
        self.assertEqual((p["rota"], p["desempate"]), ("debate", "fable"))

    # ---------------------------------------------------------------- desempate do debate
    def test_debate_sem_consenso_o_fable_desempata_com_as_respostas_do_debate(self):
        res, f = self.rodar("haiku", "critica", falsos=Falsos(debate_status="sem_consenso"))
        self.assertEqual(res["degrau"], "fable")
        self.assertEqual(res["debate"]["status"], "sem_consenso")
        self.assertEqual([p["degrau"] for p in res["caminho"]], ["debate", "fable"])
        self.assertIn("O DEBATE ENTRE AS OUTRAS IAS (sem_consenso)", f.claude[0]["pedido"])
        self.assertIn("--- codex / astra ---", f.claude[0]["pedido"])

    def test_debate_sem_resposta_ou_com_uma_so_tambem_vai_ao_desempate(self):
        for st in ("opiniao_unica", "sem_ia"):
            res, f = self.rodar("haiku", "critica", falsos=Falsos(debate_status=st))
            self.assertEqual(res["degrau"], "fable", st)

    def test_desempate_sem_cota_do_fable_vai_ao_opus_so_se_quem_pediu_esta_abaixo(self):
        meio = cota("claude-code", 60, 40, 10)  # acima dos 50 do Fable, abaixo dos 85 do Opus
        res, f = self.rodar("haiku", "critica", claude=meio, falsos=Falsos(debate_status="sem_consenso"))
        self.assertEqual(res["degrau"], "opus")
        res, f = self.rodar("opus", "critica", claude=meio, falsos=Falsos(debate_status="sem_consenso"))
        self.assertEqual((res["degrau"], f.claude), ("debate", []))
        self.assertIn("sem desempate", res["por_que"])

    def test_limite_do_fable_e_50_por_cento_da_janela(self):
        cfg = escada.config(delegar.ler_roteamento())
        self.assertEqual(cfg["claude"]["fable"]["limite_5h"], 50)
        self.assertTrue(cfg["fable_so_desempate"])
        self.assertEqual(cfg["complexidade"], {"media": "externo_leve", "alta": "externo", "critica": "debate"})

    def test_roteamento_real_sem_carbon_nem_neon_e_medio_no_astra_low(self):
        cfg = escada.config(delegar.ler_roteamento())
        modelos = [c["modelo"] for c in cfg["externo"] + cfg["externo_leve"]]
        modelos += [c["modelo"] for vaga in cfg["debate"]["participantes"] for c in vaga]
        self.assertFalse([m for m in modelos if "carbon" in m or "neon" in m], modelos)
        leve = cfg["externo_leve"][0]
        self.assertEqual((leve["ia"], leve["modelo"], leve["esforco"]), ("codex", "gpt-6.3-astra", "low"))
        self.assertEqual(escada.rotear("haiku", "media", cfg, [], 1)[:2], ("externo", "externo_leve"))
        vagas = [[(c["modelo"], c["esforco"]) for c in v] for v in cfg["debate"]["participantes"]]
        self.assertEqual([v[0] for v in vagas],
                         [("gpt-6.3-astra", "medium"), ("gpt-6.2-sol", "medium"), ("gemini-4-hydrogen-high", None)])

    def test_alta_vai_ao_revisor_externo_unico_e_critica_ao_debate(self):
        cfg = escada.config(delegar.ler_roteamento())
        tipo, degrau, porque = escada.rotear("opus", "alta", cfg, [], 1)
        self.assertEqual((tipo, degrau), ("externo", None))
        self.assertIn("revisor externo único", porque)
        self.assertEqual(escada.rotear("opus", "critica", cfg, [], 1)[0], "debate")
        # de quem já é Haiku, a alta também vai direto ao externo, sem passar pelo Opus
        self.assertEqual(escada.rotear("haiku", "alta", cfg, [], 1)[0], "externo")

    def test_desempate_respeita_o_teto_de_chamadas_da_cadeia(self):
        env = {"ESCADA_CADEIA": "cadeia-teste-5", "ESCADA_NIVEL": "0"}
        for _ in range(5):
            self.rodar("haiku", "media", env=env)
        res, f = self.rodar("haiku", "critica", env=env, falsos=Falsos(debate_status="sem_consenso"))
        self.assertEqual((res["degrau"], f.claude), ("debate", []))
        self.assertIn("teto de chamadas", res["por_que"])

    # ---------------------------------------------------------------- revisor só acha
    def test_todo_revisor_e_pedido_para_so_apontar_sem_escrever_a_correcao(self):
        _, f = self.rodar("haiku", "media")
        self.assertIn(escada.debater.SO_ACHA, f.claude[0]["pedido"])
        _, f = self.rodar("haiku", "media", claude=cota("claude-code", 90, 40, 10))
        self.assertIn(escada.debater.SO_ACHA, f.externo[0]["pedido"])
        self.assertIn("{so_acha}", escada.debater.PEDIDO_DEBATE)

    def test_codex_de_varias_contas_nao_e_segurado_pelo_ritmo_e_pede_troca_quando_enche(self):
        cfg = escada.config(delegar.ler_roteamento())
        estado = [{"ia": "codex", "usado_5h": 25, "usado_7d": 73, "folga_semana": -33},
                  {"ia": "gemini", "usado_5h": 6, "usado_7d": 65, "folga_semana": -26}]
        cand, _ = escada.escolher_externo(estado, cfg, lambda ia: True)
        self.assertEqual((cand["ia"], cand["modelo"]), ("codex", "gpt-6.3-astra"))
        self.assertNotIn("rebaixado", cand)
        estado[0]["usado_5h"] = delegar.TETO - 1
        self.assertIsNone(delegar._motivo_fora(estado[0], 60, -10, set(cfg["contas_trocaveis"])), "vai até o teto")
        estado[0]["usado_5h"] = delegar.TETO
        motivo = delegar._motivo_fora(estado[0], 60, -10, set(cfg["contas_trocaveis"]))
        self.assertIn("troque de conta", motivo)

    def test_todos_segurados_so_pelo_ritmo_usa_o_primeiro_como_ultimo_recurso(self):
        cfg = escada.config(delegar.ler_roteamento())
        estado = [{"ia": "codex", "usado_5h": 100, "usado_7d": 73, "folga_semana": -33},
                  {"ia": "gemini", "usado_5h": 6, "usado_7d": 65, "folga_semana": -26}]
        cand, fora = escada.escolher_externo(estado, cfg, lambda ia: True)
        self.assertEqual(cand["ia"], "gemini", "antes: nenhum revisor e o pedido de revisao se perdia")
        self.assertIn("último recurso", cand["rebaixado"])
        self.assertTrue(any("troque de conta" in f["motivo"] for f in fora))

    def test_resposta_sem_fecho_nao_inventa_veredito(self):
        res, _ = self.rodar("haiku", "media", falsos=Falsos(claude_txt="só texto, sem as duas linhas"))
        self.assertIsNone(res["veredito"])
        self.assertIsNone(res["confianca"])


class Fecho(unittest.TestCase):
    def test_le_veredito_e_confianca_com_acento_e_negrito(self):
        self.assertEqual(escada.ler_fecho("x\n**VEREDITO:** ok\n**CONFIANÇA:** média"), ("ok", "media"))
        self.assertEqual(escada.ler_fecho("VEREDITO: a\nCONFIANCA: alta"), ("a", "alta"))


if __name__ == "__main__":
    unittest.main()
