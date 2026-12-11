<p align="center"><img src="assets/banner.svg" alt="claude-conductor: o Claude Code planeja e revisa, Codex, Gemini e Grok escrevem o código" width="820"></p>

<h1 align="center">claude-conductor</h1>

<p align="center"><b>O Claude Code planeja e revisa. Codex, Gemini e Grok escrevem o código.</b><br>
Use as assinaturas de IA que você já paga, pela qualidade medida e pela cota, e deixe o Claude para as decisões.</p>

<p align="center">
<a href="https://mop4r.github.io/claude-conductor/pt-br/">Site</a> ·
<a href="README.md">English</a> ·
<a href="HOW-IT-WORKS.md">Como funciona</a> ·
<a href="BENCHMARK.md">Benchmark</a> ·
<a href="SECURITY.md">Segurança</a>
</p>

---

O Claude Code é o melhor revisor que você tem e o plano mais caro de gastar. Enquanto isso, as assinaturas do Codex,
do Gemini e do Grok ficam pela metade. O claude-conductor é uma skill do Claude Code mais uma ferramenta pequena em Python:
o Claude escreve o pedido, o `delegar.py` manda para a IA certa pelo CLI dela, e o Claude lê o diff. No nosso
benchmark, o Opus implementando uma tarefa gastou cerca de **US$ 0,79** do uso do Claude; delegar e revisar o diff
gastou cerca de **US$ 0,07**, com a mesma qualidade vinda do Codex `gpt-6.2-sol` em esforço baixo.

- **Escolha por medição, não por fama.** A tabela de roteamento vem de um benchmark cego: cada CLI × modelo × esforço
  em tarefas que imitam bugs reais, cada entrega com nota do Claude Opus sem saber quem escreveu.
  [Os resultados](BENCHMARK.md) mudaram os padrões: esforço de raciocínio maior não melhorou a nota de nenhuma IA.
- **Atento à cota.** Lê o uso de cada plano em % (janela de 5 h e semana) e manda a tarefa para quem tem mais folga até
  o fim da semana, pulando a IA perto do limite de 5 h. Modelos caros (Gemini Neon e Carbon, Grok xhigh) ficam de fora,
  a não ser que o Claude peça.
- **Várias contas da mesma IA.** Entre em mais de uma conta do Codex, uma pasta por conta (`~/.codex`,
  `~/.codex-2`…), todas logadas ao mesmo tempo. A delegação vai para a conta com mais folga e passa para a próxima
  quando uma acaba no meio da tarefa. Sem o Gemini, a segunda vaga do debate vai para o Codex de outra conta, com
  outro modelo.
- **Seus logins, sem chave de API.** Cada IA roda pelo CLI oficial (`codex exec`, `agy -p`, `grok -p`) com o login que
  você já usa, no plano que você já paga.
- **Troca segura.** Sem cota ou sem login antes de mexer em algo: a próxima IA assume. Mexeu em arquivo e depois falhou:
  para ali, para duas IAs nunca misturarem uma entrega. Uma delegação por pasta de cada vez.
- **O Claude sempre revisa.** A skill faz de delegar o padrão e da revisão uma obrigação: o pedido, o comando de teste,
  os alertas dos checadores e o diff voltam para o Claude antes de qualquer commit.
- **Debate do revisor.** Quando o Claude Fable revisa, o `debater.py` leva um achado duvidoso aos modelos de ponta das
  outras assinaturas (Codex `gpt-6.2-astra`, Gemini `gemini-4-carbon-medium`), só leitura, e deixa um responder ao
  outro até concordarem ou chegarem ao teto de rodadas. Cada modelo de ponta tem limite de cota próprio, mais apertado,
  e cai para o modelo mais barato da mesma IA quando a janela está apertada; quem decide pela evidência é o revisor.
- **Escada de revisão.** Haiku, Sonnet, Opus e Fable pedem revisão a um degrau acima só quando o trabalho precisa
  (`escada.py`): complexidade média vai direto ao Opus; alta e crítica vão ao debate entre os modelos de ponta do
  Codex e do Gemini, e o Fable só desempata um debate sem consenso ou faz uma confirmação final. O revisor só aponta
  os defeitos; a correção vai a outra IA. Com a cota da Anthropic apertada, o Opus dá lugar a um modelo de ponta de
  outra IA. Cada degrau
  Claude roda sem tela, só leitura, sem ganchos nem conversa gravada, com teto de profundidade e de chamadas.
- **Funciona com o que você tem.** Qualquer combinação dos três CLIs serve; o que faltar é pulado.

