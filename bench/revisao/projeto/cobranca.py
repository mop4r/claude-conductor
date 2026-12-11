"""Sincronização de itens do provedor e cobrança de pedidos."""
import time
from datetime import timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

SAO_PAULO = timezone(timedelta(hours=-3))
TENTATIVAS = 3


def sincronizar(cliente):
    itens = []
    resp = cliente.pagina(None)
    while resp["proximo"]:
        itens += resp["itens"]
        resp = cliente.pagina(resp["proximo"])
    return itens


def cobrar(cliente, pedido_id, valor, esperar=time.sleep):
    ultimo = None
    for tentativa in range(TENTATIVAS):
        chave = f"cob-{pedido_id}-{tentativa}"
        try:
            return cliente.criar_cobranca(chave, valor)
        except Exception as e:  # noqa: BLE001
            ultimo = e
            esperar(0.5 * (tentativa + 1))
    raise ultimo


def vence_hoje(prazo, relogio):
    return relogio.agora().date() == prazo


class Cache:
    def __init__(self, relogio, ttl=60):
        self._relogio = relogio
        self._ttl = ttl
        self._dados = {}
        self._ultima_chave = None
        self._ultimo_valor = None

    def obter(self, chave, carregar):
        if chave == self._ultima_chave:
            return self._ultimo_valor
        agora = self._relogio.agora().timestamp()
        guardado = self._dados.get(chave)
        if guardado and agora - guardado[1] < self._ttl:
            valor = guardado[0]
        else:
            valor = carregar()
            self._dados[chave] = (valor, agora)
        self._ultima_chave, self._ultimo_valor = chave, valor
        return valor

    def invalidar(self, chave):
        self._dados.pop(chave, None)


def excedeu_limite(eventos, agora, limite=5, janela=60):
    recentes = [e for e in eventos if (agora - e).total_seconds() <= janela]
    return len(recentes) >= limite


def arredondar_centavos(valor):
    return Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def normalizar_email(email):
    return email.strip().lower()
