"""Rentabilidade contra o CDI, resumo dos índices e rendimento mensal do Inter."""
import json

import pytest

import gerar_painel as gp


def linha(data, rent, rend=10.0, aportes=0.0, final=100.0, **kw):
    return {"data": data, "rent_pct": rent, "rendimento": rend, "aportes_liquidos": aportes, "final": final, "pct_cdi": None, **kw}


IND = {"cdi": {"2025-01-15": 1.0, "2025-02-15": 1.0}, "ipca": {"2025-01": 0.5}}
OFICIAL = {"desde_inicio": {"pct_cdi": 116.02}}


def xp(*linhas):
    return {"abertura": "2025-01-01", "mensal": list(linhas), "performance": OFICIAL, "por_ano": ["oficial"]}


def test_cdi_do_periodo_e_percentual_do_mes():
    r = gp.recalcular_xp(xp(linha("2025-01-31", 2.0)), IND)["mensal"][0]
    assert r["cdi_pct"] == pytest.approx(1.0)
    assert r["pct_cdi"] == pytest.approx(200.0)
    assert r["ipca_pct"] == 0.5


def test_mantem_percentual_oficial_do_portal():
    r = gp.recalcular_xp(xp(linha("2025-01-31", 2.0, pct_cdi=None) | {"pct_cdi": 198.5}), IND)["mensal"][0]
    assert r["pct_cdi"] == 198.5


def test_data_inicial_fica_de_fora_e_a_final_entra():
    """O período é (desde, data]: o CDI do dia da foto anterior já foi contado no mês anterior."""
    ind = {"cdi": {"2025-01-10": 1.0, "2025-01-20": 2.0}, "ipca": {}}
    r = gp.recalcular_xp(xp(linha("2025-01-20", 1.0, desde="2025-01-10")), ind)["mensal"][0]
    assert r["cdi_pct"] == pytest.approx(2.0)


def test_sem_meses_novos_ficam_os_numeros_oficiais():
    r = gp.recalcular_xp(xp(linha("2025-01-31", 2.0)), IND)
    assert r["performance"] is OFICIAL
    assert r["por_ano"] == ["oficial"]


def test_com_meses_novos_a_performance_e_recalculada():
    r = gp.recalcular_xp(xp(linha("2025-01-31", 2.0, aportes=50, final=60), linha("2025-02-28", 1.0, aportes=25, final=90, fonte="pluggy")), IND)
    d = r["performance"]["desde_inicio"]
    assert d["rent_pct"] == pytest.approx(3.02)
    assert d["pct_cdi"] == pytest.approx(150.25, abs=0.01)
    assert d["aportes_liquidos"] == 75
    assert d["rendimento"] == 20
    assert r["performance_em"] == "2025-02-28"


def test_contagem_de_meses_e_por_ano():
    linhas = [linha("2024-12-31", 0.0, rend=-0.01, final=10), linha("2025-01-31", 2.0, final=20), linha("2025-02-28", -1.0, rend=-5, final=30, fonte="pluggy")]
    ind = {"cdi": {"2024-12-15": 1.0, "2025-01-15": 1.0, "2025-02-15": 1.0}, "ipca": {}}
    dados = xp(*linhas) | {"abertura": "2024-12-01"}
    r = gp.recalcular_xp(dados, ind)
    p = r["performance"]
    assert (p["meses_positivos"], p["meses_negativos"]) == (1, 2)  # rendimento de -R$ 0,01 conta como negativo
    assert (p["meses_acima_cdi"], p["meses_abaixo_cdi"]) == (1, 2)
    assert (p["melhor_mes_pct"], p["pior_mes_pct"]) == (2.0, -1.0)
    assert [(a["ano"], a["final"]) for a in r["por_ano"]] == [(2024, 10), (2025, 30)]


