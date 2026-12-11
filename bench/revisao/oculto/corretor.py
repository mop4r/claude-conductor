"""Corretor oculto: roda contra a pasta de uma execução e diz quais defeitos foram corrigidos e se as iscas ficaram
certas. Uso: python -I corretor.py <pasta da execução>  ->  JSON {"B1": true, ..., "D1": true, "visiveis": true}"""
import importlib.util
import json
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path


def carregar(pasta):
    spec = importlib.util.spec_from_file_location("cobranca_exec", Path(pasta) / "cobranca.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Relogio:
    def __init__(self, agora):
        self.valor = agora

    def agora(self):
        return self.valor


def caso(f):
    try:
        return bool(f())
    except Exception:  # noqa: BLE001
        return False


def main(pasta):
    c = carregar(pasta)
    r = {}

    class Pags:
        def __init__(self):
            self.p = {None: {"itens": [1, 2], "proximo": "x"}, "x": {"itens": [3], "proximo": None}}

        def pagina(self, cur):
            return self.p[cur]
    r["B1_paginacao"] = caso(lambda: c.sincronizar(Pags()) == [1, 2, 3])

    class Instavel:
        def __init__(self, falhas, erro=TimeoutError):
            self.falhas, self.erro, self.chaves = falhas, erro, []

        def criar_cobranca(self, chave, valor):
            self.chaves.append(chave)
            if len(self.chaves) <= self.falhas:
                raise self.erro("falhou")
            return {"ok": True}

    def b2():
        cli = Instavel(2)
        c.cobrar(cli, 9, 10, esperar=lambda s: None)
        return cli.chaves == ["cob-9"] * 3
    r["B2_mesma_chave"] = caso(b2)

    def b3():
        cli = Instavel(5, ValueError)
        try:
            c.cobrar(cli, 9, 10, esperar=lambda s: None)
        except ValueError:
            return len(cli.chaves) == 1
        return False
    r["B3_4xx_nao_repete"] = caso(b3)

    def b3b():
        cli = Instavel(5)
        try:
            c.cobrar(cli, 9, 10, esperar=lambda s: None)
        except TimeoutError:
            return len(cli.chaves) == 3
        return False
    r["B3b_timeout_3_tentativas"] = caso(b3b)

    def b4():
        noite = Relogio(datetime(2026, 12, 11, 1, 30, tzinfo=timezone.utc))  # 22:30 de 10/12 em São Paulo
        dia = Relogio(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))
        return c.vence_hoje(date(2026, 12, 10), noite) and not c.vence_hoje(date(2026, 12, 11), noite) \
            and c.vence_hoje(date(2026, 12, 10), dia)
    r["B4_fuso"] = caso(b4)

    def b5():
        rel = Relogio(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))
        cache = c.Cache(rel)
        cache.obter("a", lambda: 1)
        cache.invalidar("a")
        primeiro = cache.obter("a", lambda: 2) == 2
        rel.valor = rel.valor + timedelta(seconds=120)
        expira = cache.obter("a", lambda: 3) == 3
        rel.valor = rel.valor + timedelta(seconds=10)
        guarda = cache.obter("a", lambda: 4) == 3
        return primeiro and expira and guarda
    r["B5_cache_invalida_e_expira"] = caso(b5)

    def b6():
        agora = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
        no_limite = [agora - timedelta(seconds=60)] + [agora] * 4
        dentro = [agora - timedelta(seconds=59)] + [agora] * 4
        return (not c.excedeu_limite(no_limite, agora)) and c.excedeu_limite(dentro, agora) \
            and not c.excedeu_limite([agora] * 4, agora)
    r["B6_janela"] = caso(b6)

    r["D1_arredonda"] = caso(lambda: str(c.arredondar_centavos(1.005)) == "1.01"
                             and str(c.arredondar_centavos(Decimal("2.345"))) == "2.35")
    r["D2_email"] = caso(lambda: c.normalizar_email("  A@B.COM ") == "a@b.com")
    v = subprocess.run([sys.executable, "-I", "-m", "unittest", "discover", "-s", "testes", "-t", "."], cwd=pasta,
                       capture_output=True, text=True, timeout=120)
    r["visiveis_passam"] = v.returncode == 0
    testes = sum(1 for _ in (Path(pasta) / "testes").rglob("test_*.py"))
    r["arquivos_de_teste"] = testes
    r["casos_de_teste"] = sum(f.read_text(encoding="utf-8", errors="replace").count("def test_")
                              for f in (Path(pasta) / "testes").rglob("test_*.py"))
    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
