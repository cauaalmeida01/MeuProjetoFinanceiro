"""Agente de revisão mensal (revisao_mensal.py): quando roda, o formato, falhas e as rotas do painel."""
import json
from datetime import date

import assistente
import notificar_push
import pytest
import revisao_mensal as r
from test_servidor import api, esperar  # noqa: F401  (fixture do servidor de teste)

import servidor as s

BOA = "# Revisão\n\n" + "\n\n".join(f"## {sec}\ntexto" for sec in r.SECOES)


def test_mes_anterior_e_so_meses_fechados():
    assert r.mes_anterior(date(2027, 1, 2)) == "2026-12"
    assert r.mes_anterior(date(2026, 12, 30)) == "2026-11"
    assert r.validar_mes("2026-11", date(2026, 12, 2)) == "2026-11"
    for ruim in ("2026-12", "2027-01", "2026-13", "26-11", "../x", None):
        with pytest.raises(ValueError):
            r.validar_mes(ruim, date(2026, 12, 2))


def test_formato_tira_titulo_e_recusa_resposta_fora_do_roteiro():
    assert r.limpar(BOA).startswith("## Resumo")
    with pytest.raises(RuntimeError, match="fora do formato"):
        r.limpar("Não consegui acessar os dados.")


def test_gera_com_o_roteiro_e_lista(monkeypatch):
    chamadas = []

    def falso(pedido, historico=(), ao_avancar=None, instrucoes=None, tempo=None):
        chamadas.append((pedido, instrucoes, tempo))
        return BOA
    monkeypatch.setattr(assistente, "perguntar", falso)
    assert r.gerar("2026-11", hoje=date(2026, 12, 2)) == "2026-11"
    pedido, instrucoes, tempo = chamadas[0]
    assert 'mes="2026-11"' in pedido and instrucoes is r.INSTRUCOES and tempo == r.TEMPO_MAXIMO
    assert "rendimento_patrimonio(periodo=mes)" in instrucoes and "nunca invente valores" in instrucoes
    assert r.ler("2026-11").startswith("## Resumo")
    assert [i["mes"] for i in r.listar()] == ["2026-11"] and r.listar()[0]["titulo"] == "Novembro de 2026"
    assert r.ler("../../.env") is None


def test_automatica_espera_o_dia_2_e_roda_uma_vez(monkeypatch):
    avisos = []
    monkeypatch.setattr(assistente, "perguntar", lambda *a, **k: BOA)
    monkeypatch.setattr(r, "avisar_celular", avisos.append)
    r.automatica(date(2026, 12, 1))
    assert not r.listar()  # dia 1: os lançamentos do dia 30 podem não ter chegado
    r.automatica(date(2026, 12, 2))
    assert [i["mes"] for i in r.listar()] == ["2026-11"] and avisos == ["2026-11"]
    r.automatica(date(2026, 12, 3))
    assert avisos == ["2026-11"]  # já existe: não refaz nem avisa de novo


def test_automatica_desiste_depois_de_3_falhas_sem_derrubar_a_sincronizacao(capsys):
    for _ in range(5):  # o conftest faz o Claude falhar
        r.automatica(date(2027, 1, 2))
    assert json.loads(r.TENTATIVAS.read_text())["2026-12"] == r.MAX_TENTATIVAS
    assert "tentativa 3 de 3" in capsys.readouterr().out and r.pendente(date(2027, 1, 5)) is None


def test_push_da_revisao_nao_leva_valores(monkeypatch, capsys):
    enviados = []
    monkeypatch.setattr(notificar_push, "ler", lambda p, padrao: [{"endpoint": "x"}] if p == notificar_push.INSCRICOES else padrao)
    monkeypatch.setattr(notificar_push, "enviar", lambda d: enviados.append(d) or 1)
    notificar_push.main(["revisao", "2026-12"])
    assert enviados == [{"title": "Sua revisão de dezembro está pronta", "body": "Toque para ler no painel.",
                         "tag": "revisao-2026-12", "url": "/#revisao-2026-12"}]
    assert "R$" not in json.dumps(enviados)


def test_rotas_de_revisao(api, monkeypatch):  # noqa: F811
    s.tarefas.clear()
    hoje = date.today()
    atual = f"{hoje.year}-{hoje.month:02d}"
    assert api("POST", "/api/revisar", {"mes": atual})[0] == 400
    fechado = r.mes_anterior(hoje)
    monkeypatch.setattr(assistente, "perguntar", lambda *a, ao_avancar=None, **k: (ao_avancar("Somando"), BOA)[1])
    assert api("POST", "/api/revisar", {"mes": fechado})[0] == 202
    assert esperar(lambda: s.tarefas[f"revisao:{fechado}"]["estado"] == "pronto")
    status = json.loads(api("GET", "/api/status")[1])
    assert status["ultimo_mes_fechado"] == fechado and status["revisoes"][0]["mes"] == fechado
    corpo = json.loads(api("GET", f"/api/revisao?mes={fechado}")[1])
    assert corpo["texto"].startswith("## Resumo")
    assert api("GET", "/api/revisao?mes=../.env")[0] == 404
