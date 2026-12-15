import io
import json
import time
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import painel  # noqa: E402


def evento(texto):
    return json.dumps({"item": {"type": "agent_message", "text": texto}}, ensure_ascii=False)


class Painel(unittest.TestCase):
    def setUp(self):
        escalonar = painel.ESCALONAR_S
        painel.ESCALONAR_S = 0
        self.addCleanup(setattr, painel, "ESCALONAR_S", escalonar)
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name)
        self.pasta = self.raiz / "projeto"
        self.pasta.mkdir()
        self.git("init", "--quiet")
        self.git("config", "core.hooksPath", str(self.raiz / "sem-hooks"))
        self.git("config", "commit.gpgSign", "false")
        codigo = self.pasta / "a.txt"
        codigo.write_text("base\n", encoding="utf-8")
        self.git("add", "a.txt")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")
        codigo.write_text("mudança\n", encoding="utf-8")
        self.git("commit", "-qam", "mudança")
        self.antes = self.git("rev-parse", "HEAD")
        self.pedido = self.raiz / "contexto.md"
        self.contexto = "  Contexto com acentuação e 🧪\n\n"
        self.pedido.write_text(self.contexto, encoding="utf-8", newline="\n")
        self.saida = self.raiz / "saida"
        self.chamadas = []
        self.lock = threading.Lock()

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.pasta), "-c", "user.name=Teste", "-c", "user.email=teste@example.invalid", *args],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", check=True, timeout=30,
        ).stdout.strip()

    def rodar(self, *args, status=None, barreira=None):
        def delegar_falso(cmd, **opcoes):
            copia = Path(cmd[cmd.index("--pasta") + 1])
            ia = cmd[cmd.index("--ia") + 1]
            modelo = cmd[cmd.index("--modelo") + 1]
            esforco = cmd[cmd.index("--esforco") + 1] if "--esforco" in cmd else None
            pedido = Path(cmd[cmd.index("--pedido") + 1]).read_text(encoding="utf-8")
            self.assertEqual(cmd[:3], [sys.executable, "-I", str(painel.AQUI / "delegar.py")])
            self.assertEqual(cmd[cmd.index("--tipo") + 1], "revisao")
            self.assertEqual(opcoes["stdin"], subprocess.DEVNULL)
            self.assertEqual(opcoes["timeout"], 2700)
            self.assertEqual(opcoes["encoding"], "utf-8")
            head = painel.git(copia, "rev-parse", "HEAD")
            self.assertEqual(head, self.git("rev-parse", "HEAD"))
            with self.lock:
                self.chamadas.append((ia, modelo, esforco, copia, pedido))
            if barreira and ia == "codex":
                barreira.wait(timeout=15)
            if barreira and ia == "gemini":
                self.assertTrue(barreira.n_waiting == 0 and barreira.parties == 3)
                self.assertEqual(len(self.chamadas), 4)
            situacao = (status or {}).get((modelo, esforco), "ok")
            if situacao == "erro":
                raise OSError("falha injetada")
            if situacao == "timeout":
                raise subprocess.TimeoutExpired(cmd, opcoes["timeout"])
            registro = None
            if situacao != "sem_ia":
                registro = self.raiz / f"{modelo}-{esforco}"
                registro.mkdir()
                resposta = f"Revisão completa de {modelo}/{esforco} 🧪\nCONCLUSAO: limpo\n"
                if situacao == "sem_conclusao":
                    situacao, resposta = "ok", "Não consegui ler o pedido. Cole o conteúdo aqui.\n"
                if esforco == "medium":
                    (registro / "resposta.md").write_text(resposta, encoding="utf-8")
                    (registro / f"saida-{ia}.txt").write_text(evento("resposta bruta"), encoding="utf-8")
                else:
                    bruto = evento(resposta) if ia == "codex" else json.dumps({"response": resposta})
                    (registro / f"saida-{ia}.txt").write_text(bruto, encoding="utf-8")
            resultado = {"status": situacao, "registro": str(registro) if registro else None, "segundos": 3,
                         "resposta": "trecho truncado"}
            return subprocess.CompletedProcess(cmd, int(situacao != "ok"), f"log\n{json.dumps(resultado)}\n", "")

        stdout = io.StringIO()
        with redirect_stdout(stdout):
            codigo = painel.main(["--pasta", str(self.pasta), "--base", self.base, "--pedido", str(self.pedido),
                                  "--saida", str(self.saida), *args], rodar=delegar_falso)
        return codigo, stdout.getvalue()

    def conferir_limpeza(self):
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertFalse(list(self.raiz.glob("projeto-painel-*")))

    def test_recusa_pasta_suja(self):
        (self.pasta / "a.txt").write_text("sem commit", encoding="utf-8")
        codigo, stdout = self.rodar()
        self.assertEqual(codigo, 2)
        self.assertIn("pasta suja", json.loads(stdout.strip().splitlines()[-1])["motivo"])
        self.assertFalse(self.chamadas)
        self.assertFalse(self.saida.exists())
        self.conferir_limpeza()

    def test_rodada1_grava_respostas_completas_de_tres_revisores(self):
        codigo, stdout = self.rodar()
        self.assertEqual(codigo, 0)
        resultado = json.loads(stdout.splitlines()[-1])
        self.assertEqual((resultado["status"], resultado["rodada"]), ("ok", 1))
        revisores = resultado["revisores"]
        self.assertEqual([(r["ia"], r["modelo"], r["esforco"]) for r in revisores], [
            ("codex", "gpt-6.3-astra", "medium"),
            ("codex", "gpt-6.2-sol", "medium"),
            ("codex", "gpt-6.2-sol", "low"),
        ])
        self.assertEqual(len({chamada[3] for chamada in self.chamadas}), 3)
        todos = Path(resultado["todos"]).read_text(encoding="utf-8")
        for r in revisores:
            resposta = f"Revisão completa de {r['modelo']}/{r['esforco']} 🧪\nCONCLUSAO: limpo\n"
            relatorio = Path(r["arquivo"]).read_text(encoding="utf-8")
            self.assertTrue(relatorio.startswith("status=ok segundos=3 registro="))
            self.assertTrue(relatorio.endswith(resposta))
            self.assertEqual(r["bytes"], len(resposta.encode("utf-8")))
            self.assertIn(f"## {r['quem']}\n\n{relatorio}", todos)
        for *_, pedido in self.chamadas:
            self.assertIn(f"git diff {self.base}...HEAD", pedido)
            self.assertIn(self.contexto, pedido)
            self.assertIn(painel.SO_ACHA, pedido)
        self.assertEqual(len(list(self.saida.iterdir())), 4)
        self.conferir_limpeza()

    def test_front_adiciona_gemini_e_tres_revisores_rodam_em_paralelo(self):
        codigo, stdout = self.rodar("--front", barreira=threading.Barrier(3))
        self.assertEqual(codigo, 0)
        resultado = json.loads(stdout.strip().splitlines()[-1])
        self.assertEqual(len(resultado["revisores"]), 4)
        gemini = resultado["revisores"][-1]
        self.assertEqual((gemini["ia"], gemini["modelo"], gemini["esforco"]),
                         ("gemini", "gemini-4-hydrogen-high", None))
        self.assertIn("Revisão completa de gemini", Path(gemini["arquivo"]).read_text(encoding="utf-8"))
        self.conferir_limpeza()

    def test_rodada2_exige_os_dois_argumentos(self):
        for faltando, args in [
            ("--antes", ["--achados", str(self.pedido)]),
            ("--achados", ["--antes", self.antes]),
        ]:
            with self.subTest(faltando=faltando):
                codigo, stdout = self.rodar("--rodada", "2", *args)
                self.assertEqual(codigo, 2)
                self.assertIn(faltando, json.loads(stdout.strip().splitlines()[-1])["motivo"])
        self.assertFalse(self.chamadas)
        self.assertFalse(self.saida.exists())
        self.conferir_limpeza()

    def test_rodada2_usa_os_achados_e_os_dois_revisores_dirigidos(self):
        (self.pasta / "a.txt").write_text("corrigido\n", encoding="utf-8")
        self.git("commit", "-qam", "corrigido")
        achados = self.raiz / "achados.md"
        achados.write_text("Achado 1: falta checagem\n", encoding="utf-8")
        codigo, stdout = self.rodar("--rodada", "2", "--achados", str(achados), "--antes", self.antes, "--front")
        self.assertEqual(codigo, 0)
        resultado = json.loads(stdout.strip().splitlines()[-1])
        self.assertEqual(resultado["rodada"], 2)
        self.assertEqual([(r["modelo"], r["esforco"]) for r in resultado["revisores"]],
                         [("gpt-6.3-astra", "medium"), ("gpt-6.2-sol", "medium")])
        for *_, pedido in self.chamadas:
            self.assertIn("Achado 1: falta checagem", pedido)
            self.assertIn(f"git diff {self.antes}..HEAD", pedido)
            self.assertIn(f"git diff {self.base}...HEAD", pedido)
            self.assertIn(painel.SO_ACHA, pedido)
            self.assertIn(self.contexto, pedido)
        self.conferir_limpeza()

    def test_um_sem_ia_deixa_o_resultado_parcial(self):
        codigo, stdout = self.rodar(status={("gpt-6.3-astra", "medium"): "sem_ia"})
        self.assertEqual(codigo, 0)
        resultado = json.loads(stdout.strip().splitlines()[-1])
        self.assertEqual(resultado["status"], "parcial")
        self.assertEqual([r["status"] for r in resultado["revisores"]], ["sem_ia", "ok", "ok"])
        todos = Path(resultado["todos"]).read_text(encoding="utf-8")
        self.assertIn("status=sem_ia", todos)
        self.assertEqual(todos.count("Revisão completa"), 2)
        self.conferir_limpeza()

    def test_revisor_sem_conclusao_falha_e_rodada_nao_sai_limpa(self):
        # 15/12/2026: os três revisores não abriram o terminal, pediram o pedido colado e o painel disse "limpo"
        codigo, stdout = self.rodar(status={("gpt-6.2-sol", "low"): "sem_conclusao"})
        linhas = stdout.strip().splitlines()
        resultado = json.loads(linhas[-1])
        self.assertEqual(resultado["status"], "parcial")
        self.assertEqual([r["status"] for r in resultado["revisores"]], ["ok", "ok", "falhou"])
        self.assertIn("INCOMPLETA: 2 de 3", linhas[-2])
        self.assertNotIn("nada acima de baixa", linhas[-2])
        self.assertIn("sem a linha CONCLUSAO", Path(resultado["todos"]).read_text(encoding="utf-8"))
        self.conferir_limpeza()

    def test_revisores_partem_escalonados(self):
        painel.ESCALONAR_S = 0.4
        inicio = time.monotonic()
        codigo, _ = self.rodar()
        self.assertEqual(codigo, 0)
        self.assertGreaterEqual(time.monotonic() - inicio, 0.8)

    def test_nenhuma_resposta_sai_com_codigo_1_e_registra_os_status(self):
        codigo, stdout = self.rodar(status={("gpt-6.3-astra", "medium"): "sem_ia",
                                           ("gpt-6.2-sol", "medium"): "mexeu_em_leitura",
                                           ("gpt-6.2-sol", "low"): "timeout"})
        self.assertEqual(codigo, 1)
        resultado = json.loads(stdout.strip().splitlines()[-1])
        self.assertEqual(resultado["status"], "sem_ia")
        self.assertEqual([r["status"] for r in resultado["revisores"]], ["sem_ia", "mexeu_em_leitura", "prazo"])
        self.conferir_limpeza()

    def test_remove_a_copia_quando_o_executor_falha(self):
        codigo, stdout = self.rodar(status={("gpt-6.3-astra", "medium"): "erro"})
        self.assertEqual(codigo, 0)
        resultado = json.loads(stdout.strip().splitlines()[-1])
        self.assertEqual(resultado["status"], "parcial")
        revisor = resultado["revisores"][0]
        self.assertEqual(revisor["status"], "falhou")
        self.assertIn("falha injetada", Path(revisor["arquivo"]).read_text(encoding="utf-8"))
        self.conferir_limpeza()

    def test_copia_tem_prazo_proprio_maior_que_o_dos_comandos_git(self):
        # Repositório grande numa máquina carregada leva mais de um minuto para o checkout da cópia.
        prazos = []
        original = subprocess.run

        def run_espiao(cmd, *a, **k):
            if "worktree" in cmd and "add" in cmd:
                prazos.append(k.get("timeout"))
            return original(cmd, *a, **k)

        with patch.object(painel.subprocess, "run", side_effect=run_espiao):
            codigo, _ = self.rodar()
        self.assertEqual(codigo, 0)
        self.assertTrue(prazos)
        self.assertTrue(all(p == painel.PRAZO_COPIA for p in prazos))
        self.assertGreater(painel.PRAZO_COPIA, painel.PRAZO_GIT)
        self.conferir_limpeza()

    def test_copia_interrompida_no_meio_do_checkout_sai_mesmo_travada(self):
        # O "worktree add" que estoura o prazo deixa a cópia travada (locked); um --force só não a remove.
        original = painel.git

        def git_que_trava(pasta, *args, **k):
            if args[:2] == ("worktree", "add"):
                original(pasta, *args, **k)
                original(pasta, "worktree", "lock", args[-2])
                raise subprocess.TimeoutExpired(["git", *args], 1)
            return original(pasta, *args, **k)

        with patch.object(painel, "git", side_effect=git_que_trava):
            codigo, stdout = self.rodar()
        resultado = json.loads(stdout.strip().splitlines()[-1])
        self.assertTrue(all(r["status"] == "prazo" for r in resultado["revisores"]))
        self.conferir_limpeza()

    def test_ver_mostra_os_pedidos_sem_criar_worktree_nem_saida(self):
        with patch.object(painel, "git", wraps=painel.git) as git:
            codigo, stdout = self.rodar("--ver", "--front")
        self.assertNotIn("worktree", [chamada.args[1] for chamada in git.call_args_list])
        self.assertEqual(codigo, 0)
        self.assertIn("gemini-4-hydrogen-high", stdout)
        self.assertEqual(stdout.count(self.contexto), 4)
        self.assertFalse(self.chamadas)
        self.assertFalse(self.saida.exists())
        self.conferir_limpeza()

    def test_extrair_ultima_mensagem_do_codex(self):
        bruto = "\n".join([evento("rascunho"), "aviso", evento("última mensagem 🧪"),
                           '{"item":{"type":"command_execution","text":"comando"}}', '{"type":"turn.completed"}'])
        self.assertEqual(painel.extrair(bruto), "última mensagem 🧪")

    def test_extrair_json_multilinha_do_gemini(self):
        bruto = "aviso\n" + json.dumps({"response": "resposta do Gemini\n", "stats": {}}, indent=2)
        self.assertEqual(painel.extrair(bruto), "resposta do Gemini\n")


class Graus(unittest.TestCase):
    def test_conta_alta_media_bloqueia_e_ignora_baixa(self):
        texto = "1. **Alta · a trava**\n- [Média] o filtro\n- **Baixa**: nome\nseveridade: bloqueia\n"
        self.assertEqual(painel.graus(texto), {"bloqueia": 1, "alta": 1, "media": 1})

    def test_titulo_com_travessao_conta(self):
        self.assertEqual(painel.graus("### 1. Alta — o fanout\n### 2. Média — o filtro"), {"bloqueia": 0, "alta": 1, "media": 1})

    def test_linha_de_tabela_conta(self):
        texto = "| Severidade | Local |\n|---|---|\n| **Alta · antigo** | Boards.java:447 |\n| **Média** | X.java:1 |"
        self.assertEqual(painel.graus(texto), {"bloqueia": 0, "alta": 1, "media": 1})

    def test_texto_sem_achado_da_zero(self):
        self.assertEqual(painel.graus("Nada acima de baixa."), {"bloqueia": 0, "alta": 0, "media": 0})


if __name__ == "__main__":
    unittest.main()
