"""Cotação diária do bitcoin (CoinGecko) e do Ibovespa (Yahoo Finance) para dados/mercado.json.

Uso:  python3 scripts/cotacoes_mercado.py
Também roda dentro de sincronizar_pluggy.py. Nenhuma das duas fontes pede cadastro ou chave,
e nada seu é enviado: só se pede o preço público do ativo.
Serve para cotar o que o Open Finance não cota (a cripto comprada pelo Inter) e para comparar
com o CDI e o Ibovespa no mesmo período.
"""
import json
from datetime import UTC, date, datetime
from pathlib import Path

import radar_b3

RAIZ = Path(__file__).resolve().parent.parent
MERCADO = RAIZ / "dados" / "mercado.json"
COINGECKO = "https://api.coingecko.com/api/v3/coins/{}/market_chart?vs_currency=brl&days=365&interval=daily"


def por_dia(pontos):
    """[(timestamp em ms, preço)] → [[AAAA-MM-DD, preço]], um por dia (o último do dia vale)."""
    dias = {datetime.fromtimestamp(t / 1000, UTC).date().isoformat(): round(p, 2) for t, p in pontos}
    return [[d, p] for d, p in sorted(dias.items())]


def cripto(moeda="bitcoin"):
    return por_dia(radar_b3.get_json(COINGECKO.format(moeda))["prices"])


def atualizar():
    merc = json.loads(MERCADO.read_text(encoding="utf-8")) if MERCADO.exists() else {}
    merc["bitcoin"] = cripto("bitcoin")
    _, serie, _ = radar_b3.historico("^BVSP")
    merc["ibovespa"] = [[d, round(p, 2)] for d, p in serie]
    merc["atualizado_em"] = date.today().isoformat()
    MERCADO.write_text(json.dumps(merc), encoding="utf-8")
    return merc


if __name__ == "__main__":
    m = atualizar()
    print(f"Bitcoin R$ {m['bitcoin'][-1][1]:,.2f} ({m['bitcoin'][-1][0]}) · Ibovespa {m['ibovespa'][-1][1]:,.0f} pts")
