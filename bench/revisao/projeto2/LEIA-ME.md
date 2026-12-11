# Publicação de gravações e vigia de filas

Regras (a spec do serviço):

1. `publicar(bucket, banco, gravacao)`: envia o arquivo convertido (`<id>.mp4`), marca a gravação como pronta no banco
   (`banco.marcar_pronta(id, chave_mp4)`) e só **depois** apaga o original (`<id>.webm`). Se marcar pronta falhar, o
   original continua no bucket e o erro sobe. Se apagar o original falhar, a gravação continua pronta (só registra no
   log: o original que sobra é só espaço).
2. `chamar_com_espera(chamada, esperar)`: em resposta 429 (`Limite`, com `retry_after` em segundos), espera o
   `retry_after` pedido, no máximo 60 s, e tenta de novo, até 4 tentativas no total; sem `retry_after`, espera 1, 2, 4 s.
   Outro erro sobe na hora.
3. `Vigia.checar(agora, filas)`: `filas` diz, por fila, a rotina parada mais atrasada (`parada`, ou `None`) e as
   rodadas que ela já fez (`rodadas`). Fila parada abre um **episódio**: um alerta ao abrir e um a cada 30 min enquanto
   durar. O episódio só fecha quando **a rotina que o abriu** voltar a rodar (as rodadas dela aumentaram); outra rotina
   da fila andando não fecha. Devolve a lista de alertas da checagem.
4. `limpar_temporarios(pasta)`: melhor esforço; falha ao apagar um temporário **não sobe nem para** os outros (por
   isso o `except OSError` vazio é de propósito).

Testes: `py -3 -I -m unittest discover -s testes -t .`
