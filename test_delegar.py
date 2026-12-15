import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clis  # noqa: E402
import delegar  # noqa: E402

ROT = {"limite_5h": 80, "folga_minima": -15, "prazo_s": {"medio": 60},
       "tipos": {"medio": [[{"ia": "codex", "modelo": "c1", "esforco": "medium"},
                            {"ia": "gemini", "modelo": "g1", "esforco": None}],
                           [{"ia": "grok", "modelo": "k1", "esforco": "high"}]],
                 "revisao": [[{"ia": "gemini", "modelo": "g1", "esforco": None}]]}}


def cota(ia, u5=None, u7=None, folga=None):
    return {"ia": ia, "usado_5h": u5, "usado_7d": u7, "folga_semana": folga}


COTAS_BOAS = [cota("codex", 10, 20, 5), cota("gemini", 10, 20, 30), cota("grok", None, 40, 10)]


class Escolher(unittest.TestCase):
    def test_codex_prioriza_menor_uso_em_5h_e_desempata_pela_semana(self):
        estado = [
            {**cota("codex", 20, 10, 5), "conta": "codex"},
            {**cota("codex", 10, 20, 5), "conta": "codex-2"},
            {**cota("codex", 10, 30, 5), "conta": "codex-3"},
        ]
        ordem, _ = delegar.escolher("medio", ROT, estado)
        self.assertEqual(ordem[0]["conta"], "codex-2")

    def test_conta_trocavel_vai_ate_o_teto_e_pula_so_a_cheia(self):
        # 11/12/2026: várias contas, cada uma até acabar, mesmo com limite menor no candidato; 14/12/2026: "acabar" é o
        # teto de todos os planos (o dono: "no máximo entre 90% e poucos cada")
        cand = {**ROT["tipos"]["medio"][0][0], "limite_5h": 60}
        rot = {**ROT, "tipos": {"medio": [[cand]]}, "contas_trocaveis": ["codex"]}
        estado = [{**cota("codex", 5, delegar.TETO, 5), "conta": "codex"},
                  {**cota("codex", delegar.TETO - 1, 10, 5), "conta": "codex-2"},
                  {**cota("codex", delegar.TETO, 20, 5), "conta": "codex-3"}]
        ordem, fora = delegar.escolher("medio", rot, estado)
        self.assertEqual([c["conta"] for c in ordem], ["codex-2"])
        ordem, fora = delegar.escolher("medio", rot, estado[2:])
        self.assertEqual(ordem, [])
        self.assertIn("5 h", fora[0]["motivo"])

    def test_cada_conta_apta_vira_uma_tentativa_na_ordem_da_folga(self):
        rot = {**ROT, "contas_trocaveis": ["codex"]}
        estado = [{**cota("codex", 70, 10, 5), "conta": "codex"},
                  {**cota("codex", 10, 20, 5), "conta": "codex-2"},
                  {**cota("codex", 40, 30, 5), "conta": "codex-3"},
                  cota("gemini", 10, 20, 1), cota("grok", None, 40, 10)]
        ordem, _ = delegar.escolher("medio", rot, estado)
        self.assertEqual([c.get("conta", c["ia"]) for c in ordem], ["codex-2", "codex-3", "codex", "gemini", "grok"])

    def test_codex_pede_troca_quando_todas_as_contas_estao_cheias(self):
        rot = {**ROT, "contas_trocaveis": ["codex"]}
        estado = [{**cota("codex", 100, 10, 5), "conta": "codex"},
                  {**cota("codex", 2, 100, 5), "conta": "codex-2"}]
        ordem, fora = delegar.escolher("medio", rot, estado)
        self.assertNotIn("codex", [c["ia"] for c in ordem])
        self.assertIn("troque de conta", fora[0]["motivo"])

    def test_dentro_do_grupo_vai_quem_tem_mais_folga(self):
        ordem, _ = delegar.escolher("medio", ROT, COTAS_BOAS)
        self.assertEqual([c["ia"] for c in ordem], ["gemini", "codex", "grok"])

    def test_janela_de_5h_no_limite_tira_a_ia(self):
        ordem, fora = delegar.escolher("medio", ROT, [cota("codex", 80, 20, 5), cota("gemini", 10, 20, 0),
                                                      cota("grok", None, 40, 10)])
        self.assertEqual([c["ia"] for c in ordem], ["gemini", "grok"])
        self.assertIn("5 h", fora[0]["motivo"])

    def test_teto_de_todos_os_planos_fica_entre_90_e_poucos(self):
        self.assertTrue(90 <= delegar.TETO < 95)
        sem_limite = {k: v for k, v in ROT.items() if k != "limite_5h"}
        base = [cota("gemini", 1, 10, 0), cota("grok", None, 10, 0)]
        for u7, entra in ((delegar.TETO - 1, True), (delegar.TETO, False)):
            ordem, _ = delegar.escolher("medio", ROT, [cota("codex", 1, u7, 0)] + base)
            self.assertEqual("codex" in [c["ia"] for c in ordem], entra, f"semana em {u7}%")
        for u5, entra in ((89, True), (90, False)):
            ordem, _ = delegar.escolher("medio", sem_limite, [cota("codex", u5, 10, 0)] + base)
            self.assertEqual("codex" in [c["ia"] for c in ordem], entra, f"janela de 5 h em {u5}% sem limite no roteamento")

    def test_ia_forcada_tambem_respeita_o_teto(self):
        # 14/12/2026: antes só o Codex forçado conferia a cota; Gemini, Grok e Claude forçados passavam do teto
        for ia, nome in (("gemini", "gemini"), ("grok", "grok"), ("claude", "claude-code")):
            fixa = {"ia": ia, "modelo": "m", "esforco": None}
            cand, fora = delegar.escolher_fixa(fixa, ROT, [cota(nome, 10, delegar.TETO, 0)])
            self.assertEqual((cand, fora[0]["motivo"].startswith("semana")), ([], True), ia)
            cand, fora = delegar.escolher_fixa(fixa, ROT, [cota(nome, 10, 20, 0)])
            self.assertEqual((len(cand), fora), (1, []), ia)

    def test_semana_cheia_tira_a_ia(self):
        ordem, _ = delegar.escolher("medio", ROT, [cota("codex", 1, 97, 0), cota("gemini", 1, 10, 0),
                                                   cota("grok", None, 10, 0)])
        self.assertNotIn("codex", [c["ia"] for c in ordem])

    def test_folga_negativa_vai_para_o_fim_como_ultimo_recurso(self):
        ordem, _ = delegar.escolher("medio", ROT, [cota("codex", 1, 50, -30), cota("gemini", 1, 10, 5),
                                                   cota("grok", None, 10, 0)])
        self.assertEqual([c["ia"] for c in ordem], ["gemini", "grok", "codex"])

    def test_sem_leitura_de_cota_ainda_e_candidata(self):
        ordem, _ = delegar.escolher("medio", ROT, [])
        self.assertEqual(len(ordem), 3)


