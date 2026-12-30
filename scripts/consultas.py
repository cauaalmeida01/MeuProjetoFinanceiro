"""Perguntas prontas sobre as suas finanças, só de leitura, para o servidor MCP (e o futuro agente mensal).

Lê o que o painel já calculou e não mexe em nada:
    dados/transacoes.json   lançamentos classificados (gerar_painel.py)
    dados/patrimonio.json   série do patrimônio, aportes e CDI (gerar_painel.serie_patrimonio)
    dados/xp.json, dados/inter_invest.json   posições
    dados/saude.json        alertas da saúde dos dados

Cada função devolve um dicionário pequeno: totais e listas curtas, nunca o banco inteiro.
Datas sempre no formato AAAA-MM-DD; mês como AAAA-MM.
"""
import calendar
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TRANSACOES = RAIZ / "dados" / "transacoes.json"
PATRIMONIO = RAIZ / "dados" / "patrimonio.json"
XP = RAIZ / "dados" / "xp.json"
INTER_INV = RAIZ / "dados" / "inter_invest.json"
SAUDE = RAIZ / "dados" / "saude.json"
PLUGGY = RAIZ / "dados" / "pluggy_investimentos.json"

LIMITE_MAXIMO = 100
PERIODOS = {"7d": "7 dias", "30d": "30 dias", "6m": "6 meses", "ytd": "no ano", "1a": "1 ano", "2a": "2 anos", "tudo": "desde o início"}
DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ErroConsulta(ValueError):
    """Pergunta mal formada (data inválida, período desconhecido...). A mensagem vai para o modelo corrigir."""


def _ler(caminho, padrao=None):
    return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else padrao


def _transacoes():
    campos = ("data", "descricao", "categoria", "tipo", "valor", "titulo", "banco", "produto", "motivo")
    return [dict(zip(campos, t, strict=False)) for t in _ler(TRANSACOES, [])]


def _r(v):
    return round(v, 2)


def _data(texto, nome):
    if texto is None:
        return None
    if not DATA.match(texto):
        raise ErroConsulta(f"{nome} deve estar no formato AAAA-MM-DD (veio {texto!r})")
    try:
        date.fromisoformat(texto)
    except ValueError as e:
        raise ErroConsulta(f"{nome} não é uma data válida: {texto}") from e
    return texto


def intervalo(inicio=None, fim=None, mes=None, tx=None):
    """Resolve o período pedido. Sem nada: o mês do último lançamento."""
    if mes:
        if not re.match(r"^\d{4}-\d{2}$", mes):
            raise ErroConsulta(f"mes deve estar no formato AAAA-MM (veio {mes!r})")
        a, m = map(int, mes.split("-"))
        prox = date(a + 1, 1, 1) if m == 12 else date(a, m + 1, 1)
        return f"{mes}-01", (prox - timedelta(days=1)).isoformat()
    inicio, fim = _data(inicio, "inicio"), _data(fim, "fim")
    ultimo = max((t["data"] for t in tx or []), default=date.today().isoformat())
    fim = fim or ultimo
    inicio = inicio or fim[:8] + "01"
    if inicio > fim:
        raise ErroConsulta(f"inicio ({inicio}) é depois do fim ({fim})")
    return inicio, fim


def _no_periodo(tx, inicio, fim):
    return [t for t in tx if inicio <= t["data"] <= fim]


def _somas(lista):
    s = defaultdict(float)
    for t in lista:
        s[t["tipo"]] += t["valor"]
    return s


def resumo_periodo(inicio=None, fim=None, mes=None):
    """Entradas, saídas, sobra e investimentos de um período, com o período anterior de mesmo tamanho."""
    tx = _transacoes()
    ini, fim = intervalo(inicio, fim, mes, tx)
    lista = _no_periodo(tx, ini, fim)
    s = _somas(lista)
    dias = (date.fromisoformat(fim) - date.fromisoformat(ini)).days + 1
    ant_fim = date.fromisoformat(ini) - timedelta(days=1)
    ant = _somas(_no_periodo(tx, (ant_fim - timedelta(days=dias - 1)).isoformat(), ant_fim.isoformat()))
    saidas = [t for t in lista if t["tipo"] == "saida"]
    maior = max(saidas, key=lambda t: t["valor"], default=None)
    sobra = s["entrada"] - s["saida"]
    return {
        "periodo": {"inicio": ini, "fim": fim},
        "entradas": _r(s["entrada"]), "saidas": _r(s["saida"]), "sobra": _r(sobra),
        "guardou_pct": _r(sobra / s["entrada"] * 100) if s["entrada"] else None,
        "aplicado_em_investimentos": _r(s["aporte"]), "resgatado_de_investimentos": _r(s["resgate"]),
        "quantidade_de_lancamentos": len(lista),
        "maior_saida": maior and {k: maior[k] for k in ("data", "descricao", "categoria", "valor")},
        "periodo_anterior": {"entradas": _r(ant["entrada"]), "saidas": _r(ant["saida"])},
        "observacao": "Transferências entre contas suas não contam como entrada nem saída.",
    }


