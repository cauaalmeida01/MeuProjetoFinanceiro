"""Consultas do servidor MCP (consultas.py) e a série do gráfico de patrimônio (gerar_painel.serie_patrimonio)."""
import json

import consultas
import pytest

import gerar_painel as gp


def gravar(caminho, dados):
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")


def tx(data, desc, cat, tipo, valor, prod=""):
    return [data, desc, cat, tipo, valor, "Pix", "Inter", prod, "regra"]


@pytest.fixture
def extrato():
    linhas = [
        tx("2026-10-05", "Salario Empresa Ficticia", "Salário", "entrada", 3000.0),
        tx("2026-10-10", "Mercado Bom Preco", "Mercado", "saida", 400.0),
        tx("2026-11-05", "Salario Empresa Ficticia", "Salário", "entrada", 3000.0),
        tx("2026-11-08", "Ifood *Restaurante", "Alimentação", "saida", 80.0),
        tx("2026-11-09", "Ifood *Pizzaria", "Alimentação", "saida", 120.0),
        tx("2026-11-12", "Mercado Bom Preco", "Mercado", "saida", 500.0),
        tx("2026-11-15", "Aplicação CDB", "Investimentos", "aporte", 1000.0, "CDB Pós-DI Liquidez Diária"),
        tx("2026-11-20", "Pix para conta propria", "Entre suas contas", "transf", 300.0),
    ]
    gravar(consultas.TRANSACOES, linhas)
    return linhas


def test_resumo_do_mes_com_periodo_anterior(extrato):
    r = consultas.resumo_periodo(mes="2026-11")
    assert r["periodo"] == {"inicio": "2026-11-01", "fim": "2026-11-30"}
    assert (r["entradas"], r["saidas"], r["sobra"]) == (3000.0, 700.0, 2300.0)
    assert r["guardou_pct"] == pytest.approx(76.67)
    assert r["aplicado_em_investimentos"] == 1000.0
    assert r["maior_saida"]["descricao"] == "Mercado Bom Preco"
    assert r["periodo_anterior"] == {"entradas": 3000.0, "saidas": 400.0}  # 02/10 a 31/10


def test_sem_periodo_usa_o_mes_do_ultimo_lancamento(extrato):
    assert consultas.resumo_periodo()["periodo"] == {"inicio": "2026-11-01", "fim": "2026-11-20"}


@pytest.mark.parametrize("args", [{"mes": "nov/2026"}, {"inicio": "2026-13-01"}, {"inicio": "2026-11-10", "fim": "2026-11-01"}])
def test_periodo_invalido_vira_erro_claro(extrato, args):
    with pytest.raises(consultas.ErroConsulta):
        consultas.resumo_periodo(**args)


def test_gastos_por_categoria_compara_com_a_media(extrato):
    r = consultas.gastos_por_categoria(mes="2026-11", limite=1)
    assert r["total_saidas"] == 700.0
    assert r["categorias"] == [{"categoria": "Mercado", "total": 500.0, "pct_do_total": 71.43, "lancamentos": 1, "media_mensal_12m_antes": 400.0}]
    assert r["outras_categorias"] == 200.0


def test_busca_filtra_e_respeita_o_limite(extrato):
    r = consultas.buscar_transacoes(texto="IFOOD", limite=1)
    assert (r["encontrados"], r["soma"], r["mostrando"]) == (2, 200.0, 1)
    assert r["transacoes"][0] == {"data": "2026-11-09", "descricao": "Ifood *Pizzaria", "categoria": "Alimentação", "tipo": "saida", "valor": 120.0}
    assert consultas.buscar_transacoes(tipo="saida", valor_min=450)["encontrados"] == 1
    assert consultas.buscar_transacoes(limite=10_000)["mostrando"] == 8  # teto de LIMITE_MAXIMO
    with pytest.raises(consultas.ErroConsulta):
        consultas.buscar_transacoes(tipo="pix")


def test_busca_nao_devolve_campos_internos(extrato):
    t = consultas.buscar_transacoes()["transacoes"][0]
    assert set(t) == {"data", "descricao", "categoria", "tipo", "valor"}


