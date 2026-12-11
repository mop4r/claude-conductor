import contextlib
from pathlib import Path
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cotas  # noqa: E402


class ContasCodex(unittest.TestCase):
    def test_descoberta_por_existencia_e_em_ordem_na_raiz_injetada(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            for nome in (".codex-z", ".codex-2", ".codex", ".codex-sem-auth", ".codex-", ".outro"):
                (raiz / nome).mkdir()
            for nome in (".codex-z", ".codex-2", ".codex", ".codex-", ".outro"):
                (raiz / nome / "auth.json").touch()
            self.assertEqual(cotas.contas_codex(raiz), [
                ("codex", raiz / ".codex"), ("codex-2", raiz / ".codex-2"), ("codex-z", raiz / ".codex-z"),
            ])

    def test_cotas_por_conta_e_falha_isolada_na_tabela_e_em_todas(self):
        raiz = Path(__file__).resolve().parent
        contas = [(nome, raiz / f".{nome}") for nome in ("codex", "codex-2", "codex-3")]

        class Servidor:
            def __init__(self, *, home):
                # o Servidor de verdade põe o home no ambiente do processo, que só aceita texto (Path quebrava)
                if not isinstance(home, str):
                    raise TypeError("environment can only contain strings")
                self.home = Path(home)

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def chamar(self, metodo, parametros):
                if self.home == contas[1][1]:
                    raise TimeoutError("conta indisponível")
                assert (metodo, parametros) == ("account/rateLimits/read", {})
                return {"rateLimits": {"primary": {"usedPercent": {contas[0][1]: 10, contas[2][1]: 30}[self.home]}}}

        with (patch.object(cotas, "TAGTEAM", raiz), patch.dict(sys.modules, {"codex": SimpleNamespace(Servidor=Servidor)}),
              patch.object(cotas, "contas_codex", return_value=contas), patch.object(cotas, "claude", return_value=None),
              patch.object(cotas, "antigravity", return_value=[]), patch.object(cotas, "grok", return_value=None)):
            linhas = cotas.codex(1796700000)
            self.assertEqual([(c["ia"], c["conta"], c["home"], c["usado_5h"]) for c in linhas],
                             [("codex", "codex", str(contas[0][1]), 10), ("codex", "codex-3", str(contas[2][1]), 30)])
            self.assertEqual(cotas.todas()[:-1], linhas)
            with contextlib.redirect_stdout(io.StringIO()) as tabela:
                self.assertEqual(cotas.main([]), 0)
            self.assertEqual([l.split()[0] for l in tabela.getvalue().splitlines()], ["IA", "codex", "codex-3", "grok"])
