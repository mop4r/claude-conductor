#!/bin/bash
# Matriz de modelo x esforço, rodada quando a janela de 5 h de cada provedor renova. Uso: bash madrugada.sh codex|gemini|grok
# Ordem = prioridade: se a cota acabar no meio, o bench.py pula o resto, que roda na próxima vez.
cd "$(dirname "$0")" || exit 1
SEIS=resil-anexos,paginacao,cache-aviso,cotacao,post-repete,tela-carrega
esperar() { until python -I -c "import sys;sys.path.insert(0,'.');import bench;$1" 2>/dev/null; do sleep 600; done; }
case "$1" in
codex)
  esperar "c=bench.cota_codex();sys.exit(0 if c and (c['5h'] or 0)<30 else 1)"
  env BENCH_LOTE=-codex python -I bench.py fazer codex-terra
  env BENCH_LOTE=-codex python -I bench.py fazer codex@gpt-6.1-terra@high $SEIS
  env BENCH_LOTE=-codex python -I bench.py fazer codex@gpt-6.2-sol@low $SEIS
  env BENCH_LOTE=-codex python -I bench.py fazer codex@gpt-6.2-sol@high $SEIS
  env BENCH_LOTE=-codex python -I bench.py fazer codex-sol-cota relogio,reserva,cotacao,paginacao
  env BENCH_LOTE=-codex python -I bench.py fazer codex@gpt-6.1-terra@xhigh $SEIS
  env BENCH_LOTE=-codex python -I bench.py fazer codex@gpt-6.1-terra@low $SEIS ;;
gemini)
  esperar "c=bench.cota_gemini();sys.exit(0 if c and c.get('gemini_5h',0)>=90 else 1)"
  env BENCH_LOTE=-gemini python -I bench.py fazer gemini-neon-cota,gemini-hydrogen-cota relogio,reserva,cotacao
  env BENCH_LOTE=-gemini python -I bench.py fazer agy@gemini-4-hydrogen-low $SEIS
  env BENCH_LOTE=-gemini python -I bench.py fazer gemini-hydrogen-med
  env BENCH_LOTE=-gemini python -I bench.py fazer gemini-carbon
  env BENCH_LOTE=-gemini python -I bench.py fazer agy@gemini-4-carbon-low $SEIS
  env BENCH_LOTE=-gemini python -I bench.py fazer agy@gemini-4-neon-low $SEIS ;;
grok)
  env BENCH_LOTE=-grok2 BENCH_PARALELO=2 python -I bench.py fazer grok@grok-4.7@high,grok@grok-4.7@low $SEIS
  env BENCH_LOTE=-grok2 python -I bench.py fazer grok@grok-4.7@high
  env BENCH_LOTE=-grok2 python -I bench.py fazer grok@grok-4.7@xhigh $SEIS ;;
esac
echo "fim $1 $(date)"