def test_doze_meses_usa_so_as_ultimas_linhas():
    linhas = [linha(f"2025-{m:02d}-28", 1.0, rend=1, fonte="pluggy") for m in range(1, 13)] + [linha("2026-01-28", 1.0, rend=1, fonte="pluggy")]
    ind = {"cdi": {"2025-01-15": 1.0}, "ipca": {}}
    assert gp.recalcular_xp(xp(*linhas), ind)["performance"]["doze_meses"]["rendimento"] == 12


def test_sem_indices_nao_altera():
    dados = xp(linha("2025-01-31", 2.0))
    assert gp.recalcular_xp(dados, None) is dados
    assert gp.recalcular_xp(None, IND) is None


def test_resumo_indices():
    ind = {"cdi": {"2024-01-10": 5.0, "2025-06-10": 1.0, "2025-06-11": 1.0}, "ipca": {f"2025-{m:02d}": 1.0 for m in range(1, 13)} | {"2024-12": 9.0}}
    r = gp.resumo_indices(ind)
    assert r["cdi_12m"] == pytest.approx(2.01)  # 2024-01-10 está a mais de 365 dias do último dado
    assert r["ipca_12m"] == pytest.approx(12.68)  # só os últimos 12 meses
    assert r["cdi_mensal"]["2025-06"] == pytest.approx(2.01)
    assert (r["cdi_ate"], r["ipca_ate"]) == ("2025-06-11", "2025-12")


def test_resumo_sem_indices():
    assert gp.resumo_indices(None) is None


def test_rendimento_mensal_do_inter_desconta_aplicacoes():
    gp.INTER_INV.write_text(json.dumps({"_fonte": "x", "total": 1100, "posicoes": [],
                                        "mensal": [{"mes": "2026-01", "valor": 1000}, {"mes": "2026-02", "valor": 1110}]}), encoding="utf-8")
    tx = [["2026-02-05", "CDB", "Investimentos", "aporte", 150, "Aplicação", "Inter", "CDB"],
          ["2026-02-20", "CDB", "Investimentos", "resgate", 50, "Resgate", "Inter", "CDB"],
          ["2026-02-06", "Ana", "Investimentos", "aporte", 999, "Pix enviado", "Inter", "XP"]]
    r = gp.carregar_inter_inv(tx)
    assert r["mensal"][0]["rendimento"] is None
    assert r["mensal"][1]["aportes_liquidos"] == 100
    assert r["mensal"][1]["rendimento"] == 10  # 1110 - 1000 - 100; o envio para a XP não entra
    assert "_fonte" not in r


def test_caixa_refaz_o_saldo_do_inter_pelo_extrato():
    linhas = [{"data": "2026-01-05", "valor": 1000.0}, {"data": "2026-01-20", "valor": -300.0},
              {"data": "2026-03-02", "valor": -200.0}, {"data": "2026-03-03", "valor": 50.0}]
    tipos = ["entrada", "aporte", "transf", "saida"]
    tx = [["2026-01-20", "Prot.1 Prefixado 2029", "Investimentos", "aporte", 300.0, "Debito Online Td", "Inter", "Tesouro Prefixado 2029", ""],
          ["2026-01-21", "CDB", "Investimentos", "aporte", 80.0, "Aplicação", "Inter", "CDB", ""]]
    gp.PLUGGY.write_text(json.dumps({"saldos": {"inter": 550.0, "xp": 10.0}}), encoding="utf-8")
    r = gp.carregar_caixa(linhas, tipos, tx)
    # o mês sem lançamento (fevereiro) repete o saldo; o último mês fecha com o saldo do banco
    assert r["saldo_mes"]["2026-01"] == 700.0 and r["saldo_mes"]["2026-02"] == 700.0 and r["saldo_mes"]["2026-03"] == 550.0
    assert r["entre_contas"] == {"2026-03": -200.0}
    assert (r["inter"], r["xp"]) == (550.0, 10.0)
    assert r["fora"] == [{"produto": "Tesouro Prefixado 2029", "aplicado": 300.0}]


