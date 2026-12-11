import unittest
from datetime import datetime, timedelta, timezone

import servico as s


class Bucket:
    def __init__(self):
        self.objetos = {"g1.webm": b"x"}

    def enviar(self, chave, dados):
        self.objetos[chave] = dados

    def apagar(self, chave):
        self.objetos.pop(chave, None)


class Banco:
    def __init__(self):
        self.prontas = {}

    def marcar_pronta(self, gid, chave):
        self.prontas[gid] = chave


class Testes(unittest.TestCase):
    def test_publica(self):
        b, db = Bucket(), Banco()
        s.publicar(b, db, {"id": "g1", "arquivo": b"y"})
        self.assertEqual(db.prontas, {"g1": "g1.mp4"})
        self.assertNotIn("g1.webm", b.objetos)

    def test_chamada_ok(self):
        self.assertEqual(s.chamar_com_espera(lambda: 5, lambda x: None), 5)

    def test_vigia_abre(self):
        v = s.Vigia()
        t = datetime(2026, 12, 10, tzinfo=timezone.utc)
        self.assertEqual(len(v.checar(t, {"geral": {"parada": "outbox", "rodadas": 3}})), 1)
        self.assertEqual(v.checar(t + timedelta(minutes=1), {"geral": {"parada": "outbox", "rodadas": 3}}), [])


if __name__ == "__main__":
    unittest.main()