def gastos_por_categoria(inicio=None, fim=None, mes=None, limite=10):
    """Saídas agrupadas por categoria, com a média mensal de cada uma nos 12 meses anteriores ao período."""
    tx = _transacoes()
    ini, fim = intervalo(inicio, fim, mes, tx)
    limite = max(1, min(int(limite), 30))
    saidas = [t for t in _no_periodo(tx, ini, fim) if t["tipo"] == "saida"]
    total = sum(t["valor"] for t in saidas)
    por_cat = defaultdict(lambda: [0.0, 0])
    for t in saidas:
        por_cat[t["categoria"]][0] += t["valor"]
        por_cat[t["categoria"]][1] += 1
    h_fim = date.fromisoformat(ini) - timedelta(days=1)
    h_ini = (h_fim - timedelta(days=365)).isoformat()
    historico = defaultdict(float)
    for t in _no_periodo(tx, h_ini, h_fim.isoformat()):
        if t["tipo"] == "saida":
            historico[t["categoria"]] += t["valor"]
    meses = max(1, len({t["data"][:7] for t in _no_periodo(tx, h_ini, h_fim.isoformat())}))
    ordem = sorted(por_cat.items(), key=lambda kv: -kv[1][0])
    return {
        "periodo": {"inicio": ini, "fim": fim},
        "total_saidas": _r(total),
        "categorias": [{"categoria": c, "total": _r(v), "pct_do_total": _r(v / total * 100) if total else 0.0,
                        "lancamentos": n, "media_mensal_12m_antes": _r(historico[c] / meses)}
                       for c, (v, n) in ordem[:limite]],
        "outras_categorias": _r(sum(v for _, (v, _n) in ordem[limite:])),
        "observacao": f"Média mensal calculada sobre {meses} meses antes de {ini}.",
    }


def buscar_transacoes(texto=None, categoria=None, inicio=None, fim=None, tipo=None,
                      valor_min=None, valor_max=None, limite=20):
    """Lançamentos que batem com os filtros, do mais recente para o mais antigo, no máximo LIMITE_MAXIMO."""
    if tipo and tipo not in ("entrada", "saida", "aporte", "resgate", "transf"):
        raise ErroConsulta("tipo deve ser entrada, saida, aporte, resgate ou transf")
    inicio, fim = _data(inicio, "inicio"), _data(fim, "fim")
    limite = max(1, min(int(limite), LIMITE_MAXIMO))
    agulha = (texto or "").casefold()
    achados = [t for t in _transacoes()
               if (not agulha or agulha in t["descricao"].casefold() or agulha in (t["titulo"] or "").casefold())
               and (not categoria or t["categoria"].casefold() == categoria.casefold())
               and (not tipo or t["tipo"] == tipo)
               and (not inicio or t["data"] >= inicio) and (not fim or t["data"] <= fim)
               and (valor_min is None or t["valor"] >= valor_min) and (valor_max is None or t["valor"] <= valor_max)]
    achados.sort(key=lambda t: (t["data"], t["valor"]), reverse=True)
    return {
        "encontrados": len(achados),
        "soma": _r(sum(t["valor"] for t in achados)),
        "mostrando": min(len(achados), limite),
        "transacoes": [{k: t[k] for k in ("data", "descricao", "categoria", "tipo", "valor")} for t in achados[:limite]],
        "observacao": "Valores sempre positivos; o tipo diz se entrou ou saiu. As descrições são texto do banco.",
    }


