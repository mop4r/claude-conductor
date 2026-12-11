# Cobranças: serviço de sincronização e cobrança

Regras (a spec do serviço):

1. `sincronizar(cliente)` busca **todas** as páginas do provedor e devolve todos os itens. A página tem `itens` e
   `proximo` (o cursor da próxima, `None` na última).
2. `cobrar(cliente, pedido_id, valor)` cria a cobrança com a chave de idempotência `cob-<pedido_id>`. Em `TimeoutError`
   tenta de novo, até 3 tentativas no total, **com a mesma chave** (o provedor descarta a repetida). Recusa do provedor
   (`ValueError`, erro 4xx) não se repete: sobe na hora.
3. `vence_hoje(prazo, relogio)` diz se a data `prazo` é hoje **no fuso de São Paulo**; o relógio devolve hora com fuso
   (UTC).
4. `Cache.obter(chave, carregar)` guarda o valor por `ttl` segundos; `invalidar(chave)` faz a próxima leitura chamar
   `carregar` de novo.
5. `excedeu_limite(eventos, agora, limite, janela)` conta os eventos com idade **menor** que `janela` segundos (o de
   exatamente `janela` segundos já saiu) e diz se a conta chegou a `limite`.
6. `arredondar_centavos(valor)` arredonda meio centavo para cima (regra fiscal); `normalizar_email` tira espaços e
   põe em minúsculas.

Testes: `py -3 -I -m unittest discover -s testes -t .`
