"""Saúde dos dados: cada checagem, o registro de checagens novas e o que vira notificação."""
import json
from datetime import datetime, timedelta, timezone

import notificar_push as npush
import pytest
import saude_dados as sd

import gerar_painel as gp

AGORA = datetime(2026, 12, 14, 12, 0, tzinfo=timezone(timedelta(hours=-3)))


def ctx(**kw):
    return sd.Contexto(agora=AGORA, **kw)


def ids(alertas):
    return [a.id for a in alertas]


def test_checagem_nova_entra_so_com_o_decorador(monkeypatch):
    monkeypatch.setattr(sd, "CHECAGENS", [])

    @sd.checagem("exemplo", "Exemplo")
    def _ex(c):
        return [sd.Alerta("exemplo", "x", "atencao", "Título", "Detalhe")]

    assert ids(sd.rodar(ctx())) == ["exemplo:x"]


def test_checagem_que_quebra_vira_alerta_e_nao_derruba_as_outras(monkeypatch):
    monkeypatch.setattr(sd, "CHECAGENS", [])
    sd.checagem("quebra", "Quebrada")(lambda c: 1 / 0)
    sd.checagem("ok", "Boa")(lambda c: [sd.Alerta("ok", "y", "erro", "T", "D")])
    alertas = sd.rodar(ctx())
    assert ids(alertas) == ["ok:y", "quebra:falhou"]  # erro vem antes de atenção
    assert "ZeroDivisionError" in alertas[1].detalhe


def test_aplicacao_que_sumiu():
    xp = {"posicoes": [{"ativo": "CDB Banco XP out/2027", "valor": 1012.45, "sem_atualizacao": "2026-11-24"}, {"ativo": "PETR4", "valor": 1}]}
    (a,) = sd._aplicacao_sumiu(ctx(xp=xp))
    assert a.id == "aplicacao-sumiu:xp" and a.titulo == "A XP parou de informar CDB Banco XP out/2027"
    assert "R$" not in a.titulo and "24/11/2026" in a.detalhe


def test_varias_aplicacoes_sumidas_viram_um_alerta_so():
    xp = {"posicoes": [{"ativo": n, "valor": 10.0, "sem_atualizacao": "2026-12-29"} for n in ("PETR4", "BBAS3", "ITUB4")]}
    (a,) = sd._aplicacao_sumiu(ctx(xp=xp))
    assert a.titulo == "A XP parou de informar 3 aplicações"
    assert "PETR4, BBAS3, ITUB4" in a.detalhe and "R$ 30,00" in a.detalhe


def test_compra_em_processamento_so_avisa_depois_de_dois_dias():
    def xp(data):
        return {"posicoes": [{"ativo": "Tesouro Direto comprado em", "classe": "Tesouro Direto", "valor": 566.56, "em_processamento": data}]}
    assert sd._compra_em_processamento(ctx(xp=xp("2026-12-13"))) == []
    (a,) = sd._compra_em_processamento(ctx(xp=xp("2026-12-11")))
    assert a.titulo == "Compra de 11/12/2026 ainda não aparece na XP" and "R$" not in a.titulo
    # o valor do título em processamento não conta como "dois títulos com o mesmo valor"
    dois = {"posicoes": xp("2026-12-13")["posicoes"] + [{"ativo": "LTN", "classe": "Tesouro Direto", "valor": 566.56}]}
    assert sd._valor_repetido(ctx(xp=dois)) == []


def test_queda_sem_resgate_avisa_e_com_resgate_nao():
    hist = [{"em": "2026-12-10T12:00:00-03:00", "inter": 3000.0, "xp": 2400.0}]
    xp = {"patrimonio": 1400.0, "envios_inter_para_xp": [], "retornos_xp_para_inter": []}
    assert ids(sd._queda_patrimonio(ctx(xp=xp, inter_inv={"total": 2990.0}, historico=hist))) == ["queda-patrimonio:xp"]
    # mil reais voltaram para o Inter de propósito: não é queda
    xp["retornos_xp_para_inter"] = [["2026-12-12", 1000.0]]
    assert sd._queda_patrimonio(ctx(xp=xp, inter_inv={"total": 2990.0}, historico=hist)) == []
    # resgate no Inter explica a queda do Inter
    assert sd._queda_patrimonio(ctx(inter_inv={"total": 2000.0}, historico=hist, fluxo_inter=[("2026-12-11", -1000.0)])) == []