def test_cotacao_manual_entra_no_que_o_open_finance_nao_cota():
    tx = [["2026-11-17", "Criptomoedas", "Investimentos", "aporte", 200.0, "Compra", "Inter", "Criptomoedas (Inter)", ""]]
    gp.PLUGGY.write_text(json.dumps({"saldos": {}}), encoding="utf-8")
    manuais = {"Criptomoedas (Inter)": {"data": "2026-11-21", "aplicado": 198.0, "valor": 187.75},
               "Tesouro Prefixado 2029": {"data": "2026-11-21", "valor": 240.0}}  # sem compra: não aparece
    r = gp.carregar_caixa([], [], tx, manuais)
    assert r["fora"] == [{"produto": "Criptomoedas (Inter)", "aplicado": 198.0, "valor": 187.75, "data": "2026-11-21"}]


def test_tesouro_e_cripto_nao_entram_no_rendimento_do_inter():
    gp.INTER_INV.write_text(json.dumps({"total": 1000, "posicoes": [],
                                        "mensal": [{"mes": "2026-10", "valor": 1000}, {"mes": "2026-11", "valor": 1010}]}), encoding="utf-8")
    tx = [["2026-11-18", "Prot.1 Prefixado 2029", "Investimentos", "aporte", 239.02, "Debito Online Td", "Inter", "Tesouro Prefixado 2029", ""]]
    assert gp.carregar_inter_inv(tx)["mensal"][-1]["rendimento"] == 10


def test_cripto_cotada_pelo_mercado_e_comparada_com_cdi_e_ibovespa():
    manuais = {"Criptomoedas (Inter)": {"moeda": "bitcoin", "desde": "2026-11-17", "aplicado": 200.0, "preco_medio": 400000.0},
               "Outra": {"data": "2026-11-21", "valor": 10.0}}
    mercado = {"bitcoin": [["2026-11-16", 390000.0], ["2026-11-17", 400000.0], ["2026-11-19", 380000.0]],
               "ibovespa": [["2026-11-17", 100.0], ["2026-11-18", 110.0]]}
    cdi = {"2026-11-17": 1.0, "2026-11-18": 1.0, "2026-11-19": 1.0}
    r = gp.cotar_pelo_mercado(manuais, mercado, cdi)
    c = r["Criptomoedas (Inter)"]
    assert (c["quantidade"], c["valor"], c["preco_mercado"], c["data"]) == (0.0005, 190.0, 380000.0, "2026-11-19")
    # dia da compra vale o aplicado; dois dias depois o CDI rendeu 2 dias e o Ibovespa usa o último fechamento
    assert c["comparativo"] == [["2026-11-17", 200.0, 200.0, 200.0], ["2026-11-19", 190.0, 204.02, 220.0]]
    assert r["Outra"] == manuais["Outra"]  # sem "moeda", fica como você informou


def test_tesouro_que_a_pluggy_passou_a_cotar_sai_do_custo_e_entra_no_fluxo_do_inter():
    tx = [["2026-11-18", "Prot.1 Prefixado 2029", "Investimentos", "aporte", 239.02, "Debito Online Td", "Inter", "Tesouro Prefixado 2029", ""]]
    gp.INTER_INV.write_text(json.dumps({"total": 1250, "posicoes": [{"produto": "Tesouro Prefixado 2029", "valor": 240}],
                                        "mensal": [{"mes": "2026-10", "valor": 1000}, {"mes": "2026-11", "valor": 1250}]}), encoding="utf-8")
    # o aporte no Tesouro explica o salto do patrimônio: não vira rendimento
    assert gp.carregar_inter_inv(tx)["mensal"][-1]["rendimento"] == round(1250 - 1000 - 239.02, 2)
    gp.PLUGGY.write_text(json.dumps({"saldos": {}}), encoding="utf-8")
    assert gp.carregar_caixa([], [], tx, None, gp.produtos_cotados())["fora"] == []
