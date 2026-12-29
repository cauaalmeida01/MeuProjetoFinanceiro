"""Saúde dos dados: checagens que avisam quando um número do painel pode estar errado.

Roda dentro de gerar_painel.py, a cada sincronização. O resultado vai para dados/saude.json,
para o card "Saúde dos dados" no topo do painel e, se o alerta for novo, para o celular (notificar_push.py).

Como criar uma checagem nova
----------------------------
Escreva uma função que recebe o `Contexto` e devolve uma lista de `Alerta`, e decore com
@checagem("id-curto", "Nome para pessoas"). Só isso: ela entra no card, no push e na contagem.

    @checagem("exemplo", "Explica o que confere")
    def _exemplo(ctx):
        if algo_estranho(ctx):
            return [Alerta("exemplo", "chave", "atencao", "Título curto", "Explicação com valores")]
        return []

Regras:
- `chave` identifica o alerta: a mesma chave em duas sincronizações é o mesmo alerta (não notifica de novo).
- `titulo` vai para a notificação, que aparece na tela bloqueada: sem valores em R$.
- `detalhe` fica só no painel e pode ter valores.
- Uma checagem que quebrar vira um alerta "A checagem X falhou", sem derrubar as outras.
"""
import json
import statistics
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta

NIVEIS = ("erro", "atencao")  # erro: número certamente errado; atencao: pode estar errado
JANELA_QUEDA = 7  # dias olhados para trás na checagem de queda do patrimônio
QUEDA_MAXIMA = 0.10
DIAS_COMPRA = 2  # dias que uma compra pode ficar sem virar posição antes de avisar
# gasto fora do padrão: calibrado no histórico real (dez/2026) para dar ~1 aviso a cada 2 meses
OUTLIER_DIAS = 7          # olha as saídas da última semana
OUTLIER_DESVIOS = 6       # acima de mediana + 6 desvios robustos (MAD × 1,4826) da categoria
OUTLIER_VEZES = 4         # e acima de 4× a mediana da categoria
OUTLIER_PISO = 150.0      # e acima deste valor (gasto pequeno nunca alerta)
OUTLIER_MINIMO = 8        # categorias com menos saídas que isso no último ano ficam de fora


@dataclass(frozen=True)
class Alerta:
    checagem: str
    chave: str
    nivel: str
    titulo: str
    detalhe: str

    @property
    def id(self):
        return f"{self.checagem}:{self.chave}"


@dataclass
class Contexto:
    """Tudo que as checagens podem olhar. Campos ausentes ficam None: a checagem decide o que fazer."""
    agora: datetime
    xp: dict | None = None             # dados/xp.json
    inter_inv: dict | None = None      # dados/inter_invest.json
    pluggy: dict | None = None         # dados/pluggy_investimentos.json
    indices: dict | None = None        # dados/indices.json
    mercado: dict | None = None        # dados/mercado.json
    caixa: dict | None = None          # o mesmo CAIXA do painel
    fluxo_inter: list = field(default_factory=list)  # [(data, valor)]: + aplicação, − resgate no Inter
    historico: list = field(default_factory=list)    # [{"em", "inter", "xp"}] das gerações anteriores
    transacoes: list = field(default_factory=list)   # as do painel: [data, descrição, categoria, tipo, valor, ...]

    @property
    def hoje(self):
        return self.agora.date()


CHECAGENS = []  # [(id, nome, função)], na ordem em que foram declaradas


def checagem(id_, nome):
    def registrar(funcao):
        CHECAGENS.append((id_, nome, funcao))
        return funcao
    return registrar


def rodar(ctx):
    alertas = []
    for id_, nome, funcao in CHECAGENS:
        try:
            alertas += funcao(ctx)
        except Exception as e:  # uma checagem com defeito não pode esconder as outras
            alertas.append(Alerta(id_, "falhou", "atencao", f"A checagem “{nome}” falhou", f"{type(e).__name__}: {e}"))
    return sorted(alertas, key=lambda a: (NIVEIS.index(a.nivel), a.checagem, a.chave))


def dmy(iso):
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def reais(v):
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def dias_desde(iso, hoje):
    return (hoje - date.fromisoformat(iso[:10])).days


# ---------------------------------------------------------------- checagens

@checagem("aplicacao-sumiu", "Aplicação que sumiu do Open Finance sem resgate")
def _aplicacao_sumiu(ctx):
    """Um alerta só, mesmo que várias somam juntas: costuma ser uma falha só da XP."""
    sumidas = [p for p in (ctx.xp or {}).get("posicoes", []) if p.get("sem_atualizacao")]
    if not sumidas:
        return []
    nomes = ", ".join(p["ativo"] for p in sumidas)
    desde = min(p["sem_atualizacao"] for p in sumidas)
    titulo = f"A XP parou de informar {sumidas[0]['ativo']}" if len(sumidas) == 1 else f"A XP parou de informar {len(sumidas)} aplicações"
    return [Alerta("aplicacao-sumiu", "xp", "atencao", titulo,
                   f"{nomes} sumiram da Pluggy (marcadas como resgatadas, com valor zero) sem o dinheiro voltar para a conta. "
                   f"O painel mantém o último valor de cada uma, de {dmy(desde)}, somando "
                   f"{reais(sum(p['valor'] for p in sumidas))}. Se você não vendeu, é falha do Open Finance e costuma voltar sozinha."
                   if len(sumidas) > 1 else
                   f"Sumiu da Pluggy sem o dinheiro voltar para a conta. O painel mantém o valor de "
                   f"{dmy(desde)} ({reais(sumidas[0]['valor'])}). Se você não resgatou, é falha do Open Finance.")]


