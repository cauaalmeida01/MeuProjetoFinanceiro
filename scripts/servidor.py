"""Servidor local do painel: abre o painel no navegador e liga os botões aos scripts.

Uso:  python3 scripts/servidor.py          (abre http://127.0.0.1:8765)
      python3 scripts/servidor.py --porta 9000 --sem-navegador

Só aceita conexões do próprio computador. Para abrir no celular pelo Tailscale, o `tailscale serve`
repassa os pedidos para cá, e o endereço do Mac na rede Tailscale (ex.: meu-mac.tail1234.ts.net)
vai na linha PAINEL_HOSTS do .env; só esses nomes, por HTTPS, são aceitos além do 127.0.0.1.
Com ele rodando, o painel ganha:
- "Adicionar ação" e "Remover" no Radar B3 (scripts/radar_b3.py);
- "Analisar" em cada ação, que roda a skill /analisar-acao pelo Claude Code em segundo plano;
- a lista de relatórios de dados/relatorios/, para ler no próprio painel;
- as revisões mensais de dados/revisoes/ e o botão para gerar a do último mês (scripts/revisao_mensal.py);
- "Sincronizar agora" (scripts/sincronizar_pluggy.py);
- manifesto e ícone para "Adicionar à Tela de Início" abrir como app, em tela cheia (PWA);
- notificações dos alertas de saúde dos dados (sw.js, /api/push/*, scripts/notificar_push.py);
- "Pergunte sobre suas finanças": o Claude Code responde só com o MCP do painel (scripts/assistente.py).
Pelo Live Server (ou outra página em 127.0.0.1/localhost) os botões também aparecem, desde que este
servidor esteja rodando: o painel o procura na porta 8765. Aberto como arquivo, fica sem os botões.
"""
import argparse
import contextlib
import io
import json
import re
import secrets
import shutil
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistente  # noqa: E402
import base_dados  # noqa: E402
import revisao_mensal  # noqa: E402

import gerar_painel  # noqa: E402
import radar_b3  # noqa: E402
import sincronizar_pluggy  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
PAINEL = RAIZ / "painel" / "index.html"
RELATORIOS = RAIZ / "dados" / "relatorios"
# o que faz o painel virar app na tela inicial (PWA): só entra na página servida aqui, não no artifact nem na demo
PWA_HEAD = """<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/icones/icone-180.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Livro-Caixa">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="theme-color" content="#FFFFFF" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#000000" media="(prefers-color-scheme: dark)">
"""
ARQUIVOS_PWA = {  # caminho pedido → (arquivo, tipo); lista fechada, nada além disso sai da pasta
    "/manifest.webmanifest": (RAIZ / "painel" / "manifest.webmanifest", "application/manifest+json"),
    "/apple-touch-icon.png": (RAIZ / "painel" / "icones" / "icone-180.png", "image/png"),
    "/sw.js": (RAIZ / "painel" / "sw.js", "text/javascript; charset=utf-8"),
    **{f"/icones/icone-{n}.png": (RAIZ / "painel" / "icones" / f"icone-{n}.png", "image/png") for n in (180, 192, 512)},
}
# páginas do próprio computador (este servidor, o Live Server do VS Code etc.) podem usar a API
ORIGEM_LOCAL = re.compile(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$")
HOST_LOCAL = {"127.0.0.1", "localhost"}
NOME_HOST = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
ENDERECO_PUSH = re.compile(r"^https://([a-z0-9-]+\.)*(web\.push\.apple\.com|fcm\.googleapis\.com|"
                           r"updates\.push\.services\.mozilla\.com|notify\.windows\.com)/[^\s]{1,2000}$")
NOME_RELATORIO = re.compile(r"^ANALISE-[A-Z]{4}\d{1,2}-\d{4}-\d{2}-\d{2}\.md$")
# o que o Claude pode fazer sozinho durante a análise: rodar o radar, buscar na web e salvar o relatório
FERRAMENTAS = ["Bash(python3 scripts/radar_b3.py:*)", "WebSearch", "WebFetch"]

def hosts_extras(env=RAIZ / ".env"):
    """Nomes aceitos além do 127.0.0.1: PAINEL_HOSTS=meu-mac.tail1234.ts.net (separados por vírgula) no .env."""
    if not env.exists():
        return set()
    for linha in env.read_text(encoding="utf-8").splitlines():
        k, _, v = linha.partition("=")
        if k.strip() == "PAINEL_HOSTS":
            return {h.strip().lower() for h in v.strip().strip("'\"").split(",") if NOME_HOST.match(h.strip().lower())}
    return set()


HOSTS = hosts_extras()
def push(*args):
    """Roda scripts/notificar_push.py com o Python do .venv (é lá que está a pywebpush)."""
    python = RAIZ / ".venv" / "bin" / "python"
    if not python.exists():
        raise RuntimeError("as notificações precisam do .venv com a pywebpush (pip install pywebpush)")
    r = subprocess.run([str(python), str(RAIZ / "scripts" / "notificar_push.py"), *args],
                       cwd=RAIZ, capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1][:300])
    return r.stdout.strip()


