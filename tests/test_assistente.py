"""Caixa de perguntas do painel: o Claude Code só com o MCP do painel (assistente.py) e as rotas do servidor."""
import json
import stat
import threading

import assistente as a
import pytest
from assistente import perguntar as perguntar_real  # o conftest troca a.perguntar por uma trava
from test_servidor import api, esperar  # noqa: F401  (fixture do servidor de teste)

import servidor as s


def test_valida_pergunta_e_historico():
    assert a.validar("  quanto   gastei?  ") == ("quanto gastei?", [])
    for ruim in ("", "   ", None, "x" * 501):
        with pytest.raises(a.ErroPergunta):
            a.validar(ruim)
    hist = [{"pergunta": "p1", "resposta": "r1"}, {"pergunta": 1, "resposta": "x"}, "lixo",
            {"pergunta": "p2", "resposta": "r" * 5000, "extra": "ignorado"}]
    _, limpo = a.validar("e agora?", hist)
    assert limpo == [{"pergunta": "p2", "resposta": "r" * a.MAX_TRECHO}]  # só as 3 últimas, só texto
    _, limpo = a.validar("e agora?", hist[:1] + hist[3:])
    assert [h["pergunta"] for h in limpo] == ["p1", "p2"]


def test_prompt_leva_a_conversa_anterior():
    assert a.montar_prompt("quanto?") == "quanto?"
    texto = a.montar_prompt("e em novembro?", [{"pergunta": "delivery em dezembro?", "resposta": "R$ 100"}])
    assert "delivery em dezembro?" in texto and "R$ 100" in texto and texto.endswith("Pergunta nova: e em novembro?")


def test_claude_roda_sem_ferramentas_proprias_e_so_com_o_mcp_do_painel():
    cmd = a.comando("/bin/claude")
    valor = lambda flag: cmd[cmd.index(flag) + 1]  # noqa: E731
    assert valor("--tools") == ""  # nenhuma ferramenta embutida: sem terminal, arquivos ou internet
    assert valor("--allowedTools") == "mcp__painel-financeiro"
    assert valor("--permission-mode") == "dontAsk"  # o que não está liberado é negado, sem perguntar
    assert "--strict-mcp-config" in cmd and "--no-session-persistence" in cmd and "--disable-slash-commands" in cmd
    assert list(json.loads(valor("--mcp-config"))["mcpServers"]) == ["painel-financeiro"]
    assert cmd[1] == "-p" and cmd[2].startswith("--")  # a pergunta não vai como argumento


def eventos(*itens):
    return [json.dumps(i) for i in itens]


def test_le_etapas_e_resposta_do_stream():
    etapas = []
    linhas = eventos({"type": "system", "subtype": "init"},
                     {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "mcp__painel-financeiro__carteira"}]}},
                     {"type": "assistant", "message": {"content": [{"type": "text", "text": "..."}]}},
                     {"type": "result", "subtype": "success", "is_error": False, "result": " **R$ 10,00** "})
    assert a.ler_eventos(["não é json"] + linhas, etapas.append) == "**R$ 10,00**"
    assert etapas == ["Olhando a carteira"]
    with pytest.raises(RuntimeError, match="limite"):
        a.ler_eventos(eventos({"type": "result", "subtype": "success", "is_error": True, "result": "limite de uso"}))
    with pytest.raises(RuntimeError, match="sem resposta"):
        a.ler_eventos([])


@pytest.fixture
def claude_falso(tmp_path, monkeypatch):
    """Um 'claude' de mentira que devolve a pergunta recebida pela entrada padrão."""
    script = tmp_path / "claude"
    script.write_text("#!/bin/sh\nP=$(cat)\nprintf '%s\\n' "
                      "'{\"type\":\"assistant\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"mcp__painel-financeiro__resumo_periodo\"}]}}'\n"
                      "printf '{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":false,\"result\":\"ok: %s\"}\\n' \"$P\"\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    original = a.comando
    monkeypatch.setattr(a, "comando", lambda claude=None, instrucoes=a.INSTRUCOES: original(str(script), instrucoes))
    return script


def test_perguntar_manda_a_pergunta_pela_entrada_padrao(claude_falso):
    etapas = []
    assert perguntar_real("--help; rm -rf", ao_avancar=etapas.append) == "ok: --help; rm -rf"
    assert etapas == ["Somando entradas e saídas"]


def test_rota_de_pergunta_valida_responde_e_uma_por_vez(api, monkeypatch):  # noqa: F811
    s.perguntas.clear()
    assert api("POST", "/api/perguntar", {"pergunta": " "})[0] == 400
    liberar = threading.Event()

    def falso(pergunta, historico, ao_avancar, **kw):
        ao_avancar("Olhando a carteira")
        liberar.wait(5)
        return f"resposta para {pergunta} com {len(historico)} anteriores"

    monkeypatch.setattr(a, "perguntar", falso)
    status, texto, _ = api("POST", "/api/perguntar", {"pergunta": "quanto?", "historico": [{"pergunta": "a", "resposta": "b"}]})
    assert status == 202
    pid = json.loads(texto)["id"]
    assert api("POST", "/api/perguntar", {"pergunta": "outra"})[0] == 409
    assert esperar(lambda: json.loads(api("GET", f"/api/pergunta?id={pid}")[1]).get("etapa") == "Olhando a carteira")
    liberar.set()
    assert esperar(lambda: json.loads(api("GET", f"/api/pergunta?id={pid}")[1])["estado"] == "pronto")
    assert json.loads(api("GET", f"/api/pergunta?id={pid}")[1])["resposta"] == "resposta para quanto? com 1 anteriores"
    assert api("GET", "/api/pergunta?id=../../etc")[0] == 404


def test_pergunta_de_outro_site_e_barrada(api):  # noqa: F811
    status, _, _ = api("POST", "/api/perguntar", {"pergunta": "quanto?"}, {"Origin": "https://site-malicioso.example"})
    assert status == 403