@checagem("compra-em-processamento", "Compra que não virou posição")
def _compra_em_processamento(ctx):
    """Normal levar um dia útil; avisa só depois de DIAS_COMPRA dias."""
    return [Alerta("compra-em-processamento", p["em_processamento"] + "|" + str(p["valor"]), "atencao",
                   f"Compra de {dmy(p['em_processamento'])} ainda não aparece na XP",
                   f"{reais(p['valor'])} saíram da conta da XP para {p['classe']} e o título ainda não veio pelo Open Finance. "
                   "O painel conta pelo valor pago até ele aparecer. Confira no app da XP se a compra foi concluída.")
            for p in (ctx.xp or {}).get("posicoes", [])
            if p.get("em_processamento") and dias_desde(p["em_processamento"], ctx.hoje) > DIAS_COMPRA]


@checagem("queda-patrimonio", "Queda do patrimônio sem resgate")
def _queda_patrimonio(ctx):
    """Compara com cada foto dos últimos dias, já somando o que entrou e saiu de propósito desde ela."""
    atual = {"inter": (ctx.inter_inv or {}).get("total"), "xp": (ctx.xp or {}).get("patrimonio")}
    xp = ctx.xp or {}
    fluxos = {"inter": ctx.fluxo_inter,
              "xp": [(d, v) for d, v in xp.get("envios_inter_para_xp", [])] + [(d, -v) for d, v in xp.get("retornos_xp_para_inter", [])]}
    limite = (ctx.hoje - timedelta(days=JANELA_QUEDA)).isoformat()
    alertas = []
    for banco, nome in (("inter", "Inter"), ("xp", "XP")):
        if not atual[banco]:
            continue
        esperados = [(f["em"], f[banco] + sum(v for d, v in fluxos[banco] if f["em"][:10] < d <= ctx.hoje.isoformat()))
                     for f in ctx.historico if f["em"][:10] >= limite and f.get(banco)]
        if not esperados:
            continue
        quando, esperado = max(esperados, key=lambda e: e[1])
        if atual[banco] < esperado * (1 - QUEDA_MAXIMA):
            alertas.append(Alerta("queda-patrimonio", banco, "erro", f"Patrimônio da {nome} caiu mais de {QUEDA_MAXIMA:.0%}",
                                  f"Era de se esperar {reais(esperado)} (foto de {dmy(quando)} mais aportes e resgates) e veio "
                                  f"{reais(atual[banco])}. Sem resgate que explique, deve ser dado faltando no Open Finance."))
    return alertas


@checagem("valor-repetido", "Dois títulos com exatamente o mesmo valor")
def _valor_repetido(ctx):
    vistos = {}
    for p in (ctx.xp or {}).get("posicoes", []):
        if p.get("classe") in ("Tesouro Direto", "Renda Fixa") and p.get("valor") and not p.get("em_processamento"):
            vistos.setdefault(round(p["valor"], 2), []).append(p["ativo"])
    return [Alerta("valor-repetido", " = ".join(sorted(nomes)), "atencao", "Dois títulos da XP vieram com o mesmo valor",
                   f"{' e '.join(sorted(nomes))} valem exatamente {reais(v)}. Títulos diferentes quase nunca coincidem: "
                   "provavelmente a XP copiou o valor de um no outro.")
            for v, nomes in vistos.items() if len(nomes) > 1]


@checagem("banco-atrasado", "Banco sem atualizar no Open Finance")
def _banco_atrasado(ctx):
    alertas = []
    for banco, item in ((ctx.pluggy or {}).get("itens") or {}).items():
        nome = {"inter": "Inter", "xp": "XP"}.get(banco, banco)
        if item.get("status") not in (None, "UPDATED"):
            alertas.append(Alerta("banco-atrasado", banco, "erro", f"Conexão com o {nome} com problema",
                                  f"A Pluggy informa “{item['status']}”. Pode ser preciso reconectar o banco no Meu Pluggy."))
        elif item.get("atualizado") and dias_desde(item["atualizado"], ctx.hoje) > 2:
            alertas.append(Alerta("banco-atrasado", banco, "atencao", f"O {nome} não atualiza há {dias_desde(item['atualizado'], ctx.hoje)} dias",
                                  f"Última atualização da Pluggy em {dmy(item['atualizado'])}. Saldos e posições podem estar velhos."))
    return alertas