class CLIFalso:
    """Imita os CLIs: cada chamada consome um roteiro (escreve arquivo? código, saída)."""

    def __init__(self, roteiro):
        self.roteiro = list(roteiro)
        self.chamadas = []

    def __call__(self, cmd, modo, prompt, cwd, prazo, env):
        nome_pedido = prompt.split()[4]
        pedido = (Path(cwd) / nome_pedido).read_text(encoding="utf-8")
        self.chamadas.append({"cmd": cmd, "prompt": prompt, "env": env, "pedido": pedido, "prazo": prazo})
        escreve, codigo, saida = self.roteiro.pop(0)
        if escreve:
            (Path(cwd) / escreve).write_text("feito\n", encoding="utf-8")
        return codigo, saida, 1.0


def resposta_ok(texto="pronto: fiz X"):
    return json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": texto}})


SEM_CREDITOS = '\n'.join((
    json.dumps({"type": "error", "message": "Your workspace is OUT OF CREDITS."}),
    json.dumps({"type": "turn.failed"}),
))


class Delegar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name) / "workspace" / "proj"
        self.pasta.mkdir(parents=True)
        (self.pasta / "a.py").write_text("x = 1\n", encoding="utf-8")
        self.reg_antigo = delegar.REGISTRO
        delegar.REGISTRO = Path(self.tmp.name) / "registro"
        delegar.REGISTRO.mkdir()

    def tearDown(self):
        delegar.REGISTRO = self.reg_antigo
        self.tmp.cleanup()

    def rodar(self, roteiro, tipo="medio", estado=COTAS_BOAS, rot=ROT, **kw):
        cli = CLIFalso(roteiro)
        amb = delegar.Ambiente(rot=rot, estado_cotas=estado, rodar=cli, agora=lambda: 1796700000.0,
                               instalado=kw.pop("instalado", lambda _ia: True))
        res = delegar.delegar(self.pasta, "faça X", tipo, amb=amb, **kw)
        return res, cli

    def test_roda_com_o_home_escolhido_e_registra_o_nome_da_conta(self):
        home = str(self.pasta / ".codex-2")
        estado = [{**cota("codex", 40, 10, 5), "conta": "codex", "home": str(self.pasta / ".codex")},
                  {**cota("codex", 10, 20, 5), "conta": "codex-2", "home": home}]
        res, cli = self.rodar([(None, 0, resposta_ok())], estado=estado)
        self.assertEqual(cli.chamadas[0]["env"], {"ORQUESTRADOR": "1", "CODEX_HOME": home})
        self.assertEqual(res["conta"], "codex-2")
        self.assertEqual(res["tentativas"][0]["conta"], "codex-2")
        for arquivo in (Path(res["registro"]) / "resultado.json", delegar.REGISTRO / "delegacoes.jsonl"):
            self.assertEqual(json.loads(arquivo.read_text(encoding="utf-8"))["conta"], "codex-2")

    def test_conta_sem_creditos_antes_de_mudar_arquivos_passa_a_vez(self):
        rot_antigo = ROT.get("contas_trocaveis")
        ROT["contas_trocaveis"] = ["codex"]
        try:
            h1, h2 = str(self.pasta / ".codex"), str(self.pasta / ".codex-2")
            estado = [{**cota("codex", 10, 10, 5), "conta": "codex", "home": h1},
                      {**cota("codex", 50, 20, 5), "conta": "codex-2", "home": h2},
                      cota("gemini", 10, 20, 1), cota("grok", None, 40, 10)]
            res, cli = self.rodar([(None, 1, SEM_CREDITOS), ("b.py", 0, resposta_ok())], estado=estado)
        finally:
            ROT.pop("contas_trocaveis") if rot_antigo is None else ROT.__setitem__("contas_trocaveis", rot_antigo)
        self.assertEqual(res["status"], "ok")
        self.assertEqual([c["env"].get("CODEX_HOME") for c in cli.chamadas], [h1, h2])
        self.assertEqual([t.get("conta") for t in res["tentativas"]], ["codex", "codex-2"])
        self.assertEqual(res["tentativas"][0]["status"], "cota_ou_conta")

    def test_ver_mostra_a_conta_codex_com_modelo_fixo(self):
        estado = [{**cota("codex", 40, 10, 5), "conta": "codex"},
                  {**cota("codex", 10, 20, 5), "conta": "codex-2"}]
        with (patch.object(delegar, "validar_pasta", return_value=self.pasta),
              patch.object(delegar, "ler_pedido", return_value="faça X"),
              patch.object(delegar, "ler_roteamento", return_value=ROT),
              patch.object(delegar.cotas, "todas", return_value=estado),
              patch.object(delegar, "delegar") as executar,
              contextlib.redirect_stdout(io.StringIO()) as saida):
            self.assertEqual(delegar.main(["--pasta", str(self.pasta), "--pedido", "p.md", "--ver",
                                          "--ia", "codex", "--modelo", "c1"]), 0)
            executar.assert_not_called()
        self.assertEqual(json.loads(saida.getvalue())["candidatos"][0]["conta"], "codex-2")

    def test_cli_que_quebra_nao_deixa_pedido_nem_trava(self):
        def quebra(*_a):
            raise OSError("CLI não instalado")
        amb = delegar.Ambiente(rot=ROT, estado_cotas=COTAS_BOAS, rodar=quebra, agora=lambda: 1796700000.0,
                               instalado=lambda _ia: True)
        with self.assertRaises(OSError):
            delegar.delegar(self.pasta, "faça X", "medio", amb=amb)
        self.assertFalse(any((self.pasta / ".orquestrador").glob("pedido-*")))
        self.assertFalse((self.pasta / ".orquestrador" / "trava").exists())

    def test_sucesso_lista_os_arquivos_e_poe_a_marca_no_prompt(self):
        res, cli = self.rodar([("b.py", 0, resposta_ok())])
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["arquivos"], ["b.py"])
        self.assertTrue(cli.chamadas[0]["prompt"].startswith(clis.MARCA))
        self.assertEqual(cli.chamadas[0]["env"], {"ORQUESTRADOR": "1"})
        self.assertFalse(any((self.pasta / ".orquestrador").glob("pedido-*")), "pedido apagado no fim")
        self.assertFalse((self.pasta / ".orquestrador" / "trava").exists(), "trava solta no fim")

    def test_falha_de_cota_sem_mudanca_tenta_a_proxima_ia(self):
        res, cli = self.rodar([(None, 1, "Error: usage limit reached"), ("b.py", 0, resposta_ok())])
        self.assertEqual(res["status"], "ok")
        self.assertEqual([t["status"] for t in res["tentativas"]], ["cota_ou_conta", "ok"])
        self.assertEqual(len(cli.chamadas), 2)

    def test_falha_depois_de_mexer_nao_passa_para_outra_ia(self):
        estado = [cota("codex", 10, 20, 30), cota("gemini", 10, 20, 5)]
        res, cli = self.rodar([("b.py", 1, SEM_CREDITOS), ("c.py", 0, resposta_ok())], estado=estado)
        self.assertEqual(len(cli.chamadas), 1)
        self.assertEqual(res["ia"], "codex")
        self.assertEqual(res["status"], "sem_cota_no_meio")
        self.assertEqual(res["arquivos"], ["b.py"])
        self.assertIn("trabalho parcial", res["motivo"])
        registro = Path(res["registro"]) / "resultado.json"
        self.assertEqual(json.loads(registro.read_text(encoding="utf-8")), res)

    def test_todas_sem_cota(self):
        res, _ = self.rodar([(None, 1, "429 Too Many Requests")] * 3)
        self.assertEqual(res["status"], "sem_ia")

    def test_revisao_que_mexe_em_arquivo_e_recusada(self):
        res, cli = self.rodar([("b.py", 0, resposta_ok())], tipo="revisao")
        self.assertEqual(res["status"], "mexeu_em_leitura")
        self.assertIn("read_file(*)", json.dumps(cli.chamadas[0]["cmd"]))

    def test_teste_vermelho_marca_a_entrega(self):
        cmd = f'"{sys.executable}" -c "import sys; sys.exit(3)"'
        res, _ = self.rodar([("b.py", 0, resposta_ok())], teste=cmd)
        self.assertEqual(res["status"], "teste_falhou")
        self.assertEqual(res["teste"]["codigo"], 3)

    def test_teste_verde_mantem_ok(self):
        cmd = f'"{sys.executable}" -c "pass"'
        res, _ = self.rodar([("b.py", 0, resposta_ok())], teste=cmd)
        self.assertEqual(res["status"], "ok")

    def test_trava_impede_duas_delegacoes_na_mesma_pasta(self):
        with delegar.Trava(self.pasta, 60):
            with self.assertRaises(delegar.ErroDeUso):
                self.rodar([("b.py", 0, resposta_ok())])

    def test_trava_de_dono_morto_e_retomada_na_hora(self):
        # a delegação anterior foi morta por fora (falta de memória, janela fechada): a trava ficou
        trava = self.pasta / ".orquestrador" / "trava"
        trava.parent.mkdir(exist_ok=True)
        trava.write_text("999999", encoding="utf-8")
        with delegar.Trava(self.pasta, 3600, vivo=lambda pid: False):
            self.assertEqual(trava.read_text(encoding="utf-8"), str(os.getpid()))
        self.assertFalse(trava.exists())

    def test_trava_de_dono_vivo_continua_valendo(self):
        trava = self.pasta / ".orquestrador" / "trava"
        trava.parent.mkdir(exist_ok=True)
        trava.write_text("999999", encoding="utf-8")
        with self.assertRaises(delegar.ErroDeUso):
            with delegar.Trava(self.pasta, 3600, vivo=lambda pid: True):
                pass
        self.assertEqual(trava.read_text(encoding="utf-8"), "999999")

    def test_trava_sem_pid_legivel_segue_a_validade(self):
        # criada e ainda não escrita (ou corrompida): sem dono conhecido, vale o prazo de antes
        trava = self.pasta / ".orquestrador" / "trava"
        trava.parent.mkdir(exist_ok=True)
        trava.write_text("", encoding="utf-8")
        with self.assertRaises(delegar.ErroDeUso):
            with delegar.Trava(self.pasta, 3600, vivo=lambda pid: False):
                pass

    def test_processo_vivo_consulta_sem_matar(self):
        # no Windows, os.kill(pid, 0) encerra o processo; a consulta não pode mexer nele
        import subprocess
        # sleep proposital: o filho só precisa ficar vivo enquanto o teste o consulta (é morto no finally)
        filho = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.assertTrue(delegar._processo_vivo(filho.pid))
            # sleep proposital: dá tempo de um encerramento disparado pela consulta aparecer no poll
            time.sleep(0.3)
            self.assertIsNone(filho.poll(), "a consulta matou o processo")
        finally:
            filho.kill()
            filho.wait(timeout=10)
        self.assertFalse(delegar._processo_vivo(filho.pid))
        self.assertFalse(delegar._processo_vivo(0))

    def test_ia_sem_cli_instalado_sai_da_fila(self):
        res, cli = self.rodar([("b.py", 0, resposta_ok())], instalado=lambda ia: ia != "gemini")
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["ia"], "codex")
        self.assertIn({"ia": "gemini", "modelo": "g1", "esforco": None, "grupo": 0, "folga": 30,
                       "motivo": "CLI não instalado"}, res["fora"])
        self.assertEqual(len(cli.chamadas), 1)

    def test_nenhum_cli_instalado(self):
        res, cli = self.rodar([], instalado=lambda _ia: False)
        self.assertEqual((res["status"], cli.chamadas), ("sem_ia", []))

    def test_checar_divide_lista_longa_em_lotes(self):
        nomes = [f"{'pasta com nome bem comprido/' * 3}arquivo-{i:03}.ts" for i in range(400)]
        (self.pasta / nomes[0]).parent.mkdir(parents=True)
        for nome in nomes:
            (self.pasta / nome).write_text("ok", encoding="utf-8")
        retorno = subprocess.CompletedProcess([], 0, stdout="arquivo.ts: 1: alerta\n" * 30)
        with patch.object(delegar.subprocess, "run", return_value=retorno) as rodar, \
                patch.object(delegar, "CHECADORES", [Path(sys.executable)]):
            alertas = delegar._checar(self.pasta, nomes)
        chamadas = [chamada.args[0] for chamada in rodar.call_args_list]
        self.assertGreater(len(chamadas), 1)
        self.assertTrue(all(len(subprocess.list2cmdline(c)) < delegar.LINHA_MAX for c in chamadas))
        self.assertEqual([a for c in chamadas for a in c[3:]], [str(self.pasta / n) for n in nomes])
        self.assertEqual(alertas, ["arquivo.ts: 1: alerta"] * 50)

    def test_falha_do_checador_vira_alerta_e_grava_resultado(self):
        for erro, detalhe in ((OSError("linha muito longa"), "linha muito longa"),
                              (subprocess.TimeoutExpired([], 300), "prazo excedido")):
            with self.subTest(erro=type(erro).__name__):
                with patch.object(delegar.subprocess, "run", side_effect=erro), \
                        patch.object(delegar, "CHECADORES", [Path(sys.executable)]):
                    res, _ = self.rodar([("b.py", 0, resposta_ok())])
                registro = Path(res["registro"]) / "resultado.json"
                gravado = json.loads(registro.read_text(encoding="utf-8"))
                self.assertEqual(gravado["status"], "ok")
                self.assertEqual(gravado["alertas"], [f"{Path(sys.executable).name}: falha na checagem: {detalhe}"])
                (self.pasta / "b.py").unlink()

    def test_acento_perdido_vira_alerta(self):
        (self.pasta / "pt.html").write_text("<p>c?digo, decis?es, n?o h? e configura??o</p>", encoding="utf-8")
        (self.pasta / "ok.md").write_text("código certo; e o ? sozinho não conta", encoding="utf-8")
        (self.pasta / "fffd.txt").write_bytes("texto com � no meio".encode("utf-8"))
        alertas = delegar._checar(self.pasta, ["pt.html", "ok.md", "fffd.txt"])
        self.assertEqual(sorted(a.split(":")[0] for a in alertas if "acento" in a), ["fffd.txt", "pt.html"])

    def test_url_com_query_nao_e_acento_perdido(self):
        # três endereços com ?limit= num arquivo de código: não é texto que perdeu acento
        (self.pasta / "api.ts").write_text(
            "get('/a?limit=50'); get('/b?max=500'); get('/c?limit=20'); // ação", encoding="utf-8")
        alertas = delegar._checar(self.pasta, ["api.ts"])
        self.assertEqual([a for a in alertas if "acento" in a], [])

    def test_teste_com_cd_roda_na_subpasta_sem_shell(self):
        sub = self.pasta / "frontend"
        sub.mkdir()
        cmd = f'cd frontend && "{sys.executable}" -c "import os; open(\'onde.txt\', \'w\').write(os.getcwd())"'
        r = delegar._teste(self.pasta, cmd, 60)
        self.assertTrue(r["ok"], r)
        self.assertEqual(Path((sub / "onde.txt").read_text()).resolve(), sub.resolve())

    def test_teste_com_cd_para_fora_da_pasta_e_recusado(self):
        with self.assertRaises(delegar.ErroDeUso):
            delegar._teste(self.pasta, f'cd .. && "{sys.executable}" -c "pass"', 60)

    def test_teste_com_encadeamento_de_shell_e_recusado_com_o_motivo(self):
        with self.assertRaises(delegar.ErroDeUso) as e:
            delegar._teste(self.pasta, f'"{sys.executable}" -c "pass" && echo fim', 60)
        self.assertIn("shell", str(e.exception))

    def test_resposta_vazia_nao_e_sucesso(self):
        res, _ = self.rodar([("b.py", 0, "")])
        self.assertEqual(res["status"], "falhou")

    def test_grava_resposta_inteira_e_preserva_o_corte_do_json(self):
        texto = "começo\r\n" + "é" * 4100
        res, _ = self.rodar([(None, 0, resposta_ok(texto))])
        self.assertEqual(res["resposta"], texto[-4000:])
        self.assertEqual((Path(res["registro"]) / "resposta.md").read_bytes(), texto.encode("utf-8"))

    def test_alerta_usa_saida_bruta_das_tentativas_da_mesma_ia(self):
        estado = [{**cota("codex", 10, 20, 5), "conta": "codex"},
                  {**cota("codex", 20, 20, 5), "conta": "codex-2"}]
        log = json.dumps({"item": {"type": "command_execution", "command": "Get-Content ..\\vizinho\\A.java"}})
        (self.pasta.parent / "vizinho").mkdir(exist_ok=True)
        (self.pasta.parent / "vizinho" / "A.java").write_text("x", encoding="utf-8")
        with patch.object(Path, "home", return_value=self.pasta.parent.parent):
            res, _ = self.rodar([(None, 1, log + "\n" + SEM_CREDITOS), (None, 0, resposta_ok())], estado=estado)
        caminho = str(self.pasta.parent / "vizinho" / "A.java")
        self.assertEqual(res["fora_da_pasta"], [caminho])
        self.assertIn("leu fora da pasta: " + caminho, res["alertas"])

    rot_premortem = {**ROT, "tipos": {**ROT["tipos"], "pesado": ROT["tipos"]["medio"],
                                      "simples": ROT["tipos"]["medio"]},
           "premortem": {"tipos": ["pesado", "medio"], "ia": "codex", "modelo": "pre", "esforco": "medium",
                         "max_bytes": 6000, "prazo_s": 360}}

    def test_ver_mostra_modelo_do_premortem_e_respeita_opcao_de_desligar(self):
        args = ["--pasta", str(self.pasta), "--pedido", "p.md", "--ver"]
        with (patch.object(delegar, "validar_pasta", return_value=self.pasta),
              patch.object(delegar, "ler_pedido", return_value="faça X"),
              patch.object(delegar, "ler_roteamento", return_value=self.rot_premortem),
              patch.object(delegar.cotas, "todas", return_value=COTAS_BOAS),
              patch.object(delegar, "delegar") as executar):
            for opcoes, esperado in (([], {"ia": "codex", "modelo": "pre", "esforco": "medium"}),
                                     (["--sem-premortem"], None), (["--tipo", "simples"], None)):
                with contextlib.redirect_stdout(io.StringIO()) as saida:
                    self.assertEqual(delegar.main(args + opcoes), 0)
                self.assertEqual(json.loads(saida.getvalue())["premortem"], esperado)
            executar.assert_not_called()

    def test_roda_antes_do_escritor_so_nos_tipos_habilitados(self):
        for tipo, ativo, espera in (("pesado", True, True), ("medio", True, True), ("simples", True, False),
                                    ("revisao", True, False), ("medio", False, False)):
            with self.subTest(tipo=tipo, ativo=ativo):
                pergunta = "O que acontece se repetir? Prova: chamar duas vezes."
                roteiro = [(None, 0, resposta_ok(pergunta))] if espera else []
                res, cli = self.rodar(roteiro + [(None, 0, resposta_ok())], tipo=tipo,
                                      rot=self.rot_premortem, premortem=ativo)
                self.assertEqual(res["status"], "ok")
                self.assertEqual(len(cli.chamadas), 2 if espera else 1)
                if espera:
                    revisao, escritor = cli.chamadas
                    self.assertIn("read-only", revisao["cmd"])
                    self.assertIn("pre", revisao["cmd"])
                    self.assertEqual(revisao["prazo"], 360)
                    self.assertTrue(revisao["pedido"].endswith("faça X"))
                    self.assertTrue(escritor["pedido"].endswith("faça X" + delegar.PREMORTEM_SECAO + pergunta))
                    self.assertEqual(res["premortem"]["bytes"], len(pergunta.encode("utf-8")))
                else:
                    self.assertIsNone(res["premortem"])
                    self.assertNotIn(delegar.PREMORTEM_SECAO, cli.chamadas[0]["pedido"])

    def test_fallback_e_falha_final_nao_impedem_escritor(self):
        for codigo in (0, -9):
            with self.subTest(codigo=codigo):
                res, cli = self.rodar([(None, -9, ""), (None, codigo, resposta_ok("pergunta")),
                                       (None, 0, resposta_ok())], rot=self.rot_premortem)
                self.assertEqual(res["status"], "ok")
                self.assertEqual([c["prazo"] for c in cli.chamadas], [360, 360, 60])
                self.assertIn("g1", cli.chamadas[1]["cmd"])
                self.assertEqual(res["premortem"]["status"], "ok" if codigo == 0 else "prazo")
                self.assertEqual(res["alertas"], [] if codigo == 0 else ["pré-mortem indisponível: prazo"])
                self.assertEqual(delegar.PREMORTEM_SECAO in cli.chamadas[-1]["pedido"], codigo == 0)

    def test_corta_por_bytes_em_quebra_de_linha(self):
        primeira = "é" * 2500
        texto = primeira + "\n" + "é" * 1200
        rot = {**self.rot_premortem, "premortem": {**self.rot_premortem["premortem"], "max_bytes": 6000}}
        res, cli = self.rodar([(None, 0, resposta_ok(texto)), (None, 0, resposta_ok())], rot=rot)
        self.assertEqual(res["premortem"]["bytes"], 5000)
        self.assertTrue(cli.chamadas[-1]["pedido"].endswith(delegar.PREMORTEM_SECAO + primeira))