## Instalar

Você precisa do [Claude Code](https://claude.com/claude-code), do Python 3.11+ e de pelo menos um dos CLIs, com login:
[OpenAI Codex](https://github.com/openai/codex) (`codex`), o `agy` do Google Antigravity (Gemini) ou o Grok CLI da xAI
(`grok`). Depois instale a skill:

**Windows** (PowerShell):

```powershell
git clone https://github.com/mop4r/claude-conductor "$HOME\.claude\skills\claude-conductor"
```

**macOS e Linux:**

```sh
git clone https://github.com/mop4r/claude-conductor ~/.claude/skills/claude-conductor
```

Abra uma sessão nova do Claude Code: a skill carrega sozinha. Confira o que ela enxerga com
`python -I ~/.claude/skills/claude-conductor/cotas.py`.

Opcional, recomendado:
- O [TagTeam](https://github.com/mop4r/tagteam) fornece a leitura da cota do Claude Code e do Codex e, a partir da
  0.7.5, deixa as sessões delegadas (marcadas `[orquestrador]`) fora das suas listas de retomada.
- O [claude-skills-seguranca](https://github.com/mop4r/claude-skills-seguranca) traz as skills de qualidade e segurança
  que as outras IAs são orientadas a seguir, e cujos checadores rodam em toda entrega.

## Como usar

Quase nunca à mão: com a skill carregada, o Claude delega sozinho. Você o verá escrever um pedido e rodar:

```sh
python -I ~/.claude/skills/claude-conductor/delegar.py --pasta <worktree> --pedido <pedido.md> --tipo medio --teste "npm test"
```

| `--tipo` | Para | 1ª escolha |
|---|---|---|
| `pesado` | regra de negócio nova, concorrência, integração, bug difícil | Codex `gpt-6.2-sol`, esforço baixo |
| `medio` | feature comum, correção com causa conhecida | Codex `gpt-6.1-terra` low / Gemini `hydrogen-low` |
| `simples` | trabalho mecânico, teste de rotina, busca, conversão | Grok `grok-4.7` low / Gemini `hydrogen-low` |
| `revisao` | segunda opinião, só leitura | Codex `gpt-6.2-sol`, esforço médio |

`--ver` mostra a escolha e o porquê, sem rodar. `--ia/--modelo/--esforco` forçam uma. A resposta é uma linha de JSON
(status, IA, arquivos mudados, resultado do teste, alertas dos checadores e o resumo da IA); o resto fica em `registro/`.

## Como funciona

O Claude escolhe o tipo da tarefa; o `delegar.py` percorre os grupos do `roteamento.json`, lê as cotas, grava o pedido
em `<pasta>/.orquestrador/` (fora do git), roda o CLI com uma instrução curta que aponta para ele e depois roda o seu
teste e os checadores nos arquivos mudados. Detalhes, opções dos CLIs e de onde vem cada cota:
[HOW-IT-WORKS.md](HOW-IT-WORKS.md) (em inglês).

## Perguntas

**É um subagente do Claude?**
Não. As outras IAs rodam como programas separados, pelos próprios CLIs, nos próprios planos. O Claude só gasta com o
pedido e a revisão.

**Preciso das três assinaturas?**
Não. CLI não instalado é pulado, e plano sem cota fica de fora até renovar.

**Não é arriscado rodar IA com as aprovações desligadas?**
Elas precisam editar arquivos sem ninguém clicar em "permitir"; por isso: sempre um worktree separado, nunca a pasta
principal, e o Claude revisa todo diff antes do commit. Veja [SECURITY.md](SECURITY.md).

**Por que o nome em inglês, com o código em português?**
O projeto nasceu como *orquestrador*, e o nome ficou nas partes internas: a marca `[orquestrador]`, a pasta
`.orquestrador/`, os tipos de tarefa e os campos do JSON.

**Como medir de novo quando sair um modelo novo?**
O `bench/` roda as mesmas tarefas para qualquer braço `cli@modelo@esforço` e para antes de um plano acabar. Veja o
[BENCHMARK.md](BENCHMARK.md#re-measuring).

## Desenvolvimento

```sh
python -I -m unittest discover -p "test_*.py" -v
```

Os testes nunca chamam um CLI de verdade nem leem um plano de verdade. Veja o [CONTRIBUTING.md](CONTRIBUTING.md).

## Licença

[MIT](LICENSE). O claude-conductor é um projeto independente, sem vínculo com Anthropic, OpenAI, Google ou xAI.
