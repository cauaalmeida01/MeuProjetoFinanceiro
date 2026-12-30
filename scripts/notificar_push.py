"""Notificações no celular (Web Push) para os alertas de saúde dos dados.

Uso (sempre com o Python do .venv, que tem a pywebpush):
  .venv/bin/python scripts/notificar_push.py           envia os alertas novos de dados/saude.json
  .venv/bin/python scripts/notificar_push.py chave     mostra a chave pública (cria o par na 1ª vez)
  .venv/bin/python scripts/notificar_push.py teste     manda uma notificação de teste para os aparelhos

Como funciona: o celular (o app da tela inicial) se inscreve e recebe um endereço do serviço de push
da Apple/Google; o servidor do painel guarda esse endereço em dados/push_inscricoes.json. Aqui, a
mensagem é cifrada para aquele aparelho (só ele lê) e assinada com a chave VAPID deste Mac.
Só alerta novo vira notificação; o que já foi avisado fica em dados/push_avisados.json.
Nada de valores em R$ na notificação: ela aparece na tela bloqueada.
"""
import base64
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

RAIZ = Path(__file__).resolve().parent.parent
DADOS = RAIZ / "dados"
CHAVE = DADOS / "push_vapid.pem"            # chave privada deste Mac: nunca sai daqui
INSCRICOES = DADOS / "push_inscricoes.json"
AVISADOS = DADOS / "push_avisados.json"
SAUDE = DADOS / "saude.json"
# o servidor só manda para serviços de push conhecidos (evita usar o Mac para chamar endereços quaisquer)
SERVICOS = ("web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com", "notify.windows.com")
# a Apple exige um contato no "sub" do VAPID; vai para o serviço de push, então não é o seu e-mail
CONTATO = "mailto:livro-caixa@example.com"


def ler(caminho, padrao):
    return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else padrao


def gravar(caminho, dados):
    caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")


def endereco_valido(endpoint):
    u = urlparse(endpoint or "")
    return u.scheme == "https" and any(u.hostname == s or (u.hostname or "").endswith("." + s) for s in SERVICOS)


def mensagem(novos):
    """Uma notificação só, mesmo com vários alertas novos (sem valores)."""
    if not novos:
        return None
    if len(novos) == 1:
        return {"title": novos[0]["titulo"], "body": "Toque para ver o detalhe no painel.", "tag": novos[0]["id"], "url": "/"}
    return {"title": f"{len(novos)} alertas novos nos seus dados",
            "body": " · ".join(a["titulo"] for a in novos[:3]) + (" …" if len(novos) > 3 else ""), "tag": "saude", "url": "/"}


def novos_alertas(saude, avisados):
    """Alertas que ainda não viraram notificação, e a lista atualizada de avisados.

    Quem sumiu do saude.json sai dos avisados: se voltar a acontecer, avisa de novo.
    """
    atuais = {a["id"]: a for a in saude.get("alertas", [])}
    return [a for i, a in atuais.items() if i not in avisados], sorted(atuais)


def chave_publica():
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid
    if CHAVE.exists():
        v = Vapid.from_file(str(CHAVE))
    else:
        v = Vapid()
        v.generate_keys()
        v.save_key(str(CHAVE))
        CHAVE.chmod(0o600)
    bruta = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(bruta).rstrip(b"=").decode()


def enviar(dados):
    """Manda para todos os aparelhos inscritos; tira os que o serviço diz que não existem mais."""
    from pywebpush import WebPushException, webpush
    chave_publica()  # garante o par de chaves
    inscricoes, validas, enviadas = ler(INSCRICOES, []), [], 0
    for s in inscricoes:
        try:
            webpush(subscription_info=s, data=json.dumps(dados, ensure_ascii=False), vapid_private_key=str(CHAVE),
                    vapid_claims={"sub": CONTATO}, ttl=24 * 3600, timeout=20)
            validas.append(s)
            enviadas += 1
        except WebPushException as e:
            status = getattr(e.response, "status_code", None)
            if status in (404, 410):  # aparelho desinscrito ou app removido da tela inicial
                print(f"  push: inscrição expirada removida ({urlparse(s['endpoint']).hostname})")
                continue
            validas.append(s)
            print(f"  push: falhou ({status or e})")
    if validas != inscricoes:
        gravar(INSCRICOES, validas)
    return enviadas


def main(args):
    if args[:1] == ["chave"]:
        print(chave_publica())
        return
    if args[:1] == ["teste"]:
        n = enviar({"title": "Notificações ligadas", "body": "Os alertas de saúde dos dados vão chegar aqui.", "tag": "teste", "url": "/"})
        print(f"Teste enviado para {n} aparelho(s).")
        return
    if args[:1] == ["revisao"] and len(args) == 2 and re.match(r"^\d{4}-\d{2}$", args[1]):
        meses = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
                 "outubro", "novembro", "dezembro"]
        nome = meses[int(args[1][5:]) - 1]  # só o nome do mês: nenhum valor vai na notificação
        n = enviar({"title": f"Sua revisão de {nome} está pronta", "body": "Toque para ler no painel.",
                    "tag": f"revisao-{args[1]}", "url": f"/#revisao-{args[1]}"}) if ler(INSCRICOES, []) else 0
        print(f"Push: revisão de {nome} avisada em {n} aparelho(s).")
        return
    novos, avisados = novos_alertas(ler(SAUDE, {}), set(ler(AVISADOS, [])))
    if novos and ler(INSCRICOES, []):
        n = enviar(mensagem(novos))
        print(f"Push: {len(novos)} alerta(s) novo(s) enviado(s) para {n} aparelho(s).")
    elif novos:
        print(f"Push: {len(novos)} alerta(s) novo(s), mas nenhum aparelho inscrito.")
    gravar(AVISADOS, avisados)


if __name__ == "__main__":
    main(sys.argv[1:])
