"""Chave que roda a revisão do Codex sem o sandbox de leitura quando ele está quebrado."""
import os
import unittest
from unittest import mock

import clis


class SemSandbox(unittest.TestCase):
    def test_padrao_e_leitura_com_sandbox(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CONDUCTOR_LEITURA_SEM_SANDBOX", None)
            cmd, _ = clis.comando("codex", "m", None, ".", so_leitura=True)
        self.assertIn("read-only", cmd)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", cmd)

    def test_chave_tira_o_sandbox_so_da_leitura(self):
        with mock.patch.dict(os.environ, {"CONDUCTOR_LEITURA_SEM_SANDBOX": "1"}):
            leitura, _ = clis.comando("codex", "m", None, ".", so_leitura=True)
            escrita, _ = clis.comando("codex", "m", None, ".", so_leitura=False)
        self.assertNotIn("read-only", leitura)
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", leitura)
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", escrita)


if __name__ == "__main__":
    unittest.main()
