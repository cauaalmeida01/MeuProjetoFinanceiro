"""Agente de revisão mensal: o Claude lê o mês fechado pelas ferramentas do MCP do painel e escreve a revisão.

Diferente da caixa de perguntas (um chat), aqui o Claude recebe um objetivo e um roteiro e encadeia
sozinho as consultas: resumo do mês, categorias, maiores gastos, rendimento, saúde dos dados.
Roda com as mesmas travas de scripts/assistente.py: sem ferramentas próprias, só o MCP de leitura.

Uso:
  python3 scripts/revisao_mensal.py              gera a revisão do mês passado (se ainda não existe)
  python3 scripts/revisao_mensal.py 2026-11      gera (ou refaz) a revisão de um mês fechado
A sincronização chama `automatica()`: a partir do dia 2, gera a do mês anterior uma vez e avisa o celular.
"""
import json
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistente  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
REVISOES = RAIZ / "dados" / "revisoes"
TENTATIVAS = REVISOES / ".tentativas.json"
MES = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
DIA_MINIMO = 2  # espera o dia 2 para os lançamentos do último dia do mês chegarem pela Pluggy
MAX_TENTATIVAS = 3  # se o Claude falhar (limite de uso, sem login), tenta nas próximas sincronizações e desiste
TEMPO_MAXIMO = 600
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro"]
SECOES = ["Resumo", "O mês em números", "Gastos fora do padrão", "Lançamentos para conferir", "Investimentos",
          "Qualidade dos dados", "Para o próximo mês"]

INSTRUCOES = """Você é o agente de revisão mensal das finanças pessoais do usuário e escreve em português do Brasil.
Antes de escrever, colete os dados com as ferramentas, nesta ordem:
1. resumo_periodo(mes) para entradas, saídas, sobra, investimentos e o mês anterior;
2. gastos_por_categoria(mes, limite=12) para as categorias e a média mensal de cada uma;
3. buscar_transacoes(inicio, fim, tipo="saida", valor_min=...) para os maiores gastos do mês e para entender
   cada categoria que ficou bem acima da média (procure divisões de conta devolvidas por Pix, que aparecem como entradas);
4. rendimento_patrimonio(periodo=mes) para o rendimento da carteira no mês e a comparação com o CDI;
5. saude_dos_dados() para os alertas que afetam a confiança dos números.
Escreva em Markdown, sem título principal (o painel já mostra o mês), com exatamente estas seções:
## Resumo: 3 ou 4 frases com o que mais importa no mês.
## O mês em números: tabela com Entradas, Saídas, Sobra, % guardado e Investido (líquido), no mês e no mês anterior.
## Gastos fora do padrão: categorias bem acima da média, com o que explica cada uma.
## Lançamentos para conferir: gastos grandes ou estranhos, possíveis duplicidades, contas divididas.
## Investimentos: rendimento do mês em R$ e %, comparado ao CDI, e os aportes.
## Qualidade dos dados: os alertas que mexem nos números, ou "Sem alertas".
## Para o próximo mês: 2 ou 3 observações práticas, presas aos números deste mês.
Seja objetivo: umas 450 palavras no total. Seção sem nada relevante leva uma linha dizendo isso.
""" + assistente.REGRAS


def nome_mes(mes):
    ano, m = mes.split("-")
    return f"{MESES[int(m) - 1]} de {ano}"


def mes_anterior(hoje):
    return f"{hoje.year - 1}-12" if hoje.month == 1 else f"{hoje.year}-{hoje.month - 1:02d}"


def arquivo(mes):
    return REVISOES / f"{mes}.md"


