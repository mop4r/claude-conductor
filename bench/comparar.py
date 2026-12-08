"""Compara os braços só nas tarefas que todos fizeram (mesma régua): nota do Opus, aprovação, tempo e cota por tarefa.

Uso: python -I comparar.py [ids separados por vírgula]   (padrão: as SEIS tarefas da matriz de esforço)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench  # noqa: E402

SEIS = ["resil-anexos", "paginacao", "cache-aviso", "cotacao", "post-repete", "tela-carrega"]


def _media(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def _f(x, casas=1):
    return "-" if x is None else f"{x:.{casas}f}"


def main(argv):
    ids = argv[0].split(",") if argv else SEIS
    revs = {}
    for r in bench._ler(bench.OUT / "revisao-opus.jsonl"):
        if r.get("res"):
            revs[(r["braco"], r["id"])] = r["res"]
    linhas = {}
    for j in bench._fazer_todos():
        if j["id"] in ids:
            linhas.setdefault(j["braco"], {})[j["id"]] = j     # a última execução de cada tarefa vale
    print(f"tarefas: {', '.join(ids)}")
    print(f"{'braço':<28} {'n':>2} {'nota':>5} {'aprov':>6} {'seg':>6} {'cota5h/t':>9} {'cota7d/t':>9}  pior")
    tab = []
    for b, por_id in linhas.items():
        if set(por_id) != set(ids):
            continue
        notas = [(revs.get((b, i)) or {}).get("nota") for i in ids]
        if any(n is None for n in notas):
            continue
        aprov = sum(1 for i in ids if (revs.get((b, i)) or {}).get("aprovado"))
        deltas = [bench._delta_cota(por_id[i]) for i in ids]
        c5 = _media([d[0] for d in deltas if d])
        c7 = _media([d[1] for d in deltas if d])
        seg = _media([por_id[i]["seg"] for i in ids])
        pior = min(zip(notas, ids, strict=True))
        tab.append((_media(notas), b, aprov, seg, c5, c7, pior))
    for nota, b, aprov, seg, c5, c7, pior in sorted(tab, reverse=True):
        print(f"{b:<28} {len(ids):>2} {nota:>5.1f} {aprov:>3}/{len(ids):<2} {_f(seg, 0):>6} {_f(c5, 2):>9} "
              f"{_f(c7, 2):>9}  {pior[1]} {pior[0]}")


if __name__ == "__main__":
    main(sys.argv[1:])