def inscrever(sub, sair=False):
    """Guarda (ou tira) o endereço de push de um aparelho em dados/push_inscricoes.json."""
    caminho = RAIZ / "dados" / "push_inscricoes.json"
    lista = json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else []
    lista = [x for x in lista if x["endpoint"] != sub["endpoint"]] + ([] if sair else [sub])
    caminho.write_text(json.dumps(lista, indent=1), encoding="utf-8")
    return len(lista)


trava = threading.Lock()  # radar, sincronização e geração do painel mexem nos mesmos arquivos
tarefas = {}  # "analise:PETR4" / "sincronizar" → {estado, inicio, fim, mensagem}


def rodar(funcao, *args):
    """Roda um script em Python capturando o que ele imprime."""
    saida = io.StringIO()
    with trava, contextlib.redirect_stdout(saida):
        funcao(*args)
    return saida.getvalue().strip()


perguntas = {}  # id → {estado, etapa, resposta/erro}; uma pergunta por vez, guarda só as últimas
ID_PERGUNTA = re.compile(r"^[0-9a-f]{16}$")


def nova_pergunta(pergunta, historico):
    """Começa a responder em segundo plano e devolve o id para o painel acompanhar (None se já houver uma rodando)."""
    if any(p["estado"] == "rodando" for p in perguntas.values()):
        return None
    pid = secrets.token_hex(8)
    for velho in list(perguntas)[:-19]:
        perguntas.pop(velho)
    perguntas[pid] = estado = {"estado": "rodando", "etapa": "Lendo a pergunta", "inicio": datetime.now().isoformat(timespec="seconds")}

    def corpo():
        try:
            estado["resposta"] = assistente.perguntar(pergunta, historico, lambda etapa: estado.update(etapa=etapa))
            estado["estado"] = "pronto"
        except Exception as e:
            estado.update(estado="erro", erro=str(e)[-400:])

    threading.Thread(target=corpo, daemon=True).start()
    return pid


def em_segundo_plano(chave, alvo):
    if tarefas.get(chave, {}).get("estado") == "rodando":
        return False
    tarefas[chave] = {"estado": "rodando", "inicio": datetime.now().isoformat(timespec="seconds")}

    def corpo():
        try:
            msg = alvo()
            tarefas[chave].update(estado="pronto", mensagem=msg)
        except Exception as e:  # o painel mostra o erro em vez de travar
            tarefas[chave].update(estado="erro", mensagem=str(e)[-500:])
        tarefas[chave]["fim"] = datetime.now().isoformat(timespec="seconds")

    threading.Thread(target=corpo, daemon=True).start()
    return True


def analisar(ticker):
    claude = shutil.which("claude")
    if not claude:
        raise RuntimeError("Claude Code não encontrado no PATH")
    RELATORIOS.mkdir(parents=True, exist_ok=True)
    antes = set(RELATORIOS.glob(f"ANALISE-{ticker}-*.md"))
    r = subprocess.run([claude, "-p", f"/analisar-acao {ticker}", "--permission-mode", "acceptEdits",
                        "--allowedTools", *FERRAMENTAS], cwd=RAIZ, capture_output=True, text=True, timeout=1800)
    (RELATORIOS / f".log-{ticker}.txt").write_text(r.stdout + "\n" + r.stderr, encoding="utf-8")
    novos = sorted(set(RELATORIOS.glob(f"ANALISE-{ticker}-*.md")) - antes) or \
        sorted(RELATORIOS.glob(f"ANALISE-{ticker}-*.md"), key=lambda p: p.stat().st_mtime)[-1:]
    if r.returncode != 0 or not novos:
        raise RuntimeError(f"a análise não gerou relatório (veja dados/relatorios/.log-{ticker}.txt)")
    return novos[-1].name


def salvar_categoria(desc, categoria):
    """Confirma uma categoria vinda de "Revisar Outros": grava a regra privada e refaz o painel."""
    regras = json.loads(gerar_painel.REGRAS_PESSOAIS.read_text(encoding="utf-8")) if gerar_painel.REGRAS_PESSOAIS.exists() else {}
    regras.setdefault("destinos", {})[desc.lower()] = categoria
    temporario = gerar_painel.REGRAS_PESSOAIS.with_suffix(".tmp")
    temporario.write_text(json.dumps(regras, ensure_ascii=False, indent=2), encoding="utf-8")
    temporario.replace(gerar_painel.REGRAS_PESSOAIS)
    base_dados.registrar_regra("destino", desc.lower(), "revisao")
    gerar_painel.main()


