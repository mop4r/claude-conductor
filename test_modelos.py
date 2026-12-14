import json
import tempfile
import unittest
from pathlib import Path

import modelos


class Modelos(unittest.TestCase):
    def test_primeira_checagem_so_aprende_e_a_seguinte_avisa_o_novo(self):
        estado = {"conhecidos": {}, "pendentes": [], "checado": 0}
        modelos.checar(estado, {"codex": {"gpt-6.2-astra", "gpt-6.2-sol"}}, 100)
        self.assertEqual(estado["pendentes"], [])
        modelos.checar(estado, {"codex": {"gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.3-astra"}}, 200)
        self.assertEqual([p["modelo"] for p in estado["pendentes"]], ["gpt-6.3-astra"])
        self.assertIn("gpt-6.3-astra", modelos.aviso(estado))
        # a mesma checagem de novo não duplica o aviso
        modelos.checar(estado, {"codex": {"gpt-6.3-astra"}}, 300)
        self.assertEqual(len(estado["pendentes"]), 1)

    def test_fonte_vazia_nao_apaga_nem_avisa(self):
        estado = {"conhecidos": {"agy": ["gemini-4-neon-high"]}, "pendentes": [], "checado": 0}
        modelos.checar(estado, {"agy": set()}, 100)
        self.assertEqual(estado["conhecidos"]["agy"], ["gemini-4-neon-high"])
        self.assertEqual(estado["pendentes"], [])

    def test_leitura_das_saidas_de_cada_cli(self):
        agy = "Fetching available models...\ngemini-4-neon-high\tGemini 4 Neon (High)\nclaude-opus-5-5-low\tClaude Opus 5.5 (Low)\n"
        self.assertEqual(modelos.modelos_agy(agy), {"gemini-4-neon-high", "claude-opus-5-5-low"})
        grok = "Default model: grok-4.7\n\nAvailable models:\n  - default\n  * grok-4.7 (default)\n  - composer-2.5\n"
        self.assertEqual(modelos.modelos_grok(grok), {"grok-4.7", "composer-2.5"})
        with tempfile.TemporaryDirectory() as t:
            conta = Path(t) / ".codex-2"
            conta.mkdir()
            (conta / "models_cache.json").write_text(json.dumps({"models": [{"slug": "gpt-6.3-astra"}, {"slug": "x y"}]}),
                                                     encoding="utf-8")
            self.assertEqual(modelos.modelos_codex(Path(t)), {"gpt-6.3-astra"})

    def test_claude_le_os_nomes_do_executavel_sem_data_nem_lixo_grudado(self):
        dados = (b"xxclaude-haiku-5-5claude-sonnet-5-5a..claude-opus-4-20250514-v1..claude-fable-5-2tier"
                 b"..claude-opus-4-5xhighclaude-3-5-so..claude-sonnet-4-5-20250929")
        self.assertEqual(modelos.modelos_claude(dados), {"claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-4",
                                                          "claude-fable-5-2", "claude-opus-4-5", "claude-sonnet-4-5"})

    def test_visto_tira_do_aviso(self):
        with tempfile.TemporaryDirectory() as t:
            caminho = Path(t) / "estado.json"
            estado = {"conhecidos": {}, "pendentes": [{"fonte": "codex", "modelo": "m1", "visto_em": "x"}], "checado": 0}
            modelos.gravar_estado(estado, caminho)
            lido = modelos.ler_estado(caminho)
            lido["pendentes"] = [p for p in lido["pendentes"] if p["modelo"] != "m1"]
            self.assertEqual(modelos.aviso(lido), "")


if __name__ == "__main__":
    unittest.main()