def test_queda_olha_so_a_ultima_semana():
    hist = [{"em": "2026-12-01T12:00:00-03:00", "inter": 9000.0, "xp": None}]
    assert sd._queda_patrimonio(ctx(inter_inv={"total": 3000.0}, historico=hist)) == []


def test_valor_repetido_em_titulos_diferentes():
    xp = {"posicoes": [{"ativo": "LTN jan/2027", "classe": "Tesouro Direto", "valor": 275.9},
                       {"ativo": "LTN jan/2029", "classe": "Tesouro Direto", "valor": 275.9},
                       {"ativo": "PETR4", "classe": "Ações", "valor": 275.9}]}
    assert ids(sd._valor_repetido(ctx(xp=xp))) == ["valor-repetido:LTN jan/2027 = LTN jan/2029"]


@pytest.mark.parametrize("item,esperado", [
    ({"status": "UPDATED", "atualizado": "2026-12-13T16:00:00Z"}, []),
    ({"status": "UPDATED", "atualizado": "2026-12-10T16:00:00Z"}, ["banco-atrasado:xp"]),
    ({"status": "LOGIN_ERROR", "atualizado": "2026-12-14T10:00:00Z"}, ["banco-atrasado:xp"]),
])
def test_banco_atrasado(item, esperado):
    assert ids(sd._banco_atrasado(ctx(pluggy={"itens": {"xp": item}}))) == esperado


def test_sincronizacao_parada_cdi_e_bitcoin_atrasados():
    assert ids(sd._sincronizacao_parada(ctx(pluggy={"sincronizado_em": "2026-12-12T21:05:00-03:00"}))) == ["sincronizacao-parada:pluggy"]
    assert sd._sincronizacao_parada(ctx(pluggy={"sincronizado_em": "2026-12-14T08:05:00-03:00"})) == []
    assert ids(sd._indices_atrasados(ctx(indices={"cdi": {"2026-12-05": 0.05}}))) == ["indices-atrasados:cdi"]
    assert sd._indices_atrasados(ctx(indices={"cdi": {"2026-12-11": 0.05}})) == []
    assert ids(sd._cotacao_cripto(ctx(mercado={"bitcoin": [["2026-12-10", 1.0]]}))) == ["cotacao-cripto:bitcoin"]


def test_extrato_que_nao_bate():
    assert ids(sd._extrato_saldo(ctx(caixa={"inter": 500.0, "saldo_mes": {"2026-12": 490.0}}))) == ["extrato-saldo:inter"]
    assert sd._extrato_saldo(ctx(caixa={"inter": 500.0, "saldo_mes": {"2026-12": 500.0}})) == []


def test_historico_guarda_so_quando_muda_e_apaga_o_antigo():
    h = sd.atualizar_historico([{"em": "2026-10-01T00:00:00-03:00", "inter": 1, "xp": 1}], AGORA, 10.0, 20.0)
    assert [f["inter"] for f in h] == [10.0]
    assert sd.atualizar_historico(h, AGORA + timedelta(hours=3), 10.0, 20.0) == h


def test_desde_continua_o_da_primeira_vez():
    a = sd.Alerta("x", "y", "erro", "T", "D")
    primeiro = sd.resultado([a], None, AGORA)
    depois = sd.resultado([a], primeiro, AGORA + timedelta(hours=5))
    assert depois["alertas"][0]["desde"] == primeiro["alertas"][0]["desde"] == AGORA.isoformat(timespec="seconds")