class ForaDaPasta(unittest.TestCase):
    def test_filtra_normaliza_e_ordena_caminhos_de_jsonl_e_texto(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = str(Path(tmp).resolve())
            base = raiz + r"\workspace\repos\p"
            for arq in (r"p-v6\A.java", r"p-v6\B.java", r"p-v6\com espaço.java", r"projeto\dentro.java",
                        r"ignorar\fora.java"):
                (Path(base) / arq).parent.mkdir(parents=True, exist_ok=True)
                (Path(base) / arq).write_text("x", encoding="utf-8")
            msys = "/" + raiz[0].lower() + raiz[2:].replace("\\", "/")
            log = json.dumps({"type": "item.completed", "item": {"type": "command_execution",
                              "command": "Get-Content " + base + r"\p-v6\A.java"}})
            saida = "\n".join((log, r"Get-Content ..\p-v6\B.java,",
                               "Get-Content " + base + r"\projeto\dentro.java",
                               "Get-Content " + base + r"\ignorar\fora.java",
                               r"Get-Content C:\Windows\x",
                               "Get-Content `" + msys + "/workspace/repos/p/p-v6/A.java`",
                               'Get-Content "' + base.replace("\\", "/") + '/p-v6/com espaço.java".',
                               # import relativo de um arquivo de dentro (resolve contra a pasta do arquivo): não acusa
                               "import { x } from '../../core/auth/session-store';",
                               # a própria pasta acima da de trabalho também não
                               "cd ..\\"))
            with patch.object(Path, "home", return_value=Path(raiz)):
                caminhos = delegar.fora_da_pasta(saida, base + r"\projeto", [base + r"\ignorar"])
        self.assertEqual(sorted(Path(c).name for c in caminhos), ["A.java", "B.java", "com espaço.java"])


class Pasta(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "ws"
        (self.ws / "proj").mkdir(parents=True)
        antigo = delegar.WS
        delegar.WS = self.ws
        self.addCleanup(setattr, delegar, "WS", antigo)

    def test_dentro_da_workspace_vale_e_fora_e_recusada(self):
        self.assertEqual(delegar.validar_pasta(self.ws / "proj"), (self.ws / "proj").resolve())
        fora = Path(self.tmp.name) / "fora"
        fora.mkdir()
        with self.assertRaises(delegar.ErroDeUso):
            delegar.validar_pasta(fora)

    def test_pasta_de_segredos_e_recusada(self):
        for nome in ("credenciais", "Credentials", ".ssh"):
            cred = self.ws / "proj" / nome
            cred.mkdir()
            with self.subTest(nome), self.assertRaises(delegar.ErroDeUso):
                delegar.validar_pasta(cred)


def _vivo(pid):
    """O processo ainda existe (Windows: OpenProcess + código de saída; POSIX: sinal 0)."""
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)              # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            codigo = ctypes.c_ulong()
            return bool(k.GetExitCodeProcess(h, ctypes.byref(codigo))) and codigo.value == 259   # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:                                                   # Linux: morto e ainda não recolhido (zumbi) já é morto
        with open(f"/proc/{pid}/stat", encoding="ascii") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def _morre_em(pid, prazo_s=5.0):
    """Espera o processo sumir, com prazo (o sistema leva um instante para recolher o morto)."""
    fim = time.monotonic() + prazo_s
    while _vivo(pid):
        if time.monotonic() > fim:
            return False
        # sleep proposital: espera a condição com prazo, não um tempo fixo
        time.sleep(0.1)
    return True


class RodarDeVerdade(unittest.TestCase):
    """clis.rodar com processo real: a saída do filho tem que voltar capturada, nunca no stdout de quem chama."""

    def test_captura_stdout_stderr_e_prompt_por_stdin(self):
        with tempfile.TemporaryDirectory() as t:
            codigo = "import sys; d = sys.stdin.read(); print('OUT:' + d); print('ERR', file=sys.stderr)"
            cod, saida, _ = clis.rodar([sys.executable, "-c", codigo], "stdin", "olá", t, 60)
        self.assertEqual(cod, 0)
        self.assertIn("OUT:olá", saida)
        self.assertIn("ERR", saida)

    def test_prompt_por_argumento_e_variavel_extra(self):
        with tempfile.TemporaryDirectory() as t:
            codigo = "import os, sys; print(sys.argv[1], os.environ['ORQUESTRADOR'])"
            cod, saida, _ = clis.rodar([sys.executable, "-c", codigo], "arg", "pedido", t, 60, {"ORQUESTRADOR": "1"})
        self.assertEqual((cod, saida.split()[:2]), (0, ["pedido", "1"]))

    def test_prompt_por_arquivo_chega_inteiro_com_acento_e_o_arquivo_some(self):
        # o grok.cmd passa pelo cmd.exe: argumento perde acento e tem teto de 8191 caracteres
        pedido = "faça a correção já ✓ " + "x" * 9000
        with tempfile.TemporaryDirectory() as t:
            codigo = ("import sys; sys.stdout.reconfigure(encoding='utf-8'); "
                      "c = open(sys.argv[1], encoding='utf-8').read(); print(sys.argv[1]); print(len(c), c[:20])")
            cod, saida, _ = clis.rodar([sys.executable, "-c", codigo], "arquivo", pedido, t, 60)
            self.assertEqual(os.listdir(t), [], "o arquivo do pedido nunca fica na pasta de trabalho")
        caminho, resto = saida.strip().splitlines()[:2]
        self.assertEqual((cod, resto), (0, f"{len(pedido)} faça a correção já ✓"))
        self.assertFalse(os.path.exists(caminho), "o arquivo do pedido e apagado no fim")

    def test_prazo_encerra_tambem_o_neto(self):
        # o programa real costuma ser um neto atrás de um lançador (.cmd, npx): ele também tem que morrer (R383)
        with tempfile.TemporaryDirectory() as t:
            pid = Path(t) / "neto.pid"
            # sleep proposital: é o neto que demora, e o teste prova que o prazo o encerra junto
            neto =f"import os, time; open({str(pid)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
            pai = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {neto!r}])"
            cod, _saida, seg = clis.rodar([sys.executable, "-c", pai], "nenhum", "", t, 3)
            self.assertEqual(cod, -9)
            self.assertLess(seg, 40)
            self.assertTrue(pid.is_file(), "o neto chegou a rodar")
            self.assertTrue(_morre_em(int(pid.read_text())), "o neto foi encerrado junto")

    def test_grok_recebe_o_pedido_por_arquivo(self):
        cmd, modo = clis.comando("grok", "grok-4.7", "low", Path("."))
        self.assertEqual((cmd[-1], modo), ("--prompt-file", "arquivo"))

    def test_claude_recebe_modelo_esforco_e_so_leitura_nas_revisoes(self):
        cmd, modo = clis.comando("claude", "haiku", "low", Path("."))
        self.assertEqual(modo, "stdin")
        self.assertEqual(cmd[cmd.index("--model") + 1], "haiku")
        self.assertEqual(cmd[cmd.index("--effort") + 1], "low")
        self.assertIn("--dangerously-skip-permissions", cmd)
        self.assertIn("project", cmd, "sem as configurações do usuário (ganchos, memória)")
        leitura, _ = clis.comando("claude", "haiku", "low", Path("."), so_leitura=True)
        self.assertNotIn("--dangerously-skip-permissions", leitura)
        self.assertNotIn("Edit", leitura)
        self.assertEqual(leitura[leitura.index("--permission-mode") + 1], "dontAsk")

    def test_claude_le_a_cota_do_plano_do_claude_code(self):
        self.assertEqual(delegar.NOME_COTA["claude"], "claude-code")
        texto, uso = clis.ler_resposta('{"type": "result", "result": "feito", "total_cost_usd": 0.03,'
                                       ' "usage": {"input_tokens": 10, "output_tokens": 5}}')
        self.assertEqual((texto, uso["entrada"], uso["saida"]), ("feito", 10, 5))

    def test_prazo_estourado_encerra_e_devolve_menos_9(self):
        with tempfile.TemporaryDirectory() as t:
            # sleep proposital: é o filho que demora, e o teste prova que o prazo o encerra
            cod, _saida, seg = clis.rodar([sys.executable, "-c", "import time; time.sleep(60)"], "arg", "x", t, 2)
        self.assertEqual(cod, -9)
        self.assertLess(seg, 40)


class LerResposta(unittest.TestCase):
    def test_codex_agy_e_grok(self):
        codex = resposta_ok("A") + "\n" + json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5,
                                                                                         "output_tokens": 2}})
        self.assertEqual(clis.ler_resposta(codex)[0], "A")
        self.assertEqual(clis.ler_resposta(codex)[1]["saida"], 2)
        agy = json.dumps({"status": "SUCCESS", "response": "B", "usage": {"input_tokens": 1}})
        self.assertEqual(clis.ler_resposta(agy)[0], "B")
        grok = json.dumps({"text": "C", "usage": {"output_tokens": 3}, "total_cost_usd": 0.5}, indent=2)
        texto, uso = clis.ler_resposta(grok)
        self.assertEqual((texto, uso["custo_usd"]), ("C", 0.5))

    def test_falha_de_conta(self):
        self.assertTrue(clis.falha_de_conta(1, "Error: Not signed in", ""))
        self.assertFalse(clis.falha_de_conta(0, "fala de rate limit no código", "pronto"))
        self.assertFalse(clis.falha_de_conta(1, "SyntaxError", ""))


if __name__ == "__main__":
    unittest.main()