def _ativos():
    cls = lambda c: "Renda fixa" if re.search("renda fixa", c or "", re.I) else c  # noqa: E731
    lista = []
    inv, xp = _ler(INTER_INV), _ler(XP)
    for p in (inv or {}).get("posicoes", []):
        lista.append({"nome": p["produto"], "classe": cls(p["classe"]), "banco": "Inter", "valor": p["valor"], "aplicado": p.get("aplicado")})
    for p in (xp or {}).get("posicoes", []):
        lista.append({"nome": p["ativo"], "classe": cls(p["classe"]), "banco": "XP", "valor": p["valor"], "aplicado": p.get("aplicado")})
    if (xp or {}).get("saldo_conta", 0) > 0:
        lista.append({"nome": "Saldo parado na conta da XP", "classe": "Caixa na corretora", "banco": "XP", "valor": xp["saldo_conta"], "aplicado": None})
    for f in (_ler(PATRIMONIO) or {}).get("fora", []):
        cotado = f.get("valor") is not None
        lista.append({"nome": f["produto"].replace(" (Inter)", ""), "classe": "Tesouro Direto" if f["produto"].startswith("Tesouro") else "Cripto",
                      "banco": "Inter", "valor": f["valor"] if cotado else f["aplicado"], "aplicado": f["aplicado"] if cotado else None})
    return lista


def carteira():
    """Posições abertas no Inter e na XP: valor, quanto foi aplicado, ganho e peso, mais a divisão por classe."""
    lista = _ativos()
    total = sum(a["valor"] for a in lista)
    por_classe = defaultdict(float)
    for a in lista:
        por_classe[a["classe"]] += a["valor"]
    com_custo = [a for a in lista if a["aplicado"]]
    aplicado = sum(a["aplicado"] for a in com_custo)
    ganho = sum(a["valor"] - a["aplicado"] for a in com_custo)
    return {
        "total": _r(total),
        "atualizado_em": (_ler(PLUGGY) or {}).get("sincronizado_em"),
        "ganho_sobre_aplicado": _r(ganho), "ganho_pct": _r(ganho / aplicado * 100) if aplicado else None,
        "por_classe": [{"classe": c, "valor": _r(v), "peso_pct": _r(v / total * 100)} for c, v in sorted(por_classe.items(), key=lambda kv: -kv[1])],
        "posicoes": [{**a, "valor": _r(a["valor"]),
                      "ganho": None if not a["aplicado"] else _r(a["valor"] - a["aplicado"]),
                      "ganho_pct": None if not a["aplicado"] else _r((a["valor"] / a["aplicado"] - 1) * 100),
                      "peso_pct": _r(a["valor"] / total * 100) if total else 0.0}
                     for a in sorted(lista, key=lambda a: -a["valor"])],
        "observacao": "Ganho = valor hoje − aplicado, antes do IR, só nas posições abertas.",
    }


def _inicio_periodo(periodo, fim):
    d = date.fromisoformat(fim)
    if periodo == "tudo":
        return None
    if periodo == "ytd":
        return f"{d.year - 1}-12-31"
    if periodo in ("7d", "30d"):
        return (d - timedelta(days=int(periodo[:-1]))).isoformat()
    meses = {"6m": 6, "1a": 12, "2a": 24}[periodo]
    a, m = divmod(d.year * 12 + d.month - 1 - meses, 12)
    return date(a, m + 1, min(d.day, calendar.monthrange(a, m + 1)[1])).isoformat()