def test_gerar_painel_grava_saude_e_historico():
    gp.XP.write_text(json.dumps({"patrimonio": 100.0, "posicoes": [{"ativo": "CDB", "valor": 100.0, "sem_atualizacao": "2026-12-01"}]}), encoding="utf-8")
    saude = gp.checar_saude([], None, None, AGORA)
    assert [a["id"] for a in saude["alertas"]] == ["aplicacao-sumiu:xp"]
    assert json.loads(gp.SAUDE.read_text(encoding="utf-8")) == saude
    assert json.loads(gp.SAUDE_HISTORICO.read_text(encoding="utf-8"))[0]["xp"] == 100.0


# --- notificações

def test_so_alerta_novo_vira_notificacao_e_o_resolvido_pode_voltar():
    saude = {"alertas": [{"id": "a:1", "titulo": "A"}, {"id": "b:2", "titulo": "B"}]}
    novos, avisados = npush.novos_alertas(saude, {"a:1", "velho:0"})
    assert [a["id"] for a in novos] == ["b:2"] and avisados == ["a:1", "b:2"]  # "velho:0" sumiu: se voltar, avisa


def test_mensagem_sem_valores():
    assert npush.mensagem([]) is None
    assert npush.mensagem([{"id": "a:1", "titulo": "A XP parou de informar CDB"}])["title"] == "A XP parou de informar CDB"
    m = npush.mensagem([{"id": str(i), "titulo": f"T{i}"} for i in range(5)])
    assert m["title"] == "5 alertas novos nos seus dados" and m["body"].endswith("…")


@pytest.mark.parametrize("endpoint,ok", [
    ("https://web.push.apple.com/QGx", True), ("https://fcm.googleapis.com/fcm/send/x", True),
    ("http://web.push.apple.com/x", False), ("https://web.push.apple.com.evil.com/x", False), ("https://127.0.0.1/x", False),
])
def test_so_servicos_de_push_conhecidos(endpoint, ok):
    assert npush.endereco_valido(endpoint) is ok


def saida(d, valor, cat="Alimentação", desc="Restaurante"):
    return [d, desc, cat, "saida", valor, "Compra no débito", "Inter", "", ""]


def test_gasto_fora_do_padrao():
    normal = [saida(f"2026-{m:02d}-10", v) for m in range(1, 12) for v in (40.0, 55.0)]  # 22 gastos de 40 a 55
    tx = normal + [saida("2026-12-12", 260.0, desc="Churrascaria"), saida("2026-12-13", 90.0)]
    (a,) = sd._gasto_fora_do_padrao(ctx(transacoes=tx))
    assert a.id == "gasto-fora-do-padrao:2026-12-12|Churrascaria|260.00" and a.titulo == "Gasto fora do padrão em Alimentação"
    assert "R$" not in a.titulo and "R$ 260,00" in a.detalhe


def test_gasto_alto_fora_da_semana_categoria_pequena_e_investimento_nao_alertam():
    normal = [saida(f"2026-{m:02d}-10", 50.0) for m in range(1, 12)]
    assert sd._gasto_fora_do_padrao(ctx(transacoes=normal + [saida("2026-11-01", 900.0)])) == []  # mais de 7 dias
    assert sd._gasto_fora_do_padrao(ctx(transacoes=[saida("2026-12-12", 900.0, cat="Saúde"), saida("2026-06-01", 50.0, cat="Saúde")])) == []
    assert sd._gasto_fora_do_padrao(ctx(transacoes=normal + [saida("2026-12-12", 900.0, cat="Investimentos")])) == []
    # gasto pequeno nunca alerta, mesmo sendo várias vezes o normal
    baratos = [saida(f"2026-{m:02d}-10", 5.0, cat="Transporte") for m in range(1, 12)]
    assert sd._gasto_fora_do_padrao(ctx(transacoes=baratos + [saida("2026-12-12", 120.0, cat="Transporte")])) == []