def relatorios():
    if not RELATORIOS.exists():
        return []
    itens = []
    for p in RELATORIOS.glob("ANALISE-*.md"):
        if NOME_RELATORIO.match(p.name):
            _, ticker, data = p.stem.split("-", 2)
            itens.append({"nome": p.name, "ticker": ticker, "data": data})
    return sorted(itens, key=lambda i: (i["data"], i["ticker"]), reverse=True)


class Painel(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def responder(self, status, corpo, tipo="application/json; charset=utf-8"):
        dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        self.cors()
        self.end_headers()
        self.wfile.write(dados)

    @staticmethod
    def origem_ok(origem):
        return bool(ORIGEM_LOCAL.match(origem)) or origem in {f"https://{h}" for h in HOSTS}

    def cors(self):
        origem = self.headers.get("Origin")
        if origem and self.origem_ok(origem):
            self.send_header("Access-Control-Allow-Origin", origem)
            self.send_header("Vary", "Origin")

    def local(self):
        """Pedido do próprio computador ou do Tailscale: Host conhecido e, se vier de uma página, página conhecida.

        O Host barra sites que apontam o próprio domínio para 127.0.0.1 (DNS rebinding); a Origin barra
        páginas de outros sites tentando usar os botões.
        """
        origem = self.headers.get("Origin")
        return self.headers.get("Host", "").split(":")[0].lower() in HOST_LOCAL | HOSTS and \
            (origem is None or self.origem_ok(origem))

    def do_OPTIONS(self):
        if not self.local():
            return self.responder(403, {"erro": "origem não permitida"})
        self.send_response(204)
        self.cors()
        self.send_header("Access-Control-Allow-Methods", "GET, POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    def do_GET(self):
        caminho, _, consulta = self.path.partition("?")
        if not self.local():  # a página tem seus dados: mesma checagem da API
            return self.responder(403, {"erro": "origem não permitida"})
        if caminho in ("/", "/index.html"):
            pagina = PAINEL.read_text(encoding="utf-8").replace("</head>", PWA_HEAD + "<script>window.SERVIDOR_LOCAL=true</script>\n</head>", 1)
            return self.responder(200, pagina.encode(), "text/html; charset=utf-8")
        if caminho in ARQUIVOS_PWA:
            arquivo, tipo = ARQUIVOS_PWA[caminho]
            return self.responder(200, arquivo.read_bytes(), tipo) if arquivo.exists() else self.responder(404, {"erro": "não encontrado"})
        if caminho == "/api/status":
            return self.responder(200, {"ok": True, "tarefas": tarefas, "relatorios": relatorios(),
                                        "revisoes": revisao_mensal.listar(),
                                        "ultimo_mes_fechado": revisao_mensal.mes_anterior(datetime.now().date())})
        if caminho == "/api/push/chave":
            try:
                return self.responder(200, {"chave": push("chave")})
            except Exception as e:
                return self.responder(503, {"erro": str(e)})
        if caminho == "/api/pergunta":
            pid = dict(p.split("=", 1) for p in consulta.split("&") if "=" in p).get("id", "")
            if not ID_PERGUNTA.match(pid) or pid not in perguntas:
                return self.responder(404, {"erro": "pergunta não encontrada"})
            return self.responder(200, perguntas[pid])
        if caminho == "/api/revisao":
            mes = dict(p.split("=", 1) for p in consulta.split("&") if "=" in p).get("mes", "")
            texto = revisao_mensal.ler(mes)
            if texto is None:
                return self.responder(404, {"erro": "revisão não encontrada"})
            return self.responder(200, {"mes": mes, "titulo": revisao_mensal.nome_mes(mes).capitalize(), "texto": texto})
        if caminho == "/api/relatorio":
            nome = dict(p.split("=", 1) for p in consulta.split("&") if "=" in p).get("nome", "")
            if not NOME_RELATORIO.match(nome) or not (RELATORIOS / nome).exists():
                return self.responder(404, {"erro": "relatório não encontrado"})
            return self.responder(200, {"nome": nome, "texto": (RELATORIOS / nome).read_text(encoding="utf-8")})
        self.responder(404, {"erro": "não encontrado"})

    def do_POST(self):
        # só aceita pedidos de páginas do próprio computador ou do Tailscale (protege contra sites e DNS de terceiros)
        if not self.local():
            return self.responder(403, {"erro": "origem não permitida"})
        try:
            corpo = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self.responder(400, {"erro": "pedido inválido"})
        ticker = str(corpo.get("ticker", "")).strip().upper()
        if self.path in ("/api/radar/adicionar", "/api/radar/remover", "/api/analisar") and not radar_b3.TICKER.match(ticker):
            return self.responder(400, {"erro": "Use o código da B3, como PETR4 ou WEGE3."})

        if self.path == "/api/radar/adicionar":
            try:
                radar_b3.historico(ticker + ".SA")
            except Exception:
                return self.responder(404, {"erro": f"Não encontrei cotações de {ticker} na B3."})
            msg = rodar(lambda: (radar_b3.main(["--adicionar", ticker]), radar_b3.main([]), gerar_painel.main()))
            return self.responder(200, {"ok": True, "mensagem": next((l for l in msg.splitlines() if l.startswith("Radar B3")), "")})
        if self.path == "/api/radar/remover":
            rodar(lambda: (radar_b3.main(["--remover", ticker]), radar_b3.main([]), gerar_painel.main()))
            return self.responder(200, {"ok": True})
        if self.path == "/api/categoria":
            desc, categoria = str(corpo.get("descricao", "")), str(corpo.get("categoria", ""))
            tx = json.loads(gerar_painel.SAIDA_JSON.read_text(encoding="utf-8"))
            # só aceita o que o painel oferece: uma descrição que está em "Outros" e uma categoria que já existe
            validas = {t[2] for t in tx if t[3] == "saida"} - {"Outros"}
            if not any(t[1] == desc and t[2] == "Outros" for t in tx) or categoria not in validas:
                return self.responder(400, {"erro": "Descrição ou categoria inválida."})
            rodar(salvar_categoria, desc, categoria)
            return self.responder(200, {"ok": True})
        if self.path in ("/api/push/inscrever", "/api/push/cancelar"):
            sub = {"endpoint": str(corpo.get("endpoint", "")), "keys": corpo.get("keys") or {}}
            # só serviços de push conhecidos: o servidor nunca manda nada para um endereço qualquer
            if not ENDERECO_PUSH.match(sub["endpoint"]) or not all(isinstance(sub["keys"].get(k), str) for k in ("p256dh", "auth")):
                return self.responder(400, {"erro": "Inscrição de notificação inválida."})
            sub["keys"] = {k: sub["keys"][k] for k in ("p256dh", "auth")}
            return self.responder(200, {"ok": True, "aparelhos": inscrever(sub, sair=self.path.endswith("cancelar"))})
        if self.path == "/api/push/teste":
            try:
                return self.responder(200, {"ok": True, "mensagem": push("teste")})
            except Exception as e:
                return self.responder(503, {"erro": str(e)})
        if self.path == "/api/perguntar":
            try:
                pergunta, historico = assistente.validar(corpo.get("pergunta"), corpo.get("historico"))
            except assistente.ErroPergunta as e:
                return self.responder(400, {"erro": str(e)})
            pid = nova_pergunta(pergunta, historico)
            if not pid:
                return self.responder(409, {"erro": "Espere a pergunta anterior terminar."})
            return self.responder(202, {"ok": True, "id": pid})
        if self.path == "/api/revisar":
            try:
                mes = revisao_mensal.validar_mes(corpo.get("mes"))
            except ValueError as e:
                return self.responder(400, {"erro": str(e)})
            chave = f"revisao:{mes}"
            iniciou = em_segundo_plano(chave, lambda: revisao_mensal.gerar(mes, lambda etapa: tarefas[chave].update(etapa=etapa)))
            return self.responder(202 if iniciou else 409, {"ok": iniciou, "erro": None if iniciou else "Essa revisão já está sendo escrita."})
        if self.path == "/api/analisar":
            iniciou = em_segundo_plano(f"analise:{ticker}", lambda: analisar(ticker))
            return self.responder(202 if iniciou else 409, {"ok": iniciou, "erro": None if iniciou else "Essa análise já está rodando."})
        if self.path == "/api/sincronizar":
            iniciou = em_segundo_plano("sincronizar", lambda: rodar(sincronizar_pluggy.main).splitlines()[-1])
            return self.responder(202 if iniciou else 409, {"ok": iniciou})
        self.responder(404, {"erro": "não encontrado"})


def main():
    ap = argparse.ArgumentParser(description="Servidor local do painel")
    ap.add_argument("--porta", type=int, default=8765)
    ap.add_argument("--sem-navegador", action="store_true")
    a = ap.parse_args()
    rodar(gerar_painel.main)
    try:
        servidor = ThreadingHTTPServer(("127.0.0.1", a.porta), Painel)
    except OSError:
        sys.exit(f"A porta {a.porta} já está em uso: o painel provavelmente já está ligado (scripts/ligar_painel.sh).")
    url = f"http://127.0.0.1:{a.porta}"
    print(f"Painel em {url}  (Ctrl+C para parar)")
    if not a.sem_navegador:
        webbrowser.open(url)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor parado.")


if __name__ == "__main__":
    main()
