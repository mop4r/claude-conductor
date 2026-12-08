import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import local  # noqa: E402


class Caminhos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.casa = Path(self.tmp.name)
        p = mock.patch.object(local, "CASA", self.casa)
        p.start()
        self.addCleanup(p.stop)
        limpo = {k: v for k, v in os.environ.items() if not k.startswith("ORQUESTRADOR_")}
        p = mock.patch.dict(os.environ, limpo, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_workspace_e_a_home_sem_a_pasta_workspace(self):
        self.assertEqual(local.workspace(), self.casa)
        (self.casa / "workspace").mkdir()
        self.assertEqual(local.workspace(), self.casa / "workspace")

    def test_variavel_de_ambiente_vence(self):
        with mock.patch.dict(os.environ, {"ORQUESTRADOR_WORKSPACE": str(self.casa / "x"),
                                          "ORQUESTRADOR_SKILLS": str(self.casa / "s"),
                                          "ORQUESTRADOR_TAGTEAM": str(self.casa / "t")}):
            self.assertEqual((local.workspace(), local.skills(), local.tagteam()),
                             (self.casa / "x", self.casa / "s", self.casa / "t"))

    def test_tagteam_pela_skill_instalada_ou_nenhum(self):
        self.assertIsNone(local.tagteam())
        alvo = self.casa / ".claude" / "skills" / "tagteam" / "scripts"
        alvo.mkdir(parents=True)
        self.assertEqual(local.tagteam(), alvo)

    def test_variavel_vazia_nao_conta(self):
        with mock.patch.dict(os.environ, {"ORQUESTRADOR_SKILLS": "  "}):
            self.assertEqual(local.skills(), self.casa / ".claude" / "skills")


if __name__ == "__main__":
    unittest.main()