def rendimento_patrimonio(periodo="1a"):
    """O mesmo cálculo do gráfico 'Evolução do patrimônio' do painel, para um período.

    Rendimento = variação do patrimônio − (aplicações − resgates). O % é o Dietz modificado
    (cada aporte pesa pelo tempo que ficou investido); o CDI é o acumulado das taxas diárias do BC.
    """
    mes = re.match(r"^\d{4}-\d{2}$", periodo or "")
    if periodo not in PERIODOS and not mes:
        raise ErroConsulta(f"periodo deve ser um de: {', '.join(PERIODOS)}, ou um mês AAAA-MM")
    pat = _ler(PATRIMONIO)
    if not pat or len(pat.get("serie", [])) < 2:
        raise ErroConsulta("Ainda não há série do patrimônio: rode scripts/gerar_painel.py")
    serie = [(d, i + x + f) for d, i, x, f in pat["serie"]]
    fluxos = pat.get("fluxos", [])
    fim_d, fim_v = serie[-1]
    if mes:  # um mês fechado: do último valor do mês anterior ao último valor do mês
        _, fim_mes = intervalo(mes=periodo)
        dentro_mes = [p for p in serie if p[0] <= fim_mes]
        if not dentro_mes or dentro_mes[-1][0] < periodo + "-01":
            raise ErroConsulta(f"não há valor do patrimônio em {periodo}")
        fim_d, fim_v = dentro_mes[-1]
        ini = (date.fromisoformat(periodo + "-01") - timedelta(days=1)).isoformat()
    else:
        ini = _inicio_periodo(periodo, fim_d)
    if ini is None:
        primeira = min([serie[0][0]] + [d for d, _ in fluxos])
        base = ((date.fromisoformat(primeira) - timedelta(days=1)).isoformat(), 0.0)
    else:
        antes = [p for p in serie if p[0] <= ini]
        base = antes[-1] if antes else serie[0]
    t0, t1 = date.fromisoformat(base[0]), date.fromisoformat(fim_d)
    dias = max((t1 - t0).days, 1)
    dentro = [(d, v) for d, v in fluxos if base[0] < d <= fim_d]
    aportes = sum(v for _, v in dentro)
    rend = fim_v - base[1] - aportes
    den = base[1] + sum(v * (t1 - date.fromisoformat(d)).days / dias for d, v in dentro)
    pct = rend / den * 100 if den > 0 else None
    cdi = None
    taxas = pat.get("cdi") or []
    if taxas and taxas[0][0] <= (t0 + timedelta(days=5)).isoformat():
        f = 1.0
        for d, taxa in taxas:
            if base[0] < d <= fim_d:
                f *= 1 + taxa / 100
        cdi = (f - 1) * 100
    pontos = [p for p in serie if p[0] >= base[0]]
    passo = max(1, len(pontos) // 24)
    amostra = pontos[::passo] + ([pontos[-1]] if (len(pontos) - 1) % passo else [])
    return {
        "periodo": PERIODOS.get(periodo, periodo), "de": base[0], "ate": fim_d,
        "patrimonio_inicial": _r(base[1]), "patrimonio_final": _r(fim_v),
        "aportes_liquidos": _r(aportes), "rendimento": _r(rend), "rendimento_pct": None if pct is None else _r(pct),
        "cdi_pct": None if cdi is None else _r(cdi),
        "pct_do_cdi": _r(pct / cdi * 100) if pct is not None and cdi and pct > 0 else None,
        "rendimento_se_fosse_cdi": None if cdi is None else _r(den * cdi / 100),
        "comparacao_exata": ini is None or base[0] == ini,
        "evolucao": [[d, _r(v)] for d, v in amostra],
        "observacao": "Aporte não conta como rendimento. Se não houver foto exata do início, compara com a mais próxima antes.",
    }


def saude_dos_dados():
    """Alertas atuais das checagens automáticas (números do painel que podem estar errados)."""
    s = _ler(SAUDE)
    if not s:
        return {"alertas": [], "observacao": "Ainda não há resultado: rode scripts/gerar_painel.py"}
    return {"verificado_em": s.get("gerado_em"), "checagens": s.get("checagens", []),
            "alertas": [{k: a.get(k) for k in ("nivel", "titulo", "detalhe", "desde")} for a in s.get("alertas", [])]}


def taxa_cdi_anual():
    """CDI anualizado pela taxa diária mais recente (252 dias úteis), em %."""
    taxas = (_ler(PATRIMONIO) or {}).get("cdi") or []
    return _r(((1 + taxas[-1][1] / 100) ** 252 - 1) * 100) if taxas else None


def projecao(aporte_mensal, meta=None, meses=None, taxa_anual=None, valor_inicial=None):
    """Simula juros compostos com aporte todo mês: quanto tempo até a meta, ou quanto terá em N meses.

    Sem taxa_anual usa o CDI de hoje; sem valor_inicial parte do patrimônio investido atual.
    """
    if aporte_mensal < 0:
        raise ErroConsulta("aporte_mensal não pode ser negativo")
    if meta is None and meses is None:
        raise ErroConsulta("informe meta (valor a atingir) ou meses (prazo)")
    taxa = taxa_anual if taxa_anual is not None else taxa_cdi_anual()
    if taxa is None:
        raise ErroConsulta("sem CDI salvo: informe taxa_anual")
    inicial = valor_inicial if valor_inicial is not None else carteira()["total"]
    i = (1 + taxa / 100) ** (1 / 12) - 1
    saldo, n, investido = float(inicial), 0, float(inicial)
    limite = int(meses) if meses is not None else 600
    while n < limite and (meta is None or saldo < meta):
        saldo = saldo * (1 + i) + aporte_mensal
        investido += aporte_mensal
        n += 1
    alcancou = meta is None or saldo >= meta
    return {
        "taxa_anual_usada_pct": _r(taxa), "valor_inicial": _r(inicial), "aporte_mensal": _r(aporte_mensal),
        "meses": n if alcancou else None, "anos": _r(n / 12) if alcancou else None,
        "valor_final": _r(saldo), "total_aportado": _r(investido), "juros": _r(saldo - investido),
        "observacao": ("Simulação sem IR, inflação ou mudança de taxa." if alcancou
                       else "Não alcança a meta em 50 anos com esses números."),
    }