@checagem("sincronizacao-parada", "Sincronização automática parada")
def _sincronizacao_parada(ctx):
    em = (ctx.pluggy or {}).get("sincronizado_em")
    if em and (ctx.agora - datetime.fromisoformat(em)).total_seconds() > 36 * 3600:
        return [Alerta("sincronizacao-parada", "pluggy", "erro", "A sincronização automática parou",
                       f"A última foi em {dmy(em)} às {em[11:16]}. Confira se o Mac ficou desligado ou se o agendamento falhou "
                       "(dados/sincronizacao.log).")]
    return []


@checagem("indices-atrasados", "CDI do Banco Central atrasado")
def _indices_atrasados(ctx):
    cdi = (ctx.indices or {}).get("cdi") or {}
    if cdi and dias_desde(max(cdi), ctx.hoje) > 5:
        return [Alerta("indices-atrasados", "cdi", "atencao", "CDI sem atualizar há alguns dias",
                       f"O último CDI salvo é de {dmy(max(cdi))}: a API do Banco Central não está respondendo. "
                       "Comparações com o CDI ficam um pouco desatualizadas.")]
    return []


@checagem("cotacao-cripto", "Cotação do bitcoin atrasada")
def _cotacao_cripto(ctx):
    serie = (ctx.mercado or {}).get("bitcoin") or []
    if serie and dias_desde(serie[-1][0], ctx.hoje) > 2:
        return [Alerta("cotacao-cripto", "bitcoin", "atencao", "Cotação do bitcoin desatualizada",
                       f"A última cotação da CoinGecko é de {dmy(serie[-1][0])}; o valor da cripto no painel está parado.")]
    return []


@checagem("extrato-saldo", "Extrato do Inter batendo com o saldo")
def _extrato_saldo(ctx):
    c = ctx.caixa or {}
    if c.get("inter") is None or not c.get("saldo_mes"):
        return []
    calculado = c["saldo_mes"][max(c["saldo_mes"])]
    if abs(calculado - c["inter"]) >= 0.01:
        return [Alerta("extrato-saldo", "inter", "atencao", "Extrato do Inter não bate com o saldo",
                       f"A soma do extrato dá {reais(calculado)} e o banco informa {reais(c['inter'])} "
                       f"(diferença de {reais(c['inter'] - calculado)}). Faltam lançamentos que o Open Finance ainda não mandou.")]
    return []


@checagem("gasto-fora-do-padrao", "Saída muito acima do normal da categoria")
def _gasto_fora_do_padrao(ctx):
    """Z-score robusto: compara cada saída da semana com as da mesma categoria nos 12 meses anteriores.

    Mediana e MAD (desvio absoluto mediano) não se deixam levar por um ou dois gastos enormes do passado,
    como a média e o desvio-padrão se deixariam.
    """
    saidas = [t for t in ctx.transacoes if t[3] == "saida" and t[2] != "Investimentos"]
    inicio = (ctx.hoje - timedelta(days=OUTLIER_DIAS)).isoformat()
    alertas = []
    for t in (t for t in saidas if t[0] >= inicio):
        ano_antes = (date.fromisoformat(t[0]) - timedelta(days=365)).isoformat()
        hist = [x[4] for x in saidas if x[2] == t[2] and ano_antes <= x[0] < t[0]]
        if len(hist) < OUTLIER_MINIMO:
            continue
        mediana = statistics.median(hist)
        mad = statistics.median(abs(v - mediana) for v in hist) * 1.4826
        limite = max(mediana + OUTLIER_DESVIOS * mad, OUTLIER_VEZES * mediana, OUTLIER_PISO)
        if t[4] > limite:
            alertas.append(Alerta("gasto-fora-do-padrao", f"{t[0]}|{t[1]}|{t[4]:.2f}", "atencao", f"Gasto fora do padrão em {t[2]}",
                                  f"{t[1]} em {dmy(t[0])}: {reais(t[4])}. O normal em {t[2]} é perto de {reais(mediana)} "
                                  f"(mediana de {len(hist)} saídas nos 12 meses anteriores). Se foi você, é só um aviso."))
    return alertas


# ---------------------------------------------------------------- estado

def atualizar_historico(historico, agora, inter, xp, dias=30):
    """Guarda uma foto do patrimônio por geração (só quando muda), apagando as de mais de `dias`."""
    limite = (agora - timedelta(days=dias)).isoformat()
    fotos = [f for f in historico if f["em"] >= limite]
    if (inter or xp) and (not fotos or (fotos[-1].get("inter"), fotos[-1].get("xp")) != (inter, xp)):
        fotos.append({"em": agora.isoformat(timespec="seconds"), "inter": inter, "xp": xp})
    return fotos


def resultado(alertas, anterior, agora):
    """O que vai para dados/saude.json e para o painel. "desde" é a primeira vez que o alerta apareceu."""
    desde = {a["id"]: a["desde"] for a in (anterior or {}).get("alertas", [])}
    return {"gerado_em": agora.isoformat(timespec="seconds"), "checagens": [nome for _, nome, _ in CHECAGENS],
            "alertas": [{**asdict(a), "id": a.id, "desde": desde.get(a.id, agora.isoformat(timespec="seconds"))} for a in alertas]}


def ler(caminho, padrao=None):
    return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else padrao
