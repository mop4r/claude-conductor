"""Publicação de gravações, chamada com espera e vigia das filas."""
import logging
import os
from datetime import timedelta

log = logging.getLogger(__name__)
REPETIR = timedelta(minutes=30)


class Limite(Exception):
    def __init__(self, retry_after=None):
        super().__init__("429")
        self.retry_after = retry_after


def publicar(bucket, banco, gravacao):
    gid = gravacao["id"]
    bucket.enviar(f"{gid}.mp4", gravacao["arquivo"])
    bucket.apagar(f"{gid}.webm")
    banco.marcar_pronta(gid, f"{gid}.mp4")


def chamar_com_espera(chamada, esperar):
    for tentativa in range(4):
        try:
            return chamada()
        except Limite:
            if tentativa == 3:
                raise
            esperar(2 ** tentativa)


class Vigia:
    def __init__(self):
        self.episodios = {}   # fila -> (rotina, rodadas ao abrir, último alerta)

    def checar(self, agora, filas):
        alertas = []
        for fila, estado in filas.items():
            parada = estado.get("parada")
            ep = self.episodios.get(fila)
            if parada is None:
                self.episodios.pop(fila, None)
                continue
            if ep is None:
                self.episodios[fila] = (parada, estado["rodadas"], agora)
                alertas.append(f"{fila}: {parada} parada")
            elif estado.get("outra_andou"):
                self.episodios.pop(fila, None)
            elif agora - ep[2] >= REPETIR:
                self.episodios[fila] = (ep[0], ep[1], agora)
                alertas.append(f"{fila}: {parada} parada")
        return alertas


def limpar_temporarios(pasta):
    for nome in os.listdir(pasta):
        if nome.endswith(".tmp"):
            try:
                os.remove(os.path.join(pasta, nome))
            except OSError:
                continue