def listar():
    """Revisões já geradas, da mais nova para a mais antiga."""
    if not REVISOES.exists():
        return []
    itens = [{"mes": p.stem, "titulo": nome_mes(p.stem).capitalize(),
              "gerada_em": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes")}
             for p in REVISOES.glob("*.md") if MES.match(p.stem)]
    return sorted(itens, key=lambda i: i["mes"], reverse=True)


def ler(mes):
    if not MES.match(mes or "") or not arquivo(mes).exists():
        return None
    return arquivo(mes).read_text(encoding="utf-8")


def validar_mes(mes, hoje=None):
    """Só meses fechados: a revisão de um mês pela metade sairia errada."""
    hoje = hoje or date.today()
    if not MES.match(str(mes or "")):
        raise ValueError("Use o mês no formato AAAA-MM.")
    if mes > mes_anterior(hoje):
        raise ValueError("Só dá para revisar um mês que já terminou.")
    return mes


def limpar(texto):
    """Confere se o Claude seguiu o formato e tira um título principal, se ele tiver posto."""
    texto = re.sub(r"^\s*#\s[^\n]*\n+", "", texto.strip())
    faltando = [s for s in SECOES if f"## {s}" not in texto]
    if len(faltando) > 2:
        raise RuntimeError(f"a revisão veio fora do formato (faltou: {', '.join(faltando)})")
    return texto + "\n"


def gerar(mes, ao_avancar=lambda etapa: None, hoje=None):
    """Roda o agente para um mês fechado e grava dados/revisoes/AAAA-MM.md. Devolve o mês."""
    validar_mes(mes, hoje)
    pedido = (f"Escreva a revisão mensal de {nome_mes(mes)} (mes=\"{mes}\", de {mes}-01 até o último dia do mês). "
              "Siga o roteiro das instruções.")
    texto = limpar(assistente.perguntar(pedido, ao_avancar=ao_avancar, instrucoes=INSTRUCOES, tempo=TEMPO_MAXIMO))
    REVISOES.mkdir(parents=True, exist_ok=True)
    temporario = arquivo(mes).with_suffix(".tmp")
    temporario.write_text(texto, encoding="utf-8")
    temporario.replace(arquivo(mes))
    return mes


def pendente(hoje=None):
    """O mês que a sincronização deve revisar agora, ou None."""
    hoje = hoje or date.today()
    mes = mes_anterior(hoje)
    if hoje.day < DIA_MINIMO or arquivo(mes).exists():
        return None
    tentativas = json.loads(TENTATIVAS.read_text(encoding="utf-8")) if TENTATIVAS.exists() else {}
    return None if tentativas.get(mes, 0) >= MAX_TENTATIVAS else mes


def anotar_falha(mes):
    tentativas = json.loads(TENTATIVAS.read_text(encoding="utf-8")) if TENTATIVAS.exists() else {}
    tentativas[mes] = tentativas.get(mes, 0) + 1
    REVISOES.mkdir(parents=True, exist_ok=True)
    TENTATIVAS.write_text(json.dumps(tentativas), encoding="utf-8")
    return tentativas[mes]


def avisar_celular(mes):
    """Push sem valores: só diz que a revisão está pronta (scripts/notificar_push.py, Python do .venv)."""
    python = RAIZ / ".venv" / "bin" / "python"
    if python.exists():
        subprocess.run([str(python), str(RAIZ / "scripts" / "notificar_push.py"), "revisao", mes],
                       cwd=RAIZ, capture_output=True, text=True, timeout=120)


def automatica(hoje=None):
    """Chamada no fim da sincronização. Nunca levanta erro: a revisão não pode derrubar a sincronização."""
    mes = pendente(hoje)
    if not mes:
        return
    print(f"Revisão mensal: o Claude está escrevendo a de {nome_mes(mes)}…")
    try:
        gerar(mes, hoje=hoje)
    except Exception as e:
        n = anotar_falha(mes)
        print(f"Atenção: a revisão de {nome_mes(mes)} falhou ({str(e)[-200:]}); tentativa {n} de {MAX_TENTATIVAS}")
        return
    print(f"Revisão de {nome_mes(mes)} pronta em dados/revisoes/{mes}.md")
    try:
        avisar_celular(mes)
    except Exception as e:
        print(f"Atenção: não deu para avisar o celular da revisão ({e})")


def main(args):
    mes = args[0] if args else mes_anterior(date.today())
    if not args and arquivo(mes).exists():
        print(f"A revisão de {nome_mes(mes)} já existe: dados/revisoes/{mes}.md (passe o mês para refazer).")
        return
    try:
        validar_mes(mes)
    except ValueError as e:
        sys.exit(str(e))
    print(f"Gerando a revisão de {nome_mes(mes)}…")
    gerar(mes, ao_avancar=lambda etapa: print(f"  {etapa}"))
    print(f"Pronta: dados/revisoes/{mes}.md")


if __name__ == "__main__":
    main(sys.argv[1:])