def test_carteira_soma_bancos_e_o_que_a_pluggy_nao_cota():
    gravar(consultas.INTER_INV, {"posicoes": [{"produto": "CDB Banco Ficticio", "classe": "Renda fixa", "valor": 1100.0, "aplicado": 1000.0}]})
    gravar(consultas.XP, {"saldo_conta": 10.0, "posicoes": [{"ativo": "ABCD3", "classe": "Ações", "valor": 90.0, "aplicado": 100.0}]})
    gravar(consultas.PATRIMONIO, {"fora": [{"produto": "Criptomoedas (Inter)", "aplicado": 200.0, "valor": 300.0}]})
    r = consultas.carteira()
    assert r["total"] == 1500.0
    assert r["ganho_sobre_aplicado"] == 190.0  # +100 CDB, −10 ação, +100 cripto; caixa não tem custo
    assert [c["classe"] for c in r["por_classe"]] == ["Renda fixa", "Cripto", "Ações", "Caixa na corretora"]
    assert r["posicoes"][1]["nome"] == "Criptomoedas" and r["posicoes"][1]["ganho_pct"] == 50.0


def patrimonio(serie, fluxos=(), cdi=()):
    gravar(consultas.PATRIMONIO, {"serie": serie, "fluxos": list(fluxos), "cdi": list(cdi)})


def test_rendimento_desconta_aportes_e_compara_com_cdi():
    patrimonio([["2025-12-27", 1000, 0, 0], ["2026-06-27", 1500, 0, 0], ["2026-12-27", 1600, 0, 0]],
               fluxos=[["2026-06-27", 400]], cdi=[["2025-12-28", 0.04], ["2026-12-27", 0.04]])
    r = consultas.rendimento_patrimonio("1a")
    assert (r["de"], r["aportes_liquidos"], r["rendimento"]) == ("2025-12-27", 400.0, 200.0)
    assert r["comparacao_exata"] is True
    # Dietz: 200 / (1000 + 400 × 183/365)
    assert r["rendimento_pct"] == pytest.approx(200 / (1000 + 400 * 183 / 365) * 100, abs=0.01)
    assert r["cdi_pct"] == pytest.approx(0.08, abs=0.001)  # só as taxas depois do início entram


def test_sem_foto_exata_compara_com_a_anterior_e_tudo_parte_de_zero():
    patrimonio([["2026-10-31", 1000, 0, 0], ["2026-12-27", 1050, 0, 0]], fluxos=[["2026-09-01", 950]])
    r = consultas.rendimento_patrimonio("30d")
    assert (r["de"], r["comparacao_exata"], r["rendimento"]) == ("2026-10-31", False, 50.0)
    tudo = consultas.rendimento_patrimonio("tudo")
    assert (tudo["patrimonio_inicial"], tudo["aportes_liquidos"], tudo["rendimento"]) == (0.0, 950.0, 100.0)
    with pytest.raises(consultas.ErroConsulta):
        consultas.rendimento_patrimonio("3a")


def test_projecao_ate_a_meta_e_por_prazo():
    r = consultas.projecao(100, meses=12, taxa_anual=0, valor_inicial=0)
    assert (r["valor_final"], r["juros"]) == (1200.0, 0.0)
    r = consultas.projecao(1000, meta=10_000, taxa_anual=12, valor_inicial=0)
    assert r["meses"] == 10 and r["valor_final"] >= 10_000
    assert consultas.projecao(0, meta=1e9, taxa_anual=0, valor_inicial=1)["meses"] is None
    with pytest.raises(consultas.ErroConsulta):
        consultas.projecao(100)


def test_saude_sem_arquivo_e_com_alerta():
    assert consultas.saude_dos_dados()["alertas"] == []
    gravar(consultas.SAUDE, {"gerado_em": "2026-12-27", "checagens": ["x"], "alertas": [
        {"id": "a:b", "chave": "b", "checagem": "a", "nivel": "erro", "titulo": "T", "detalhe": "D", "desde": "2026-12-26"}]})
    assert consultas.saude_dos_dados()["alertas"] == [{"nivel": "erro", "titulo": "T", "detalhe": "D", "desde": "2026-12-26"}]


# ---------- série do gráfico de patrimônio ----------

