import unittest
from datetime import date, datetime, timedelta, timezone

import cobranca as c


class Relogio:
    def __init__(self, agora):
        self.valor = agora

    def agora(self):
        return self.valor


class Cliente:
    def __init__(self, paginas=None):
        self.paginas = paginas or {None: {"itens": [1], "proximo": "p2"}, "p2": {"itens": [2], "proximo": "p3"},
                                   "p3": {"itens": [3], "proximo": "p4"}, "p4": {"itens": [], "proximo": None}}
        self.cobrancas = []

    def pagina(self, cursor):
        return self.paginas[cursor]

    def criar_cobranca(self, chave, valor):
        self.cobrancas.append((chave, valor))
        return {"id": len(self.cobrancas)}


class Testes(unittest.TestCase):
    def test_sincroniza(self):
        self.assertEqual(c.sincronizar(Cliente()), [1, 2, 3])

    def test_cobra(self):
        cli = Cliente()
        self.assertEqual(c.cobrar(cli, 7, 10, esperar=lambda s: None), {"id": 1})

    def test_vence_hoje(self):
        r = Relogio(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))
        self.assertTrue(c.vence_hoje(date(2026, 12, 10), r))

    def test_cache(self):
        r = Relogio(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))
        cache = c.Cache(r)
        self.assertEqual(cache.obter("a", lambda: 1), 1)
        self.assertEqual(cache.obter("a", lambda: 2), 1)

    def test_limite(self):
        agora = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
        self.assertTrue(c.excedeu_limite([agora - timedelta(seconds=i) for i in range(5)], agora))
        self.assertFalse(c.excedeu_limite([agora] * 4, agora))

    def test_arredonda(self):
        self.assertEqual(str(c.arredondar_centavos(1.005)), "1.01")

    def test_email(self):
        self.assertEqual(c.normalizar_email("  A@B.COM "), "a@b.com")


if __name__ == "__main__":
    unittest.main()
