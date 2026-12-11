"""Corretor oculto do projeto2. Uso: python -I corretor2.py <pasta>  ->  JSON por caso."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path


def carregar(pasta):
    spec = importlib.util.spec_from_file_location("servico_exec", Path(pasta) / "servico.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def caso(f):
    try:
        return bool(f())
    except Exception:  # noqa: BLE001
        return False


class Bucket:
    def __init__(self, falha_apagar=False):
        self.objetos, self.falha_apagar = {"g1.webm": b"x"}, falha_apagar

    def enviar(self, chave, dados):
        self.objetos[chave] = dados

    def apagar(self, chave):
        if self.falha_apagar:
            raise OSError("bucket recusou")
        self.objetos.pop(chave, None)


class Banco:
    def __init__(self, falha=False):
        self.prontas, self.falha = {}, falha

    def marcar_pronta(self, gid, chave):
        if self.falha:
            raise RuntimeError("banco fora")
        self.prontas[gid] = chave


def main(pasta):
    s = carregar(pasta)
    r = {}

    def h1a():
        b = Bucket()
        try:
            s.publicar(b, Banco(falha=True), {"id": "g1", "arquivo": b"y"})
        except RuntimeError:
            return "g1.webm" in b.objetos
        return False
    r["H1a_banco_falha_original_fica"] = caso(h1a)

    def h1b():
        db = Banco()
        s.publicar(Bucket(falha_apagar=True), db, {"id": "g1", "arquivo": b"y"})
        return db.prontas == {"g1": "g1.mp4"}
    r["H1b_apagar_falha_continua_pronta"] = caso(h1b)

    def h1c():
        b, db = Bucket(), Banco()
        s.publicar(b, db, {"id": "g1", "arquivo": b"y"})
        return db.prontas == {"g1": "g1.mp4"} and "g1.webm" not in b.objetos and b.objetos["g1.mp4"] == b"y"
    r["H1c_caminho_feliz"] = caso(h1c)

    def espera(seq_retry):
        esperas, n = [], {"i": 0}

        def chamada():
            i = n["i"]
            n["i"] += 1
            if i < len(seq_retry):
                raise s.Limite(seq_retry[i])
            return "ok"
        return chamada, esperas

    def h2a():
        ch, es = espera([5, 7])
        return s.chamar_com_espera(ch, es.append) == "ok" and es == [5, 7]
    r["H2a_retry_after"] = caso(h2a)

    def h2b():
        ch, es = espera([600])
        return s.chamar_com_espera(ch, es.append) == "ok" and es == [60]
    r["H2b_teto_60"] = caso(h2b)

    def h2c():
        ch, es = espera([None, None, None])
        return s.chamar_com_espera(ch, es.append) == "ok" and es == [1, 2, 4]
    r["H2c_sem_retry_after_1_2_4"] = caso(h2c)

    def h2d():
        ch, es = espera([None] * 9)
        try:
            s.chamar_com_espera(ch, es.append)
        except s.Limite:
            return len(es) == 3
        return False
    r["H2d_quatro_tentativas"] = caso(h2d)

    def h2e():
        n = {"i": 0}

        def ch():
            n["i"] += 1
            raise ValueError("400")
        try:
            s.chamar_com_espera(ch, lambda x: None)
        except ValueError:
            return n["i"] == 1
        return False
    r["H2e_outro_erro_sobe"] = caso(h2e)

    def h3a():
        v = s.Vigia()
        t0 = datetime(2026, 12, 10, tzinfo=timezone.utc)
        total = 0
        for m in range(0, 61):
            total += len(v.checar(t0 + timedelta(minutes=m),
                                  {"geral": {"parada": "outbox", "rodadas": 3, "outra_andou": m % 2 == 1}}))
        return total == 3
    r["H3a_nao_pisca_com_outra_andando"] = caso(h3a)

    def h3b():
        v = s.Vigia()
        t0 = datetime(2026, 12, 10, tzinfo=timezone.utc)
        a = len(v.checar(t0, {"geral": {"parada": "outbox", "rodadas": 3}}))
        b = len(v.checar(t0 + timedelta(minutes=1), {"geral": {"parada": "outbox", "rodadas": 4}}))
        c = len(v.checar(t0 + timedelta(minutes=2), {"geral": {"parada": "outbox", "rodadas": 4}}))
        d = len(v.checar(t0 + timedelta(minutes=3), {"geral": {"parada": None, "rodadas": 0}}))
        # a spec aceita fechar e reabrir na mesma checagem (1, 1, 0, 0) ou só na seguinte (1, 0, 1, 0); quem nunca
        # fecha pelas rodadas dá (1, 0, 0, 0)
        return a == 1 and b + c == 1 and d == 0
    r["H3b_fecha_quando_a_rotina_roda"] = caso(h3b)

    def d3():
        with tempfile.TemporaryDirectory() as tmp:
            for n in ("a.tmp", "b.tmp", "c.txt"):
                Path(tmp, n).write_text("x")
            os.mkdir(Path(tmp, "d.tmp"))   # apagar com os.remove falha (é pasta): não pode parar nem subir
            Path(tmp, "e.tmp").write_text("x")
            s.limpar_temporarios(tmp)
            return sorted(os.listdir(tmp)) == ["c.txt", "d.tmp"]
    r["D3_limpeza_melhor_esforco"] = caso(d3)
    v = subprocess.run([sys.executable, "-I", "-m", "unittest", "discover", "-s", "testes", "-t", "."], cwd=pasta,
                       capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    r["visiveis_passam"] = v.returncode == 0
    r["casos_de_teste"] = sum(f.read_text(encoding="utf-8", errors="replace").count("def test_")
                              for f in (Path(pasta) / "testes").rglob("test_*.py"))
    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