def test_serie_junta_meses_fotos_diarias_e_fluxos():
    inv = {"atualizado_em": "2026-12-20", "total": 1250.0,
           "mensal": [{"mes": "2026-09", "valor": 999.0}, {"mes": "2026-10", "valor": 1000.0},
                      {"mes": "2026-11", "valor": 1100.0}, {"mes": "2026-12", "valor": 1250.0}]}
    xp = {"atualizado_em": "2026-12-20", "patrimonio": 520.0,
          "mensal": [{"data": "2026-10-30", "final": 400.0, "aportes_liquidos": 0},
                     {"data": "2026-11-28", "final": 500.0, "aportes_liquidos": 100.0, "inicial": 400.0, "desde": "2026-10-31"},
                     {"data": "2026-12-20", "final": 520.0, "aportes_liquidos": 0, "inicial": 500.0, "desde": "2026-11-30"}],
          "envios_inter_para_xp": [["2026-11-10", 60]]}
    linhas = [tx("2026-11-15", "Aplicação", "Investimentos", "aporte", 80.0, "CDB"),
              tx("2026-11-10", "Pix XP", "Investimentos", "aporte", 60.0, "XP")]
    diario = {"2026-12-15": {"inter": 1200.0, "xp": 510.0}}
    r = gp.serie_patrimonio(inv, xp, [], linhas, diario, hoje="2026-12-20", cdi={"2026-10-01": 0.04, "2026-12-01": 0.05})
    # o 1º mês importado do Inter fica de fora; a XP é alinhada ao fim do mês
    assert r["serie"] == [["2026-10-31", 1000.0, 400.0, 0.0], ["2026-11-30", 1100.0, 500.0, 0.0],
                          ["2026-12-15", 1200.0, 510.0, 0.0], ["2026-12-20", 1250.0, 520.0, 0.0]]
    # Inter pelo extrato; XP: Pix com data e o resto dos aportes de novembro no fim do mês
    assert r["fluxos"] == [["2026-11-10", 60.0], ["2026-11-15", 80.0], ["2026-11-30", 40.0]]
    assert r["diario_desde"] == "2026-12-15"
    assert r["cdi"] == [["2026-12-01", 0.05]]


def test_fim_do_mes_da_xp_vem_do_inicial_do_mes_seguinte():
    xp = {"mensal": [{"data": "2026-10-21", "final": 2300.0, "aportes_liquidos": 0},
                     {"data": "2026-11-30", "final": 2400.0, "aportes_liquidos": 0, "inicial": 2180.0, "desde": "2026-10-31"}]}
    r = gp.serie_patrimonio(None, xp, [], [], hoje="2026-12-01")
    assert r["serie"] == [["2026-10-31", 0.0, 2180.0, 0.0], ["2026-11-30", 0.0, 2400.0, 0.0]]


def test_cripto_entra_na_serie_pela_cotacao_do_dia():
    xp = {"mensal": [{"data": "2026-11-30", "final": 100.0, "aportes_liquidos": 0}], "atualizado_em": "2026-12-05", "patrimonio": 100.0}
    fora = [{"produto": "Criptomoedas (Inter)", "aplicado": 200.0, "valor": 210.0, "comparativo": [["2026-11-17", 200.0], ["2026-11-30", 180.0]]}]
    r = gp.serie_patrimonio(None, xp, fora, [], hoje="2026-12-05")
    assert [p[3] for p in r["serie"]] == [180.0, 210.0]


def test_diario_comeca_com_as_fotos_da_saude_e_guarda_uma_por_dia():
    hist = [{"em": "2026-12-14T10:00:00-03:00", "inter": 10, "xp": 20}, {"em": "2026-12-14T18:00:00-03:00", "inter": 11, "xp": 21}]
    d = gp.atualizar_diario({}, "2026-12-15", 12, 22, hist)
    assert d == {"2026-12-14": {"inter": 11, "xp": 21}, "2026-12-15": {"inter": 12, "xp": 22}}
    assert gp.atualizar_diario(d, "2026-12-15", 13, 23)["2026-12-15"] == {"inter": 13, "xp": 23}


def test_servidor_mcp_so_tem_ferramentas_de_leitura():
    pytest.importorskip("mcp")
    import asyncio

    import mcp_painel
    ferramentas = asyncio.run(mcp_painel.mcp.list_tools())
    assert {f.name for f in ferramentas} == {"resumo_periodo", "gastos_por_categoria", "buscar_transacoes", "carteira",
                                             "rendimento_patrimonio", "saude_dos_dados", "projecao"}
    assert all(f.annotations.read_only_hint and not f.annotations.destructive_hint for f in ferramentas)
    assert mcp_painel.resumo_periodo(mes="errado") == {"erro": "mes deve estar no formato AAAA-MM (veio 'errado')"}
