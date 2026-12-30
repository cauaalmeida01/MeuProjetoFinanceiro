# Meu Painel Financeiro

[![Testes](https://github.com/cauaalmeida01/MeuProjetoFinanceiro/actions/workflows/testes.yml/badge.svg)](https://github.com/cauaalmeida01/MeuProjetoFinanceiro/actions/workflows/testes.yml)

Painel de finanças pessoais que junta a conta do **Inter** e a corretora **XP** num só lugar. O que ele faz:
- busca o extrato e os investimentos sozinho, via Open Finance;
- categoriza cada gasto;
- gera insights;
- compara a carteira com CDI, IPCA e Ibovespa.

Os dados reais nunca saem do computador do dono; a versão pública usa dados fictícios.

**[▶ Ver a demonstração](https://cauaalmeida01.github.io/MeuProjetoFinanceiro/)** · dados fictícios, mesmo código do painel real

| Visão geral | Investimentos |
|---|---|
| ![Visão geral: entradas, saídas, categorias e insights](docs/img/geral.png) | ![Investimentos: Inter, XP, CDI e IPCA](docs/img/investimentos.png) |

## Destaques

- **Sincronização automática por Open Finance**:
  - a [Pluggy](https://pluggy.ai) traz o extrato do Inter e as posições da XP várias vezes ao dia;
  - quando o Mac acorda sem internet, ela espera a rede voltar;
  - quando a API demora, tenta de novo;
  - se um banco falha, o outro é salvo mesmo assim.
- **Categorização por regras:**
  - regras por estabelecimento, versionadas;
  - regras por pessoa, privadas;
  - detecção automática de Pix para pessoa física.
  - Com isso, a fatia de gastos sem categoria ("Outros") caiu de 74,5% para menos de 6%.
- **Conciliação entre bancos:** um Pix do Inter para o próprio CPF só conta como aporte quando o valor aparece na conta da XP. O resto é tratado como transferência entre contas suas.
- **Rentabilidade contra o CDI, recalculada:** com o CDI diário da API do Banco Central, o cálculo bate com o portal da XP: **115,99% contra 116,02%** do CDI desde a abertura.
- **Radar B3:** preço, risco (volatilidade e maior queda), proventos e fundamentos das ações, com dados do Yahoo Finance e do Fundamentus. Mostra os números lado a lado, sem recomendação de compra ou venda.
- **Sugestões de categoria com IA local:** um Naive Bayes escrito do zero sugere categorias para o que as regras não reconhecem, e você confirma com um clique. Nenhum dado sai do computador.
- **Rastreabilidade:** cada lançamento aponta para a regra que o classificou, e o painel mostra esse motivo. Mudanças de categoria ficam no histórico do banco.
- **Análise de ações com IA:** um botão roda a skill `/analisar-acao` do Claude Code em segundo plano e devolve um relatório de pesquisa em português.
- **Servidor local seguro:**
  - Python puro, sem dependências;
  - só aceita conexões do próprio computador;
  - CORS restrito a origens locais;
  - checagem de Host contra ataques de DNS rebinding;
  - nomes de arquivo validados contra acesso a outras pastas.

## Arquitetura

As decisões e o porquê de cada uma estão em [ARQUITETURA.md](ARQUITETURA.md).

```mermaid
flowchart LR
  P[Pluggy / Open Finance<br>Inter + XP] --> S[sincronizar_pluggy.py]
  B[Banco Central<br>CDI e IPCA] --> S
  Y[Yahoo Finance<br>Fundamentus] --> R[radar_b3.py]
  S --> D[(dados/<br>privado, fora do Git)]
  R --> D
  D --> G[gerar_painel.py<br>classifica e calcula]
  G --> H[painel/index.html]
  H --> SV[servidor.py<br>127.0.0.1:8765]
  SV -- botão Analisar --> C[Claude Code<br>/analisar-acao]
  F[gerar_demo.py<br>dados fictícios] --> DOCS[docs/index.html<br>GitHub Pages]
```

**Stack:**
- **Python 3**, só biblioteca padrão, com um banco **SQLite** modelado em cinco tabelas.
- **Front-end:** HTML, CSS e JavaScript puros, com gráficos em Chart.js.
- **Agendamento:** launchd (macOS).
- **Dados externos:** APIs da Pluggy, do Banco Central (SGS), do Yahoo Finance, do Fundamentus e da brapi.

**Privacidade como requisito:**
- extrato, nomes de terceiros e chaves ficam em `dados/` e `.env`, os dois no `.gitignore`;
- o repositório só tem código e regras genéricas;
- a demo pública é gerada por `scripts/gerar_demo.py` sem ler nada de `dados/`.

## Estrutura

```
regras_categorias.json      regras por estabelecimento (iFood → Alimentação…)
scripts/gerar_painel.py     classifica o extrato e gera o painel
scripts/base_dados.py       banco SQLite: esquema, migrações e consultas
scripts/importar_extrato.py junta um extrato novo ao histórico
scripts/sincronizar_pluggy.py busca o extrato na Pluggy e gera o painel
scripts/indices_bcb.py       baixa CDI e IPCA do Banco Central
scripts/radar_b3.py          Radar B3: cotações, proventos e fundamentos das suas ações
scripts/servidor.py          abre o painel com os botões (adicionar ação, analisar, sincronizar)
scripts/ligar_painel.sh      deixa o servidor sempre ligado no Mac e cria o app "Painel Financeiro"
scripts/agendar_sincronizacao.sh liga/desliga a sincronização automática no Mac
scripts/sugerir_categorias.py sugere categorias para o que está em Outros (Naive Bayes local)
scripts/gerar_demo.py        gera a demonstração pública (docs/) com dados fictícios
scripts/consultas.py         perguntas prontas sobre as finanças, só de leitura (base do MCP)
scripts/mcp_painel.py        servidor MCP: deixa o Claude consultar o painel
scripts/assistente.py        caixa "Pergunte sobre suas finanças" do painel (Claude Code só com o MCP)
scripts/revisao_mensal.py    agente que escreve sozinho a revisão do mês que passou
tests/                       testes automatizados (pytest)
.claude/skills/analisar-acao skill /analisar-acao TICKER (relatório de pesquisa em português)
painel/base.html            estrutura da página, sem dados
painel/estilo.css           visual e temas claro/escuro
painel/app.js               filtros, gráficos, insights e botões
docs/                       demonstração pública (GitHub Pages)

dados/                      NÃO vai para o GitHub
  financas.db               transações, categorias, regras e histórico de classificação (SQLite)
  regras_pessoais.json      pessoas → categoria, e seus próprios nomes
  xp.json                   posição, evolução mensal e conciliação da XP
  inter_invest.json         posição e evolução mensal dos investimentos do Inter
  transacoes.json           gerado
  patrimonio.json           gerado: patrimônio dia a dia, aportes e CDI (gráfico e MCP)
  patrimonio_diario.json    uma foto por dia do patrimônio de cada banco
painel/index.html           gerado, com seus dados (NÃO vai para o GitHub)
```

## Testes

```bash
python3 -m venv .venv
.venv/bin/pip install pytest ruff
.venv/bin/pytest
.venv/bin/ruff check .
```

São mais de 300 testes, que rodam em cerca de 1 segundo, a cada push, pelo GitHub Actions. Eles cobrem:
- as regras de classificação e a conciliação entre bancos;
- os cálculos contra CDI e IPCA;
- a junção do extrato sem duplicar;
- a sincronização: novas tentativas, falha de um banco, fuso horário;
- a atualização das posições da XP;
- o Radar B3 e as sugestões de categoria;
- a segurança do servidor: origens de fora, acesso a outras pastas, tickers inválidos;
- a garantia de que a demo não contém dados reais.

Os testes nunca acessam a internet nem a pasta `dados/`: um fixture aponta todos os caminhos para uma pasta temporária e bloqueia a rede.

## Atualizar a demonstração

```bash
python3 scripts/gerar_demo.py
```

O script gera `docs/index.html` a partir de uma pessoa fictícia, a "Ana Exemplo", com 24 meses de extrato. O extrato passa pelo mesmo classificador do painel real. CDI, IPCA e cotações são dados públicos, buscados na hora. Faça commit e push, e o GitHub Pages publica sozinho.

## Painel sempre ligado no Mac

```bash
scripts/ligar_painel.sh            # liga uma vez; depois sobe sozinho ao entrar no Mac
scripts/ligar_painel.sh remover    # desliga
```

O script transforma o `servidor.py` num serviço do macOS, como o agendamento da sincronização:
- ele fica rodando em segundo plano em `http://127.0.0.1:8765`, uma porta acessível só deste Mac;
- se cair, volta sozinho;
- o app **Painel Financeiro**, em `~/Applications`, abre o painel no navegador e pode ir para o Dock.

Não precisa de VS Code nem de terminal aberto. O log fica em `dados/servidor.log`.

## Abrir o painel com os botões

```bash
python3 scripts/servidor.py
```

O comando abre `http://127.0.0.1:8765` no navegador. Para parar, use Ctrl+C. Com o servidor rodando, o painel ganha alguns botões:
- **Sincronizar agora**, no topo;
- **Adicionar ação**, **Analisar**, **Último relatório** e **Remover**, no Radar B3;
- a lista de relatórios, que abrem dentro do próprio painel.

O **Analisar** roda `claude -p "/analisar-acao TICKER"` em segundo plano. Leva alguns minutos e usa a sua conta do Claude Code. Durante a análise, o Claude só tem permissão para rodar o `radar_b3.py`, buscar na web e salvar o relatório. O log fica em `dados/relatorios/.log-TICKER.txt`.

O servidor só aceita conexões do próprio computador. Se você prefere o Go Live (Live Server) do VS Code, os botões também aparecem lá, contanto que o `servidor.py` esteja rodando em outro terminal: o painel procura o servidor na porta 8765. Sem o servidor, o painel mostra uma dica de como ligá-lo. Aberto como arquivo, ele funciona igual, só que sem os botões.

## Gerar o painel

```bash
python3 scripts/gerar_painel.py
```

Depois abra `painel/index.html` no navegador.

## Atualização automática (Pluggy / Open Finance)

Os bancos ficam conectados no [Meu Pluggy](https://meu.pluggy.ai), e a API da Pluggy entrega o extrato dos últimos ~12 meses. Crie um `.env` na raiz (já está no `.gitignore`):

```
PLUGGY_CLIENT_ID=...
PLUGGY_CLIENT_SECRET=...
PLUGGY_ITEM_IDS=id-do-inter,id-da-xp
```

Os Item IDs ficam em dashboard.pluggy.ai, em Demo, no menu ⋮ de cada conexão, opção "Copiar Item ID".

```bash
python3 scripts/sincronizar_pluggy.py          # sincroniza agora
scripts/agendar_sincronizacao.sh               # liga a sincronização (8h, 12h, 15h, 18h e 21h)
scripts/agendar_sincronizacao.sh remover       # desliga
```

O histórico antigo continua em `dados/financas.db`; só o período que a Pluggy cobre é substituído, numa transação que não deixa o histórico pela metade e mantém a identidade de cada lançamento. Os investimentos do Inter também vêm da Pluggy, gravados em `dados/inter_invest.json`. Da XP vêm as posições, o saldo, os proventos e os Pix recebidos do Inter (que entram na conciliação de `envios_inter_para_xp`), gravados em `dados/xp.json`. A cada mês o script guarda o patrimônio da XP em `fotos_mensais` e, a partir de novembro de 2026, calcula aportes e rendimento do mês; a rentabilidade acumulada e o % do CDI são recalculados com o CDI e o IPCA da API pública do Banco Central (`scripts/indices_bcb.py`, salvos em `dados/indices.json`). Encadeando os meses do portal da XP, esse cálculo dá 115,99% do CDI desde a abertura, contra 116,02% do portal. O log, com a data e a hora de cada execução, fica em `dados/sincronizacao.log`. A Pluggy busca os bancos uma vez por dia, então uma compra de hoje normalmente aparece no painel no dia seguinte. A sincronização roda várias vezes ao dia para não perder essa atualização. Ela espera a internet voltar se o Mac acabou de acordar, tenta de novo quando a Pluggy demora e salva um banco mesmo se o outro falhar. A autorização do Open Finance vence em até 12 meses e precisa ser renovada no Meu Pluggy.

## Radar B3 e /analisar-acao

O Radar B3 mostra, para as ações da sua carteira na XP e as que você acompanha:
- preço e retorno em 1, 3 e 12 meses comparados ao Ibovespa e ao CDI;
- distância da máxima do ano, volatilidade e maior queda;
- dividend yield de 12 meses;
- P/L, P/VP, ROE, margem e dívida/patrimônio.

Ele é atualizado em cada sincronização. Não é recomendação de compra ou venda.

```bash
python3 scripts/radar_b3.py --adicionar WEGE3 VALE3   # acompanhar
python3 scripts/radar_b3.py --remover WEGE3           # parar de acompanhar
python3 scripts/radar_b3.py                           # atualizar agora
```

As cotações e os proventos vêm do Yahoo Finance. Os indicadores (P/L, P/VP, ROE, margem e dívida líquida) vêm do [Fundamentus](https://www.fundamentus.com.br). Nenhum dos dois precisa de chave. Da [brapi.dev](https://brapi.dev) vêm o setor e a descrição da empresa, com o `BRAPI_TOKEN` no `.env`. O plano grátis dela não libera os indicadores.

Com o Claude Code aberto nesta pasta, `/analisar-acao PETR4` monta um relatório de pesquisa em `dados/relatorios/`, com números, comparação com o setor, notícias, pontos a favor e contra e riscos. Não traz veredito de compra ou venda.

## Perguntar ao Claude sobre as finanças (MCP)

`scripts/mcp_painel.py` é um servidor [MCP](https://modelcontextprotocol.io) que deixa o Claude Code (ou o Claude Desktop) consultar o painel. Ele roda no seu Mac e fala com o Claude pela própria máquina (stdio), sem abrir porta. Todas as ferramentas só leem o que o painel já calculou e devolvem resumos, não o banco inteiro:

| Ferramenta | Responde |
|---|---|
| `resumo_periodo` | entradas, saídas, sobra e investimentos de um período, com o período anterior |
| `gastos_por_categoria` | ranking das categorias com a média dos 12 meses anteriores |
| `buscar_transacoes` | lançamentos por texto, categoria, data, tipo e valor (até 100) |
| `carteira` | posições do Inter e da XP, ganho e divisão por classe |
| `rendimento_patrimonio` | quanto rendeu num período (7d a tudo), sem contar aportes, contra o CDI |
| `saude_dos_dados` | alertas das checagens automáticas |
| `projecao` | quanto tempo até uma meta, ou quanto terá em N meses, com aporte mensal |

```bash
.venv/bin/pip install "mcp>=2.4"
claude mcp add painel-financeiro -- "$PWD/.venv/bin/python" "$PWD/scripts/mcp_painel.py"
```

Para uma ferramenta nova: escreva a função em `scripts/consultas.py` e registre em `scripts/mcp_painel.py` com `@ferramenta`.

### Perguntar pelo próprio painel

Com o servidor do Mac ligado, o topo do painel tem a caixa **Pergunte sobre suas finanças** (no Mac e no celular pelo Tailscale). O `servidor.py` roda o Claude Code em segundo plano (`scripts/assistente.py`) com:
- nenhuma ferramenta própria (`--tools ""`): sem terminal, arquivos ou internet;
- só o MCP do painel (`--strict-mcp-config`, `--allowedTools mcp__painel-financeiro`, `--permission-mode dontAsk`);
- a pergunta pela entrada padrão, até 500 caracteres, uma por vez, e as 3 últimas perguntas e respostas como contexto;
- sessão que não fica salva (`--no-session-persistence`).

Usa o login do Claude Code do Mac (o seu plano), sem chave de API. No artifact e na demonstração a caixa não aparece.

### Revisão mensal (agente)

Na primeira sincronização a partir do dia 2 de cada mês, `scripts/revisao_mensal.py` pede ao Claude a revisão do mês anterior. Diferente da caixa de perguntas, ele recebe um objetivo e um roteiro e encadeia sozinho as consultas do MCP: resumo do mês, categorias contra a média, maiores gastos, rendimento contra o CDI e saúde dos dados.

- A revisão fica em `dados/revisoes/AAAA-MM.md` e aparece em **Revisões mensais**, no card de perguntas.
- O celular recebe "Sua revisão de dezembro está pronta", sem valores; tocar abre a revisão.
- As travas são as mesmas da caixa de perguntas, e a resposta só é salva se vier no formato das 7 seções.
- Se o Claude falhar (limite de uso, sem login), tenta de novo nas próximas sincronizações, até 3 vezes; depois, use o botão "Gerar" no painel.
- Para gerar ou refazer na mão: `python3 scripts/revisao_mensal.py 2026-11`.

## Atualizar à mão

1. Pegue o extrato do período novo no formato `data|titulo|descricao|valor|tipo`.
2. `python3 scripts/importar_extrato.py caminho/do/novo.psv`. Ele substitui tudo a partir da primeira data do arquivo novo, então repetir um período não duplica nada.
3. `python3 scripts/gerar_painel.py`

## Categorias

Com o painel aberto pelo `servidor.py`, a seção **Revisar "Outros"**, na Visão geral, lista os maiores gastos sem categoria, com a sugestão do modelo quando ele tem confiança. Ao salvar, a escolha vira uma regra sua em `dados/regras_pessoais.json`. Para ver as métricas do modelo: `python3 scripts/sugerir_categorias.py`.

- Estabelecimentos: `regras_categorias.json`. A primeira regra que bater vence.
- Pessoas: `dados/regras_pessoais.json`. Em `destinos` ficam os Pix enviados (amigos, família, faxina…) e em `origens`, os recebidos (ex.: família). Essas regras têm prioridade.
- Pix para pessoas físicas que nenhuma regra reconhece vão para **Pix para pessoas**. O resto que nada reconhece vai para **Outros**. Aplicações e resgates contam como investimento, e Pix entre contas suas não conta como gasto.
