"""remover_copia: nova tentativa e pasta vazia que o git não apagou."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import painel


class RemoverCopia(unittest.TestCase):
    def test_tenta_de_novo_e_desiste_com_aviso(self):
        falha = subprocess.CalledProcessError(255, "git")
        with mock.patch.object(painel, "git", side_effect=falha) as g, mock.patch.object(painel.time, "sleep"):
            with tempfile.TemporaryDirectory() as t:
                copia = Path(t) / "c"
                copia.mkdir()
                (copia / "x").write_text("x")
                self.assertFalse(painel.remover_copia(Path(t), copia, tentativas=3, espera=0))
        self.assertEqual(g.call_count, 3)

    def test_pasta_vazia_restante_e_apagada(self):
        chamadas = []

        def git(_pasta, *args, **_kw):
            chamadas.append(args[:2])
            if args[:2] == ("worktree", "remove"):
                raise subprocess.CalledProcessError(255, "git")
            return ""

        with mock.patch.object(painel, "git", side_effect=git), mock.patch.object(painel.time, "sleep"):
            with tempfile.TemporaryDirectory() as t:
                copia = Path(t) / "c"
                copia.mkdir()
                self.assertTrue(painel.remover_copia(Path(t), copia, tentativas=2, espera=0))
                self.assertFalse(copia.exists())
        self.assertIn(("worktree", "prune"), chamadas)


if __name__ == "__main__":
    unittest.main()
