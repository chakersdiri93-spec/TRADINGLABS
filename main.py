#!/usr/bin/env python3
"""
Chakrounview v18 - terminal de trading style TradingView, avec des données réelles.

  Crypto                       : Binance (temps réel)
  Or et argent (XAUUSD/XAGUSD) : OKX (temps réel, contrats XAU/USDT et XAG/USDT)
  Forex, actions, indices      : Yahoo Finance
  Comptes                      : MetaTrader 5 et Binance (Binance en lecture seule), bouton « Comptes »
  Trading                      : MetaTrader 5 seulement, désactivé par défaut (bouton « Trader »)
  Plusieurs graphiques         : menu « Grilles » (2, 4, 6 ou 8 graphiques indépendants)
  En cas de problème           : http://127.0.0.1:8050/diagnostic

Installation :  pip install flask requests yfinance
MetaTrader 5 :  pip install MetaTrader5   (puis ouvrir MT5 et se connecter à son compte)
Lancement    :  python terminal.py
Adresse      :  http://127.0.0.1:8050  (s'ouvre tout seul)

Aucun ordre MetaTrader 5 ne part tant que tu n'as pas activé le trading toi-même (et confirmé chaque ordre sur un compte réel).

Nouveautés v18 : roue de réglage indépendante sur chaque indicateur (couleur, taille du texte et paramètres propres), sans liste globale de réglages des indicateurs.
Nouveautés v17 : correction du rafraîchissement temps réel du graphique (mise à jour de la série principale distincte des séries d'indicateurs).
Nouveautés v16 : widget Delta + Bid/Ask, bandeau Totals activable, couleurs personnalisées des Big Trades et taille/couleur de texte propres à chaque indicateur.
Nouveautés v15 : styles graphiques avancés et couleurs personnalisées.
Nouveautés v14 : fenêtres flottantes (déplaçables, redimensionnables), saisie clavier de l'intervalle (ex. 5 + Entrée), journal de trading par compte.
Nouveautés v13 : boutons de zoom et agrandissement, panneau « ⚡ Scalp » (compte démo ou MT5) avec lignes d'ordres
déplaçables sur le graphique, détection des absorptions (order flow), heatmap de liquidité (activable / désactivable).
"""
import hashlib
import hmac
import html
import json
import math
import os
import re
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlencode

try:
    import requests
    import yfinance as yf
    from flask import Flask, Response, abort, jsonify, request
except ImportError as e:
    print(f"\nModule manquant : {e.name}\nInstalle les dépendances avec :\n\n"
          f"    {sys.executable} -m pip install flask requests yfinance\n")
    sys.exit(1)

try:
    import MetaTrader5 as mt5          # facultatif, Windows uniquement
except ImportError:
    mt5 = None

PORT = int(os.environ.get("PORT", "8050"))
PUBLIC_DEPLOY = os.environ.get("CHAKROUNVIEW_PUBLIC") == "1" or bool(os.environ.get("RENDER_EXTERNAL_HOSTNAME"))
BINANCE_HOSTS = ["https://data-api.binance.vision", "https://api.binance.com"]
SECOND_TF = ["10s", "15s", "30s", "45s"]
TIMEFRAMES = [*SECOND_TF, "1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w"]
SECONDS = {"10s": 10, "15s": 15, "30s": 30, "45s": 45, "1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}
# périodes des indicateurs (modifiables dans les réglages)
PERIODS = {"sma20": 20, "sma50": 50, "sma200": 200, "ema9": 9, "ema21": 21, "rsi": 14,
           "bb": 20, "bbm": 2.0, "macd_fast": 12, "macd_slow": 26, "macd_signal": 9,
           "vol_ma": 20, "mfi": 14, "cmf": 20, "force": 13}
# timeframe -> (intervalle Yahoo, profondeur d'historique)
YAHOO_TF = {
    "1m": ("1m", "5d"), "5m": ("5m", "1mo"), "15m": ("15m", "60d"), "30m": ("30m", "60d"),
    "1h": ("1h", "6mo"), "4h": ("1h", "2y"), "1d": ("1d", "5y"), "1w": ("1wk", "10y"),
}
ALIASES = {
    "BTC": "BTCUSDT", "BITCOIN": "BTCUSDT", "ETHEREUM": "ETHUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT", "XRP": "XRPUSDT",
    "GOLD": "XAUUSD", "OR": "XAUUSD", "XAUUSD=X": "XAUUSD", "SILVER": "XAGUSD", "ARGENT": "XAGUSD", "XAGUSD=X": "XAGUSD",
    "JPY=X": "USDJPY=X",
    "NAS100": "NQ=F", "US100": "NQ=F", "US30": "YM=F", "US500": "ES=F",
    "SPX": "^GSPC", "CAC40": "^FCHI", "DAX": "^GDAXI",
}
OKX_SYMBOLS = {"XAUUSD": "XAU-USDT-SWAP", "XAGUSD": "XAG-USDT-SWAP", "XPTUSD": "XPT-USDT-SWAP", "XPDUSD": "XPD-USDT-SWAP",
               "XCU": "XCU-USDT-SWAP", "BZ": "BZ-USDT-SWAP", "CL": "CL-USDT-SWAP", "NG": "NG-USDT-SWAP"}
OKX_CT = {"XAU-USDT-SWAP": 0.001, "XAG-USDT-SWAP": 0.01, "XPT-USDT-SWAP": 0.001, "XPD-USDT-SWAP": 0.001, "XCU-USDT-SWAP": 1.0,
          "BZ-USDT-SWAP": 0.01, "CL-USDT-SWAP": 0.1, "NG-USDT-SWAP": 1.0}
OKX_NAMES = {"XAUUSD": "Or", "XAGUSD": "Argent", "XPTUSD": "Platine", "XPDUSD": "Palladium", "XCU": "Cuivre", "BZ": "Pétrole Brent", "CL": "Pétrole WTI", "NG": "Gaz naturel"}
# actions tokenisées OKX (contrats USDT, 24h/24, temps réel) : liste de secours, mise à jour au démarrage
OKX_STOCKS = """
ANTHROPIC AAOI AAPL ABBV ACN ADBE ADI AEHR AGPU ALAB AMAT AMC AMD AMDL AMGN AMZN APLD APP ARM ASML ASTS AVGO
AXTI BAC BB BE BIDU BILI BITO BMNR BOT BRKB BSP BWET BX BYD CBRS CEG CGNX CIEN COHR COIN COST CRCL CRDO CRM
CRML CRWV CRWD CSCO CSOPSKHYNIX2L CSOPSAMSUNG2L CVNA CXMT CYPH DDOG DELL DIS DJT DKNG DRAM EIDO EQT EWJ EWY
EWZ EWZS FLEX FLNC FLY FWDI GE GEV GIGADEV GILD GLW GME GOOGL GPRO GS GTLB HANMI HIMS HOOD HPE HUT HYUNDAI
IBIT IBKR IBM ILMN INFQ INTC INTW INTU IONQ IREN ISRG IWM JD JNJ JP225 JPM KBLAMINATES KIOXIA KLAC KO KORU
KR200 KSTR KUAISHOU KWEB LENOVO LGELECTRONICS LI LITE LLY LRCX LUNR LYTE MARA MCD MDB MEITUAN MELI META
MINIMAX MOONSHOT MP MPWR MRK MRNA MRVL MSFT MSTR MSTU MU MURATA MUU MVLL NAVER NBIS NET NFLX NIO NKE NOK NOW
NVDA NVDL NVO OKLO OKTA ON ONDS OPENAI ORCL OSCR OURA OUST OXY PANW PDD PENG PEP PFE PLTR POET POPMART PURR
PYPL QCOM QNT QQQ RAM RDDT RDW RIOT RIVN RKLB ROK RUM SAMSUNG SECZ SHAZ SHEIN SHLD SHOP SIMO SKDD SKHYNIX SKHY
SKUU SMCI SMH SMR SNDK SNOW SNPS SNXX SOFTBANK SOFI SONY SOXL SOXS SOXX SPCX SPCH SPY SQQQ SSPC STRC TEAM TEM
TENCENT TER TLT TMF TQQQ TSEM TSLA TSLL TSM TTMI TTWO TWLO TWST TXN UMC UNH UNITREE URNM US100 US500 USAR USO
UVXY V VICR VRT VST WDC WEN WMT WUXIBIO XBI XIAOMI XLE XLF XLV XOM ZHIPU ZHONGJI ZM EWT
""".split()
for _t in OKX_STOCKS:
    OKX_SYMBOLS.setdefault(_t, _t + "-USDT-SWAP"); OKX_CT.setdefault(_t + "-USDT-SWAP", 1.0)
ALIASES.update({"OIL": "CL", "WTI": "CL", "PETROLE": "CL", "BRENT": "BZ", "GAS": "NG", "COPPER": "XCU", "CUIVRE": "XCU",
                "PLATINUM": "XPTUSD", "PLATINE": "XPTUSD", "PALLADIUM": "XPDUSD", "CL=F": "CL"})


def okx_refresh():
    """Ajoute tous les contrats USDT d'OKX qui ne sont pas du crypto (actions, métaux, matières premières, indices...)."""
    try:
        for x in okx_get("/api/v5/public/instruments", {"instType": "SWAP"}):
            if x.get("state") != "live" or x.get("settleCcy") != "USDT" or x.get("instCategory") not in ("3", "4", "5", "6", "7"):
                continue
            base = x["instId"].split("-")[0]
            key = base + "USD" if base in ("XAU", "XAG", "XPT", "XPD") else base
            OKX_SYMBOLS[key] = x["instId"]; OKX_CT[x["instId"]] = float(x["ctVal"])
    except Exception:
        pass


def okx_unit(symbol):
    return OKX_SYMBOLS[symbol].split("-")[0]
OKX_BARS = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1H", "4h": "4H", "1d": "1Dutc", "1w": "1Wutc"}
CURRENCIES = set("USD EUR GBP JPY CHF CAD AUD NZD SEK NOK DKK PLN HUF CZK TRY ZAR MXN SGD HKD CNH CNY INR BRL THB ILS MAD AED SAR KRW".split())
FOREX_MAIN = "EURUSD GBPUSD USDJPY USDCHF AUDUSD USDCAD NZDUSD EURGBP EURJPY GBPJPY EURCHF AUDJPY".split()
NAMES = {
    "XAUUSD": "Or (temps réel)", "XAGUSD": "Argent (temps réel)",
    "BTCUSDT": "Bitcoin", "ETHUSDT": "Ethereum", "SOLUSDT": "Solana", "PAXGUSDT": "Or tokenisé (PAXG)",
    "GC=F": "Or (contrat à terme)", "SI=F": "Argent (contrat à terme)", "CL=F": "Pétrole WTI",
    "NQ=F": "Nasdaq 100 (future)", "ES=F": "S&P 500 (future)", "YM=F": "Dow Jones (future)",
    "^GSPC": "S&P 500", "^FCHI": "CAC 40", "^GDAXI": "DAX", "AAPL": "Apple", "NVDA": "Nvidia",
    "TSLA": "Tesla", "MSFT": "Microsoft", "MC.PA": "LVMH",
}
NAMES.update({pair + "=X": pair[:3] + "/" + pair[3:] for pair in FOREX_MAIN})


class UnknownSymbol(Exception):
    pass


# --------------------------------------------------------------------------- cache
_cache = {}
_cache_lock = threading.Lock()


def cached(key, ttl, loader):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    value = loader()
    with _cache_lock:
        _cache[key] = (time.time(), value)
        if len(_cache) > 200:
            del _cache[min(_cache, key=lambda k: _cache[k][0])]
    return value


# --------------------------------------------------------------------------- données
http = requests.Session()


def is_pair(s):
    """Paire de devises écrite en 6 lettres : EURUSD, GBPJPY, USDCAD..."""
    return len(s) == 6 and s[:3] in CURRENCIES and s[3:] in CURRENCIES and s[:3] != s[3:]


def normalize(symbol):
    s = (symbol or "").strip()
    if s.upper().startswith("MT5:"):
        name = bridge.find(s[4:])
        if not name:
            raise UnknownSymbol("Symbole MT5 introuvable : connecte MetaTrader 5 dans « Comptes ».")
        return "MT5:" + name
    s = s.upper().replace("/", "")
    s = ALIASES.get(s, s)
    if is_pair(s):
        return s + "=X"
    if not re.fullmatch(r"[A-Z0-9.^=\-]{1,20}", s):
        raise UnknownSymbol("Symbole invalide")
    return s


def is_crypto(symbol):
    return bool(re.fullmatch(r"[A-Z0-9]{2,15}(USDT|USDC|FDUSD)|(BTC|ETH|SOL|BNB|XRP)(EUR|BTC)", symbol))


def source_of(symbol):
    if symbol.startswith("MT5:"):
        return "mt5"
    if symbol in OKX_SYMBOLS:
        return "okx"
    return "binance" if is_crypto(symbol) else "yahoo"


def display_name(symbol):
    if symbol in NAMES:
        return NAMES[symbol]
    if re.fullmatch(r"[A-Z]{6}=X", symbol):
        return symbol[:3] + "/" + symbol[3:6]
    return ""


def binance_get(path, params):
    last_error = None
    for host in BINANCE_HOSTS:
        try:
            r = http.get(host + path, params=params, timeout=8)
            if r.status_code == 400:
                raise UnknownSymbol("Symbole inconnu sur Binance")
            r.raise_for_status()
            return r.json()
        except UnknownSymbol:
            raise
        except Exception as e:
            last_error = e
    raise ConnectionError(f"Binance injoignable : {last_error}")


def binance_candles(symbol, tf):
    rows = binance_get("/api/v3/klines", {"symbol": symbol, "interval": tf, "limit": 1000})
    out = []
    for r in rows:
        c = {"time": r[0] // 1000, "open": float(r[1]), "high": float(r[2]), "low": float(r[3]),
             "close": float(r[4]), "volume": float(r[5])}
        if len(r) > 9:
            c["buy_volume"] = float(r[9])      # volume acheté « au marché » (taker buy)
        out.append(c)
    return out


def resample(candles, seconds):
    out = []
    for c in candles:
        start = c["time"] - c["time"] % seconds
        if out and out[-1]["time"] == start:
            last = out[-1]
            last["high"] = max(last["high"], c["high"])
            last["low"] = min(last["low"], c["low"])
            last["close"] = c["close"]
            last["volume"] += c["volume"]
            if "buy_volume" in c:
                last["buy_volume"] = last.get("buy_volume", 0.0) + c["buy_volume"]
        else:
            out.append({**c, "time": start})
    return out


def yahoo_candles(symbol, tf):
    interval, period = YAHOO_TF[tf]
    df = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False)
    if df is None or df.empty:
        raise UnknownSymbol("Aucune donnée Yahoo Finance pour ce symbole")
    by_time = {}
    for idx, row in df.iterrows():
        o, h, l, c = (float(row[k]) for k in ("Open", "High", "Low", "Close"))
        if any(math.isnan(x) for x in (o, h, l, c)):
            continue
        volume = float(row.get("Volume", 0) or 0)
        if tf in ("1d", "1w"):   # on garde la date de la place de cotation
            t = int(datetime(idx.year, idx.month, idx.day, tzinfo=timezone.utc).timestamp())
        else:
            t = int(idx.timestamp())
        by_time[t] = {"time": t, "open": o, "high": h, "low": l, "close": c,
                      "volume": 0.0 if math.isnan(volume) else volume}
    candles = [by_time[t] for t in sorted(by_time)]
    return resample(candles, 4 * 3600) if tf == "4h" else candles


def okx_get(path, params):
    try:
        r = http.get("https://www.okx.com" + path, params=params, timeout=8)
        r.raise_for_status()
        j = r.json()
    except Exception as e:
        raise ConnectionError(f"OKX injoignable ({type(e).__name__}). Ouvre /diagnostic pour le détail.")
    if j.get("code") != "0" or not j.get("data"):
        raise ConnectionError(f"OKX : {j.get('msg') or 'aucune donnée'}")
    return j["data"]


def okx_page(instrument, tf, after=None):
    """Jusqu'à 300 bougies, de la plus récente à la plus ancienne."""
    params = {"instId": instrument, "bar": OKX_BARS[tf], "limit": 300}
    if after:
        params["after"] = after
    return [{"time": int(r[0]) // 1000, "open": float(r[1]), "high": float(r[2]), "low": float(r[3]),
             "close": float(r[4]), "volume": float(r[5])} for r in okx_get("/api/v5/market/candles", params)]


def okx_history(instrument, tf):
    out, after = [], None
    for _ in range(4):
        try:
            page = okx_page(instrument, tf, after)
        except ConnectionError:
            if out:            # fin de l'historique disponible
                break
            raise
        out += page
        if len(page) < 300:
            break
        after = page[-1]["time"] * 1000
    return out


def okx_candles(instrument, tf):
    older = cached(("okx-history", instrument, tf), 120.0, lambda: okx_history(instrument, tf))
    merged = {c["time"]: c for c in older + okx_page(instrument, tf)}
    return [merged[t] for t in sorted(merged)][-1000:]


# --------------------------------------------------------------------------- bougies en secondes
class SecondStore:
    """Bougies d'une seconde en mémoire (crypto : Binance, or et argent : OKX), regroupées ensuite en 10/15/30/45 s."""
    KEEP = 20000     # secondes conservées

    def __init__(self, source, symbol):
        self.source, self.symbol = source, symbol
        self.page = 1000 if source == "binance" else 300
        self.rows, self.lock, self.updated, self.covered = {}, threading.Lock(), 0.0, None

    def fetch(self, before=None, history=False):
        """Une page de bougies 1 s, se terminant juste avant `before` (secondes)."""
        if self.source == "binance":
            params = {"symbol": self.symbol, "interval": "1s", "limit": 1000}
            if before:
                params["endTime"] = before * 1000 - 1
            return [(r[0] // 1000, *map(float, r[1:6]), *([float(r[9])] if len(r) > 9 else [])) for r in binance_get("/api/v3/klines", params)]
        params = {"instId": OKX_SYMBOLS[self.symbol], "bar": "1s", "limit": 300}
        if before:
            params["after"] = before * 1000
        path = "/api/v5/market/history-candles" if history else "/api/v5/market/candles"
        return [(int(r[0]) // 1000, *map(float, r[1:6])) for r in okx_get(path, params)]

    def add(self, page):
        for row in page:
            self.rows[row[0]] = row

    def backfill(self, wanted_from):
        ends = list(range(self.covered, wanted_from, -self.page))[:18]     # 18 pages au plus (limite des API)
        if not ends:
            return

        def one(end):
            try:
                return self.fetch(before=end, history=True)
            except Exception:
                return None

        with ThreadPoolExecutor(max_workers=5) as pool:
            for end, page in zip(ends, pool.map(one, ends)):      # de la plus récente à la plus ancienne
                if not page:
                    break                                         # on ne laisse pas de trou dans l'historique
                self.add(page)
                self.covered = min(x[0] for x in page)

    def candles(self, step):
        span = min(400 * step, 5400 if self.source == "okx" else 12000)
        with self.lock:
            if time.time() - self.updated >= 0.8:
                page = self.fetch()
                if not page:
                    raise ConnectionError("Aucune donnée à la seconde pour le moment")
                first = min(x[0] for x in page)
                if self.covered is None or first > max(self.rows) + 1:     # premier appel, ou trop longue absence
                    self.rows, self.covered = {}, first
                self.add(page)
                self.updated = time.time()
            end = max(self.rows)
            if self.covered > end - span + self.page // 2:
                self.backfill(end - span)
            if len(self.rows) > self.KEEP + 1000:
                for t in sorted(self.rows)[:-self.KEEP]:
                    del self.rows[t]
                self.covered = max(self.covered, min(self.rows))
            ordered = [self.rows[t] for t in sorted(self.rows) if t >= self.covered]
        candles = resample([{"time": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume": r[5],
                             **({"buy_volume": r[6]} if len(r) > 6 else {})}
                            for r in ordered], step)
        if len(candles) > 1 and ordered[0][0] % step:     # la toute première bougie est incomplète
            candles = candles[1:]
        return candles[-1000:]


class LiveForex:
    """Forex en secondes sans MT5 : cours publics de Swissquote relevés chaque seconde.
    Il n'y a pas d'historique : les bougies se construisent à partir de l'ouverture du symbole."""
    URL = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/{}/{}"
    IDLE = 1800      # arrêt du relevé après 30 minutes sans affichage

    def __init__(self, symbol):
        self.base, self.quote = symbol[:3], symbol[3:6]
        self.ticks, self.lock, self.thread, self.used, self.problem = [], threading.Lock(), None, 0.0, ""

    def read(self):
        try:
            r = http.get(self.URL.format(self.base, self.quote), timeout=6)
            r.raise_for_status()
            entry = r.json()[0]
            price = entry["spreadProfilePrices"][0]
            stamp = entry["ts"] / 1000
            mid = round((float(price["bid"]) + float(price["ask"])) / 2, 6)
        except Exception as e:
            self.problem = f"Cours forex à la seconde injoignables ({type(e).__name__})"
            return
        if time.time() - stamp > 120:
            self.problem = "Marché forex fermé : pas de cours en direct pour le moment"
            return
        self.problem = ""
        with self.lock:
            self.ticks.append((int(time.time()), mid))
            del self.ticks[:-20000]

    def run(self):
        while time.time() - self.used < self.IDLE:
            started = time.time()
            self.read()
            time.sleep(max(0.2, 1.0 - (time.time() - started)))

    def candles(self, step):
        self.used = time.time()
        if self.thread is None or not self.thread.is_alive():
            self.read()
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()
        with self.lock:
            ticks = list(self.ticks)
        if not ticks:
            raise ConnectionError(self.problem or "En attente du premier cours…")
        return ticks_to_candles(ticks, step)


def ticks_to_candles(ticks, step):
    """[(heure en secondes, prix)] triés -> bougies. Le volume est le nombre de cotations."""
    out = []
    for t, price in ticks:
        start = t - t % step
        if out and out[-1]["time"] == start:
            c = out[-1]
            c["high"], c["low"] = max(c["high"], price), min(c["low"], price)
            c["close"] = price
            c["volume"] += 1
        else:
            out.append({"time": start, "open": price, "high": price, "low": price, "close": price, "volume": 1.0})
    return out[-1000:]


_stores, _stores_lock = {}, threading.Lock()


def second_candles(symbol, tf):
    source, step = source_of(symbol), SECONDS[tf]
    if source == "mt5":
        return bridge.second_candles(symbol[4:], step)
    if source in ("okx", "binance"):
        make = lambda: SecondStore(source, symbol)
    elif symbol.endswith("=X"):
        make = lambda: LiveForex(symbol)
    else:
        raise UnknownSymbol("Les bougies en secondes n'existent pas pour ce symbole (actions, indices, futures). "
                            "Choisis 1m ou plus.")
    with _stores_lock:
        store = _stores.get(symbol) or _stores.setdefault(symbol, make())
    return store.candles(step)


def get_candles(symbol, tf):
    source = source_of(symbol)
    if tf in SECOND_TF:
        return cached(("c", symbol, tf), 0.8, lambda: second_candles(symbol, tf))
    if source == "mt5":
        return cached(("c", symbol, tf), 0.8, lambda: bridge.candles(symbol[4:], tf))
    if source == "okx":
        return cached(("c", symbol, tf), 1.5, lambda: okx_candles(OKX_SYMBOLS[symbol], tf))
    if source == "binance":
        ttl, loader = 1.0, binance_candles
    else:
        ttl, loader = (5.0 if symbol.endswith("=X") else 10.0), yahoo_candles
    candles = cached(("c", symbol, tf), ttl, lambda: loader(symbol, tf))
    if not candles:
        raise UnknownSymbol("Aucune donnée pour ce symbole")
    return candles


# --------------------------------------------------------------------------- indicateurs
def sma(values, n):
    out, total = [None] * len(values), 0.0
    for i, v in enumerate(values):
        total += v
        if i >= n:
            total -= values[i - n]
        if i >= n - 1:
            out[i] = total / n
    return out


def ema(values, n):
    out = [None] * len(values)
    if len(values) < n:
        return out
    k, prev = 2 / (n + 1), sum(values[:n]) / n
    out[n - 1] = prev
    for i in range(n, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def bollinger(values, n=20, mult=2.0):
    mid = sma(values, n)
    up, low = [None] * len(values), [None] * len(values)
    for i in range(n - 1, len(values)):
        sd = math.sqrt(sum((x - mid[i]) ** 2 for x in values[i - n + 1:i + 1]) / n)
        up[i], low[i] = mid[i] + mult * sd, mid[i] - mult * sd
    return up, mid, low


def rsi(values, n=14):
    out = [None] * len(values)
    if len(values) <= n:
        return out
    diffs = [b - a for a, b in zip(values, values[1:])]
    gain = sum(max(d, 0) for d in diffs[:n]) / n
    loss = sum(max(-d, 0) for d in diffs[:n]) / n

    def value():
        if loss == 0:
            return 100.0 if gain > 0 else 50.0
        return 100 - 100 / (1 + gain / loss)

    out[n] = value()
    for i in range(n, len(diffs)):
        gain = (gain * (n - 1) + max(diffs[i], 0)) / n
        loss = (loss * (n - 1) + max(-diffs[i], 0)) / n
        out[i + 1] = value()
    return out


def macd(values, fast=12, slow=26, signal=9):
    f, s = ema(values, fast), ema(values, slow)
    line = [a - b if a is not None and b is not None else None for a, b in zip(f, s)]
    valid = [x for x in line if x is not None]
    sig = [None] * (len(line) - len(valid)) + ema(valid, signal)
    hist = [a - b if a is not None and b is not None else None for a, b in zip(line, sig)]
    return line, sig, hist


def vwap(candles):
    """VWAP remis à zéro chaque jour (UTC)."""
    out, day, pv, vol = [], None, 0.0, 0.0
    for c in candles:
        d = c["time"] // 86400
        if d != day:
            day, pv, vol = d, 0.0, 0.0
        pv += (c["high"] + c["low"] + c["close"]) / 3 * c["volume"]
        vol += c["volume"]
        out.append(pv / vol if vol else None)
    return out


def heikin_ashi(candles):
    out = []
    for c in candles:
        close = (c["open"] + c["high"] + c["low"] + c["close"]) / 4
        open_ = (out[-1]["open"] + out[-1]["close"]) / 2 if out else (c["open"] + c["close"]) / 2
        out.append({"time": c["time"], "open": open_, "close": close,
                    "high": max(c["high"], open_, close), "low": min(c["low"], open_, close)})
    return out


def volume_profile(candles, bins=48, value_area=0.70):
    """Profil de volume : POC, VAH, VAL. Le volume de chaque bougie est réparti sur son range."""
    if not candles:
        return None
    lo = min(c["low"] for c in candles)
    hi = max(c["high"] for c in candles)
    total = sum(c["volume"] for c in candles)
    if total <= 0 or hi <= lo:
        return None
    step = (hi - lo) / bins
    rows = [0.0] * bins
    for c in candles:
        first = min(int((c["low"] - lo) / step), bins - 1)
        last = min(int((c["high"] - lo) / step), bins - 1)
        rng = c["high"] - c["low"]
        if rng <= 0 or first == last:
            rows[first] += c["volume"]
            continue
        for i in range(first, last + 1):
            overlap = min(c["high"], lo + (i + 1) * step) - max(c["low"], lo + i * step)
            rows[i] += c["volume"] * max(overlap, 0) / rng
    poc = max(range(bins), key=rows.__getitem__)
    a = b = poc
    area, target = rows[poc], sum(rows) * value_area
    while area < target and (a > 0 or b < bins - 1):
        below = rows[a - 1] if a > 0 else -1
        above = rows[b + 1] if b < bins - 1 else -1
        if above >= below:
            b += 1
            area += rows[b]
        else:
            a -= 1
            area += rows[a]
    return {"low": lo, "step": step, "rows": rows, "poc": lo + (poc + 0.5) * step,
            "vah": lo + (b + 1) * step, "val": lo + a * step}


def volume_indicators(candles, p):
    """Delta (réel si la source donne le volume acheteur, sinon estimé), CVD, OBV, A/D, CMF, MFI, oscillateur, Force Index."""
    n = len(candles)
    vol = [c["volume"] for c in candles]
    empty = {k: [None] * n for k in ("vol_ma", "delta", "cvd", "obv", "ad", "cmf", "mfi", "vol_osc", "force")}
    if n == 0 or not any(vol):
        return empty
    delta, clv = [], []
    for c in candles:
        rng = c["high"] - c["low"]
        buy = c["buy_volume"] if "buy_volume" in c else (c["volume"] * (c["close"] - c["low"]) / rng if rng > 0 else c["volume"] / 2)
        delta.append(2 * buy - c["volume"])
        clv.append(((c["close"] - c["low"]) - (c["high"] - c["close"])) / rng if rng > 0 else 0.0)
    cvd, obv, ad, total, running, flow = [], [], [], 0.0, 0.0, 0.0
    for i, c in enumerate(candles):
        total += delta[i]
        cvd.append(total)
        if i:
            running += vol[i] if c["close"] > candles[i - 1]["close"] else -vol[i] if c["close"] < candles[i - 1]["close"] else 0
        obv.append(running)
        flow += clv[i] * vol[i]
        ad.append(flow)
    typical = [(c["high"] + c["low"] + c["close"]) / 3 for c in candles]
    pos, neg = [0.0] * n, [0.0] * n
    for i in range(1, n):
        raw = typical[i] * vol[i]
        if typical[i] > typical[i - 1]:
            pos[i] = raw
        elif typical[i] < typical[i - 1]:
            neg[i] = raw
    mfi, cmf = [None] * n, [None] * n
    k = p["mfi"]
    for i in range(k, n):
        a, b = sum(pos[i - k + 1:i + 1]), sum(neg[i - k + 1:i + 1])
        mfi[i] = 50.0 if a + b == 0 else 100.0 if b == 0 else 100 - 100 / (1 + a / b)
    k = p["cmf"]
    for i in range(k - 1, n):
        v = sum(vol[i - k + 1:i + 1])
        cmf[i] = sum(clv[j] * vol[j] for j in range(i - k + 1, i + 1)) / v if v else None
    fast, slow = sma(vol, 5), sma(vol, 10)
    osc = [(f - s) / s * 100 if f is not None and s else None for f, s in zip(fast, slow)]
    moves = [0.0] + [vol[i] * (candles[i]["close"] - candles[i - 1]["close"]) for i in range(1, n)]
    return {"vol_ma": sma(vol, p["vol_ma"]), "delta": delta, "cvd": cvd, "obv": obv, "ad": ad, "cmf": cmf, "mfi": mfi,
            "vol_osc": osc, "force": ema(moves, p["force"])}


def indicators(candles, tf, p=PERIODS):
    close = [c["close"] for c in candles]
    bb_up, bb_mid, bb_low = bollinger(close, p["bb"], p["bbm"])
    line, signal, hist = macd(close, p["macd_fast"], p["macd_slow"], p["macd_signal"])
    return {
        "sma20": sma(close, p["sma20"]), "sma50": sma(close, p["sma50"]), "sma200": sma(close, p["sma200"]),
        "ema9": ema(close, p["ema9"]), "ema21": ema(close, p["ema21"]),
        "bb_up": bb_up, "bb_mid": bb_mid, "bb_low": bb_low,
        "vwap": vwap(candles) if tf not in ("1d", "1w") else [None] * len(candles),
        "rsi": rsi(close, p["rsi"]), "macd": line, "macd_signal": signal, "macd_hist": hist,
        **volume_indicators(candles, p),
    }


# --------------------------------------------------------------------------- MetaTrader 5
class TradeError(Exception):
    pass


class MT5Bridge:
    """Se branche sur un terminal MetaTrader 5 déjà ouvert. Les ordres ne partent que si le trading est activé à la main."""
    TF = {"1m": "TIMEFRAME_M1", "5m": "TIMEFRAME_M5", "15m": "TIMEFRAME_M15", "30m": "TIMEFRAME_M30",
          "1h": "TIMEFRAME_H1", "4h": "TIMEFRAME_H4", "1d": "TIMEFRAME_D1", "1w": "TIMEFRAME_W1"}
    ORDERS = {2: "BUY LIMIT", 3: "SELL LIMIT", 4: "BUY STOP", 5: "SELL STOP", 6: "BUY STOP LIMIT", 7: "SELL STOP LIMIT"}

    def __init__(self):
        self.lock = threading.RLock()
        self.connected = False
        self.error = ""
        self.symbols = {}      # NOM EN MAJUSCULES -> informations du symbole
        self.offset = None     # décalage de l'heure du serveur du broker par rapport à UTC (secondes)
        self.last_tick = {}
        self.trading = False   # ordres autorisés (à activer à la main, jamais mémorisé)
        self.allow_live = False

    def _missing(self):
        self.error = "Module absent. Ferme le terminal, tape : python -m pip install MetaTrader5 puis relance."
        return False

    def _ready(self):
        self.symbols = {x.name.upper(): x for x in (mt5.symbols_get() or [])}
        self.connected, self.error, self.offset, self.last_tick = True, "", None, {}
        return True

    def _fail(self, message):
        self.connected, self.symbols = False, {}
        self.error = f"{message} {mt5.last_error()}"
        return False

    def connect(self):
        """Utilise le compte déjà ouvert dans MetaTrader 5."""
        with self.lock:
            if mt5 is None:
                return self._missing()
            if not mt5.initialize(timeout=30000) or mt5.account_info() is None:
                return self._fail("Aucun compte disponible. Vérifie que MetaTrader 5 est installé et connecté.")
            return self._ready()

    def login(self, login, password, server):
        """Connecte n'importe quel compte MT5. Le mot de passe n'est ni conservé ni écrit par le terminal."""
        with self.lock:
            if mt5 is None:
                return self._missing()
            refused = ("Connexion refusée. Vérifie le numéro, le mot de passe, le nom exact du serveur, "
                       "et que MetaTrader 5 est installé.")
            if mt5.initialize(timeout=30000):
                if not mt5.login(login, password=password, server=server, timeout=30000):
                    return self._fail(refused)
            elif not mt5.initialize(login=login, password=password, server=server, timeout=30000):
                return self._fail(refused)
            return self._ready()

    def disconnect(self):
        with self.lock:
            if mt5 is not None and self.connected:
                mt5.shutdown()
            self.connected, self.symbols, self.error, self.offset = False, {}, "", None
            self.trading = self.allow_live = False

    def find(self, wanted):
        """Nom exact chez le broker, sinon variante avec suffixe (XAUUSD -> XAUUSDm, GOLD...)."""
        if not self.connected:
            return None
        w = wanted.strip().upper()
        for name in (w, {"XAUUSD": "GOLD", "GOLD": "XAUUSD"}.get(w)):
            if name in self.symbols:
                return self.symbols[name].name
        if len(w) >= 6:
            close = sorted((k for k in self.symbols if k.startswith(w) and len(k) - len(w) <= 4), key=len)
            if close:
                return self.symbols[close[0]].name
        return None

    def search(self, query, limit=6):
        if not self.connected:
            return []
        q = query.upper()
        hits = sorted((k for k, x in self.symbols.items() if q in k or q in x.description.upper()),
                      key=lambda k: (not k.startswith(q), len(k)))
        return [{"symbol": "MT5:" + self.symbols[k].name, "name": "MT5 · " + self.symbols[k].description}
                for k in hits[:limit]]

    def info(self, name):
        return self.symbols.get(name.upper())

    def _detect_offset(self, name):
        tick = mt5.symbol_info_tick(name)
        if not tick:
            return
        previous, self.last_tick[name] = self.last_tick.get(name), tick.time
        if previous is None or tick.time == previous:      # marché inactif : on ne peut rien déduire
            return
        diff = tick.time - time.time()
        rounded = round(diff / 1800) * 1800
        if abs(diff - rounded) < 90 and abs(rounded) <= 14 * 3600:
            self.offset = rounded

    def candles(self, name, tf):
        with self.lock:
            mt5.symbol_select(name, True)
            rates = mt5.copy_rates_from_pos(name, getattr(mt5, self.TF[tf]), 0, 1000)
            if rates is None or len(rates) == 0:
                raise ConnectionError(f"MT5 n'a pas renvoyé de données {mt5.last_error()}")
            self._detect_offset(name)
            shift = 0 if tf in ("1d", "1w") else (self.offset or 0)
            return [{"time": int(r["time"]) - shift, "open": float(r["open"]), "high": float(r["high"]),
                     "low": float(r["low"]), "close": float(r["close"]), "volume": float(r["tick_volume"])}
                    for r in rates]

    def second_candles(self, name, step):
        """Bougies en secondes construites avec les ticks de MT5 (prix bid, comme les graphiques MT5)."""
        with self.lock:
            mt5.symbol_select(name, True)
            tick = mt5.symbol_info_tick(name)
            if not tick or not tick.time:
                raise ConnectionError(f"MT5 n'a pas renvoyé de prix {mt5.last_error()}")
            self._detect_offset(name)
            end = int(tick.time) + 1
            ticks = mt5.copy_ticks_range(name, end - min(500 * step, 14400), end, mt5.COPY_TICKS_ALL)
            if ticks is None or len(ticks) == 0:
                raise ConnectionError(f"MT5 n'a pas renvoyé de ticks {mt5.last_error()}")
            shift = self.offset or 0
            return ticks_to_candles([(int(t["time"]) - shift, float(t["bid"] or t["last"]))
                                     for t in ticks if t["bid"] or t["last"]], step)

    # ---- ordres : seulement si le trading a été activé, jamais sur un compte réel sans autorisation explicite
    def set_trading(self, enabled, allow_live):
        with self.lock:
            if not self.connected:
                raise TradeError("MetaTrader 5 n'est pas connecté.")
            self.trading, self.allow_live = bool(enabled), bool(allow_live)
            return "Trading activé" if self.trading else "Trading désactivé"

    def _guard(self):
        if mt5 is None or not self.connected:
            raise TradeError("MetaTrader 5 n'est pas connecté.")
        if not self.trading:
            raise TradeError("Le trading est désactivé : active-le dans « Trader ».")
        a = mt5.account_info()
        if a is None:
            raise TradeError("Compte MT5 indisponible.")
        if a.trade_mode != 0 and not self.allow_live:
            raise TradeError("Compte réel : coche d'abord « Autoriser aussi ce compte RÉEL ».")

    def _send(self, request):
        result = mt5.order_send(request)
        if result is None:
            raise TradeError(f"MT5 n'a pas répondu {mt5.last_error()}")
        if result.retcode not in (getattr(mt5, "TRADE_RETCODE_DONE", 10009), getattr(mt5, "TRADE_RETCODE_DONE_PARTIAL", 10010)):
            raise TradeError(f"Refusé par le broker : {result.comment} (code {result.retcode})")
        return result

    @staticmethod
    def _filling(info):
        if info.filling_mode & 1:
            return mt5.ORDER_FILLING_FOK
        return mt5.ORDER_FILLING_IOC if info.filling_mode & 2 else mt5.ORDER_FILLING_RETURN

    def order(self, name, side, volume, sl, tp):
        with self.lock:
            self._guard()
            if side not in ("buy", "sell"):
                raise TradeError("Sens invalide.")
            info = mt5.symbol_info(name)
            if info is None:
                raise TradeError("Symbole inconnu chez le broker.")
            mt5.symbol_select(name, True)
            step = info.volume_step or 0.01
            volume = round(round(volume / step) * step, 8)
            if not (info.volume_min <= volume <= info.volume_max):
                raise TradeError(f"Volume refusé : entre {info.volume_min} et {info.volume_max} lots (pas {step}).")
            tick = mt5.symbol_info_tick(name)
            if not tick or not tick.ask or not tick.bid:
                raise TradeError("Pas de prix pour ce symbole (marché fermé ?).")
            buy = side == "buy"
            price = tick.ask if buy else tick.bid
            if sl and (sl >= price if buy else sl <= price):
                raise TradeError("Stop loss du mauvais côté du prix.")
            if tp and (tp <= price if buy else tp >= price):
                raise TradeError("Take profit du mauvais côté du prix.")
            self._send({"action": mt5.TRADE_ACTION_DEAL, "symbol": name, "volume": volume, "price": price,
                        "type": mt5.ORDER_TYPE_BUY if buy else mt5.ORDER_TYPE_SELL, "sl": float(sl or 0), "tp": float(tp or 0),
                        "deviation": 20, "magic": 20261214, "comment": "Chakrounview", "type_time": mt5.ORDER_TIME_GTC,
                        "type_filling": self._filling(info)})
            return f"{'Achat' if buy else 'Vente'} {volume} {name} exécuté à {price}"

    def _position(self, ticket):
        found = mt5.positions_get(ticket=int(ticket))
        if not found:
            raise TradeError("Position introuvable (déjà fermée ?).")
        return found[0]

    def modify(self, ticket, sl, tp):
        with self.lock:
            self._guard()
            pos = self._position(ticket)
            self._send({"action": mt5.TRADE_ACTION_SLTP, "position": pos.ticket, "symbol": pos.symbol,
                        "sl": float(sl or 0), "tp": float(tp or 0)})
            return "SL/TP mis à jour"

    def close(self, ticket):
        with self.lock:
            self._guard()
            pos = self._position(ticket)
            tick = mt5.symbol_info_tick(pos.symbol)
            info = mt5.symbol_info(pos.symbol)
            if not tick or info is None:
                raise TradeError("Pas de prix pour fermer cette position.")
            buying = pos.type == 0     # position achetée -> on revend
            self._send({"action": mt5.TRADE_ACTION_DEAL, "symbol": pos.symbol, "volume": pos.volume, "position": pos.ticket,
                        "type": mt5.ORDER_TYPE_SELL if buying else mt5.ORDER_TYPE_BUY, "price": tick.bid if buying else tick.ask,
                        "deviation": 20, "magic": 20261214, "comment": "Chakrounview", "type_time": mt5.ORDER_TIME_GTC,
                        "type_filling": self._filling(info)})
            return "Position fermée"

    def book(self, name):
        """Profondeur de marché du broker (beaucoup de brokers forex ne la fournissent pas)."""
        with self.lock:
            nothing = ConnectionError("Ton broker ne fournit pas la profondeur de marché pour ce symbole.")
            mt5.symbol_select(name, True)
            if not hasattr(mt5, "market_book_add") or not mt5.market_book_add(name):
                raise nothing
            items = mt5.market_book_get(name)
            if not items:
                raise nothing
            bids = sorted(([float(i.price), float(i.volume_dbl or i.volume)] for i in items if i.type == 2), reverse=True)
            asks = sorted([float(i.price), float(i.volume_dbl or i.volume)] for i in items if i.type == 1)
            if not bids or not asks:
                raise nothing
            return bids, asks

    def quote(self, name):
        with self.lock:
            mt5.symbol_select(name, True)
            tick = mt5.symbol_info_tick(name)
            days = mt5.copy_rates_from_pos(name, mt5.TIMEFRAME_D1, 0, 2)
            if days is None or len(days) == 0:
                raise ConnectionError("Pas de prix MT5")
            self._detect_offset(name)
            price = float(tick.bid if tick and tick.bid else days[-1]["close"])
            prev = float(days[-2]["close"] if len(days) > 1 else days[-1]["open"])
            return {"price": price, "change": (price / prev - 1) * 100 if prev else 0.0}

    def history(self, days=90):
        """Trades clôturés (un par position) des `days` derniers jours, pour le journal."""
        with self.lock:
            if mt5 is None or not self.connected:
                raise TradeError("MetaTrader 5 n'est pas connecté.")
            now = time.time()
            deals = mt5.history_deals_get(datetime.fromtimestamp(now - days * 86400), datetime.fromtimestamp(now + 86400))
            if deals is None:
                raise TradeError(f"Historique MT5 indisponible {mt5.last_error()}")
            shift = self.offset or 0
            by_pos = {}
            for d in deals:
                if d.symbol and d.type in (0, 1):
                    by_pos.setdefault(d.position_id, []).append(d)
            reasons = {getattr(mt5, "DEAL_REASON_SL", 4): "stop loss", getattr(mt5, "DEAL_REASON_TP", 5): "take profit",
                       getattr(mt5, "DEAL_REASON_SO", 6): "stop out"}
            out = []
            for pid, ds in by_pos.items():
                ins = [d for d in ds if d.entry == 0]
                outs = [d for d in ds if d.entry in (1, 3)]
                if not ins or not outs:
                    continue
                vin, vout = sum(d.volume for d in ins), sum(d.volume for d in outs)
                if vin <= 0 or vout <= 0:
                    continue
                out.append({"ticket": pid, "symbol": "MT5:" + ins[0].symbol, "side": "buy" if ins[0].type == 0 else "sell",
                            "volume": vin, "open": sum(d.price * d.volume for d in ins) / vin,
                            "close": sum(d.price * d.volume for d in outs) / vout,
                            "pnl": sum(d.profit + d.commission + d.swap + getattr(d, "fee", 0.0) for d in ds),
                            "t_open": int(ins[0].time) - shift, "t_close": int(outs[-1].time) - shift,
                            "reason": reasons.get(outs[-1].reason, "manuel"), "bot": False})
            return out

    def account(self):
        with self.lock:
            if not self.connected:
                return {"connected": False, "error": self.error}
            terminal, a = mt5.terminal_info(), mt5.account_info()
            if terminal is None or a is None:
                self.connected, self.error = False, "Connexion à MetaTrader 5 perdue."
                return {"connected": False, "error": self.error}
            positions = [{"ticket": x.ticket, "symbol": "MT5:" + x.symbol, "side": "buy" if x.type == 0 else "sell", "volume": x.volume,
                          "open": x.price_open, "sl": x.sl, "tp": x.tp, "profit": x.profit}
                         for x in (mt5.positions_get() or [])]
            orders = [{"symbol": "MT5:" + x.symbol, "type": self.ORDERS.get(x.type, "ORDRE"),
                       "volume": x.volume_current, "price": x.price_open} for x in (mt5.orders_get() or [])]
            return {"connected": True, "login": a.login, "online": bool(terminal.connected), "broker": a.company, "server": a.server,
                    "demo": a.trade_mode == 0, "currency": a.currency, "balance": a.balance, "equity": a.equity,
                    "margin_free": a.margin_free, "profit": a.profit, "positions": positions, "orders": orders,
                    "trading": {"enabled": self.trading, "allow_live": self.allow_live}}


bridge = MT5Bridge()


# --------------------------------------------------------------------------- compte Binance
class BinanceAccount:
    """Compte Binance en LECTURE SEULE. Les clés restent en mémoire : rien n'est écrit sur le disque."""
    BASE = "https://api.binance.com"

    def __init__(self):
        self.key = self.secret = None
        self.skew, self.warning = 0, ""

    def _signed(self, path, key, secret):
        query = urlencode({"recvWindow": 10000, "timestamp": int(time.time() * 1000) + self.skew})
        signature = hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()
        try:
            r = http.get(f"{self.BASE}{path}?{query}&signature={signature}", headers={"X-MBX-APIKEY": key}, timeout=10)
        except Exception:
            raise ConnectionError("Binance injoignable")
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code != 200:
            raise PermissionError(f"Binance : {body.get('msg') or r.status_code}")
        return body

    def login(self, key, secret):
        try:
            server_time = http.get(self.BASE + "/api/v3/time", timeout=8).json()["serverTime"]
        except Exception:
            raise ConnectionError("Binance injoignable")
        self.skew = server_time - int(time.time() * 1000)
        self._signed("/api/v3/account", key, secret)          # échoue si les clés sont mauvaises
        warning = ""
        try:
            rights = self._signed("/sapi/v1/account/apiRestrictions", key, secret)
            if rights.get("enableWithdrawals") or rights.get("enableSpotAndMarginTrading"):
                warning = "Cette clé permet des ordres ou des retraits. Crée plutôt une clé en lecture seule."
        except Exception:
            pass
        self.key, self.secret, self.warning = key, secret, warning

    def logout(self):
        self.key = self.secret = None
        self.warning = ""

    def account(self):
        key, secret = self.key, self.secret
        if not key or not secret:
            return {"connected": False}
        try:
            data = cached(("binance-account", key), 15.0, lambda: self._signed("/api/v3/account", key, secret))
            prices = cached(("binance-prices",), 15.0, lambda: {
                x["symbol"]: float(x["price"]) for x in binance_get("/api/v3/ticker/price", {})})
        except Exception as e:
            return {"connected": True, "error": str(e), "balances": [], "warning": self.warning, "id": hashlib.sha1(key.encode()).hexdigest()[:8]}
        balances = []
        for b in data.get("balances", []):
            amount = float(b["free"]) + float(b["locked"])
            if amount <= 0:
                continue
            price = 1.0 if b["asset"] in ("USDT", "USDC", "FDUSD") else prices.get(b["asset"] + "USDT")
            balances.append({"asset": b["asset"], "amount": amount, "value": amount * price if price else None})
        balances.sort(key=lambda x: x["value"] or 0, reverse=True)
        return {"connected": True, "error": "", "balances": balances, "warning": self.warning,
                "total": sum(x["value"] or 0 for x in balances), "id": hashlib.sha1(key.encode()).hexdigest()[:8]}


binance_account = BinanceAccount()


# --------------------------------------------------------------------------- serveur
app = Flask(__name__)


def error(message, code):
    return jsonify({"error": message}), code


@app.get("/healthz")
def healthz():
    return jsonify({"ok": True, "service": "chakrounview"})


@app.before_request
def local_only():
    # En local, conserve la restriction localhost d'origine.
    # Sur Render, protège toutes les routes (y compris les API) par HTTP Basic Auth.
    if PUBLIC_DEPLOY:
        if request.path == "/healthz":
            return None
        username = os.environ.get("APP_USERNAME", "")
        password = os.environ.get("APP_PASSWORD", "")
        if not username or not password:
            return error("Authentification non configurée : définis APP_USERNAME et APP_PASSWORD dans Render.", 503)
        credentials = request.authorization
        valid = bool(credentials) and hmac.compare_digest(credentials.username or "", username) and hmac.compare_digest(credentials.password or "", password)
        if not valid:
            response = Response("Authentification requise", status=401, mimetype="text/plain")
            response.headers["WWW-Authenticate"] = 'Basic realm="Chakrounview", charset="UTF-8"'
            return response
        return None
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        return error("Accès refusé", 403)


def read_periods():
    periods = {}
    for key, default in PERIODS.items():
        if key == "bbm":
            v = request.args.get(key, default, type=float)
            periods[key] = min(max(v, 0.5), 5.0) if math.isfinite(v) else default
        else:
            periods[key] = min(max(request.args.get(key, default, type=int), 2), 500)
    return periods


@app.get("/api/candles")
def api_candles():
    tf = request.args.get("tf", "15m")
    if tf not in TIMEFRAMES:
        return error("Timeframe invalide", 400)
    try:
        symbol = normalize(request.args.get("symbol", "BTCUSDT"))
        candles = get_candles(symbol, tf)
    except UnknownSymbol as e:
        return error(str(e), 404)
    except Exception as e:
        return error(f"Données indisponibles : {e}", 502)
    tail = request.args.get("tail", type=int)
    cut = slice(-tail, None) if tail and tail > 0 else slice(None)
    profile_len = max(20, min(request.args.get("vp", 200, type=int), 1000))
    mt = symbol.startswith("MT5:")
    info = bridge.info(symbol[4:]) if mt else None
    closes_at = candles[-1]["time"] + SECONDS[tf]
    if mt and tf in ("1d", "1w"):
        closes_at -= bridge.offset or 0
    return jsonify({
        "symbol": symbol,
        "name": info.description if info else display_name(symbol),
        "source": "swissquote" if tf in SECOND_TF and symbol.endswith("=X") else source_of(symbol),
        "digits": info.digits if info else None,
        "closes_at": closes_at,
        "shift": (bridge.offset or 0) if mt else 0,
        "offset_known": bridge.offset is not None,
        "delta_real": bool(candles) and all("buy_volume" in c for c in candles),
        "candles": candles[cut],
        "ha": heikin_ashi(candles)[cut],
        "ind": {k: v[cut] for k, v in indicators(candles, tf, read_periods()).items()},
        "profile": volume_profile(candles[-profile_len:]),
    })


_last_quote = {}


def fetch_quote(symbol):
    source = source_of(symbol)
    if source == "mt5":
        return bridge.quote(symbol[4:])
    if source == "okx":
        d = okx_get("/api/v5/market/ticker", {"instId": OKX_SYMBOLS[symbol]})[0]
        price, opened = float(d["last"]), float(d["open24h"])
        return {"price": price, "change": (price / opened - 1) * 100 if opened else 0.0}
    if source == "binance":
        d = binance_get("/api/v3/ticker/24hr", {"symbol": symbol})
        return {"price": float(d["lastPrice"]), "change": float(d["priceChangePercent"])}
    closes = yf.Ticker(symbol).history(period="5d", interval="1d", auto_adjust=False)["Close"].dropna()
    price = float(closes.iloc[-1])
    prev = float(closes.iloc[-2]) if len(closes) > 1 else price
    return {"price": price, "change": (price / prev - 1) * 100 if prev else 0.0}


def one_quote(symbol):
    source = source_of(symbol)
    ttl = {"mt5": 1.0, "okx": 3.0, "binance": 3.0}.get(source, 30.0 if symbol.endswith("=X") else 60.0)   # Yahoo limite le nombre de requêtes

    def load():
        try:
            _last_quote[symbol] = fetch_quote(symbol)
            return _last_quote[symbol]
        except Exception:     # on garde le dernier prix connu, et on ne réessaie qu'après le délai
            old = _last_quote.get(symbol)
            return {**old, "stale": True} if old else None

    return cached(("q", symbol), ttl, load)


@app.get("/api/quotes")
def api_quotes():
    result, wanted = {}, {}
    for raw in request.args.get("symbols", "").split(",")[:40]:
        if not raw:
            continue
        try:
            wanted[raw] = normalize(raw)
        except UnknownSymbol as e:
            result[raw] = {"error": str(e)}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (raw, symbol), q in zip(wanted.items(), pool.map(one_quote, wanted.values())):
            info = bridge.info(symbol[4:]) if symbol.startswith("MT5:") else None
            result[raw] = {**(q or {"error": "Prix indisponible pour le moment"}),
                           "name": info.description if info else display_name(symbol)}
    return jsonify(result)


NO_FLOW = ("Pas de flux d'ordres public pour ce marché (forex, actions, indices). Le carnet et les gros ordres existent "
           "pour la crypto (Binance), l'or et l'argent (OKX) ; avec MT5, seulement la profondeur si ton broker la donne.")


def split_pair(symbol):
    m = re.fullmatch(r"([A-Z0-9]{2,15}?)(USDT|USDC|FDUSD|EUR|BTC)", symbol)
    return (m.group(1), m.group(2)) if m else (symbol, "")


def okx_ctval(instrument):
    """Quantité d'or / d'argent représentée par un contrat OKX."""
    try:
        return cached(("ctval", instrument), 3600.0,
                      lambda: float(okx_get("/api/v5/public/instruments", {"instType": "SWAP", "instId": instrument})[0]["ctVal"]))
    except Exception:
        return OKX_CT.get(instrument, 1.0)


def order_book(symbol, deep=0):
    """Carnet d'ordres. deep : 0 = 50 niveaux, 1 = profond (heatmap), 2 = très profond."""
    source = source_of(symbol)
    if source == "binance":
        d = binance_get("/api/v3/depth", {"symbol": symbol, "limit": (50, 1000, 5000)[deep]})
        return {"bids": [[float(a), float(b)] for a, b in d["bids"]], "asks": [[float(a), float(b)] for a, b in d["asks"]],
                "unit": split_pair(symbol)[0]}
    if source == "okx":
        inst = OKX_SYMBOLS[symbol]
        ct = okx_ctval(inst)
        d = None
        if deep == 2:
            try:
                d = okx_get("/api/v5/market/books-full", {"instId": inst, "sz": 2000})[0]
            except Exception:
                d = None
        if d is None:
            d = okx_get("/api/v5/market/books", {"instId": inst, "sz": 50 if deep == 0 else 400})[0]
        return {"bids": [[float(r[0]), float(r[1]) * ct] for r in d["bids"]],
                "asks": [[float(r[0]), float(r[1]) * ct] for r in d["asks"]], "unit": okx_unit(symbol)}
    if source == "mt5":
        bids, asks = bridge.book(symbol[4:])
        return {"bids": bids, "asks": asks, "unit": "lots"}
    raise UnknownSymbol(NO_FLOW)


FLOW_CAP = 300_000          # trades gardés en mémoire par marché
FLOW_GAP_MS = 30            # exécutions du même sens espacées de moins de 30 ms = un seul ordre


def flow_source(symbol):
    source = source_of(symbol)
    if source not in ("binance", "okx"):
        raise UnknownSymbol("Gros ordres et footprint indisponibles : " + NO_FLOW)
    return source


def raw_trades(symbol, mode, ref=None):
    """Exécutions réelles (une par ligne) : (id, ms, prix, quantité de base, sens de l'agresseur 1=achat 0=vente).
    mode : 'latest' (les plus récentes), 'after' (plus récentes que ref), 'before' (plus anciennes que ref)."""
    source = flow_source(symbol)
    if source == "binance":
        if mode == "latest":
            params = {"symbol": symbol, "limit": 1000}
        elif mode == "after":
            params = {"symbol": symbol, "limit": 1000, "fromId": ref + 1}
        else:
            start = max(ref - 1000, 0)
            if ref <= 0:
                return [], 1000
            params = {"symbol": symbol, "limit": min(1000, ref - start), "fromId": start}
        rows = binance_get("/api/v3/aggTrades", params)      # une ligne = un ordre agressif à un prix, sens exact (m)
        return [(int(r["a"]), int(r["T"]), float(r["p"]), float(r["q"]), 0 if r["m"] else 1) for r in rows], 1000
    inst = OKX_SYMBOLS[symbol]
    ct = okx_ctval(inst)
    if mode == "before":
        rows = okx_get("/api/v5/market/history-trades", {"instId": inst, "type": 1, "after": ref, "limit": 100})
        page = 100
    else:
        rows = okx_get("/api/v5/market/trades", {"instId": inst, "limit": 500})
        page = 500
    return [(int(r["tradeId"]), int(r["ts"]), float(r["px"]), float(r["sz"]) * ct, 1 if r["side"] == "buy" else 0)
            for r in rows], page


class Tape:
    """Historique des exécutions d'un marché : alimente les gros ordres et le footprint."""

    def __init__(self, symbol):
        self.symbol = symbol
        self.lock = threading.Lock()
        self.rows = {}                  # id -> (ms, prix, quantité, sens)
        self.quote = split_pair(symbol)[1] if source_of(symbol) == "binance" else "USDT"
        self.newest = None
        self.oldest = None
        self.want_ms = 0
        self.filling = False
        self.exhausted = False
        self.err = ""

    def add(self, rows):
        with self.lock:
            for i, t, p, q, side in rows:
                self.rows[i] = (t, p, q, side)
            if rows:
                ids = [r[0] for r in rows]
                self.newest = max(ids) if self.newest is None else max(self.newest, max(ids))
                self.oldest = min(ids) if self.oldest is None else min(self.oldest, min(ids))
            if len(self.rows) > FLOW_CAP * 1.1:
                for k in sorted(self.rows)[:len(self.rows) - FLOW_CAP]:
                    del self.rows[k]
                self.oldest = min(self.rows)
                self.exhausted = True       # on ne remonte plus : la mémoire est pleine

    def covered_from(self):
        with self.lock:
            return self.rows[self.oldest][0] if self.oldest is not None and self.oldest in self.rows else None

    def refresh(self):
        """Récupère les nouvelles exécutions depuis le dernier appel, sans trou."""
        if self.newest is None:
            self.add(raw_trades(self.symbol, "latest")[0])
            return
        for _ in range(8):
            rows, page = raw_trades(self.symbol, "after", self.newest)
            self.add(rows)
            if len(rows) < page or source_of(self.symbol) == "okx":
                break

    def want(self, since_ms):
        """Demande de couvrir au moins depuis since_ms : remonte l'historique en arrière-plan."""
        cov = self.covered_from()
        if self.filling:
            self.want_ms = min(self.want_ms, since_ms)
            return
        if cov is not None and cov <= since_ms or self.exhausted:
            return
        self.want_ms = since_ms
        self.filling = True
        threading.Thread(target=self._fill, daemon=True).start()

    def _fill(self):
        pages = 0
        try:
            while pages < 600 and not self.exhausted and len(self.rows) < FLOW_CAP * 0.95:
                cov = self.covered_from()
                if cov is None or cov <= self.want_ms:
                    break
                rows, page = raw_trades(self.symbol, "before", self.oldest)
                if not rows:
                    self.exhausted = True
                    break
                self.add(rows)
                pages += 1
                time.sleep(0.12 if source_of(self.symbol) == "okx" else 0.05)
            self.err = ""
        except Exception as e:
            self.err = str(e)
        finally:
            self.filling = False

    def snapshot(self, since_ms=0):
        with self.lock:
            return sorted((i, *v) for i, v in self.rows.items() if v[0] >= since_ms)


_tapes, _tapes_lock = {}, threading.Lock()


def tape_of(symbol):
    flow_source(symbol)
    with _tapes_lock:
        if symbol not in _tapes:
            _tapes[symbol] = Tape(symbol)
        return _tapes[symbol]


def live_tape(symbol):
    tape = tape_of(symbol)
    cached(("tape", symbol), 0.8, lambda: tape.refresh() or True)
    return tape


def merge_orders(snapshot):
    """Regroupe les exécutions consécutives du même sens (balayage du carnet) en un seul ordre."""
    out, cur = [], None
    for i, t, p, q, side in snapshot:
        if cur and cur["side"] == side and t - cur["last"] <= FLOW_GAP_MS:
            cur["q"] += q
            cur["value"] += p * q
            cur["n"] += 1
            cur["last"] = t
            cur["lo"], cur["hi"] = min(cur["lo"], p), max(cur["hi"], p)
        else:
            cur = {"id": i, "t": t, "last": t, "side": side, "q": q, "value": p * q, "n": 1, "lo": p, "hi": p}
            out.append(cur)
    for o in out:
        o["p"] = o["value"] / o["q"] if o["q"] else o["lo"]
        o["side"] = "buy" if o["side"] else "sell"
        del o["last"]
    return out


@app.get("/api/ohlcv")
def api_ohlcv():
    tf = request.args.get("tf", "15m")
    if tf not in TIMEFRAMES:
        return error("Timeframe invalide", 400)
    try:
        symbol = normalize(request.args.get("symbol", "BTCUSDT"))
        candles = get_candles(symbol, tf)
    except UnknownSymbol as e:
        return error(str(e), 404)
    except Exception as e:
        return error(f"Données indisponibles : {e}", 502)
    return jsonify({"symbol": symbol, "tf": tf, "candles": candles[-1000:]})


@app.get("/api/book")
def api_book():
    try:
        symbol = normalize(request.args.get("symbol", ""))
        book = cached(("book", symbol), 0.8, lambda: order_book(symbol))
    except UnknownSymbol as e:
        return error(str(e), 404)
    except Exception as e:
        return error(f"Carnet indisponible : {e}", 502)
    return jsonify({**book, "symbol": symbol})


class HeatRecorder:
    """Enregistre la profondeur du carnet à intervalle régulier : alimente la heatmap de liquidité.
    L'historique ne commence qu'au moment où la heatmap est activée (aucune source publique ne fournit l'ancien carnet)."""

    def __init__(self, symbol, deep):
        self.symbol, self.deep = symbol, deep
        self.interval = 2.0 if deep == 1 else 6.0          # le carnet très profond pèse lourd chez Binance : on l'espace
        self.cap = 1800 if deep == 1 else 600
        self.lock = threading.Lock()
        self.snaps = []                                    # (ms, prix milieu, [[case, quantité], ...])
        self.step = None
        self.unit = ""
        self.err = ""
        self.running = False
        self.asked = time.time()

    def touch(self):
        self.asked = time.time()
        with self.lock:
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            while time.time() - self.asked < 120:           # s'arrête seul 2 minutes après la dernière demande
                started, wait = time.time(), self.interval
                try:
                    self._grab()
                    self.err = ""
                except UnknownSymbol as e:
                    self.err = str(e)
                    break
                except Exception as e:
                    self.err = str(e)
                    wait = 30.0 if ("429" in self.err or "418" in self.err) else 8.0
                time.sleep(max(0.3, wait - (time.time() - started)))
        finally:
            with self.lock:
                self.running = False

    def _grab(self):
        book = order_book(self.symbol, self.deep)
        bids, asks = book["bids"], book["asks"]
        if not bids or not asks:
            raise ConnectionError("Carnet vide")
        mid = (bids[0][0] + asks[0][0]) / 2
        if self.step is None:
            span = max(asks[-1][0] - bids[-1][0], mid * 1e-5)
            self.step = nice_step(span / 220)
        cells = {}
        for p, q in bids + asks:
            k = int(math.floor(p / self.step + 1e-9))
            cells[k] = cells.get(k, 0.0) + q
        row = [[k, float("%.5g" % v)] for k, v in sorted(cells.items())]
        with self.lock:
            self.unit = book.get("unit", "")
            self.snaps.append((int(time.time() * 1000), mid, row))
            del self.snaps[:-self.cap]

    def view(self, since):
        with self.lock:
            snaps = [{"t": t, "mid": m, "bins": b} for t, m, b in self.snaps if t > since]
            first = self.snaps[0][0] if self.snaps else None
        return {"symbol": self.symbol, "deep": self.deep, "step": self.step, "interval": self.interval, "unit": self.unit,
                "from": first, "err": self.err, "snaps": snaps, "count": len(self.snaps)}


_heats, _heats_lock = {}, threading.Lock()


def heat_of(symbol, deep):
    with _heats_lock:
        for k in [k for k, h in _heats.items() if time.time() - h.asked > 600 and not h.running]:
            del _heats[k]                                   # libère la mémoire des marchés abandonnés
        return _heats.setdefault((symbol, deep), HeatRecorder(symbol, deep))


@app.get("/api/heat")
def api_heat():
    try:
        symbol = normalize(request.args.get("symbol", ""))
        if source_of(symbol) not in ("binance", "okx", "mt5"):
            raise UnknownSymbol("Heatmap de liquidité indisponible : " + NO_FLOW)
        rec = heat_of(symbol, 2 if request.args.get("deep") == "2" else 1)
        rec.touch()
        return jsonify(rec.view(request.args.get("since", 0, type=int)))
    except UnknownSymbol as e:
        return error(str(e), 404)
    except Exception as e:
        return error(f"Heatmap indisponible : {e}", 502)


@app.get("/api/trades")
def api_trades():
    since = request.args.get("since", 0, type=int)
    minimum = request.args.get("min", 0.0, type=float)
    back = min(max(request.args.get("back", 0, type=int), 0), 1440)       # minutes d'historique voulues
    soundmin = request.args.get("soundmin", 0.0, type=float)
    minq = request.args.get("minq", 0.0, type=float)
    if not math.isfinite(minq) or minq < 0:
        minq = 0.0
    if not math.isfinite(minimum) or minimum < 0:
        minimum = 0.0
    if not math.isfinite(soundmin) or soundmin < 0:
        soundmin = 0.0
    try:
        symbol = normalize(request.args.get("symbol", ""))
        tape = live_tape(symbol)
        if back:
            tape.want(int(time.time() * 1000) - back * 60000)
    except UnknownSymbol as e:
        return error(str(e), 404)
    except Exception as e:
        return error(f"Gros ordres indisponibles : {e}", 502)
    recent = tape.snapshot(0)
    sizes = sorted(o["value"] for o in merge_orders(recent[-30000:]))
    auto = sizes[min(len(sizes) - 1, int(len(sizes) * 0.99))] if sizes else 0.0
    threshold = minimum or auto
    cut = min(threshold, soundmin) if soundmin > 0 else threshold          # les sons peuvent descendre plus bas que les bulles
    orders = [o for o in merge_orders([r for r in recent if r[1] >= since - 2000]) if o["t"] >= since and (o["value"] >= cut or (minq > 0 and o["q"] >= minq))]
    return jsonify({"quote": tape.quote, "threshold": threshold, "auto": minimum <= 0, "trades": orders[-1500:],
                    "from": tape.covered_from(), "filling": tape.filling, "count": len(recent), "err": tape.err,
                    "unit": split_pair(symbol)[0] if source_of(symbol) == "binance" else okx_unit(symbol)})


@app.get("/api/delta")
def api_delta():
    """Résumé Delta + Bid/Ask. Les transactions sont réelles uniquement pour Binance/OKX.
    Le carnet est disponible uniquement si la source expose une profondeur de marché."""
    minutes = min(max(request.args.get("minutes", 15, type=int), 1), 1440)
    levels = min(max(request.args.get("levels", 10, type=int), 1), 50)
    try:
        symbol = normalize(request.args.get("symbol", ""))
        source = source_of(symbol)
    except UnknownSymbol as e:
        return error(str(e), 404)

    now_ms = int(time.time() * 1000)
    since_ms = now_ms - minutes * 60_000
    trade_error = ""
    buy_qty = sell_qty = buy_value = sell_value = 0.0
    buy_count = sell_count = 0
    from_ms = None
    filling = False
    unit = "lots" if source == "mt5" else (split_pair(symbol)[0] if source == "binance" else (okx_unit(symbol) if source == "okx" else ""))
    quote = split_pair(symbol)[1] if source == "binance" else ("USDT" if source == "okx" else "")

    if source in ("binance", "okx"):
        try:
            tape = live_tape(symbol)
            tape.want(since_ms)
            rows = tape.snapshot(since_ms)
            for _i, stamp, price, quantity, side in rows:
                if side:
                    buy_qty += quantity
                    buy_value += price * quantity
                    buy_count += 1
                else:
                    sell_qty += quantity
                    sell_value += price * quantity
                    sell_count += 1
            from_ms = tape.covered_from()
            filling = tape.filling
            if not rows:
                trade_error = tape.err or "Aucune exécution disponible sur cette fenêtre pour le moment."
        except Exception as e:
            trade_error = str(e)
    else:
        trade_error = "Delta des transactions non fourni par cette source. Disponible en exécutions réelles sur Binance et OKX."

    book_error = ""
    best_bid = best_ask = spread = spread_pct = None
    bid_qty = ask_qty = bid_value = ask_value = 0.0
    bid_rows, ask_rows = [], []
    book_unit = unit
    try:
        book = cached(("book-delta", symbol), 0.8, lambda: order_book(symbol))
        bid_rows = (book.get("bids") or [])[:levels]
        ask_rows = (book.get("asks") or [])[:levels]
        book_unit = book.get("unit", unit)
        if bid_rows:
            best_bid = bid_rows[0][0]
            bid_qty = sum(x[1] for x in bid_rows)
            bid_value = sum(x[0] * x[1] for x in bid_rows)
        if ask_rows:
            best_ask = ask_rows[0][0]
            ask_qty = sum(x[1] for x in ask_rows)
            ask_value = sum(x[0] * x[1] for x in ask_rows)
        if best_bid is not None and best_ask is not None:
            spread = best_ask - best_bid
            mid = (best_ask + best_bid) / 2
            spread_pct = spread / mid * 100 if mid else 0.0
    except Exception as e:
        book_error = str(e)

    total_value = buy_value + sell_value
    total_qty = buy_qty + sell_qty
    delta_value = buy_value - sell_value
    delta_qty = buy_qty - sell_qty
    book_total = bid_qty + ask_qty
    imbalance = (bid_qty - ask_qty) / book_total * 100 if book_total else None
    return jsonify({
        "symbol": symbol, "source": source, "minutes": minutes, "levels": levels,
        "unit": unit, "quote": quote, "book_unit": book_unit,
        "buy_qty": buy_qty, "sell_qty": sell_qty, "total_qty": total_qty, "delta_qty": delta_qty,
        "buy_value": buy_value, "sell_value": sell_value, "total_value": total_value,
        "delta_value": delta_value, "delta_pct": delta_value / total_value * 100 if total_value else 0.0,
        "buy_count": buy_count, "sell_count": sell_count, "trade_count": buy_count + sell_count,
        "from": from_ms, "filling": filling, "trade_error": trade_error,
        "best_bid": best_bid, "best_ask": best_ask, "spread": spread, "spread_pct": spread_pct,
        "bid_qty": bid_qty, "ask_qty": ask_qty, "bid_value": bid_value, "ask_value": ask_value,
        "imbalance_pct": imbalance, "book_error": book_error,
        "bids": bid_rows, "asks": ask_rows,
    })


def nice_step(x):
    if not (x > 0 and math.isfinite(x)):
        return 1.0
    e = 10 ** math.floor(math.log10(x))
    for m in (1, 2, 2.5, 5, 10):
        if x <= m * e * 1.0000001:
            return m * e
    return 10 * e


@app.get("/api/footprint")
def api_footprint():
    tf = request.args.get("tf", "5m")
    bars = min(max(request.args.get("bars", 40, type=int), 1), 120)
    mult = min(max(request.args.get("mult", 1, type=int), 1), 50)
    if tf not in TIMEFRAMES or tf == "1w":
        return error("Footprint disponible de 10 secondes à 1 jour.", 400)
    try:
        symbol = normalize(request.args.get("symbol", ""))
        tape = live_tape(symbol)
        candles = get_candles(symbol, tf)[-bars:]
    except UnknownSymbol as e:
        return error(str(e), 404)
    except Exception as e:
        return error(f"Footprint indisponible : {e}", 502)
    if not candles:
        return error("Pas de bougies", 404)
    sec, first = SECONDS[tf], candles[0]["time"]
    tape.want(first * 1000)
    ranges = sorted(c["high"] - c["low"] for c in candles)
    mid = ranges[len(ranges) // 2] or candles[-1]["close"] * 0.0005
    step = nice_step(mid / 10) * mult
    cells = [dict() for _ in candles]
    for i, t, p, q, side in tape.snapshot(first * 1000):
        k = (t // 1000 - first) // sec
        if 0 <= k < len(candles):
            idx = int(math.floor(p / step + 1e-9))
            cell = cells[k].setdefault(idx, [0.0, 0.0])
            cell[side] += q                          # [vente agressive, achat agressif]
    out = []
    for c, lv in zip(candles, cells):
        rows = sorted(([i, v[0], v[1]] for i, v in lv.items()), reverse=True)
        poc = max(rows, key=lambda r: r[1] + r[2])[0] if rows else None
        buy, sell = sum(r[2] for r in rows), sum(r[1] for r in rows)
        out.append({"t": c["time"], "lv": rows, "poc": poc, "delta": buy - sell, "vol": buy + sell})
    return jsonify({"symbol": symbol, "tf": tf, "step": step, "from": tape.covered_from(), "filling": tape.filling,
                    "err": tape.err, "bars": out, "unit": split_pair(symbol)[0] if source_of(symbol) == "binance" else okx_unit(symbol)})


@app.get("/api/resolve")
def api_resolve():
    """Texte tapé par l'utilisateur -> symbole. MT5 est prioritaire quand il est connecté."""
    raw = request.args.get("symbol", "").strip()
    name = bridge.find(raw.replace("/", "")) if not raw.upper().startswith("MT5:") else None
    if name:
        return jsonify({"symbol": "MT5:" + name})
    try:
        return jsonify({"symbol": normalize(raw)})
    except UnknownSymbol as e:
        return error(str(e), 404)


# --------------------------------------------------------------------------- comptes
def json_body():
    """Accepte uniquement les requêtes envoyées par la page du terminal elle-même."""
    origin = request.headers.get("Origin")
    if not request.is_json or (origin and origin != "http://" + request.host):
        abort(403)
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


@app.get("/api/accounts")
def api_accounts():
    return jsonify({"mt5": bridge.account(), "binance": binance_account.account()})


@app.post("/api/mt5/login")
def api_mt5_login():
    body = json_body()
    login, password, server = (str(body.get(k, "")) for k in ("login", "password", "server"))
    if not (re.fullmatch(r"\d{1,18}", login.strip()) and password and server.strip()):
        return error("Remplis le numéro de compte (chiffres), le mot de passe et le serveur.", 400)
    bridge.login(int(login), password, server.strip())
    return jsonify(bridge.account())


@app.post("/api/mt5/connect")
def api_mt5_connect():
    json_body()
    bridge.connect()
    return jsonify(bridge.account())


@app.post("/api/mt5/logout")
def api_mt5_logout():
    json_body()
    bridge.disconnect()
    return jsonify(bridge.account())


def _number(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x > 0 else None


def trade_call(fn, *args):
    try:
        return jsonify({"ok": True, "message": fn(*args)})
    except TradeError as e:
        return error(str(e), 400)
    except Exception as e:
        return error(f"Erreur MT5 : {e}", 500)


@app.post("/api/trade/enable")
def api_trade_enable():
    b = json_body()
    return trade_call(bridge.set_trading, b.get("enabled") is True, b.get("allow_live") is True)


@app.post("/api/trade/order")
def api_trade_order():
    b = json_body()
    volume = _number(b.get("volume"))
    if not volume or not isinstance(b.get("symbol"), str):
        return error("Volume ou symbole invalide.", 400)
    return trade_call(bridge.order, b["symbol"], b.get("side"), volume, _number(b.get("sl")), _number(b.get("tp")))


@app.post("/api/trade/modify")
def api_trade_modify():
    b = json_body()
    return trade_call(bridge.modify, b.get("ticket"), _number(b.get("sl")), _number(b.get("tp")))


@app.post("/api/trade/close")
def api_trade_close():
    return trade_call(bridge.close, json_body().get("ticket"))


@app.get("/grid")
def grid():
    n = request.args.get("n", 4, type=int)
    if n not in (2, 4, 6, 8):
        n = 4
    cols = {2: 2, 4: 2, 6: 3, 8: 4}[n]
    cells = "".join(f'<iframe src="/?cell={i}" title="Graphique {i}"></iframe>' for i in range(1, n + 1))
    links = "".join(f'<a href="{"/" if k == 1 else "/grid?n=%d" % k}"{" class=on" if k == n else ""}>{k}</a>' for k in (1, 2, 4, 6, 8))
    return Response(GRID.replace("__COLS__", str(cols)).replace("__ROWS__", str(n // cols)).replace("__CELLS__", cells).replace("__LINKS__", links),
                    mimetype="text/html")


GRID = """<!doctype html><html lang="fr"><meta charset="utf-8"><title>Chakrounview · grille</title>
<style>
 body{margin:0;height:100vh;display:grid;grid-template-rows:34px 1fr;background:#131722;color:#d1d4dc;font:13px -apple-system,"Segoe UI",Roboto,sans-serif}
 header{display:flex;align-items:center;gap:8px;padding:0 10px;border-bottom:1px solid #2a2e39}
 header a{color:#d1d4dc;text-decoration:none;border:1px solid #2a2e39;border-radius:4px;padding:3px 10px;background:#1e222d}
 header a.on{background:#2962ff;border-color:#2962ff;color:#fff}
 main{display:grid;grid-template-columns:repeat(__COLS__,1fr);grid-template-rows:repeat(__ROWS__,1fr);gap:2px;min-height:0;background:#2a2e39}
 iframe{width:100%;height:100%;border:0;background:#131722;min-height:0}
</style>
<header><b>📈 Chakrounview</b> Graphiques : __LINKS__ <span style="color:#787b86">chaque graphique a son propre symbole, sa propre unité et ses propres réglages</span></header>
<main>__CELLS__</main></html>"""


@app.post("/api/binance/login")
def api_binance_login():
    body = json_body()
    key, secret = (str(body.get(k, "")).strip() for k in ("key", "secret"))
    if not (re.fullmatch(r"[A-Za-z0-9]{16,128}", key) and re.fullmatch(r"[A-Za-z0-9]{16,128}", secret)):
        return error("Clé API ou clé secrète au mauvais format.", 400)
    try:
        binance_account.login(key, secret)
    except Exception as e:
        return error(str(e), 401)
    return jsonify(binance_account.account())


@app.post("/api/binance/logout")
def api_binance_logout():
    json_body()
    binance_account.logout()
    return jsonify(binance_account.account())


@app.get("/api/search")
def api_search():
    q = request.args.get("q", "").strip()[:30]
    if not q:
        return jsonify([])
    needle = q.upper()
    results = [{"symbol": s, "name": n} for s, n in NAMES.items() if needle in s or needle in n.upper()]
    results += [{"symbol": k, "name": OKX_NAMES.get(k, k) + " · OKX temps réel"} for k in sorted(OKX_SYMBOLS, key=lambda k: (not k.startswith(needle), len(k)))
                if needle in k or needle in OKX_NAMES.get(k, "").upper()][:6]
    if needle in ALIASES:
        results.insert(0, {"symbol": ALIASES[needle], "name": NAMES.get(ALIASES[needle], needle)})
    try:
        for item in yf.Search(q, max_results=8).quotes:
            results.append({"symbol": item.get("symbol", ""),
                            "name": item.get("shortname") or item.get("longname") or ""})
    except Exception:
        pass
    pair = needle.replace("/", "")
    if is_pair(pair) and pair + "=X" not in NAMES:
        results.insert(0, {"symbol": pair + "=X", "name": pair[:3] + "/" + pair[3:]})
    results = bridge.search(pair) + results
    seen, unique = set(), []
    for r in results:
        if r["symbol"] and r["symbol"] not in seen:
            seen.add(r["symbol"])
            unique.append(r)
    return jsonify(unique[:12])


@app.get("/diagnostic")
def diagnostic():
    """Teste chaque source de données depuis cet ordinateur."""
    def yahoo(symbol):
        df = yf.Ticker(symbol).history(period="5d", interval="1h", auto_adjust=False, raise_errors=True)
        if df.empty:
            raise ValueError("réponse vide")
        return f"{len(df)} bougies, dernier prix {df['Close'].dropna().iloc[-1]:.5f}"

    def module():
        if mt5 is None:
            raise ImportError("pas installé (facultatif) : python -m pip install MetaTrader5")
        return "installé"

    tests = [("Crypto — Binance", lambda: f"BTCUSDT {binance_candles('BTCUSDT', '1m')[-1]['close']}"),
             ("Or — OKX", lambda: f"XAUUSD {okx_page(OKX_SYMBOLS['XAUUSD'], '1m')[0]['close']}"),
             ("Forex — Yahoo EUR/USD", lambda: yahoo("EURUSD=X")),
             ("Forex — Yahoo GBP/JPY", lambda: yahoo("GBPJPY=X")),
             ("Actions — Yahoo Apple", lambda: yahoo("AAPL")),
             ("Module MetaTrader 5", module)]

    def run(test):
        name, check = test
        try:
            return name, "✅", check()
        except Exception as e:
            return name, "❌", f"{type(e).__name__} : {e}"

    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = "".join(f"<tr><td>{html.escape(n)}</td><td>{ok}</td><td>{html.escape(str(d)[:300])}</td></tr>"
                       for n, ok, d in pool.map(run, tests))
    return Response(f"""<!doctype html><meta charset="utf-8"><title>Diagnostic Chakrounview</title>
<body style="font:15px sans-serif;padding:24px;background:#131722;color:#d1d4dc">
<h2>Diagnostic Chakrounview</h2><table cellpadding="8">{rows}</table>
<p>Si une ligne est en ❌, envoie une capture de cette page.</p>""", mimetype="text/html")


@app.get("/")
def index():
    page = PAGE.replace("__TIMEFRAMES__", json.dumps(TIMEFRAMES)).replace("__PERIODS__", json.dumps(PERIODS))
    return Response(page, mimetype="text/html")


# --------------------------------------------------------------------------- interface
PAGE = r"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Chakrounview</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='14' fill='%232962ff'/%3E%3Cpath d='M45 20a17 17 0 1 0 0 24' fill='none' stroke='%23fff' stroke-width='5' stroke-linecap='round'/%3E%3C/svg%3E">
<script src="https://unpkg.com/lightweight-charts@5.0.8/dist/lightweight-charts.standalone.production.js"></script>
<style>
  :root { --bg:#131722; --panel:#1e222d; --line:#2a2e39; --text:#d1d4dc; --dim:#787b86; --blue:#2962ff; --up:#26a69a; --down:#ef5350; }
  body.light { --bg:#ffffff; --panel:#f0f3fa; --line:#e0e3eb; --text:#131722; --dim:#6a6d78; }
  * { box-sizing:border-box; }
  body { margin:0; height:100vh; display:grid; grid-template-rows:auto 1fr 26px; background:var(--bg); color:var(--text);
         font:13px -apple-system,"Segoe UI",Roboto,sans-serif; overflow:hidden; }
  header { display:flex; flex-wrap:wrap; align-items:center; gap:6px; padding:6px 10px; border-bottom:1px solid var(--line); }
  .logo { font-weight:700; margin-right:6px; }
  input, select, button { background:var(--panel); color:var(--text); border:1px solid var(--line); border-radius:4px; padding:5px 9px; font:inherit; }
  button { cursor:pointer; } button:hover { border-color:var(--dim); }
  button.on { background:var(--blue); border-color:var(--blue); color:#fff; }
  .sep { width:1px; height:22px; background:var(--line); margin:0 4px; }
  .drop { position:relative; }
  .menu { display:none; position:absolute; top:32px; left:0; z-index:30; background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:6px; min-width:230px; max-height:70vh; overflow:auto; box-shadow:0 8px 24px #0008; }
  .menu.open { display:block; }
  .menu label, .menu div { display:flex; gap:8px; justify-content:flex-start; padding:5px 8px; cursor:pointer; border-radius:4px; white-space:nowrap; }
  .menu label:hover, .menu div:hover { background:var(--line); }
  .menu small { color:var(--dim); margin-left:auto; padding-left:12px; }
  #indMenu { min-width:270px; max-width:min(390px, calc(100vw - 24px)); }
  #indMenu .ind-row { display:flex; align-items:center; gap:5px; padding:2px 3px; border-radius:4px; white-space:normal; }
  #indMenu .ind-row:hover { background:var(--line); }
  #indMenu .ind-toggle { display:flex; align-items:center; gap:7px; flex:1; min-width:0; padding:3px 4px; cursor:pointer; }
  #indMenu .ind-toggle input { margin:0; flex:none; }
  #indMenu .ind-label { overflow:hidden; text-overflow:ellipsis; }
  #indMenu .ind-gear { flex:none; min-width:28px; padding:3px 6px; line-height:1.2; background:transparent; }
  .indicator-settings-popover { position:fixed; z-index:10001; width:278px; max-width:calc(100vw - 16px); max-height:76vh; overflow:auto; padding:10px; background:var(--panel); color:var(--text); border:1px solid var(--blue); border-radius:8px; box-shadow:0 12px 36px #000b; }
  .isp-head { display:flex; align-items:center; justify-content:space-between; gap:8px; padding-bottom:7px; margin-bottom:7px; border-bottom:1px solid var(--line); font-weight:700; }
  .isp-head button { padding:1px 7px; }
  .isp-row { display:flex; align-items:center; justify-content:space-between; gap:8px; padding:5px 0; font-size:12px; }
  .isp-row > span { min-width:0; color:var(--text); }
  .isp-row input[type=color] { width:46px; height:25px; padding:1px; cursor:pointer; }
  .isp-row input[type=number] { width:76px; min-width:0; padding:3px 5px; }
  .isp-row select { max-width:132px; padding:3px 5px; }
  .isp-note { display:block; margin-top:7px; color:var(--dim); font-size:10px; line-height:1.4; }
  main { display:grid; grid-template-columns:46px 1fr var(--aside, 290px); min-height:0; }
  aside { position:relative; }
  #wlSplit { position:absolute; left:0; top:0; bottom:0; width:5px; cursor:col-resize; z-index:5; } #wlSplit:hover { background:var(--blue); opacity:.6; }
  #wlStrip { display:none; flex-direction:column; align-items:center; gap:10px; padding-top:6px; }
  #wlStrip span { writing-mode:vertical-rl; color:var(--dim); font-size:11px; letter-spacing:.08em; text-transform:uppercase; }
  #wlStrip button { padding:6px 4px; }
  body.wlmin main { grid-template-columns:46px 1fr 30px; }
  body.wlmin aside > *:not(#wlStrip) { display:none !important; }
  body.wlmin #wlStrip { display:flex; }
  nav { border-right:1px solid var(--line); display:flex; flex-direction:column; align-items:center; gap:1px; padding:3px 0; overflow-y:auto; min-height:0; scrollbar-width:thin; }
  nav button { flex:none; width:34px; height:27px; padding:0; display:flex; align-items:center; justify-content:center; background:transparent; border-color:transparent; color:var(--text); }
  nav button:hover { background:var(--panel); }
  nav button.on { background:var(--blue); color:#fff; }
  nav hr { flex:none; width:26px; border:0; border-top:1px solid var(--line); margin:2px 0; }
  #drawMenu { max-height:calc(100vh - 100px); }
  #drawMenu div span { display:flex; align-items:center; }
  #drawMenu hr { border:0; border-top:1px solid var(--line); }
  .logo small { font-weight:400; color:var(--dim); }
  #stage { position:relative; min-width:0; min-height:0; }
  #chart { position:absolute; inset:0; z-index:1; }
  #heat { position:absolute; inset:0; z-index:0; width:100%; height:100%; pointer-events:none; display:none; }
  #ordLayer { position:absolute; top:0; left:0; z-index:5; pointer-events:none; overflow:hidden; }
  .oc { position:absolute; right:6px; transform:translateY(-50%); display:none; align-items:center; gap:3px; height:18px; padding:0 3px 0 6px; border-radius:3px; color:#fff; font-size:11px; font-weight:600; white-space:nowrap; pointer-events:auto; cursor:ns-resize; user-select:none; touch-action:none; box-shadow:0 1px 4px #0006; }
  .oc button { padding:0 5px; height:14px; font-size:10px; line-height:12px; border:0; background:#0005; color:#fff; border-radius:2px; cursor:pointer; }
  .oc button:hover { background:#000a; }
  #zbar { position:absolute; left:50%; bottom:34px; transform:translateX(-50%); z-index:6; display:flex; align-items:center; gap:2px; padding:3px; background:var(--panel); border:1px solid var(--line); border-radius:6px; opacity:.5; transition:opacity .15s; }
  #zbar:hover { opacity:1; }
  #zbar button { min-width:28px; padding:2px 6px; font-size:13px; line-height:1.2; }
  #zbar .zs { width:1px; height:18px; background:var(--line); margin:0 3px; }
  #scalp { position:fixed; z-index:40; overflow:auto; min-width:200px; width:246px; display:none; background:var(--panel); border:1px solid var(--line); border-radius:8px; box-shadow:0 6px 22px #000a; font-size:12px; padding:6px 8px; }
  #scalp .sh { display:flex; align-items:center; gap:6px; margin-bottom:4px; } #scalp .sh select { flex:1; padding:2px 4px; } #scalp .sh button { padding:0 8px; }
  #scalp .sr { display:flex; align-items:center; gap:4px; margin:4px 0; } #scalp .sr span { color:var(--dim); } #scalp .sr input { width:62px; min-width:0; padding:3px 5px; text-align:right; }
  #scalp .sr.two button { flex:1; font-weight:700; padding:6px 4px; color:#fff; display:flex; flex-direction:column; align-items:center; line-height:1.15; }
  #scalp .sr.two small { font-weight:400; font-size:11px; opacity:.9; color:#fff; }
  #scalp .sell { background:#ef5350; border-color:#ef5350; } #scalp .buy { background:#26a69a; border-color:#26a69a; }
  #scalp .sr button:not(.sell):not(.buy) { flex:1; padding:3px 4px; font-size:11px; } #scalp .sr:nth-child(2) button, #scalp .sr:nth-child(3) button { flex:none; }
  #scInfo { margin:4px 0; line-height:1.5; font-variant-numeric:tabular-nums; } #scInfo button { width:100%; margin-top:4px; }
  #scalp label.sc { display:flex; gap:6px; align-items:flex-start; margin:3px 0; color:var(--dim); font-size:11px; } #scalp small { color:var(--dim); font-size:10.5px; line-height:1.35; display:block; margin-top:4px; }
  #ctx { position:absolute; z-index:20; display:none; background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:4px; box-shadow:0 6px 22px #000a; min-width:200px; }
  #ctx div { padding:6px 10px; cursor:pointer; border-radius:4px; white-space:nowrap; } #ctx div:hover { background:var(--line); }
  body.maxi aside { display:none; } body.maxi main { grid-template-columns:46px 1fr; }
  body.cell #zbar { bottom:30px; } body.cell #zbar .zs, body.cell #zAbs, body.cell #zHeat { display:none; }
  #overlay { position:absolute; top:0; left:0; z-index:3; pointer-events:none; overflow:hidden; }
  #stage { touch-action:none; }
  #stage.drawing #chart * { cursor:crosshair !important; }
  #stage.over #chart * { cursor:move !important; }
  #hint, #styleBar { position:absolute; top:8px; right:90px; z-index:6; display:none; background:var(--panel); border:1px solid var(--line); border-radius:6px; box-shadow:0 4px 14px #0006; }
  #hint { padding:6px 10px; font-size:12px; border-color:var(--blue); pointer-events:none; }
  #styleBar { flex-wrap:wrap; align-items:center; gap:4px; padding:5px 8px; max-width:70%; }
  #styleBar b { margin-right:6px; font-size:12px; }
  #styleBar button { padding:2px 7px; font-size:12px; }
  #styleBar button.swatch { width:18px; height:18px; padding:0; border-radius:50%; border:1px solid #888; }
  #styleBar button.swatch.on { outline:2px solid var(--blue); outline-offset:1px; }
  #styleBar input[type=color] { width:30px; height:22px; padding:1px; cursor:pointer; }
  #textBox { position:absolute; z-index:7; display:none; width:220px; border-color:var(--blue); }
  #legend { position:absolute; top:6px; left:10px; right:90px; z-index:4; pointer-events:none; font-variant-numeric:tabular-nums; line-height:1.7; }
  #legend b { font-size:15px; margin-right:8px; }
  #legend span { margin-right:9px; }
  #countdown { position:absolute; z-index:4; display:none; pointer-events:none; text-align:center; color:#fff; font-size:11px; padding:1px 0; border-radius:2px; font-variant-numeric:tabular-nums; }
  #message { position:absolute; top:45%; left:50%; transform:translate(-50%,-50%); z-index:5; background:var(--panel); border:1px solid var(--down); border-radius:6px; padding:12px 18px; max-width:80%; display:none; }
  aside { border-left:1px solid var(--line); overflow-y:auto; min-height:0; }
  aside h3 { display:flex; justify-content:space-between; align-items:center; margin:0; padding:8px 10px; font-size:11px; color:var(--dim); text-transform:uppercase; border-bottom:1px solid var(--line); border-top:1px solid var(--line); }
  #addBox { display:none; padding:6px 10px; } #addBox.open { display:block; } #addBox input { width:100%; }
  #addBox .menu { left:10px; right:10px; top:40px; }
  .row { display:grid; grid-template-columns:1fr auto 64px 16px; gap:6px; align-items:center; padding:6px 10px; cursor:pointer; font-variant-numeric:tabular-nums; }
  .row:hover, .row.active { background:var(--panel); }
  .row small { display:block; color:var(--dim); font-size:11px; max-width:120px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .row .x { color:var(--dim); opacity:.35; font-size:16px; text-align:center; } .row .x:hover { opacity:1; color:var(--down); }
  .num { text-align:right; }
  .up { color:var(--up); } .down { color:var(--down); }
  .block { padding:8px 10px; line-height:1.6; } .block small { color:var(--dim); }
  .kv { display:flex; justify-content:space-between; gap:8px; }
  .badge { font-size:10px; font-weight:700; padding:1px 6px; border-radius:3px; background:var(--blue); color:#fff; }
  .drawer { display:none; position:fixed; z-index:40; left:auto; top:56px; width:340px; min-width:260px; min-height:140px; max-width:calc(100vw - 6px); overflow:auto; background:var(--bg); border:1px solid var(--line); border-radius:8px; box-shadow:0 12px 40px #000b; padding:0 14px 14px; }
  .drawer > .field:first-child { position:sticky; top:0; z-index:3; background:var(--panel); margin:0 -14px 6px; padding:8px 14px; cursor:move; user-select:none; border-bottom:1px solid var(--line); }
  .drawer.min { height:auto !important; overflow:hidden; max-height:38px; }
  .drawer .field { flex-wrap:wrap; gap:4px 8px; }
  .drawer.moving, #scalp.moving { opacity:.9; user-select:none; }
  .rz { position:fixed; z-index:41; touch-action:none; }
  .rz-n, .rz-s { cursor:ns-resize; } .rz-e, .rz-w { cursor:ew-resize; } .rz-ne, .rz-sw { cursor:nesw-resize; } .rz-nw, .rz-se { cursor:nwse-resize; }
  .rz:hover { background:var(--blue); opacity:.5; }
  #scalp .sh { cursor:move; user-select:none; }
  #tfBox { position:fixed; left:50%; top:28%; transform:translateX(-50%); z-index:9500; display:none; background:var(--panel); border:1px solid var(--blue); border-radius:8px; padding:10px 18px; text-align:center; box-shadow:0 10px 40px #000c; min-width:170px; pointer-events:none; }
  #tfBox .tfv { font-size:28px; font-weight:700; letter-spacing:1px; margin:2px 0; font-variant-numeric:tabular-nums; } #tfBox .tfh { font-size:11px; color:var(--dim); } #tfBox .tfe { font-size:11px; color:var(--down); }
  #journal .jrbar { display:flex; gap:6px; flex-wrap:wrap; margin:6px 0; } #journal .jrbar select, #journal .jrbar input { flex:1; min-width:110px; }
  #jrErr div { font-size:11px; color:var(--dim); margin:3px 0; line-height:1.4; }
  #jrStats { display:grid; grid-template-columns:repeat(auto-fill,minmax(105px,1fr)); gap:6px; margin:8px 0; }
  #journal .jk { background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:5px 8px; display:flex; flex-direction:column; font-size:11px; } #journal .jk span { color:var(--dim); } #journal .jk b { font-size:13px; }
  #journal .up { color:var(--up); } #journal .down { color:var(--down); }
  #jrEq { width:100%; height:70px; background:var(--panel); border:1px solid var(--line); border-radius:6px; display:none; margin-bottom:6px; }
  #jrForm { display:none; background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:8px; margin:6px 0; } #jrForm .jfl { display:flex; gap:4px; flex-wrap:wrap; margin-bottom:6px; } #jrForm button { margin-right:6px; }
  #journal .je { border:1px solid var(--line); border-radius:6px; margin:5px 0; background:var(--panel); }
  #journal .jh { display:flex; gap:8px; align-items:center; padding:6px 8px; cursor:pointer; flex-wrap:wrap; font-size:12px; } #journal .jh:hover { background:#ffffff0a; }
  #journal .jd { color:var(--dim); font-size:11px; } #journal .jsd { font-size:10px; font-weight:700; } #journal .jstar { color:#f5b301; margin-left:auto; }
  #journal .jsub { padding:0 8px 6px; font-size:11px; color:var(--dim); }
  #journal .jed { padding:4px 8px 10px; border-top:1px solid var(--line); } #journal .jf { display:flex; gap:8px; align-items:center; margin:4px 0; } #journal .jf > span { width:70px; color:var(--dim); font-size:11px; flex:none; } #journal .jf input, #journal .jf select { flex:1; min-width:0; }
  #journal .jed textarea { width:100%; margin:4px 0 8px; box-sizing:border-box; resize:vertical; background:var(--bg); color:var(--text); border:1px solid var(--line); border-radius:4px; padding:6px; font:inherit; }
  #journal .jstars button { background:none; border:0; color:#f5b301; font-size:17px; padding:0 2px; cursor:pointer; }
  .drawer.open { display:block; }
  .drawer h4 { margin:18px 0 6px; font-size:11px; color:var(--dim); text-transform:uppercase; }
  .drawer form input, .drawer .wide { display:block; width:100%; margin:6px 0; }
  .drawer small { color:var(--dim); }
  .group { padding:9px 10px 3px; font-size:10px; font-weight:700; letter-spacing:.06em; color:var(--dim); text-transform:uppercase; }
  footer a { color:var(--dim); }
  .field { display:flex; justify-content:space-between; align-items:center; gap:10px; padding:3px 0; }
  .field input[type=color] { width:44px; height:24px; padding:1px; cursor:pointer; }
  .field input[type=number] { width:58px; padding:3px 6px; }
  .inputs { display:flex; gap:4px; align-items:center; }
  .presets { display:flex; flex-wrap:wrap; gap:6px; }
  footer { display:flex; justify-content:space-between; align-items:center; padding:0 10px; border-top:1px solid var(--line); color:var(--dim); font-size:11px; }
  #toasts { position:fixed; right:16px; bottom:40px; z-index:9000; display:flex; flex-direction:column; gap:8px; }
  .toast { background:var(--blue); color:#fff; padding:12px 16px; border-radius:6px; box-shadow:0 6px 20px #0008; }
  .menu .mh { color:var(--dim); font-size:10px; text-transform:uppercase; cursor:default; padding-top:8px; } .menu .mh:hover { background:none; }
  .bk { display:grid; grid-template-columns:1fr 1.2fr 1fr; gap:4px; padding:2px 6px; font-size:12px; font-variant-numeric:tabular-nums; } .bk span+span, .bk small+small { text-align:right; }
  #flow .field input { width:90px; }
  .flow-tabs { flex-wrap:wrap; }
  .delta-cards { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:6px; margin:6px 0 10px; }
  .delta-card { min-width:0; border:1px solid var(--line); background:var(--panel); border-radius:6px; padding:7px 9px; }
  .delta-card span { display:block; color:var(--dim); font-size:10px; text-transform:uppercase; letter-spacing:.04em; }
  .delta-card b { display:block; margin-top:3px; font-size:14px; font-variant-numeric:tabular-nums; overflow-wrap:anywhere; }
  #deltaDepth { max-height:190px; overflow:auto; }
  #totalsPanel { display:none; position:absolute; z-index:8; left:10px; right:10px; bottom:7px; align-items:center; gap:8px; padding:6px 9px; border:1px solid var(--line); border-radius:7px; background:color-mix(in srgb, var(--panel) 94%, transparent); box-shadow:0 4px 16px #0007; font-size:11px; font-variant-numeric:tabular-nums; }
  #totalsPanel.open { display:flex; }
  #totalsPanel .totals-label { color:var(--dim); font-weight:700; white-space:nowrap; }
  #totalsPanel .total-item { display:flex; flex-direction:column; min-width:0; gap:2px; }
  #totalsPanel .total-item span { color:var(--dim); font-size:9px; text-transform:uppercase; }
  #totalsPanel .total-item b { font-size:12px; white-space:nowrap; }
  #totalsPanel button { margin-left:auto; padding:1px 6px; }
  body.totals-on #zbar { bottom:76px; }
  body.cell aside, body.cell .gridOnly { display:none; } body.cell main { grid-template-columns:46px 1fr; }
  body.cell header { padding:3px 6px; gap:3px; } body.cell header button, body.cell header select, body.cell header input { padding:2px 5px; font-size:11px; }
  body.cell footer { font-size:10px; white-space:nowrap; overflow:hidden; } body.cell footer > span:last-child { display:none; } body.cell #legend { font-size:11px; line-height:1.4; } body.cell #legend b { font-size:12px; } body.cell .logo { display:none; }
  #splash { position:fixed; inset:0; z-index:100; background:#131722; color:#d1d4dc; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:14px; animation:splashOut .6s ease 1.8s forwards; }
  #splash svg { width:128px; height:128px; animation:splashPop .9s cubic-bezier(.2,.9,.3,1.2); } #splash b { font-size:38px; letter-spacing:.5px; animation:splashPop 1s ease; } #splash b span, .logo .v { color:#26a69a; } #splash small { color:#787b86; }
  @keyframes splashOut { to { opacity:0; visibility:hidden; } } @keyframes splashPop { from { transform:scale(.6); opacity:0; } }
  .logo { display:flex; align-items:center; gap:4px; } .logo .lg { width:22px; height:22px; } body.cell #splash { display:none; }
  @media (max-width:850px) { main { grid-template-columns:46px 1fr; } aside { display:none; } }
</style>
</head>
<body>
<svg style="position:absolute;width:0;height:0" aria-hidden="true"><symbol id="logo" viewBox="0 0 64 64"><defs><linearGradient id="lgG" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2962ff"/><stop offset="1" stop-color="#26a69a"/></linearGradient></defs><rect width="64" height="64" rx="14" fill="url(#lgG)"/><path d="M45 20a17 17 0 1 0 0 24" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round"/><g stroke="#fff" stroke-width="3" stroke-linecap="round"><line x1="26" y1="22" x2="26" y2="43"/><line x1="36" y1="18" x2="36" y2="38"/></g><rect x="22.5" y="28" width="7" height="10" rx="1.5" fill="#fff"/><rect x="32.5" y="22" width="7" height="10" rx="1.5" fill="#fff" fill-opacity=".85"/></symbol></svg>
<div id="splash"><svg><use href="#logo"/></svg><b>Chakroun<span>view</span></b><small>Terminal de trading</small></div>

<header>
  <span class="logo"><svg class="lg"><use href="#logo"/></svg><b>Chakroun<span class="v">view</span></b> <small>v16</small></span>
  <div class="drop">
    <input id="search" placeholder="Symbole : XAUUSD, GBPJPY, BTC…" autocomplete="off" size="20">
    <div class="menu" id="results"></div>
  </div>
  <span class="sep"></span>
  <span id="tfs"></span>
  <span class="sep"></span>
  <select id="type" title="Type de graphique">
    <option value="candles">Chandeliers</option><option value="heikin">Heikin Ashi</option>
    <option value="bars">Barres OHLC</option><option value="line">Ligne</option><option value="area">Aire</option>
    <option value="renko">Renko</option><option value="range">Range</option>
    <option value="tick">Tick (approché)</option><option value="volumeBars">Volume</option>
  </select>
  <div class="drop"><button id="colorBtn">🎨 Couleurs ▾</button><div class="menu" id="colorMenu"></div></div>
  <div class="drop"><button id="indBtn">Indicateurs ▾</button><div class="menu" id="indMenu"></div></div>
  <button id="logBtn" title="Échelle logarithmique">Log</button>
  <div class="drop"><button id="drawBtn">✏️ Dessin ▾</button><div class="menu" id="drawMenu"></div></div>
  <button id="alertBtn">🔔 Alerte</button>
  <button id="setBtn">⚙ Réglages</button>
  <button id="accBtn">👤 Comptes</button>
  <button id="flowBtn">📊 Flux</button>
  <button id="totalsBtn" title="Afficher / masquer les totaux Delta et Bid/Ask">Σ Totals</button>
  <button id="tradeBtn">💱 Trader</button>
  <button id="vpmBtn" title="Profils de volume par bougie M30, H1, H4…">📊 Profils MTF</button>
  <button id="jrBtn" title="Journal de trading lié à chaque compte">📓 Journal</button>
  <button id="scalpBtn" title="Ordres rapides sur le graphique (compte démo ou MT5)">⚡ Scalp</button>
  <button id="botBtn">🤖 Bot / Démo</button>
  <div class="drop gridOnly"><button id="gridBtn">▦ Grilles ▾</button><div class="menu" id="gridMenu"></div></div>
</header>
<main>
  <nav id="tools"></nav>
  <div id="stage">
    <canvas id="heat"></canvas>
    <div id="chart"></div>
    <svg id="overlay"></svg><div id="ordLayer"></div><button id="dpX" title="Supprimer le profil delta" style="display:none;position:absolute;top:6px;right:78px;z-index:6;padding:1px 7px;font-size:11px;cursor:pointer">Δ ✕</button>
    <div id="legend"></div>
    <div id="totalsPanel" aria-live="polite"></div>
    <div id="countdown" title="Temps restant avant la clôture de la bougie"></div>
    <div id="hint"></div>
    <div id="styleBar"></div>
    <input id="textBox" placeholder="Ton texte puis Entrée" maxlength="120" autocomplete="off">
    <div id="message"></div>
    <div id="zbar">
      <button id="zOut" title="Dézoomer (touche −)">−</button><button id="zIn" title="Zoomer (touche +)">+</button>
      <button id="zYOut" title="Dézoomer verticalement">↕−</button><button id="zYIn" title="Zoomer verticalement">↕+</button>
      <button id="zReset" title="Retour à l'échelle initiale (touche 0)">⟲</button>
      <button id="zMax" title="Agrandir le graphique en plein écran (touche F)">⛶</button>
      <span class="zs"></span>
      <button id="zAbs" title="Absorptions : afficher / retirer">◎ ABS</button><button id="zHeat" title="Heatmap de liquidité : afficher / retirer">🔥 Heat</button><button id="zVp" title="Profils de volume MTF : afficher / retirer">VP</button>
      <input id="zBub" type="range" min="0.3" max="3" step="0.05" title="Taille des bulles" style="width:70px;display:none">
    </div>
    <div id="scalp">
      <div class="sh"><b>⚡ Scalp</b><select id="scMode"><option value="demo">Compte démo</option><option value="mt5">MetaTrader 5</option></select><button id="scX" title="Réduire">–</button></div>
      <div class="sr"><span>Lots</span><button id="scLm">−</button><input id="scVol" inputmode="decimal"><button id="scLp">+</button></div>
      <div class="sr"><span>SL</span><input id="scSl" inputmode="decimal" placeholder="dist."><span>TP</span><input id="scTp" inputmode="decimal" placeholder="dist."><button id="scAtr" title="SL = 1 ATR, TP = 1,5 ATR">ATR</button></div>
      <div class="sr two"><button id="scSell" class="sell">VENDRE<small id="scBid"></small></button><button id="scBuy" class="buy">ACHETER<small id="scAsk"></small></button></div>
      <div class="sr"><button id="scBe" title="Place le stop loss au prix d'entrée">SL → entrée</button><button id="scRev">Inverser</button><button id="scAll">Tout fermer</button></div>
      <div id="scInfo"></div>
      <label class="sc"><input id="scHot" type="checkbox"><span>Raccourcis : Shift+B achat · Shift+S vente · Shift+X tout fermer</span></label>
      <label class="sc" id="scConfWrap"><input id="scConf" type="checkbox"><span>Confirmer chaque ordre (compte MT5 démo)</span></label>
      <small>SL / TP = distance en prix (vide = aucun). Clic droit sur le graphique : ordre limite ou stop (démo). Glisse les étiquettes SL / TP / ordre pour les déplacer.</small>
    </div>
    <div id="ctx"></div>
  </div>
  <aside>
    <div id="wlSplit" title="Glisse pour changer la largeur"></div>
    <div id="wlStrip"><button id="wlOpen" title="Afficher la watchlist (touche W)">◀</button><span>Watchlist</span></div>
    <h3>Watchlist <span><button id="addBtn" title="Ajouter un symbole">+ Ajouter</button> <button id="wlClose" title="Réduire la watchlist (touche W)">▶</button></span></h3>
    <div id="addBox" class="drop">
      <input id="addInput" placeholder="Symbole à ajouter puis Entrée" autocomplete="off">
      <div class="menu" id="addResults"></div>
    </div>
    <div id="watch"></div>
    <h3>Mes comptes <span id="accDot">○</span></h3>
    <div id="summary"></div>
    <h3>Alertes</h3>
    <div id="alerts"></div>
  </aside>
</main>
<footer><span id="status">Connexion…</span><span><a href="/diagnostic" target="_blank">Diagnostic</a> · graphiques : lightweight-charts (Apache 2.0) · <span id="clock"></span></span></footer>
<div id="settings" class="drawer"></div>
<div id="trade" class="drawer">
  <div class="field"><b>Trading MetaTrader 5</b><button id="tradeClose">Fermer ✕</button></div>
  <div id="tradeBody"></div>
</div>
<div id="bot" class="drawer">
  <div class="field"><b>Compte démo et bot scalper</b><button id="botClose">Fermer ✕</button></div>
  <div class="field"><b id="botTopState">○ Bot scalper arrêté</b><button id="botGoTop" class="on">Activer le bot</button></div>
  <small>Compte virtuel : les ordres suivent les vrais prix du marché, aucun argent réel ne bouge. Spread simulé, SL et TP exacts, marge selon le levier.</small>
  <h4>Compte démo</h4>
  <div class="field"><select id="paSel"></select><button id="paNew">+ Nouveau</button></div>
  <div id="paNewBox" class="block" style="display:none">
    <input id="paName" class="wide" placeholder="Nom du compte" value="Démo 1">
    <input id="paBal" class="wide" inputmode="decimal" value="10000" placeholder="Solde de départ ($)">
    <div class="field"><span>Levier</span><select id="paLev"><option>1</option><option>5</option><option>10</option><option>20</option><option>30</option><option>50</option><option selected>100</option><option>200</option><option>500</option></select></div>
    <button id="paCreate" class="on">Créer le compte démo</button>
  </div>
  <div id="paStats" class="block"></div>
  <div class="field"><button id="paReset">Remettre à zéro</button><button id="paDel">Supprimer</button></div>
  <h4>Ordre manuel (graphique affiché)</h4>
  <input id="paVol" class="wide" inputmode="decimal" value="0.10" placeholder="Volume (lots)">
  <input id="paSl" class="wide" inputmode="decimal" placeholder="Stop loss (prix, vide = aucun)">
  <input id="paTp" class="wide" inputmode="decimal" placeholder="Take profit (prix, vide = aucun)">
  <div class="field"><button id="paBuy" class="on">ACHETER</button><button id="paSell" style="background:#ef5350;border-color:#ef5350;color:#fff">VENDRE</button></div>
  <h4>Positions ouvertes</h4><div id="paPos"></div>
  <h4>Dernières clôtures</h4><div id="paHist"></div>
  <h4>Bot scalper</h4>
  <small>Stratégie : repli dans la tendance (EMA 9/21, RSI 7, stop = ATR). Il ne trade que sur le compte démo choisi ci-dessus.</small>
  <input id="botSyms" class="wide" placeholder="Symboles (ex. BTCUSDT, XAUUSD)">
  <div class="field"><span>Unité de temps</span><select id="botTf"><option>1m</option><option>5m</option><option>15m</option></select></div>
  <div class="field"><span>Risque par trade (%)</span><input id="botRisk" inputmode="decimal" value="0.5" style="width:70px"></div>
  <div class="field"><span>Cible / stop (R:R)</span><input id="botRr" inputmode="decimal" value="1.5" style="width:70px"></div>
  <div class="field"><span>Stop = x ATR</span><input id="botAtr" inputmode="decimal" value="1" style="width:70px"></div>
  <div class="field"><span>Positions max</span><input id="botPos" inputmode="numeric" value="3" style="width:70px"></div>
  <div class="field"><span>Perte max du jour (%)</span><input id="botLoss" inputmode="decimal" value="3" style="width:70px"></div>
  <label style="display:flex;gap:8px;padding:4px 0"><input id="botBe" type="checkbox" checked><span>Stop au prix d'entrée à +1R</span></label>
  <div class="field"><button id="botGo" class="on">Démarrer le bot</button><button id="botTest">Backtest</button></div>
  <div id="botBack" class="block" style="display:none"></div>
  <div id="botState" class="block"></div><div id="botLog"></div>
  <h4>Compte démo MetaTrader 5</h4>
  <small>MT5 ne permet pas de créer un compte depuis un programme. Crée-le dans MT5 (Fichier, Ouvrir un compte) ou chez ton broker, puis connecte-le dans « Comptes ». Ce bot ne passe jamais d'ordre sur MT5.</small>
</div>
<div id="flow" class="drawer">
  <div class="field"><b>Flux de marché</b><button id="flowClose">Fermer ✕</button></div>
  <div class="field flow-tabs"><button id="tabBook" class="on">Carnet d'ordres</button><button id="tabTrades">Gros ordres</button><button id="tabFp">Footprint</button><button id="tabDelta">Δ Bid/Ask</button><button id="tabAb">◎ Absorption</button><button id="tabHeat">🔥 Heatmap</button><button id="tabSnd">🔔 Sons</button></div>
  <div id="bookPane"></div>
  <div id="deltaPane" style="display:none">
    <div class="field"><span>Période des exécutions</span><select id="deltaWindow"><option value="1">1 minute</option><option value="5">5 minutes</option><option value="15">15 minutes</option><option value="60">1 heure</option><option value="240">4 heures</option><option value="1440">24 heures</option></select></div>
    <div class="field"><span>Niveaux Bid/Ask à totaliser</span><select id="deltaLevels"><option value="5">5 niveaux</option><option value="10">10 niveaux</option><option value="20">20 niveaux</option><option value="50">50 niveaux</option></select></div>
    <div id="deltaStatus" class="block"></div>
    <h4>Delta des exécutions</h4><div id="deltaCards" class="delta-cards"></div>
    <h4>Bid / Ask — carnet actuel</h4><div id="deltaBookCards" class="delta-cards"></div>
    <div id="deltaDepth"></div>
    <small>Le Delta est calculé à partir des transactions agressives observées pendant la période choisie. Le Bid/Ask mesure la liquidité actuellement affichée dans le carnet ; ce n'est pas le volume réellement exécuté.</small>
  </div>
  <div id="sndPane" style="display:none">
    <label class="field"><span>Sons activés</span><input id="sndOn" type="checkbox"></label>
    <div class="field"><span>Type de son</span><select id="sndMode"><option value="voice">Voix humaine</option><option value="beep">Bips</option></select></div>
    <div class="field"><span>Langue de la voix</span><select id="sndLang"><option value="en">Anglais : Buy / Sell</option><option value="fr">Français : Achat / Vente</option></select></div>
    <div class="field"><span>Vitesse de la voix</span><input id="sndRate" type="range" min="8" max="25" style="width:120px"></div>
    <label class="field"><span>Dire aussi la quantité</span><input id="sndQty" type="checkbox"></label>
    <small>Par défaut : un ordre de 10 000 USDT ou plus = Buy / Sell, 50 000 ou plus = Big Buy / Big Sell. Voix : chaque ordre qui passe le filtre est prononcé, dans l'ordre (en cas de retard, seuls les gros ordres ne sont jamais sautés). Le filtre « Quantité minimale » de l'onglet Gros ordres s'applique aussi aux voix.</small>
    <div class="field"><span>Volume</span><input id="sndVol" type="range" min="0" max="100" style="width:150px"></div>
    <small id="sndNote">Clique une fois n'importe où sur la page pour que le navigateur autorise le son.</small>
    <h4>Gros ordres (exécutions)</h4>
    <label class="field"><span>Activer</span><input id="sndT" type="checkbox"></label>
    <div class="field"><span>Buy / Sell dès (valeur en USDT)</span><input id="sndTs" inputmode="decimal" placeholder="10000" style="width:90px"></div>
    <div class="field"><span>Big Buy / Big Sell dès (USDT)</span><input id="sndTb" inputmode="decimal" placeholder="50000" style="width:90px"></div>
    <div class="field" id="sndTk"></div>
    <h4>Carnet d'ordres (murs)</h4>
    <label class="field"><span>Activer</span><input id="sndB" type="checkbox"></label>
    <div class="field"><span>Mur dès (× la taille moyenne)</span><input id="sndBw" inputmode="decimal" style="width:70px"></div>
    <div class="field"><span>Gros mur dès (×)</span><input id="sndBg" inputmode="decimal" style="width:70px"></div>
    <div class="field" id="sndBk"></div>
    <small>Mur acheteur = son d'achat, mur vendeur = son de vente. Un son ne se déclenche que pour un mur qui vient d'apparaître. Les valeurs sont dans la devise de cotation (USDT pour le crypto et l'or).</small>
  </div>
  <div id="abPane" style="display:none">
    <div class="field"><button id="abOn">Activer les absorptions</button></div>
    <div class="field"><span>Sensibilité</span><select id="abSens"><option value="faible">Faible (peu de signaux, très nets)</option><option value="normale">Normale</option><option value="forte">Forte (plus de signaux)</option></select></div>
    <label class="field"><span>Tracer le niveau d'absorption</span><input id="abLines" type="checkbox"></label>
    <label class="field"><span>Alerte à chaque nouvelle absorption</span><input id="abAlert" type="checkbox"></label>
    <div id="abInfo" class="block"></div>
    <small>Il y a absorption quand beaucoup de volume agressif (market orders) passe à un prix sans le faire bouger : des ordres limites passifs l'encaissent. Cyan ▲ : des vendeurs agressifs se font absorber en bas de bougie, le prix refuse de descendre (signal haussier). Rose ▼ : acheteurs absorbés en haut (baissier). La ligne pointillée est le niveau où l'absorption a eu lieu ; elle s'estompe quand le prix la casse. Demande les exécutions réelles : crypto, or et argent. Une bougie en cours est affichée en transparence (« ABS? ») tant qu'elle n'est pas close.</small>
  </div>
  <div id="heatPane" style="display:none">
    <div class="field"><button id="heatOn">Activer la heatmap</button><button id="heatClear">Effacer</button></div>
    <div class="field"><span>Profondeur du carnet</span><select id="heatDeep"><option value="1">Normale (1000 niveaux, 2 s)</option><option value="2">Profonde (5000 niveaux, 6 s)</option></select></div>
    <div class="field"><span>Intensité</span><input id="heatGain" type="range" min="0.4" max="4" step="0.1" style="width:120px"></div>
    <div class="field"><span>Masquer les petites quantités</span><input id="heatCut" type="range" min="0" max="40" step="1" style="width:120px"></div>
    <div id="heatInfo" class="block"></div>
    <small>La heatmap montre où se trouvent les ordres limites en attente (la liquidité) dans le carnet, et comment ils apparaissent ou disparaissent au fil du temps, derrière les bougies. Bleu : peu de liquidité, jaune et rouge : gros murs. Les carnets publics ne gardent pas d'historique : la heatmap se construit en direct à partir du moment où tu l'actives (garde la page ouverte). Elle ne couvre que les niveaux proches du prix (la profondeur que Binance et OKX donnent). Crypto, or et argent.</small>
  </div>
  <div id="fpPane" style="display:none">
    <div class="field"><button id="fpOn">Activer le footprint</button></div>
    <div class="field"><span>Regroupement des prix</span><select id="fpMult"><option value="1">auto</option><option value="2">×2</option><option value="4">×4</option><option value="8">×8</option><option value="16">×16</option></select></div>
    <div class="field"><span>Déséquilibre (rapport)</span><select id="fpRatio"><option value="2">2 : 1</option><option value="3">3 : 1</option><option value="4">4 : 1</option><option value="5">5 : 1</option></select></div>
    <div id="fpInfo" class="block"></div>
    <h4>Profil delta (à droite de l'écran)</h4>
    <div class="field"><button id="dpOn">Activer le profil delta</button></div>
    <div class="field"><span>Regroupement des prix</span><select id="dpMult"><option value="1">×1</option><option value="2">×2</option><option value="3">×3</option><option value="5">×5</option><option value="10">×10</option></select></div>
    <small id="dpInfo"></small>
  </div>
  <div id="tradesPane" style="display:none">
    <div class="field"><span id="minLabel">Seuil</span><input id="flowMin" type="number" min="0" step="any" placeholder="auto"></div>
    <div class="field"><span>Affichage des bulles</span><select id="bubMode"><option value="candle">1 bulle par bougie (au POC, taille = delta)</option><option value="orders">Ordres individuels (comme avant)</option></select></div>
    <div class="field"><span>Taille des bulles</span><input id="bubScale" type="range" min="0.3" max="3" step="0.05" style="width:130px"></div>
    <div class="field"><span>Opacité des bulles</span><input id="bubAlpha" type="range" min="10" max="90" step="5" style="width:130px"></div>
    <div class="field"><span id="minqLabel">Quantité minimale</span><input id="flowMinQ" type="number" min="0" step="any" placeholder="aucune"></div>
    <div id="tradesSum" class="block"></div><div id="tradesList"></div>
  </div>
</div>
<div id="accounts" class="drawer">
  <div class="field"><b>Connecter un compte</b><button id="accClose">Fermer ✕</button></div>
  <h4>MetaTrader 5 — forex, or, indices</h4>
  <div id="mt5State"></div>
  <form id="mt5Form" autocomplete="off">
    <input name="login" placeholder="Numéro de compte" inputmode="numeric" required>
    <input name="password" type="password" placeholder="Mot de passe (investisseur = lecture ; principal = trading)" autocomplete="new-password" required>
    <input name="server" placeholder="Serveur, ex. MonBroker-Demo" required>
    <button class="on wide">Se connecter</button>
  </form>
  <button id="mt5Open" class="wide">Utiliser le compte déjà ouvert dans MT5</button>
  <small>MetaTrader 5 doit être installé sur ce PC. Le mot de passe « investisseur » ne permet que de consulter : pour trader, il faut le mot de passe principal.</small>
  <h4>Binance — crypto</h4>
  <div id="bnState"></div>
  <form id="bnForm" autocomplete="off">
    <input name="key" placeholder="Clé API (lecture seule)" autocomplete="off" required>
    <input name="secret" type="password" placeholder="Clé secrète" autocomplete="new-password" required>
    <button class="on wide">Se connecter</button>
  </form>
  <p><small>Binance : lecture seule, aucun ordre. Le terminal n'enregistre ni mot de passe ni clé : il faut les retaper à chaque lancement.</small></p>
</div>
<div id="journal" class="drawer">
  <div class="field"><b>📓 Journal de trading</b><button id="jrClose">Fermer ✕</button></div>
  <div class="jrbar"><select id="jrAcc" title="Compte"></select></div>
  <div class="jrbar"><select id="jrPer"><option value="today">Aujourd'hui</option><option value="7">7 jours</option><option value="30">30 jours</option><option value="all">Tout</option></select><input id="jrSym" placeholder="Filtre : symbole, setup, étiquette" autocomplete="off"></div>
  <div id="jrErr"></div>
  <div id="jrStats"></div>
  <svg id="jrEq"></svg>
  <div class="jrbar"><button id="jrNote">+ Note</button><button id="jrTrade">+ Trade</button><button id="jrCsv">Export CSV</button><button id="jrClear">Effacer</button></div>
  <div id="jrForm"></div>
  <div id="jrList"></div>
</div>
<div id="vpm" class="drawer">
  <div class="field"><b>Profils de volume MTF</b><button id="vpmClose">Fermer ✕</button></div>
  <div id="vpmBody"></div>
</div>
<div id="toasts"></div>

<script>
const $ = id => document.getElementById(id);
const TFS = __TIMEFRAMES__;
const DEFAULT_PERIODS = __PERIODS__;
const SECONDS = {"10s":10,"15s":15,"30s":30,"45s":45,"1m":60,"5m":300,"15m":900,"30m":1800,"1h":3600,"4h":14400,"1d":86400,"1w":604800};
const INDICATOR_GROUPS = [
  ["Tendance", ["sma20","sma50","sma200","ema9","ema21","bb","vwap"]],
  ["Structure", ["fvg","po3"]],
  ["Volume", ["volume","vol_ma","vp","vpmtf","delta","cvd","obv","ad","cmf","mfi","vol_osc","force","totals"]],
  ["Flux (crypto, or, argent)", ["footprint","dprofile","bigtrades","bookwalls","absorb","heatmap"]],
  ["Oscillateurs", ["rsi","macd"]]];
const INDICATORS = INDICATOR_GROUPS.flatMap(g => g[1]);
const DEFAULT_INDICATOR_FONTS = Object.fromEntries(INDICATORS.map(k => [k, 12]));
const VOLKEYS = ["vol_ma","cvd","obv","ad","force"];
const DEFAULT_STYLE = {theme:"dark", bg:"#131722", grid:"#1f2330", text:"#b2b5be", up:"#26a69a", down:"#ef5350",
  borderUp:"#26a69a", borderDown:"#ef5350", wickUp:"#26a69a", wickDown:"#ef5350", line:"#2962ff",
  volumeUp:"#00bcd4", volumeDown:"#ff9800", volumeCandles:false, bigBuy:"#22c55e", bigSell:"#a855f7",
  borders:false, vgrid:true, hgrid:true, lastLine:true, countdown:true, fvgTf:"", fvgMin:0.3, fvgFilled:false, po3Tf:"1d"};
const DEFAULT_CHART_PARAMS = {renkoSize:0, rangeSize:0, tickCount:10, volumeTarget:0};
const DEFAULT_COLORS = {volume:"#90a4ae", delta:"#22c55e", deltaDown:"#ef5350", macd_hist:"#4fc3f7", fvg:"#26a69a", po3:"#f4b400", footprint:"#26a69a", dprofile:"#26a69a", bookwalls:"#26a69a", absorb:"#00e5ff", sma20:"#f7a600", sma50:"#2962ff", sma200:"#e040fb", ema9:"#00bcd4", ema21:"#ff7043", bb:"#7e57c2", vwap:"#fbc02d", rsi:"#b388ff", macd:"#2962ff", macd_signal:"#ff6d00", vol_ma:"#ffd54f", cvd:"#4dd0e1", obv:"#81c784", ad:"#ba68c8", cmf:"#4fc3f7", mfi:"#ffb74d", vol_osc:"#90a4ae", force:"#f06292"};
for (const key of INDICATORS) if (!DEFAULT_COLORS[key]) DEFAULT_COLORS[key] = "#90a4ae";
const THEMES = {
  "Sombre":      {theme:"dark",  bg:"#131722", grid:"#1f2330", text:"#b2b5be", up:"#26a69a", down:"#ef5350"},
  "Clair":       {theme:"light", bg:"#ffffff", grid:"#eceff2", text:"#131722", up:"#089981", down:"#f23645"},
  "Noir":        {theme:"dark",  bg:"#000000", grid:"#171717", text:"#c8c8c8", up:"#00e676", down:"#ff1744"},
  "Bleu/Orange": {theme:"dark",  bg:"#131722", grid:"#1f2330", text:"#b2b5be", up:"#2962ff", down:"#ff9800"},
  "Vert/Violet (référence)": {theme:"dark", bg:"#10131c", grid:"#242938", text:"#c7c9d1", up:"#22c55e", down:"#a855f7"},
  "Vert/Rose": {theme:"dark", bg:"#111827", grid:"#273244", text:"#d1d5db", up:"#10b981", down:"#ec4899"},
  "Monochrome": {theme:"dark", bg:"#101010", grid:"#292929", text:"#d4d4d4", up:"#e5e7eb", down:"#737373"}
};

const CELL = new URLSearchParams(location.search).get("cell");      // graphique n° N d'une grille (sinon fenêtre principale)
const SHARED = ["style", "colors", "periods", "watch", "alerts", "flowmin", "version"];
const slot = key => (CELL && !SHARED.includes(key) ? "pt_c" + CELL + "_" : "pt_") + key;
const CELL_DEFAULTS = [["XAUUSD","15m"],["EURUSD=X","1h"],["BTCUSDT","5m"],["GBPUSD=X","15m"],["USDJPY=X","1h"],["ETHUSDT","15m"],["XAGUSD","1h"],["GBPJPY=X","15m"]];
const FIRST = CELL ? CELL_DEFAULTS[(+CELL - 1) % 8] : ["XAUUSD", "15m"];
if (CELL) document.body.classList.add("cell");
function load(key, fallback) { try { const v = JSON.parse(localStorage.getItem(slot(key))); return v === null ? fallback : v; } catch { return fallback; } }
function save(key, value) { try { localStorage.setItem(slot(key), JSON.stringify(value)); } catch {} }

const DEFAULT_WATCH = ["XAUUSD","XAGUSD","EURUSD=X","GBPUSD=X","USDJPY=X","AUDUSD=X","USDCAD=X","USDCHF=X","GBPJPY=X",
  "BTCUSDT","ETHUSDT","SOLUSDT","^GSPC","^FCHI","AAPL","NVDA","TSLA"];
if (load("version", 1) < 3) {          // reprend l'ancienne liste en remplaçant le future or par l'or au comptant
  const rename = {"GC=F":"XAUUSD", "JPY=X":"USDJPY=X"};
  save("watch", [...new Set([...DEFAULT_WATCH, ...load("watch", []).map(s => rename[s] || s)])]);
  const last = load("symbol", "XAUUSD"); save("symbol", rename[last] || last); save("version", 3);
}

const state = {
  symbol: load("symbol", FIRST[0]), tf: load("tf", FIRST[1]), type: load("type", "candles"), log: load("log", false),
  on: load("on", {volume:true, ema9:true, ema21:true, rsi:true}),
  watch: load("watch", DEFAULT_WATCH),
  drawings: load("drawings", {}), alerts: load("alerts", []),
  style: {...DEFAULT_STYLE, ...load("style", {})}, colors: {...DEFAULT_COLORS, ...load("colors", {})},
  periods: {...DEFAULT_PERIODS, ...load("periods", {})},
  chartParams: {...DEFAULT_CHART_PARAMS, ...load("chartParams", {})},
  indicatorFonts: {...DEFAULT_INDICATOR_FONTS, ...load("indicatorFonts", {})}
};
state.on.totals = !!state.on.totals;
let data = null, chart = null, main = null, series = {}, priceLines = [], alertLines = [], tradeLines = [];
let generation = 0, pollTimer = null, hover = null, tool = "", pending = [], mouse = null, lastSvg = "", quotes = {};
let watchRows = new Map(), mt5Info = {connected:false}, bnInfo = {connected:false}, accountsLast = "", redrawTimer;

/* ---------- formats ---------- */
const short = s => s.replace(/^MT5:/, "").replace(/=X$/, "");
const GROUPS = ["Mon broker (MT5)", "Métaux et énergie", "Forex", "Crypto", "Indices et actions"];
function groupOf(s) {
  if (s.startsWith("MT5:")) return GROUPS[0];
  if (/^XA[UG]USD$|^(GC|SI|CL)=F$/.test(s)) return GROUPS[1];
  if (s.endsWith("=X")) return GROUPS[2];
  return /(USDT|USDC|FDUSD)$|^(BTC|ETH|SOL|BNB|XRP)(EUR|BTC)$/.test(s) ? GROUPS[3] : GROUPS[4];
}
const digits = p => { if (data && data.digits != null) return data.digits; const a = Math.abs(p); if (data && data.symbol.endsWith("=X")) return a >= 20 ? 3 : 5; return a >= 50 ? 2 : a >= 1 ? 4 : a >= 0.01 ? 6 : 8; };
const fmt = p => p == null ? "—" : p.toLocaleString("fr-FR", {minimumFractionDigits:digits(p), maximumFractionDigits:digits(p)});
const money = v => v.toLocaleString("fr-FR", {minimumFractionDigits:2, maximumFractionDigits:2});
const compact = v => v.toLocaleString("fr-FR", {notation:"compact", maximumFractionDigits:2});
const daily = () => state.tf === "1d" || state.tf === "1w";
const inSeconds = () => SECONDS[state.tf] < 60;
function timeText(t, full) {
  const d = new Date(t * 1000);
  if (daily()) return d.toLocaleDateString("fr-FR", {timeZone:"UTC", day:"2-digit", month:"short", year:"2-digit"});
  const clock = {hour:"2-digit", minute:"2-digit", ...(inSeconds() ? {second:"2-digit"} : {})};
  return d.toLocaleString("fr-FR", full ? {day:"2-digit", month:"short", ...clock} : clock);
}
function el(tag, text, cls) { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; }
function toast(text, ms = 5000) { const t = el("div", text, "toast"); $("toasts").append(t); setTimeout(() => t.remove(), ms); }
function label(key) {
  const p = state.periods;
  return {volume:"Volume", sma20:`SMA ${p.sma20}`, sma50:`SMA ${p.sma50}`, sma200:`SMA ${p.sma200}`, ema9:`EMA ${p.ema9}`, ema21:`EMA ${p.ema21}`,
    bb:`Bollinger ${p.bb}`, vwap:"VWAP (jour)", vp:"Profil de volume (VAH / VAL / POC)", vpmtf:"Profils de volume MTF (par bougie M30, H1, H4, jour…)", rsi:`RSI ${p.rsi}`,
    macd:`MACD ${p.macd_fast}-${p.macd_slow}-${p.macd_signal}`,
    fvg:"FVG (déséquilibres)", po3:"PO3 (unité supérieure)", vol_ma:`Moyenne du volume ${p.vol_ma}`,
    totals:"Totals (Delta + Bid/Ask, en bas)", delta: data && !data.delta_real ? "Delta du volume (estimé)" : "Delta du volume", cvd:"CVD (delta cumulé)", obv:"OBV", ad:"Accumulation / distribution",
    cmf:`CMF ${p.cmf}`, mfi:`MFI ${p.mfi}`, vol_osc:"Oscillateur de volume", force:`Force Index ${p.force}`,
    footprint:"Footprint (vente x achat par prix)", dprofile:"Profil delta (à droite)", bigtrades:"Gros ordres (bulles par bougie ou par ordre)", bookwalls:"Murs du carnet d'ordres",
    absorb:"Absorptions (order flow)", heatmap:"Heatmap de liquidité (carnet d'ordres)"}[key];
}

/* ---------- graphique ---------- */
function medianRange(rows) {
  const a = rows.slice(-40).map(c => Math.max(c.high - c.low, Math.abs(c.close - c.open))).filter(x => x > 0).sort((x,y) => x-y);
  return a.length ? a[Math.floor(a.length / 2)] : Math.max(Math.abs(rows.at(-1).close) * 0.001, 0.01);
}
function chartCandles() {
  const src = data.candles, cfg = state.chartParams, step = SECONDS[state.tf] || 60;
  if (state.type === "heikin") return data.ha;
  if (!["renko","range","tick","volumeBars"].includes(state.type)) return src;
  const out = [];
  if (state.type === "renko") {
    const size = cfg.renkoSize > 0 ? cfg.renkoSize : medianRange(src) * 0.6;
    let anchor = src[0].open, index = 0;
    for (const c of src) {
      let guard = 0;
      while (Math.abs(c.close - anchor) >= size && guard++ < 100) {
        const dir = c.close > anchor ? 1 : -1, next = anchor + dir * size;
        out.push({time:src[0].time + index++ * step, open:anchor, high:Math.max(anchor,next), low:Math.min(anchor,next), close:next, volume:c.volume});
        anchor = next;
      }
    }
    return out.length ? out : src.slice(-1);
  }
  if (state.type === "range") {
    const size = cfg.rangeSize > 0 ? cfg.rangeSize : medianRange(src) * 0.8;
    let bucket = null;
    for (const c of src) {
      if (!bucket) bucket = {...c};
      else { bucket.high=Math.max(bucket.high,c.high); bucket.low=Math.min(bucket.low,c.low); bucket.close=c.close; bucket.volume+=c.volume; bucket.time=c.time; }
      if (bucket.high - bucket.low >= size) { out.push(bucket); bucket=null; }
    }
    if (bucket && (out.length === 0 || bucket.time > out.at(-1).time)) out.push(bucket);
    return out;
  }
  if (state.type === "tick") {
    // Le flux de ce terminal fournit des bougies OHLC, pas un flux tick brut universel.
    // On regroupe donc N bougies source comme approximation explicite du mode Tick.
    const n = Math.max(1, Math.min(500, Number(cfg.tickCount) || 10));
    for (let i=0;i<src.length;i+=n) {
      const a=src.slice(i,i+n); if (!a.length) continue;
      out.push({time:a[0].time, open:a[0].open, high:Math.max(...a.map(x=>x.high)), low:Math.min(...a.map(x=>x.low)), close:a.at(-1).close, volume:a.reduce((v,x)=>v+x.volume,0)});
    }
    return out;
  }
  const target = cfg.volumeTarget > 0 ? cfg.volumeTarget : src.slice(-30).reduce((v,c)=>v+c.volume,0)/Math.max(1,Math.min(30,src.length));
  let bucket=null;
  for (const c of src) {
    if (!bucket) bucket={...c}; else {bucket.high=Math.max(bucket.high,c.high);bucket.low=Math.min(bucket.low,c.low);bucket.close=c.close;bucket.volume+=c.volume;bucket.time=c.time;}
    if (bucket.volume >= target) {out.push(bucket);bucket=null;}
  }
  if (bucket && (out.length===0 || bucket.time>out.at(-1).time)) out.push(bucket);
  return out;
}
const points = key => key === "main" ? (() => {
  const rows=chartCandles(), avg=data.candles.slice(-20).reduce((v,c)=>v+c.volume,0)/Math.max(1,Math.min(20,data.candles.length));
  return rows.map(c => {
    if (state.type === "line" || state.type === "area") return {time:c.time,value:c.close};
    if (!state.style.volumeCandles) return c;
    const highVolume = avg > 0 && c.volume >= avg * 1.5, up = c.close >= c.open;
    return {...c, color:highVolume ? (up ? state.style.volumeUp : state.style.volumeDown) : (up ? state.style.up : state.style.down),
      borderColor:highVolume ? (up ? state.style.volumeUp : state.style.volumeDown) : undefined,
      wickColor:highVolume ? (up ? state.style.volumeUp : state.style.volumeDown) : undefined};
  });
})() : data.candles.map((c, i) => point(key, i));
function point(key, i) {
  const c = data.candles[i];
  if (!c) return null;
  const t = c.time, S = state.style;
  if (key === "volume") return {time:t, value:c.volume, color: (state.colors.volume || (c.close >= c.open ? S.up : S.down)) + "88"};
  // Une série absente dans la réponse API ne doit jamais interrompre le flux temps réel.
  const values = data.ind && data.ind[key];
  const v = Array.isArray(values) ? values[i] : null;
  if (v == null) return {time:t};
  if (key === "delta" || key === "macd_hist") return {time:t, value:v, color: v >= 0 ? (state.colors[key] || S.up) : (state.colors.deltaDown || S.down)};
  return {time:t, value:v};
}

function buildChart(keepView) {
  const view = keepView && chart ? chart.timeScale().getVisibleLogicalRange() : null;
  if (chart) chart.remove();
  series = {}; priceLines = []; alertLines = []; tradeLines = []; hover = null;
  const LC = LightweightCharts, S = state.style, C = state.colors;
  chart = LC.createChart($("chart"), {
    autoSize: true,
    layout: {background:{color: state.on.heatmap ? "rgba(0,0,0,0)" : S.bg}, textColor:S.text, panes:{separatorColor:S.grid}, attributionLogo:false},
    grid: {vertLines:{color:S.grid, visible:S.vgrid}, horzLines:{color:S.grid, visible:S.hgrid}},
    crosshair: {mode: LC.CrosshairMode.Normal},
    rightPriceScale: {borderColor:S.grid, mode: state.log ? 1 : 0},
    timeScale: {borderColor:S.grid, timeVisible:!daily(), secondsVisible:inSeconds(), rightOffset:8,
      tickMarkFormatter: (t, type) => {
        const d = new Date(t * 1000), z = daily() ? {timeZone:"UTC"} : {};
        if (type === 0) return d.toLocaleDateString("fr-FR", {...z, year:"numeric"});
        if (type === 1) return d.toLocaleDateString("fr-FR", {...z, month:"short"});
        if (type === 2 || daily()) return d.toLocaleDateString("fr-FR", {...z, day:"numeric", month:"short"});
        return d.toLocaleTimeString("fr-FR", {hour:"2-digit", minute:"2-digit", ...(inSeconds() ? {second:"2-digit"} : {})});
      }},
    localization: {timeFormatter: t => timeText(t, true)}
  });
  const last = data.candles[data.candles.length - 1].close;
  const priceFormat = {type:"price", precision:digits(last), minMove:Math.pow(10, -digits(last))};
  const candleStyle = {upColor:S.up, downColor:S.down, borderVisible:S.borders, borderUpColor:S.borderUp, borderDownColor:S.borderDown, wickUpColor:S.wickUp, wickDownColor:S.wickDown};
  const kind = {candles:LC.CandlestickSeries, heikin:LC.CandlestickSeries, bars:LC.BarSeries, line:LC.LineSeries, area:LC.AreaSeries,
    renko:LC.CandlestickSeries, range:LC.CandlestickSeries, tick:LC.CandlestickSeries, volumeBars:LC.CandlestickSeries}[state.type] || LC.CandlestickSeries;
  const style = state.type === "line" ? {color:S.line, lineWidth:2} :
    state.type === "area" ? {lineColor:S.line, topColor:S.line + "55", bottomColor:S.line + "05"} :
    state.type === "bars" ? {upColor:S.up, downColor:S.down} : candleStyle;
  main = chart.addSeries(kind, {...style, priceFormat, priceLineVisible:S.lastLine});
  main.setData(points("main")); series.main = main;

  const add = (key, type, options, pane = 0) => {
    const s = chart.addSeries(type, {priceLineVisible:false, lastValueVisible:false, crosshairMarkerVisible:false, ...options}, pane);
    s.setData(points(key)); series[key] = s; return s;
  };
  const line = (key, color, pane = 0, extra = {}) => add(key, LC.LineSeries, {color:state.colors[key] || color, lineWidth:1, priceFormat, ...extra}, pane);
  if (state.on.volume || state.on.vol_ma) {
    if (state.on.volume) add("volume", LC.HistogramSeries, {priceScaleId:"vol", priceFormat:{type:"volume"}});
    if (state.on.vol_ma) add("vol_ma", LC.LineSeries, {priceScaleId:"vol", color:C.vol_ma, lineWidth:1, priceFormat:{type:"volume"}});
    chart.priceScale("vol").applyOptions({scaleMargins:{top:0.82, bottom:0}});
  }
  for (const key of INDICATORS) if (state.on[key] && /^(sma|ema|vwap)/.test(key)) line(key, C[key]);
  if (state.on.bb) { line("bb_up", C.bb); line("bb_mid", (state.colors.bb || C.bb) + "77"); line("bb_low", C.bb); }
  let pane = 0;
  if (state.on.rsi) {
    const s = line("rsi", C.rsi, ++pane, {priceFormat:{type:"price", precision:2, minMove:0.01}, lastValueVisible:true});
    for (const level of [70, 30]) s.createPriceLine({price:level, color:"#787b8688", lineStyle:2, axisLabelVisible:true});
  }
  if (state.on.macd) {
    ++pane;
    add("macd_hist", LC.HistogramSeries, {priceFormat}, pane);
    line("macd", C.macd, pane); line("macd_signal", C.macd_signal, pane);
  }
  const volFormat = {type:"volume"}, two = {type:"price", precision:2, minMove:0.01};
  if (state.on.delta) add("delta", LC.HistogramSeries, {priceFormat:volFormat}, ++pane);
  for (const [key, format, levels] of [["cvd", volFormat], ["obv", volFormat], ["ad", volFormat], ["force", volFormat],
      ["mfi", two, [80, 20]], ["cmf", two, [0]], ["vol_osc", two, [0]]]) {
    if (!state.on[key]) continue;
    const s = line(key, C[key], ++pane, {priceFormat:format, lastValueVisible:true});
    for (const level of levels || []) s.createPriceLine({price:level, color:"#787b8688", lineStyle:2, axisLabelVisible:true});
  }
  chart.panes().forEach((p, i) => p.setStretchFactor(i ? 1 : 4));
  chart.subscribeCrosshairMove(p => {
    hover = p.time == null || ["renko","range","tick","volumeBars"].includes(state.type) ? null : data.candles.findIndex(c => c.time === p.time);
    if (hover < 0) hover = null; legend();
  });
  drawProfileLines(); drawAlertLines(); drawTradeLines(); legend();
  if (view) chart.timeScale().setVisibleLogicalRange(view);
  else { const count=chartCandles().length; chart.timeScale().setVisibleLogicalRange({from: Math.max(0,count - 140), to: count + 8}); }
}

function drawProfileLines() {
  priceLines.forEach(l => main.removePriceLine(l)); priceLines = [];
  if (!state.on.vp || !data.profile) return;
  for (const [key, title, color] of [["vah","VAH","#26c6da"], ["poc","POC","#ffa000"], ["val","VAL","#26c6da"]])
    priceLines.push(main.createPriceLine({price:data.profile[key], color, lineWidth:1, lineStyle:2, title}));
}
function drawAlertLines() {
  alertLines.forEach(l => main.removePriceLine(l)); alertLines = [];
  for (const a of state.alerts.filter(a => a.symbol === state.symbol))
    alertLines.push(main.createPriceLine({price:a.price, color:"#ff9800", lineWidth:1, lineStyle:1, title:"🔔"}));
}
function legend() {
  if (!data) return;
  const n = data.candles.length, i = hover != null && hover >= 0 ? hover : n - 1;
  const c = state.type === "heikin" ? data.ha[i] : data.candles[i];
  const prev = data.candles[Math.max(i - 1, 0)].close, chg = (data.candles[i].close / prev - 1) * 100;
  const color = chg >= 0 ? state.style.up : state.style.down;
  const colored = (text, value) => { const s = el("span", text); s.style.color = value; return s; };
  const first = el("div"); first.append(el("b", short(data.symbol)), el("span", data.name + " · " + state.tf));
  const second = el("div");
  for (const [name, v] of [["O", c.open], ["H", c.high], ["B", c.low], ["C", c.close]]) second.append(colored(name + " " + fmt(v), color));
  second.append(colored((chg >= 0 ? "+" : "") + chg.toFixed(2) + " %", color));
  if (state.on.volume) second.append(el("span", "Vol " + (data.candles[i].volume ? compact(data.candles[i].volume) : "indisponible")));
  const third = el("div");
  for (const key of INDICATORS) {
    if (!state.on[key]) continue;
    const series_ = key === "bb" ? "bb_mid" : key;
    let value = null;
    if (key === "volume") value = data.candles[i].volume;
    else if (data.ind[series_]) value = data.ind[series_][i];
    const rendered = value == null ? label(key) : label(key) + " " + (["rsi","mfi","cmf","vol_osc"].includes(key) ? value.toFixed(1) : VOLKEYS.includes(key) || key === "volume" ? compact(value) : fmt(value));
    const item = colored(rendered, state.colors[key] || state.style.text);
    item.style.fontSize = (state.indicatorFonts[key] || 12) + "px"; third.append(item);
  }
  $("legend").replaceChildren(first, second, third);
}

/* ---------- compte à rebours ---------- */
function duration(s) {
  s = Math.floor(s);
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60), pad = v => String(v).padStart(2, "0");
  if (d) return `${d}j ${pad(h)}h`;
  return h ? `${h}:${pad(m)}:${pad(s % 60)}` : `${pad(m)}:${pad(s % 60)}`;
}
function updateCountdown() {
  const box = $("countdown");
  if (!state.style.countdown || !data || !chart || !chart.panes().length) { box.style.display = "none"; return; }
  const visible = chartCandles(), c = visible[visible.length - 1];
  const y = main.priceToCoordinate(c.close), height = chart.panes()[0].getHeight(), width = chart.priceScale("right").width();
  if (y == null || y < 0 || y > height || !width) { box.style.display = "none"; return; }
  const step = SECONDS[state.tf], grace = data.source === "yahoo" ? 1200 : 120;
  let left = data.closes_at - Date.now() / 1000, text = "fermé";
  if (left > -grace) {
    if (left <= 0 || left > step) left = ((left % step) + step) % step;
    text = duration(left);
  }
  if (box.textContent !== text) box.textContent = text;
  Object.assign(box.style, {display:"block", top:(y + 10) + "px", left:($("stage").clientWidth - width) + "px", width:width + "px",
    background: c.close >= c.open ? state.style.up : state.style.down});
}

/* ---------- chargement et temps réel ---------- */
function showMessage(text) { $("message").textContent = text || ""; $("message").style.display = text ? "block" : "none"; }
async function fetchJson(url) {
  const r = await fetch(url); const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || "Erreur serveur");
  return j;
}
const candlesUrl = extra => "/api/candles?" + new URLSearchParams({symbol:state.symbol, tf:state.tf, ...state.periods, ...extra});
async function reload(keepView) {
  const gen = ++generation; clearTimeout(pollTimer); $("status").textContent = "Chargement…";
  try {
    const fresh = await fetchJson(candlesUrl());
    if (gen !== generation) return;
    data = fresh; state.symbol = data.symbol; save("symbol", state.symbol); showMessage("");
    buildChart(keepView); updateWatch(); setStatus();
  } catch (e) {
    if (gen !== generation) return;
    data = null; if (chart) { chart.remove(); chart = null; main = null; }
    $("legend").replaceChildren(); showMessage(e.message); $("status").textContent = "Hors ligne — nouvel essai dans quelques secondes";
    pollTimer = setTimeout(() => reload(), state.symbol.startsWith("MT5:") || inSeconds() ? 3000 : 10000); return;
  }
  schedule(gen);
}
function setStatus() {
  const source = {binance:"Binance · temps réel", okx:"OKX (contrat en USDT) · temps réel, 24h/24, proche du cours au comptant",
    mt5:"MetaTrader 5 · prix de ton broker",
    swissquote:"Swissquote (cours publics) · forex en direct, l'historique se construit depuis l'ouverture",
    yahoo: data.symbol.endsWith("=X") ? "Yahoo Finance · forex, actualisé toutes les 6 s" : "Yahoo Finance · peut être différé (souvent 10 à 15 min sur les futures et indices)"}[data.source];
  const wait = data.source === "mt5" && !data.offset_known ? " · heure du serveur du broker (marché inactif)" : "";
  $("status").textContent = `● ${source}${wait} · mis à jour à ${new Date().toLocaleTimeString("fr-FR")}`;
}
function schedule(gen) {
  const delay = inSeconds() ? 1000 : {binance:2000, okx:2000, mt5:1000, yahoo: data.symbol.endsWith("=X") ? 6000 : 15000}[data.source];
  pollTimer = setTimeout(() => poll(gen), delay);
}
async function poll(gen) {
  try {
    const u = await fetchJson(candlesUrl({tail:5}));
    if (gen !== generation) return;
    const lastTime = data.candles[data.candles.length - 1].time;
    if (u.shift !== data.shift || u.candles[0].time > lastTime) return reload(true);   // décalage horaire détecté ou trou
    const oldLastTime = data.candles[data.candles.length - 1].time;
    let mainNeedsRefresh = false;
    u.candles.forEach((c, k) => {
      if (!c || c.time < oldLastTime) return;
      const end = data.candles.length - 1;
      const i = c.time === oldLastTime ? end : end + 1;
      data.candles[i] = c;
      if (Array.isArray(data.ha) && Array.isArray(u.ha) && u.ha[k]) data.ha[i] = u.ha[k];
      for (const key in (data.ind || {})) {
        if (Array.isArray(data.ind[key]) && u.ind && Array.isArray(u.ind[key])) data.ind[key][i] = u.ind[key][k];
      }
      // La série principale utilise points("main") / chartCandles(), pas data.ind.main.
      // Il faut donc la rafraîchir séparément au lieu d'appeler point("main", i).
      for (const key in series) {
        if (key === "main") { mainNeedsRefresh = true; continue; }
        const p = point(key, i);
        if (p && series[key]) series[key].update(p);
      }
    });
    if (mainNeedsRefresh && series.main) {
      const mainRows = points("main");
      if (["renko", "range", "tick", "volumeBars"].includes(state.type)) {
        // Ces modes reconstruisent des chandeliers synthétiques dont les temps diffèrent des bougies source.
        series.main.setData(mainRows);
      } else if (mainRows.length) {
        series.main.update(mainRows[mainRows.length - 1]);
      }
    }
    data.profile = u.profile; data.closes_at = u.closes_at; data.offset_known = u.offset_known;
    drawProfileLines(); legend(); setStatus(); updateWatch();
    checkAlerts(state.symbol, data.candles[data.candles.length - 1].close);
  } catch (e) {
    if (gen !== generation) return;
    $("status").textContent = "⚠ Mise à jour impossible : " + e.message;
  }
  schedule(gen);
}

/* ---------- watchlist ---------- */
function setSymbol(s) { state.symbol = s; resetDrawing(); updateWatch(); reload(); }
function renderWatch() {
  watchRows = new Map();
  const nodes = [];
  for (const group of GROUPS) {
    if (group === GROUPS[0] && !mt5Info.connected) continue;   // symboles du broker : seulement s'il est connecté
    const list = state.watch.filter(s => groupOf(s) === group);
    if (list.length) nodes.push(el("div", group, "group"));
    for (const s of list) {
      const row = el("div", null, "row"), name = el("div", short(s)), sub = el("small"), price = el("div", "…", "num"), chg = el("div", "", "num"), x = el("span", "×", "x");
      name.append(sub); x.title = "Retirer"; row.dataset.symbol = s;
      x.onclick = e => { e.stopPropagation(); state.watch = state.watch.filter(w => w !== s); save("watch", state.watch); renderWatch(); };
      row.onclick = () => setSymbol(s); row.append(name, price, chg, x);
      watchRows.set(s, {row, sub, price, chg}); nodes.push(row);
    }
  }
  $("watch").replaceChildren(...nodes);
  updateWatch();
}
function updateWatch() {
  for (const [s, r] of watchRows) {
    const q = {...quotes[s]};
    if (data && data.symbol === s) q.price = data.candles[data.candles.length - 1].close;
    r.row.classList.toggle("active", s === state.symbol);
    r.row.title = q.error || (q.stale ? "Dernier prix connu" : "");
    r.sub.textContent = q.name || "";
    const places = s.endsWith("=X") ? (q.price < 20 ? 5 : 3) : q.price < 10 ? 5 : 2;
    r.price.textContent = q.price != null ? q.price.toLocaleString("fr-FR", {minimumFractionDigits:places, maximumFractionDigits:places}) : q.error ? "n/d" : "…";
    r.chg.textContent = q.change == null ? "" : (q.change >= 0 ? "+" : "") + q.change.toFixed(2) + " %";
    r.chg.className = "num " + (q.change >= 0 ? "up" : "down");
  }
}
const getQuotes = list => fetchJson("/api/quotes?symbols=" + encodeURIComponent(list.join(",")));
async function refreshQuotes() {
  const all = [...new Set([...state.watch, ...state.alerts.map(a => a.symbol)])];
  try {
    if (all.length) quotes = await getQuotes(all);
    updateWatch();
    for (const s of all) if (quotes[s] && quotes[s].price != null) checkAlerts(s, quotes[s].price);
  } catch {}
  setTimeout(refreshQuotes, 4000);
}
const resolve = async s => (await fetchJson("/api/resolve?symbol=" + encodeURIComponent(s))).symbol;
async function addSymbol(s, explicit) {
  try {
    if (!explicit) s = await resolve(s);
    const q = (await getQuotes([s]))[s];
    if (!q || q.price == null) throw new Error((q && q.error) || "Symbole introuvable");
    if (state.watch.includes(s)) return toast(short(s) + " est déjà dans la liste");
    quotes[s] = q; state.watch.unshift(s); save("watch", state.watch); renderWatch(); toast(short(s) + " ajouté à la liste", 2500);
  } catch (e) { toast(e.message); }
}

/* ---------- comptes (lecture seule) ---------- */
async function postJson(url, body = {}) {
  const r = await fetch(url, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || "Erreur serveur");
  return j;
}
function kv(name, value, cls) { const line = el("div", null, "kv"); line.append(el("span", name), el("span", value, cls)); return line; }
function logoutButton(url) {
  const b = el("button", "Déconnecter", "wide");
  b.onclick = async () => {
    try { await postJson(url); } catch (e) { toast(e.message); }
    await refreshAccounts();
    if (url.includes("mt5") && state.symbol.startsWith("MT5:")) setSymbol("XAUUSD");
  };
  return b;
}
function mt5Block() {
  const info = mt5Info, sign = v => v >= 0 ? "up" : "down", block = el("div", null, "block"), title = el("div", info.broker + " ");
  title.append(el("span", info.demo ? "DÉMO" : "RÉEL", "badge")); block.append(title, el("small", `n° ${info.login} · ${info.server}`));
  if (!info.online) block.append(el("div", "⚠ MT5 n'est pas connecté au serveur du broker", "down"));
  for (const [name, value, cls] of [["Solde", info.balance], ["Équité", info.equity], ["Marge libre", info.margin_free], ["P/L en cours", info.profit, sign(info.profit)]])
    block.append(kv(name, money(value) + " " + info.currency, cls));
  return block;
}
function renderAccounts() {
  const mt = mt5Info, bn = bnInfo;
  $("accDot").textContent = mt.connected || bn.connected ? "●" : "○";
  $("accDot").className = mt.connected || bn.connected ? "up" : "";
  // panneau « Comptes » : les formulaires ne sont jamais recréés, seul l'état change
  $("mt5Form").style.display = $("mt5Open").style.display = mt.connected ? "none" : "block";
  $("bnForm").style.display = bn.connected ? "none" : "block";
  $("mt5State").replaceChildren(...(mt.connected ? [mt5Block(), logoutButton("/api/mt5/logout")] : mt.error ? [el("div", mt.error, "down")] : []));
  $("bnState").replaceChildren(...(bn.connected ? [el("div", "Compte Binance connecté", "block up"), logoutButton("/api/binance/logout")] : []));
  // résumé dans la colonne de droite
  const rows = [];
  if (mt.connected) {
    rows.push(mt5Block());
    const trade = (symbol, left, right, cls) => {
      const row = el("div", null, "kv block"); row.style.cursor = "pointer"; row.onclick = () => setSymbol(symbol);
      row.append(el("span", short(symbol) + " · " + left), el("span", right, cls)); return row;
    };
    for (const p of mt.positions) rows.push(trade(p.symbol, `${p.side.toUpperCase()} ${p.volume}`, money(p.profit), p.profit >= 0 ? "up" : "down"));
    for (const o of mt.orders) rows.push(trade(o.symbol, `${o.type} ${o.volume}`, "@ " + o.price.toLocaleString("fr-FR", {maximumFractionDigits:5}), ""));
    if (!mt.positions.length && !mt.orders.length) rows.push(el("div", "Aucune position ouverte.", "block"));
  }
  if (bn.connected) {
    const block = el("div", null, "block"); block.append(el("div", "Binance"));
    if (bn.error) block.append(el("div", bn.error, "down"));
    if (bn.warning) block.append(el("div", "⚠ " + bn.warning, "down"));
    if (bn.total != null) block.append(kv("Total estimé", money(bn.total) + " USDT"));
    for (const b of (bn.balances || []).slice(0, 12))
      block.append(kv(`${b.asset} ${b.amount.toLocaleString("fr-FR", {maximumFractionDigits:8})}`, b.value == null ? "—" : money(b.value) + " $"));
    rows.push(block);
  }
  if (!rows.length) {
    const wrap = el("div", null, "block"), b = el("button", "+ Connecter un compte");
    b.onclick = e => { e.stopPropagation(); openDrawer("accounts"); }; wrap.append(b); rows.push(wrap);
  }
  $("summary").replaceChildren(...rows);
}
async function refreshAccounts() {
  try {
    const info = await fetchJson("/api/accounts"), text = JSON.stringify(info);
    if (text === accountsLast) return;
    const wasConnected = mt5Info.connected;
    accountsLast = text; mt5Info = info.mt5; bnInfo = info.binance; renderAccounts(); drawTradeLines(); renderTrade();
    if (wasConnected !== mt5Info.connected) renderWatch();
    if (mt5Info.connected && !wasConnected && state.symbol.startsWith("MT5:") && !data) reload();
  } catch {}
}
async function accountsLoop() { await refreshAccounts(); setTimeout(accountsLoop, mt5Info.connected ? 2000 : bnInfo.connected ? 15000 : 10000); }
async function addBrokerSymbols() {          // ajoute les symboles principaux du broker à la watchlist
  for (const pair of ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY"]) {
    try { const s = await resolve(pair); if (s.startsWith("MT5:") && !state.watch.includes(s)) state.watch.push(s); } catch {}
  }
  save("watch", state.watch); renderWatch();
}
async function submitAccount(form, url, values, done) {
  const button = form.querySelector("button"); button.disabled = true; button.textContent = "Connexion…";
  try {
    const info = await postJson(url, values);
    if (!info.connected) throw new Error(info.error || "Connexion impossible");
    await refreshAccounts(); await done(info);
  } catch (e) { toast(e.message, 10000); await refreshAccounts(); }
  button.disabled = false; button.textContent = "Se connecter";
}
const mt5Fields = $("mt5Form").elements, bnFields = $("bnForm").elements;
mt5Fields.login.value = load("mt5Login", {}).login || ""; mt5Fields.server.value = load("mt5Login", {}).server || "";
$("mt5Form").onsubmit = e => {
  e.preventDefault();
  const values = {login:mt5Fields.login.value.trim(), password:mt5Fields.password.value, server:mt5Fields.server.value.trim()};
  submitAccount(e.target, "/api/mt5/login", values, async () => {
    save("mt5Login", {login:values.login, server:values.server}); mt5Fields.password.value = "";
    await addBrokerSymbols(); toast("MetaTrader 5 connecté. Tes symboles sont en haut de la watchlist.");
  });
};
$("mt5Open").onclick = async e => {
  e.target.disabled = true;
  try {
    const info = await postJson("/api/mt5/connect");
    if (!info.connected) throw new Error(info.error);
    await refreshAccounts(); await addBrokerSymbols(); toast("MetaTrader 5 connecté.");
  } catch (err) { toast(err.message, 10000); await refreshAccounts(); }
  e.target.disabled = false;
};
$("bnForm").onsubmit = e => {
  e.preventDefault();
  submitAccount(e.target, "/api/binance/login", {key:bnFields.key.value.trim(), secret:bnFields.secret.value.trim()}, () => {
    bnFields.key.value = bnFields.secret.value = ""; toast("Compte Binance connecté.");
  });
};
function openDrawer(id) { for (const d of ["settings", "accounts", "flow", "trade", "bot", "vpm"]) $(d).classList.toggle("open", d === id); }
$("accBtn").onclick = () => toggleWin("accounts");
$("accClose").onclick = () => closeWin("accounts");

/* ---------- alertes ---------- */
function renderAlerts() {
  $("alerts").replaceChildren(...state.alerts.map((a, i) => {
    const row = el("div", null, "row"), x = el("span", "×", "x");
    x.onclick = e => { e.stopPropagation(); state.alerts.splice(i, 1); save("alerts", state.alerts); renderAlerts(); if (main && data) drawAlertLines(); };
    row.onclick = () => setSymbol(a.symbol);
    row.append(el("div", short(a.symbol)), el("div", a.above ? "au-dessus de" : "en dessous de"), el("div", String(a.price), "num"), x);
    return row;
  }));
}
function checkAlerts(symbol, price) {
  const hit = state.alerts.filter(a => a.symbol === symbol && (a.above ? price >= a.price : price <= a.price));
  if (!hit.length) return;
  state.alerts = state.alerts.filter(a => !hit.includes(a)); save("alerts", state.alerts); renderAlerts();
  if (main && data) drawAlertLines();
  for (const a of hit) {
    const text = `🔔 ${short(symbol)} a atteint ${a.price}`;
    toast(text, 12000);
    if (window.Notification && Notification.permission === "granted") new Notification(text);
    try { const ac = new AudioContext(), o = ac.createOscillator(); o.connect(ac.destination); o.frequency.value = 880; o.start(); o.stop(ac.currentTime + 0.4); } catch {}
  }
}
$("alertBtn").onclick = () => {
  if (!data) return;
  const current = data.candles[data.candles.length - 1].close;
  const answer = prompt(`Alerte sur ${short(data.symbol)} — à quel prix ?`, current.toFixed(digits(current)));
  const price = parseFloat((answer || "").replace(/\s/g, "").replace(",", "."));
  if (!(price > 0)) return;
  state.alerts.push({symbol:data.symbol, price, above: price > current}); save("alerts", state.alerts);
  if (window.Notification && Notification.permission === "default") Notification.requestPermission();
  renderAlerts(); drawAlertLines();
};

/* ---------- réglages ---------- */
function applyTheme() {
  document.body.classList.toggle("light", state.style.theme === "light");
  $("legend").style.color = state.style.text;
  $("stage").style.background = state.style.bg;
}
function redraw() { clearTimeout(redrawTimer); redrawTimer = setTimeout(() => { applyTheme(); if (data) buildChart(true); }, 40); }
function renderSettings() {
  const S = state.style, box = $("settings");
  const field = (name, ...inputs) => { const row = el("div", null, "field"), group = el("div", null, "inputs"); group.append(...inputs); row.append(el("span", name), group); return row; };
  const color = (value, apply) => { const i = el("input"); i.type = "color"; i.value = value; i.oninput = () => { apply(i.value); redraw(); }; return i; };
  const pickers = {};   // « Hausse / Baisse » mettent aussi à jour les bordures et les mèches affichées
  const styleColor = (name, key, also = []) => {
    pickers[key] = color(S[key], v => { for (const k of [key, ...also]) { S[k] = v; if (pickers[k]) pickers[k].value = v; } save("style", S); });
    return field(name, pickers[key]);
  };
  const check = (name, key) => { const i = el("input"); i.type = "checkbox"; i.checked = S[key]; i.onchange = () => { S[key] = i.checked; save("style", S); redraw(); }; return field(name, i); };
  const choose = (name, key, options) => { const i = el("select"); for (const [v, t] of options) { const o = el("option", t); o.value = v; i.append(o); } i.value = S[key]; i.onchange = () => { S[key] = i.value; save("style", S); }; return field(name, i); };
  const decimal = (name, key, min, max, step) => { const i = el("input"); i.type = "number"; i.min = min; i.max = max; i.step = step;
    const chartKey = Object.hasOwn(state.chartParams, key), target = chartKey ? state.chartParams : S; i.value = target[key];
    i.onchange = () => { const v = parseFloat(i.value); if (!(v >= min && v <= max)) { i.value = target[key]; return; }
      target[key] = v; save(chartKey ? "chartParams" : "style", target); if (chartKey && data) buildChart(true); }; return field(name, i); };
  const presets = el("div", null, "presets");
  for (const [name, theme] of Object.entries(THEMES)) {
    const b = el("button", name);
    b.onclick = () => { Object.assign(S, theme, {borderUp:theme.up, borderDown:theme.down, wickUp:theme.up, wickDown:theme.down}); save("style", S); renderSettings(); redraw(); };
    presets.append(b);
  }
  const reset = el("button", "Tout réinitialiser");
  reset.onclick = () => {
    Object.assign(S, DEFAULT_STYLE); Object.assign(state.colors, DEFAULT_COLORS); Object.assign(state.periods, DEFAULT_PERIODS); Object.assign(state.chartParams, DEFAULT_CHART_PARAMS); Object.assign(state.indicatorFonts, DEFAULT_INDICATOR_FONTS);
    save("style", S); save("colors", state.colors); save("periods", state.periods); save("chartParams", state.chartParams); save("indicatorFonts", state.indicatorFonts); renderSettings(); renderIndicatorMenu(); applyTheme(); reload(true);
  };
  const close = el("button", "Fermer ✕"); close.onclick = () => box.classList.remove("open");
  const h = t => el("h4", t);
  const top = el("div", null, "field"); top.append(el("b", "Réglages du graphique"), close);
  box.replaceChildren(top,
    h("Thèmes"), presets,
    h("Bougies"), styleColor("Hausse", "up", ["borderUp","wickUp"]), styleColor("Baisse", "down", ["borderDown","wickDown"]),
    check("Colorer les chandeliers selon le volume (fort volume en accent)", "volumeCandles"),
    styleColor("Couleur volume acheteur", "volumeUp"), styleColor("Couleur volume vendeur", "volumeDown"),
    check("Afficher les bordures", "borders"), styleColor("Bordure hausse", "borderUp"), styleColor("Bordure baisse", "borderDown"),
    styleColor("Mèche hausse", "wickUp"), styleColor("Mèche baisse", "wickDown"),
    h("Couleurs des gros ordres (Big Trades)"), styleColor("Achats Big Trades", "bigBuy"), styleColor("Ventes Big Trades", "bigSell"),
    h("Fond et affichage"), styleColor("Fond", "bg"), styleColor("Grille", "grid"), styleColor("Texte", "text"), styleColor("Ligne / aire", "line"),
    check("Grille verticale", "vgrid"), check("Grille horizontale", "hgrid"), check("Ligne du dernier prix", "lastLine"), check("Compte à rebours", "countdown"),
    h("Graphiques avancés (Renko / Range / Tick / Volume)"),
    decimal("Taille brique Renko (0 = automatique)", "renkoSize", 0, 1000000, 0.01),
    decimal("Taille Range (0 = automatique)", "rangeSize", 0, 1000000, 0.01),
    decimal("Nombre de bougies source par barre Tick (approx.)", "tickCount", 1, 500, 1),
    decimal("Volume cible par barre (0 = automatique)", "volumeTarget", 0, 1000000000000, 1),
    h("Structure (FVG, PO3)"),
    choose("FVG : unité supérieure en plus", "fvgTf", [["", "Aucune"], ["15m", "15 min"], ["1h", "1 h"], ["4h", "4 h"], ["1d", "1 jour"], ["1w", "1 semaine"]]),
    decimal("FVG : taille minimale (× bougie moyenne)", "fvgMin", 0, 5, 0.1), check("FVG : afficher les comblés", "fvgFilled"),
    choose("PO3 : unité supérieure", "po3Tf", [["1h", "1 h"], ["4h", "4 h"], ["1d", "1 jour"], ["1w", "1 semaine"]]),
    h("Paramètres individuels"),
    el("small", "Chaque indicateur possède maintenant sa propre roue ⚙ dans le menu Indicateurs."),
    h(""), reset);
}
$("setBtn").onclick = () => toggleWin("settings");

/* ---------- dessins ---------- */
const svgIcon = p => `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${p}</svg>`;
const dot = (x, y) => `<circle cx="${x}" cy="${y}" r="2.2"/>`;
const TOOLS = {
  "":    {name:"Curseur / sélection", icon:'<path d="M6 3l12 9-5.5 1 3 6-2.5 1.2-3-6-4 3.8z"/>'},
  t:     {name:"Ligne de tendance", n:2, key:"KeyT", icon:'<path d="M6.5 17.5l11-11"/>' + dot(5,19) + dot(19,5)},
  ray:   {name:"Rayon", n:2, icon:'<path d="M6.5 17.5L21 3"/>' + dot(5,19) + dot(12,12)},
  x:     {name:"Ligne étendue", n:2, icon:'<path d="M3 21L21 3"/>' + dot(9,15) + dot(15,9)},
  h:     {name:"Ligne horizontale", n:1, key:"KeyH", icon:'<path d="M2 12h7.5M14.5 12H22"/>' + dot(12,12)},
  v:     {name:"Ligne verticale", n:1, key:"KeyV", icon:'<path d="M12 2v7.5M12 14.5V22"/>' + dot(12,12)},
  c:     {name:"Canal parallèle", n:3, icon:'<path d="M3 15L15 3M9 21L21 9"/>'},
  r:     {name:"Rectangle / zone", n:2, key:"KeyR", icon:'<rect x="4" y="6" width="16" height="12" rx="1"/>'},
  arrow: {name:"Flèche", n:2, icon:'<path d="M5 19L19 5M10 5h9v9"/>'},
  f:     {name:"Retracement de Fibonacci", n:2, key:"KeyF", icon:'<path d="M3 4h18M3 9.5h18M3 14.5h18M3 20h18"/>'},
  long:  {name:"Position achat (long)", n:1, icon:'<path d="M3 3h18v18H3zM3 14h18"/><path d="M12 11V6M9.5 8.5L12 6l2.5 2.5" stroke="#26a69a"/>'},
  short: {name:"Position vente (short)", n:1, icon:'<path d="M3 3h18v18H3zM3 10h18"/><path d="M12 13v5M9.5 15.5L12 18l2.5-2.5" stroke="#ef5350"/>'},
  text:  {name:"Texte", n:1, icon:'<path d="M5 6V4h14v2M12 4v16M9 20h6"/>'},
  brush: {name:"Pinceau", icon:'<path d="M14 4l6 6-9 9-6 1 1-6z"/>'},
  m:     {name:"Mesure", n:2, icon:'<path d="M3 16L16 3l5 5L8 21zM7 12l2 2M10 9l2 2M13 6l2 2"/>'}
};
TOOLS.vp = {name:"Volume profile (plage fixe)", n:2, icon:'<path d="M4 4h6M4 8h12M4 12h9M4 16h15M4 20h7"/>'};
const TOOL_GROUPS = [[""], ["t","ray","x","h","v","c"], ["r","arrow","brush","text"], ["f","long","short","m","vp"]];
const ACTIONS = {
  magnet: {name:"Aimant (colle aux mèches et clôtures)", toggle:true, icon:'<path d="M5 4v8a7 7 0 0 0 14 0V4h-4v8a3 3 0 0 1-6 0V4zM5 8h4M15 8h4"/>'},
  locked: {name:"Verrouiller les dessins", toggle:true, icon:'<rect x="5" y="11" width="14" height="9" rx="1.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>'},
  hidden: {name:"Masquer les dessins", toggle:true, icon:'<path d="M2 12s4-6.5 10-6.5S22 12 22 12s-4 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'},
  undo:   {name:"Annuler (Ctrl+Z)", icon:'<path d="M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3"/>'},
  redo:   {name:"Rétablir (Ctrl+Y)", icon:'<path d="M15 14l5-5-5-5M20 9H10a6 6 0 0 0 0 12h3"/>'},
  clear:  {name:"Supprimer (la sélection, sinon tout)", icon:'<path d="M4 7h16M10 4h4M6 7l1 13h10l1-13M10 11v5M14 11v5"/>'}
};
const COLORS = ["#2962ff","#26a69a","#ef5350","#ff9800","#e040fb","#ffffff","#000000"];
const DEFAULT_PEN = {f:"#ff9800", long:"#2962ff", short:"#2962ff", text:"#2962ff", m:"#26a69a", brush:"#ff9800"};

const flags = {magnet:false, locked:false, hidden:false, ...load("flags", {})};
const pens = load("pens", {});
const newId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
// anciens dessins (versions précédentes : points a et b) -> liste de points
for (const sym in state.drawings) {
  state.drawings[sym] = (Array.isArray(state.drawings[sym]) ? state.drawings[sym] : []).map(d =>
    d && d.pts ? d : d && d.a ? {id:newId(), type:d.type, pts:d.b ? [d.a, d.b] : [d.a]} : null).filter(Boolean);
}
save("drawings", state.drawings);

let selected = null, drag = null, swallow = false, styleFor = "", undoStacks = {}, redoStacks = {};
const list = () => state.drawings[state.symbol] ||= [];
const byId = id => list().find(d => d.id === id);
const ready = () => chart && data && data.symbol === state.symbol && chart.panes().length;
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;"}[c]));

/* conversions temps / prix <-> pixels */
function indexOf(t) {
  const c = data.candles, n = c.length, step = SECONDS[state.tf];
  if (t <= c[0].time) return (t - c[0].time) / step;
  if (t >= c[n - 1].time) return n - 1 + (t - c[n - 1].time) / step;
  let lo = 0, hi = n - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (c[m].time <= t) lo = m; else hi = m; }
  return lo + (t - c[lo].time) / (c[hi].time - c[lo].time);
}
function timeOf(i) {
  const c = data.candles, n = c.length, step = SECONDS[state.tf];
  if (i <= 0) return c[0].time + i * step;
  if (i >= n - 1) return c[n - 1].time + (i - n + 1) * step;
  const lo = Math.floor(i);
  return c[lo].time + (i - lo) * (c[lo + 1].time - c[lo].time);
}
function xAt(t) {
  const index = indexOf(t), base = Math.floor(index), ts = chart.timeScale();
  const a = ts.logicalToCoordinate(base), b = ts.logicalToCoordinate(base + 1);
  return a == null || b == null ? null : a + (index - base) * (b - a);
}
function logicalAt(x) {      // position fractionnaire (en bougies) sous le pixel x
  const ts = chart.timeScale(), l = ts.coordinateToLogical(x); if (l == null) return null;
  const a = ts.logicalToCoordinate(l), b = ts.logicalToCoordinate(l + 1);
  return a == null || b == null || a === b ? l : l + (x - a) / (b - a);
}
const yAt = p => main.priceToCoordinate(p);
function pointAt(x, y, free) {
  const l = logicalAt(x); if (l == null) return null;
  const i = free ? l : Math.round(l);
  let p = main.coordinateToPrice(y); if (p == null) return null;
  if (flags.magnet && !free && i >= 0 && i < data.candles.length) {
    const c = state.type === "heikin" ? data.ha[i] : data.candles[i];
    let best = 30;
    for (const v of [c.open, c.high, c.low, c.close]) { const gap = Math.abs(yAt(v) - y); if (gap < best) { best = gap; p = v; } }
  }
  return {t:timeOf(i), p};
}

/* forme d'un dessin : image SVG + zones cliquables + poignées */
function geometry(d) {
  const W = +$("overlay").getAttribute("width"), H = +$("overlay").getAttribute("height");
  const src = d.live ? [d.pts[0], {...d.pts[1], t:data.candles[data.candles.length - 1].time}] : d.pts;
  const pts = src.map(q => ({x:xAt(q.t), y:yAt(q.p)}));
  if (!pts.length || pts.some(q => q.x == null || q.y == null)) return null;
  const color = d.color || DEFAULT_PEN[d.type] || "#2962ff", width = d.width || 2;
  const g = {svg:"", segs:[], boxes:[], handles:pts.map((q, k) => [q.x, q.y, k])};
  const [a, b, c] = pts;
  const line = (x1, y1, x2, y2, hit = true, col = color, w = width) => {
    g.svg += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${col}" stroke-width="${w}" stroke-linecap="round"${d.dash ? ' stroke-dasharray="7 5"' : ""}/>`;
    if (hit) g.segs.push([x1, y1, x2, y2]);
  };
  const rect = (x, y, w, h, fill, stroke, hit = true) => {
    g.svg += `<rect x="${x}" y="${y}" width="${Math.max(w, 0)}" height="${Math.max(h, 0)}" fill="${fill}" stroke="${stroke}" stroke-width="1"/>`;
    if (hit) g.boxes.push([x, y, w, h]);
  };
  const text = (x, y, s, col = color, size = 11) => g.svg += `<text x="${x}" y="${y}" fill="${col}" font-size="${size}">${esc(s)}</text>`;
  const extend = (p, q) => { const dx = q.x - p.x, dy = q.y - p.y, len = Math.hypot(dx, dy) || 1, k = (W + H + 4000) / len; return {x:q.x + dx * k, y:q.y + dy * k}; };

  if (d.type === "h") { line(0, a.y, W, a.y); text(W - 78, a.y - 5, fmt(d.pts[0].p)); g.handles = [[Math.min(Math.max(a.x, 8), W - 8), a.y, 0]]; }
  else if (d.type === "v") { line(a.x, 0, a.x, H); text(a.x + 5, H - 6, timeText(Math.round(d.pts[0].t), true)); g.handles = [[a.x, Math.min(Math.max(a.y, 8), H - 8), 0]]; }
  else if (d.type === "text") {
    const size = 12 + (d.width || 2) * 2, w = [...(d.text || "")].length * size * 0.58;
    text(a.x, a.y, d.text || "", color, size); g.boxes.push([a.x - 3, a.y - size, w + 6, size + 6]);
  }
  else if (d.type === "brush") {
    g.svg += `<polyline points="${pts.map(q => q.x + "," + q.y).join(" ")}" fill="none" stroke="${color}" stroke-width="${width}" stroke-linejoin="round" stroke-linecap="round"/>`;
    for (let i = 1; i < pts.length; i++) g.segs.push([pts[i-1].x, pts[i-1].y, pts[i].x, pts[i].y]);
    g.handles = [];
  }
  else if (d.type === "vpc") vpcShape(d, g, W, H);
  else if (d.type === "vp") { if (b) vpShape(d, g, a, b, W, H, src); }
  else if (!b) return g;                                   // en cours de tracé
  else if (d.type === "t") line(a.x, a.y, b.x, b.y);
  else if (d.type === "ray") { const e = extend(a, b); line(a.x, a.y, e.x, e.y); }
  else if (d.type === "x") { const e = extend(a, b), s = extend(b, a); line(s.x, s.y, e.x, e.y); }
  else if (d.type === "arrow") {
    line(a.x, a.y, b.x, b.y);
    const angle = Math.atan2(b.y - a.y, b.x - a.x), head = 8 + width * 2;
    g.svg += `<polygon points="${b.x},${b.y} ${b.x - head * Math.cos(angle - .45)},${b.y - head * Math.sin(angle - .45)} ${b.x - head * Math.cos(angle + .45)},${b.y - head * Math.sin(angle + .45)}" fill="${color}"/>`;
  }
  else if (d.type === "c") {
    line(a.x, a.y, b.x, b.y);
    if (c) {
      const dy = c.y - (b.x === a.x ? a.y : a.y + (b.y - a.y) * (c.x - a.x) / (b.x - a.x));
      g.svg += `<polygon points="${a.x},${a.y} ${b.x},${b.y} ${b.x},${b.y + dy} ${a.x},${a.y + dy}" fill="${color}1f"/>`;
      line(a.x, a.y + dy, b.x, b.y + dy);
    }
  }
  else if (d.type === "r") rect(Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(b.x - a.x), Math.abs(b.y - a.y), color + "26", color);
  else if (d.type === "f") {
    const left = Math.min(a.x, b.x), right = Math.max(a.x, b.x, left + 60);
    line(a.x, a.y, b.x, b.y, true, "#787b86", 1);
    for (const r of [0, .236, .382, .5, .618, .786, 1]) {
      const p = d.pts[1].p + (d.pts[0].p - d.pts[1].p) * r, y = yAt(p);
      line(left, y, right, y, true, color, 1); text(left + 2, y - 3, `${r} — ${fmt(p)}`);
    }
  }
  else if (d.type === "long" || d.type === "short") {
    const [entry, target, stop] = d.pts, x = a.x, w = b.x - a.x;
    const percent = p => ((p / entry.p - 1) * 100).toFixed(2) + " %";
    const ratio = Math.abs(entry.p - stop.p) ? Math.abs(target.p - entry.p) / Math.abs(entry.p - stop.p) : 0;
    rect(x, Math.min(a.y, b.y), w, Math.abs(b.y - a.y), "#26a69a33", "#26a69a");
    rect(x, Math.min(a.y, c.y), w, Math.abs(c.y - a.y), "#ef535033", "#ef5350");
    line(x, a.y, x + w, a.y, true, color, width);
    text(x + 4, b.y + (b.y < a.y ? 13 : -5), `Cible ${fmt(target.p)} (${percent(target.p)})`, "#26a69a");
    text(x + 4, c.y + (c.y < a.y ? 13 : -5), `Stop ${fmt(stop.p)} (${percent(stop.p)})`, "#ef5350");
    text(x + 4, a.y - 5, `${d.type === "long" ? "Achat" : "Vente"} ${fmt(entry.p)} · R/R ${ratio.toFixed(2)}`, color);
    g.handles = [[x, a.y, 0], [x, b.y, 1], [x, c.y, 2], [x + w, a.y, "w"]];
  }
  else if (d.type === "m") {
    const diff = d.pts[1].p - d.pts[0].p, col = diff >= 0 ? "#26a69a" : "#ef5350";
    const bars = Math.round(indexOf(d.pts[1].t) - indexOf(d.pts[0].t)), top = Math.min(a.y, b.y), left = Math.min(a.x, b.x);
    rect(left, top, Math.abs(b.x - a.x), Math.abs(b.y - a.y), col + "33", col);
    line(a.x, a.y, b.x, b.y, false, col, 1);
    text(left + 4, top - 6, `${diff >= 0 ? "+" : ""}${fmt(diff)} (${(diff / d.pts[0].p * 100).toFixed(2)} %) · ${bars} bougies`, col);
  }
  return g;
}
function distance(px, py, [x1, y1, x2, y2]) {
  const dx = x2 - x1, dy = y2 - y1, len = dx * dx + dy * dy;
  const k = len ? Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / len)) : 0;
  return Math.hypot(px - x1 - k * dx, py - y1 - k * dy);
}
function hitTest(x, y) {
  if (flags.hidden || !ready()) return null;
  const chosen = byId(selected), g0 = chosen && geometry(chosen);
  if (g0 && !flags.locked) for (const [hx, hy, k] of g0.handles) if (Math.hypot(x - hx, y - hy) <= 9) return {d:chosen, handle:k};
  for (const d of [...list()].reverse()) {
    const g = geometry(d); if (!g) continue;
    if (g.segs.some(s => distance(x, y, s) <= 7) || g.boxes.some(([bx, by, w, h]) => x >= bx && x <= bx + w && y >= by && y <= by + h)) return {d, handle:null};
  }
  return null;
}
function renderOverlay() {
  requestAnimationFrame(renderOverlay);
  updateCountdown(); safe(drawHeat); safe(renderChips);
  if (!ready()) { if (lastSvg) $("overlay").innerHTML = lastSvg = ""; updateStyleBar(); return; }
  const width = $("chart").clientWidth - chart.priceScale("right").width(), height = chart.panes()[0].getHeight();
  if (!(width > 0 && height > 0)) return;
  $("overlay").setAttribute("width", width); $("overlay").setAttribute("height", height);
  let svg = "";
  const vp = data.profile;
  if (state.on.vp && vp) {
    const max = Math.max(...vp.rows);
    vp.rows.forEach((v, i) => {
      const top = yAt(vp.low + (i + 1) * vp.step), bottom = yAt(vp.low + i * vp.step);
      if (top == null || bottom == null) return;
      const mid = vp.low + (i + .5) * vp.step, len = v / max * width * 0.22;
      svg += `<rect x="${width - len}" y="${top}" width="${len}" height="${Math.max(bottom - top - 1, 1)}" fill="${mid >= vp.val && mid <= vp.vah ? "#26c6da44" : "#787b8633"}"/>`;
    });
  }
  svg += safe(vpmSvg, width, height) + safe(fvgSvg, width) + safe(po3Svg, width) + safe(wallsSvg, width) + safe(fpSvg, width, height) + safe(dpSvg, width, height) + safe(tapeSvg, width, height) + safe(absSvg, width, height);
  if (!flags.hidden) {
    for (const d of list()) {
      const g = geometry(d); if (!g) continue;
      svg += g.svg;
      if (d.id === selected && !flags.locked) svg += g.handles.map(([x, y]) => `<circle class="handle" cx="${x}" cy="${y}" r="5" fill="#fff" stroke="#2962ff" stroke-width="2"/>`).join("");
    }
  }
  if (tool && pending.length && mouse) {
    const g = geometry({type:tool, pts:[...pending, mouse], ...pens[tool]});
    if (g) svg += g.svg;
  }
  if (svg !== lastSvg) $("overlay").innerHTML = lastSvg = svg;
  updateStyleBar();
}

/* historique, sélection, modifications */
function persist() { save("drawings", state.drawings); }
function snapshot() {
  (undoStacks[state.symbol] ||= []).push(JSON.stringify(list()));
  if (undoStacks[state.symbol].length > 60) undoStacks[state.symbol].shift();
  redoStacks[state.symbol] = [];
}
function travel(from, to) {
  const stack = from[state.symbol];
  if (!stack || !stack.length) return;
  (to[state.symbol] ||= []).push(JSON.stringify(list()));
  state.drawings[state.symbol] = JSON.parse(stack.pop()); selected = null; pending = []; persist();
}
const undo = () => travel(undoStacks, redoStacks), redo = () => travel(redoStacks, undoStacks);
function removeDrawings() {
  if (!list().length) return;
  snapshot();
  if (byId(selected)) state.drawings[state.symbol] = list().filter(d => d.id !== selected);
  else { state.drawings[state.symbol] = []; toast("Dessins effacés — Ctrl+Z pour annuler", 3000); }
  selected = null; persist();
}
function addDrawing(type, pts, extra) {
  snapshot();
  const d = {id:newId(), type, pts, ...pens[type], ...extra};
  list().push(d); persist(); return d;
}
function change(id, values) {
  const d = byId(id); if (!d) return;
  snapshot();
  const now = byId(id); Object.assign(now, values);
  if (!("text" in values)) { pens[now.type] = {...pens[now.type], ...values}; save("pens", pens); }
  persist(); styleFor = "";
}
function updateStyleBar() {
  const d = !tool && !flags.hidden && ready() ? byId(selected) : null, bar = $("styleBar");
  const key = d ? [d.id, d.color, d.width, d.dash, d.res, d.per].join("|") : "";
  if (key === styleFor) return;
  styleFor = key; bar.style.display = d ? "flex" : "none";
  if (!d) return bar.replaceChildren();
  const button = (label, title, run, on) => { const b = el("button", label, on ? "on" : ""); b.title = title; b.onclick = run; return b; };
  const current = d.color || DEFAULT_PEN[d.type] || "#2962ff";
  const nodes = [el("b", TOOLS[d.type].name)];
  if (d.type === "vpc") {
    const per = el("select"), res = el("select");
    for (const [v, t] of VPM_PERIODS) { const o = el("option", "Bougie " + t); o.value = v; per.append(o); }
    for (const [v, t] of [["auto","Données : auto"],["1m","Données 1 min"],["5m","Données 5 min"],["15m","Données 15 min"],["30m","Données 30 min"],["chart","Unité du graphique"]]) { const o = el("option", t); o.value = v; res.append(o); }
    per.value = d.per || "1h"; res.value = d.res || "auto"; per.onchange = () => { vpm.per0 = per.value; saveVpm(); change(d.id, {per:per.value}); }; res.onchange = () => change(d.id, {res:res.value});
    const shift = k => () => { snapshot(); const x = byId(d.id); x.pts = [{t:x.pts[0].t + k * SECONDS[x.per || "1h"], p:x.pts[0].p}]; persist(); styleFor = ""; };
    const custom = el("input"); custom.type = "color"; custom.value = d.color || "#00bcd4"; custom.title = "Couleur"; custom.onchange = () => change(d.id, {color:custom.value});
    nodes.push(per, res, button("◀", "Bougie précédente", shift(-1)), button("▶", "Bougie suivante", shift(1)), custom);
  } else if (d.type === "vp") {
    const sel = el("select");
    for (const [v, t] of [["auto","Précision : auto"],["1m","Données 1 min"],["5m","Données 5 min"],["15m","Données 15 min"],["1h","Données 1 h"],["chart","Unité du graphique"]]) { const o = el("option", t); o.value = v; sel.append(o); }
    sel.value = d.res || "auto"; sel.onchange = () => change(d.id, {res:sel.value}); nodes.push(sel);
  } else if (d.type !== "m") {
    for (const col of COLORS) {
      const s = button("", col, () => change(d.id, {color:col})); s.className = "swatch" + (col === current ? " on" : ""); s.style.background = col; nodes.push(s);
    }
    const custom = el("input"); custom.type = "color"; custom.value = current; custom.title = "Autre couleur"; custom.onchange = () => change(d.id, {color:custom.value}); nodes.push(custom);
    for (const w of [1, 2, 4]) nodes.push(button(d.type === "text" ? ["A-", "A", "A+"][[1,2,4].indexOf(w)] : w + " px", "Épaisseur", () => change(d.id, {width:w}), (d.width || 2) === w));
    if (!["text","brush","r"].includes(d.type)) nodes.push(button("- - -", "Pointillés", () => change(d.id, {dash:!d.dash}), d.dash));
  }
  if (d.type === "text") nodes.push(button("Modifier", "Modifier le texte", () => editText(d)));
  nodes.push(button("🗑", "Supprimer (touche Suppr)", removeDrawings));
  bar.replaceChildren(...nodes);
}
function editText(d, point, x, y) {
  const box = $("textBox");
  if (d) { x = xAt(d.pts[0].t); y = yAt(d.pts[0].p); }
  const sym = state.symbol;
  box.value = d ? d.text : ""; box.style.display = "block";
  box.style.left = Math.max(4, Math.min(x, $("stage").clientWidth - 230)) + "px"; box.style.top = Math.max(4, y - 24) + "px";
  const close = keep => {
    if (box.style.display === "none") return;
    box.style.display = "none"; box.onkeydown = box.onblur = null;
    const value = box.value.trim();
    if (!keep || !value || sym !== state.symbol) return;
    if (d) change(d.id, {text:value}); else selected = addDrawing("text", [point], {text:value}).id;
  };
  box.onkeydown = e => { e.stopPropagation(); if (e.key === "Enter") close(true); if (e.key === "Escape") close(false); };
  box.onblur = () => close(true);
  setTimeout(() => box.focus(), 0);
}

/* outils */
function setTool(t) {
  tool = t; pending = []; mouse = null; drag = null;
  if (t) { selected = null; if (flags.hidden) setFlag("hidden", false); }
  $("stage").classList.toggle("drawing", !!t); $("stage").classList.remove("over");
  document.querySelectorAll("[data-tool]").forEach(b => b.classList.toggle("on", b.dataset.tool === t));
  const n = TOOLS[t].n;
  $("hint").textContent = !t ? "" : TOOLS[t].name + " : " + (t === "brush" ? "maintiens le clic et dessine" : t === "text" ? "clique où écrire" :
    n === 1 ? "clique sur le graphique" : n === 2 ? "clique le 1er point puis le 2e (ou glisse)" : "clique 2 points pour la ligne, puis un 3e pour la largeur") + " · Échap pour annuler";
  $("hint").style.display = t ? "block" : "none";
}
const resetDrawing = () => { selected = null; setTool(""); $("textBox").onblur = null; $("textBox").style.display = "none"; };
function setFlag(name, value) {
  flags[name] = value; save("flags", flags);
  if (name === "hidden" && value) selected = null;
  document.querySelectorAll(`[data-action=${name}]`).forEach(b => b.classList.toggle("on", value));
}
function action(name) {
  if (ACTIONS[name].toggle) return setFlag(name, !flags[name]);
  if (!ready()) return;
  if (name === "undo") undo(); else if (name === "redo") redo(); else removeDrawings();
}
function buildToolbar() {
  const button = (attr, key, info) => {
    const b = el("button"); b.dataset[attr] = key; b.title = info.name; b.setAttribute("aria-label", info.name); b.innerHTML = svgIcon(info.icon);
    b.onclick = () => attr === "tool" ? setTool(key) : action(key);
    if (attr === "tool" ? key === tool : info.toggle && flags[key]) b.classList.add("on");
    return b;
  };
  const nodes = [];
  for (const group of TOOL_GROUPS) nodes.push(...group.map(k => button("tool", k, TOOLS[k])), el("hr"));
  nodes.push(...Object.keys(ACTIONS).map(k => button("action", k, ACTIONS[k])));
  $("tools").replaceChildren(...nodes);
  const entry = (attr, key, info) => {
    const row = el("div"), icon = el("span"); icon.innerHTML = svgIcon(info.icon); row.append(icon, el("span", info.name)); row.dataset[attr === "tool" ? "menuTool" : "menuAction"] = key;
    row.onclick = () => { $("drawMenu").classList.remove("open"); attr === "tool" ? setTool(key) : action(key); };
    return row;
  };
  $("drawMenu").replaceChildren(...Object.keys(TOOLS).map(k => entry("tool", k, TOOLS[k])), el("hr"), ...Object.keys(ACTIONS).map(k => entry("action", k, ACTIONS[k])));
}
buildToolbar();
$("drawBtn").onclick = () => $("drawMenu").classList.toggle("open");

/* souris et tactile : écoutés avant le graphique, pour qu'il ne bouge pas pendant qu'on dessine */
function local(e) { const r = $("overlay").getBoundingClientRect(); return {x:e.clientX - r.left, y:e.clientY - r.top}; }
const inPane = ({x, y}) => x >= 0 && y >= 0 && x <= +$("overlay").getAttribute("width") && y <= +$("overlay").getAttribute("height");
const ours = e => e.target.closest("#styleBar, #textBox, #message, .oc, #zbar, #scalp, #ctx, .drawer, .rz, #tfBox");
function grab(e) { e.preventDefault(); e.stopPropagation(); swallow = true; }
function position(type, at) {
  const sign = type === "long" ? 1 : -1, end = pointAt(at.x + 160, at.y, true), entry = pointAt(at.x, at.y);
  const base = yAt(entry.p), target = main.coordinateToPrice(base - sign * 100), stop = main.coordinateToPrice(base + sign * 50);
  return [entry, {t:end.t, p:target}, {t:end.t, p:stop}];
}
$("stage").addEventListener("pointerdown", e => {
  if (ours(e) || !ready()) return;
  if (e.button !== 0) { if (tool) setTool(""); return; }
  const at = local(e); if (!inPane(at)) return;
  if ($("textBox").style.display === "block") { grab(e); $("textBox").blur(); return; }
  if (tool) {
    grab(e);
    const point = pointAt(at.x, at.y, tool === "brush"); if (!point) return;
    mouse = point;
    if (tool === "brush") { pending = [point]; drag = {mode:"brush"}; }
    else if (tool === "text") { setTool(""); editText(null, point, at.x, at.y); }
    else if (tool === "long" || tool === "short") { const type = tool; setTool(""); selected = addDrawing(type, position(type, at)).id; }
    else {
      pending.push(point);
      if (pending.length >= TOOLS[tool].n) finish(); else drag = {mode:"create", from:at};
    }
    return;
  }
  const hit = hitTest(at.x, at.y);
  if (!hit) { selected = null; return; }
  grab(e); selected = hit.d.id;
  if (!flags.locked) drag = {mode:"edit", id:hit.d.id, handle:hit.handle, from:at, start:logicalAt(at.x), pts:hit.d.pts.map(q => ({...q})), moved:false};
}, true);
function finish() {
  const type = tool, pts = pending;
  setTool(""); selected = addDrawing(type, pts, type === "vpc" ? {per:(pens.vpc && pens.vpc.per) || vpm.per0, res:"auto"} : undefined).id;
}
for (const name of ["mousedown", "touchstart", "touchmove"])
  $("stage").addEventListener(name, e => { if (swallow && !ours(e)) { e.stopPropagation(); if (e.cancelable) e.preventDefault(); } }, {capture:true, passive:false});
$("stage").addEventListener("dblclick", e => {
  if (tool || ours(e) || !ready()) return;
  const at = local(e), hit = inPane(at) && hitTest(at.x, at.y);
  if (!hit) return;
  e.stopPropagation(); if (hit.d.type === "text" && !flags.locked) editText(hit.d);
}, true);
window.addEventListener("pointermove", e => {
  if (!ready()) return;
  const at = local(e);
  if (tool) {
    const point = pointAt(at.x, at.y, tool === "brush");
    if (point) { mouse = point; if (drag && drag.mode === "brush" && pending.length < 800) pending.push(point); }
    return;
  }
  if (!drag || drag.mode !== "edit") { $("stage").classList.toggle("over", inPane(at) && !ours(e) && !!hitTest(at.x, at.y)); return; }
  if (!drag.moved) { if (Math.hypot(at.x - drag.from.x, at.y - drag.from.y) < 3) return; snapshot(); drag.moved = true; }
  const d = byId(drag.id); if (!d) return;
  if (drag.handle == null) {                     // déplacement de tout le dessin
    const bars = Math.round(logicalAt(at.x) - drag.start), dy = at.y - drag.from.y;
    d.pts = drag.pts.map(q => ({t:timeOf(indexOf(q.t) + bars), p:main.coordinateToPrice(yAt(q.p) + dy)}));
    return;
  }
  const point = pointAt(at.x, at.y); if (!point) return;
  if (d.type === "long" || d.type === "short") {
    const [entry, target, stop] = d.pts, up = d.type === "long";
    const above = (p, ref) => up ? Math.max(p, ref) : Math.min(p, ref), below = (p, ref) => up ? Math.min(p, ref) : Math.max(p, ref);
    if (drag.handle === "w") { const end = timeOf(Math.max(indexOf(point.t), indexOf(entry.t) + 2)); target.t = stop.t = end; }
    else if (drag.handle === 1) target.p = above(point.p, entry.p);
    else if (drag.handle === 2) stop.p = below(point.p, entry.p);
    else { entry.p = above(below(point.p, target.p), stop.p); entry.t = timeOf(Math.min(indexOf(point.t), indexOf(target.t) - 2)); }
  } else d.pts[drag.handle] = point;
});
window.addEventListener("pointerup", e => {
  setTimeout(() => swallow = false, 0);
  if (!drag) return;
  const done = drag; drag = null;
  if (!ready()) return;
  if (done.mode === "brush") { if (pending.length > 1) finish(); else pending = []; }
  else if (done.mode === "create" && tool) {      // tracé en glissant
    const at = local(e);
    if (Math.hypot(at.x - done.from.x, at.y - done.from.y) > 8) {
      const point = pointAt(at.x, at.y);
      if (point) { pending.push(point); if (pending.length >= TOOLS[tool].n) finish(); }
    }
  }
  else if (done.moved) persist();
});
window.addEventListener("pointercancel", () => { drag = null; swallow = false; });
document.addEventListener("keydown", e => {
  if (e.key === "Escape") { closeIndicatorSettings(); resetDrawing(); document.querySelectorAll(".menu").forEach(m => m.classList.remove("open")); return; }
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
  const key = e.key.toLowerCase();
  if ((e.ctrlKey || e.metaKey) && key === "z") { e.preventDefault(); e.shiftKey ? action("redo") : action("undo"); }
  else if ((e.ctrlKey || e.metaKey) && key === "y") { e.preventDefault(); action("redo"); }
  else if ((key === "delete" || key === "backspace") && byId(selected)) { e.preventDefault(); removeDrawings(); }
  else if (e.altKey && !e.ctrlKey) { const t = Object.keys(TOOLS).find(k => TOOLS[k].key === e.code); if (t) { e.preventDefault(); setTool(t); } }
});

/* ---------- unités supérieures, FVG, PO3, profils de volume, flux ---------- */
const safe = (fn, ...a) => { try { return fn(...a); } catch (e) { console.error(e); return ""; } };
const qty = v => v >= 100 ? compact(v) : v.toLocaleString("fr-FR", {maximumSignificantDigits:3});
const ohlcCache = {};
function ohlc(tf) {
  if (tf === state.tf && data) return data.candles;
  const e = ohlcCache[state.symbol + "|" + tf] ||= {candles:null, at:0, busy:false};
  if (!e.busy && Date.now() - e.at > 15000) {
    e.busy = true;
    fetchJson("/api/ohlcv?" + new URLSearchParams({symbol:state.symbol, tf})).then(j => { e.candles = j.candles; })
      .catch(() => {}).finally(() => { e.at = Date.now(); e.busy = false; });
  }
  return e.candles;
}

/* FVG : écart entre la mèche de la bougie 1 et celle de la bougie 3 */
const fvgCache = new Map();
function fvgCompute(c) {
  const n = c.length, S = state.style; if (n < 5) return [];
  let sum = 0, cnt = 0;
  for (let i = Math.max(0, n - 50); i < n; i++) { sum += c[i].high - c[i].low; cnt++; }
  const min = sum / cnt * S.fvgMin, out = [];
  for (let i = Math.max(2, n - 300); i < n; i++) {
    const a = c[i - 2], k = c[i], up = k.low > a.high;
    if (!up && !(k.high < a.low)) continue;
    const top = up ? k.low : a.low, bottom = up ? a.high : k.high;
    if (top - bottom < min) continue;
    let rt = top, rb = bottom, filledAt = null;
    for (let j = i + 1; j < n; j++) {
      if (up) { rt = Math.min(rt, c[j].low); if (rt <= bottom) { filledAt = c[j].time; break; } }
      else { rb = Math.max(rb, c[j].high); if (rb >= top) { filledAt = c[j].time; break; } }
    }
    out.push({up, t0:c[i - 1].time, top:filledAt || !up ? top : rt, bottom:filledAt || up ? bottom : rb, filledAt});
  }
  const open = out.filter(g => !g.filledAt).slice(-40), done = S.fvgFilled ? out.filter(g => g.filledAt).slice(-20) : [];
  return [...done, ...open];
}
function fvgOf(candles, tag) {
  const l = candles[candles.length - 1], S = state.style;
  const key = [state.symbol, tag, candles.length, l.time, l.high, l.low, l.close, S.fvgMin, S.fvgFilled].join("|");
  if (!fvgCache.has(key)) { fvgCache.set(key, fvgCompute(candles)); if (fvgCache.size > 12) fvgCache.delete(fvgCache.keys().next().value); }
  return fvgCache.get(key);
}
function fvgSvg(W) {
  if (!state.on.fvg) return "";
  const S = state.style; let svg = "";
  const paint = (candles, tag) => {
    for (const g of fvgOf(candles, tag)) {
      const col = g.up ? (state.colors.fvg || S.up) : S.down;
      const x1 = xAt(g.t0), x2 = g.filledAt ? xAt(g.filledAt) : W, yT = yAt(g.top), yB = yAt(g.bottom);
      if ([x1, x2, yT, yB].some(v => v == null) || x2 < 0 || x1 > W) continue;
      const mid = (yT + yB) / 2;
      svg += `<rect x="${x1}" y="${yT}" width="${Math.max(x2 - x1, 1)}" height="${Math.max(yB - yT, 1)}" fill="${col}${g.filledAt ? "0d" : tag ? "1c" : "2e"}" stroke="${tag ? col : "none"}" stroke-dasharray="4 3"/>` +
        `<line x1="${x1}" x2="${x2}" y1="${mid}" y2="${mid}" stroke="${col}" stroke-opacity=".5" stroke-dasharray="2 4"/>` +
        `<text x="${Math.max(x1, 0) + 3}" y="${yT + 10}" fill="${col}" font-size="${state.indicatorFonts.fvg || 10}">FVG${tag ? " " + tag : ""}${g.filledAt ? " (comblé)" : ""}</text>`;
    }
  };
  paint(data.candles, "");
  if (S.fvgTf && SECONDS[S.fvgTf] > SECONDS[state.tf]) { const h = ohlc(S.fvgTf); if (h && h.length) paint(h, S.fvgTf); }
  return svg;
}

/* PO3 : accumulation, manipulation, distribution de la bougie de l'unité supérieure */
function po3Tf() {
  const want = state.style.po3Tf;
  return SECONDS[want] > SECONDS[state.tf] ? want : ["1h", "4h", "1d", "1w"].find(t => SECONDS[t] > SECONDS[state.tf]) || null;
}
function po3Svg(W) {
  if (!state.on.po3) return "";
  const tf = po3Tf(); if (!tf) return "";
  const h = ohlc(tf); if (!h || !h.length) return "";
  const step = SECONDS[tf], c = data.candles, S = state.style, ltf = SECONDS[state.tf];
  const T = (x, y, s, col, size = (state.indicatorFonts.po3 || 10)) => `<text x="${x}" y="${y}" fill="${col}" font-size="${size}">${esc(s)}</text>`;
  let svg = "";
  for (const k of h.slice(-3)) {
    const bull = k.close >= k.open, col = state.colors.po3 || (bull ? S.up : S.down);
    const x1 = xAt(k.time), x2e = xAt(k.time + step), yH = yAt(k.high), yL = yAt(k.low), yO = yAt(k.open);
    if ([x1, x2e, yH, yL, yO].some(v => v == null)) continue;
    const x2 = Math.min(x2e, W), left = Math.max(x1, 0);
    svg += `<rect x="${x1}" y="${yH}" width="${Math.max(x2 - x1, 1)}" height="${Math.max(yL - yH, 1)}" fill="${col}12" stroke="${col}66" stroke-dasharray="5 4"/>` +
      `<line x1="${x1}" x2="${x2}" y1="${yO}" y2="${yO}" stroke="${col}" stroke-dasharray="6 4"/>` + T(left + 4, yO - 4, "Open " + tf, col);
    const sub = c.filter(q => q.time >= k.time && q.time < k.time + step);
    let note = "";
    if (sub.length >= 3 && sub[0].time <= k.time + ltf) {
      let hi = sub[0], lo = sub[0];
      for (const q of sub) { if (q.high > hi.high) hi = q; if (q.low < lo.low) lo = q; }
      const M = bull ? lo : hi, D = bull ? hi : lo, mp = bull ? M.low : M.high, dp = bull ? D.high : D.low;
      const classic = (bull ? k.low < k.open : k.high > k.open) && M.time <= D.time;
      const px = [xAt(k.time), xAt(M.time), xAt(D.time)], py = [yO, yAt(mp), yAt(dp)];
      if (classic && px.every(v => v != null) && py.every(v => v != null)) {
        svg += `<polyline points="${px.map((x, i) => x + "," + py[i]).join(" ")}" fill="none" stroke="#ffffffaa" stroke-width="1.5"/>` +
          `<circle cx="${px[1]}" cy="${py[1]}" r="4" fill="#ff9800"/><circle cx="${px[2]}" cy="${py[2]}" r="4" fill="${col}"/>` +
          T(left + 4, yO + 13, "A accumulation", "#b2b5be") + T(px[1] + 6, py[1] + (bull ? 14 : -7), "M manipulation", "#ff9800") + T(px[2] + 6, py[2] + (bull ? -7 : 14), "D distribution", col);
      } else note = " · pas de manipulation classique";
    }
    svg += T(left + 4, Math.min(yH, yL) + 12, `PO3 ${tf} · ${bull ? "haussier" : "baissier"}${note}`, col, 11);
  }
  const k = h[h.length - 1], col = k.close >= k.open ? S.up : S.down, cx = W - 26;
  const yO = yAt(k.open), yC = yAt(k.close), yH = yAt(k.high), yL = yAt(k.low);
  if ([yO, yC, yH, yL].every(v => v != null))
    svg += `<line x1="${cx}" x2="${cx}" y1="${yH}" y2="${yL}" stroke="${col}" stroke-width="2"/><rect x="${cx - 7}" y="${Math.min(yO, yC)}" width="14" height="${Math.max(Math.abs(yC - yO), 1)}" fill="${col}"/>` + T(cx - 9, yL + 13, tf, col);
  return svg;
}

/* profil de volume à plage fixe */
function profileOf(c, bins = 64, va = 0.7) {
  if (!c.length) return null;
  let lo = Infinity, hi = -Infinity, total = 0;
  for (const k of c) { lo = Math.min(lo, k.low); hi = Math.max(hi, k.high); total += k.volume; }
  if (!(hi > lo)) return null;
  const byTime = !(total > 0), step = (hi - lo) / bins, rows = new Array(bins).fill(0);
  for (const k of c) {
    const w = byTime ? 1 : k.volume; if (!(w > 0)) continue;
    const f = Math.min(Math.floor((k.low - lo) / step), bins - 1), l = Math.min(Math.floor((k.high - lo) / step), bins - 1), rng = k.high - k.low;
    if (rng <= 0 || f === l) { rows[f] += w; continue; }
    for (let i = f; i <= l; i++) rows[i] += w * Math.max(Math.min(k.high, lo + (i + 1) * step) - Math.max(k.low, lo + i * step), 0) / rng;
  }
  let poc = 0; rows.forEach((v, i) => { if (v > rows[poc]) poc = i; });
  let a = poc, b = poc, area = rows[poc]; const target = rows.reduce((s, v) => s + v, 0) * va;
  while (area < target && (a > 0 || b < bins - 1)) {
    const below = a > 0 ? rows[a - 1] : -1, above = b < bins - 1 ? rows[b + 1] : -1;
    if (above >= below) area += rows[++b]; else area += rows[--a];
  }
  return {low:lo, step, rows, poc:lo + (poc + .5) * step, vah:lo + (b + 1) * step, val:lo + a * step, byTime, n:c.length};
}
const vpCache = new Map();
function vpSource(d, tA) {
  const chartStep = SECONDS[state.tf];
  let tf = d.res === "chart" ? state.tf : d.res && d.res !== "auto" ? d.res : null;
  if (!tf) {
    tf = state.tf;
    for (const f of ["1m", "5m", "15m", "30m", "1h", "4h"])
      if (SECONDS[f] < chartStep && (data.candles[data.candles.length - 1].time - tA) / SECONDS[f] <= 900) { tf = f; break; }
  }
  const list = tf === state.tf ? data.candles : ohlc(tf);
  return list && list.length ? {tf, list} : {tf:state.tf, list:data.candles};
}
function vpCompute(d, tA, tB) {
  const {tf, list} = vpSource(d, tA), step = SECONDS[tf];
  const sel = list.filter(c => c.time + step > tA && c.time <= tB), l = sel[sel.length - 1];
  const key = [d.id || "tmp", tA, tB, tf, sel.length, l && l.close, l && l.volume].join("|");
  if (!vpCache.has(key)) { const r = profileOf(sel); if (r) r.tf = tf; vpCache.set(key, r); if (vpCache.size > 80) vpCache.delete(vpCache.keys().next().value); }
  return vpCache.get(key);
}
function vpShape(d, g, a, b, W, H, src) {
  const x1 = Math.min(a.x, b.x), x2 = Math.max(a.x, b.x), vp = vpCompute(d, Math.min(src[0].t, src[1].t), Math.max(src[0].t, src[1].t));
  g.handles = [[a.x, H / 2, 0], [b.x, H / 2, 1]];
  g.svg += `<rect x="${x1}" y="0" width="${x2 - x1}" height="${H}" fill="#2962ff10"/>` +
    [x1, x2].map(x => `<line x1="${x}" x2="${x}" y1="0" y2="${H}" stroke="#2962ff" stroke-dasharray="3 4"/>`).join("");
  g.segs.push([x1, 0, x1, H], [x2, 0, x2, H]);
  if (!vp) { g.svg += `<text x="${x1 + 4}" y="16" fill="#b2b5be" font-size="11">Pas de données dans cette plage</text>`; return; }
  const max = Math.max(...vp.rows), room = Math.max(60, (x2 - x1) * 0.75);
  vp.rows.forEach((v, i) => {
    const top = yAt(vp.low + (i + 1) * vp.step), bottom = yAt(vp.low + i * vp.step), mid = vp.low + (i + .5) * vp.step;
    if (top == null || bottom == null) return;
    g.svg += `<rect x="${x1}" y="${top}" width="${v / max * room}" height="${Math.max(bottom - top - 1, 1)}" fill="${mid >= vp.val && mid <= vp.vah ? "#2962ff77" : "#787b8655"}"/>`;
  });
  for (const [p, name, col] of [[vp.vah, "VAH", "#26c6da"], [vp.poc, "POC", "#ffa000"], [vp.val, "VAL", "#26c6da"]]) {
    const y = yAt(p); if (y == null) continue;
    g.svg += `<line x1="${x1}" x2="${W}" y1="${y}" y2="${y}" stroke="${col}" stroke-dasharray="${name === "POC" ? "" : "5 4"}"/><text x="${W - 70}" y="${y - 3}" fill="${col}" font-size="10">${name} ${fmt(p)}</text>`;
    if (name === "POC") g.segs.push([x1, y, W, y]);
  }
  g.svg += `<text x="${x1 + 4}" y="14" fill="#b2b5be" font-size="10">VP · ${vp.n} bougies ${vp.tf}${vp.byTime ? " · temps passé (pas de volume)" : ""}</text>`;
}
function addVpPresets() {
  const menu = $("drawMenu"); menu.append(el("hr"));
  for (const [name, kind] of [["Profil de volume : jour (UTC)", "day"], ["Profil de volume : semaine", "week"], ["Profil de volume : mois", "month"]]) {
    const row = el("div", name);
    row.onclick = () => {
      menu.classList.remove("open"); if (!ready()) return;
      const last = data.candles[data.candles.length - 1], n = new Date(last.time * 1000), day = Date.UTC(n.getUTCFullYear(), n.getUTCMonth(), n.getUTCDate());
      const start = kind === "day" ? day : kind === "week" ? day - ((n.getUTCDay() + 6) % 7) * 86400000 : Date.UTC(n.getUTCFullYear(), n.getUTCMonth(), 1);
      selected = addDrawing("vp", [{t:start / 1000, p:last.close}, {t:last.time, p:last.close}], {live:true}).id;
    };
    menu.append(row);
  }
}
addVpPresets();

/* flux : carnet d'ordres et gros ordres */
const flow = {tab:"book", min:load("flowmin", 0), minq:load("flowminq", 0), book:null, bookErr:"", walls:[], busyBook:false, busyTape:false,
  tape:{symbol:"", map:new Map(), trades:[], since:0, quote:"", unit:"", threshold:0, auto:true, err:"", from:null, filling:false}};
const fp = {mult:load("fpmult", 1), ratio:load("fpratio", 3), data:null, busy:false, err:""};
const deltaWidget = {data:null, busy:false, err:"", symbol:"", window:load("deltaWindow", 15), levels:load("deltaLevels", 10)};
const flowOpen = () => $("flow").classList.contains("open");
function setTab(t) {
  flow.tab = t;
  for (const [id, name] of [["tabBook", "book"], ["tabTrades", "trades"], ["tabFp", "fp"], ["tabDelta", "delta"], ["tabAb", "ab"], ["tabHeat", "heat"], ["tabSnd", "snd"]]) $(id).classList.toggle("on", t === name);
  $("bookPane").style.display = t === "book" ? "block" : "none"; $("tradesPane").style.display = t === "trades" ? "block" : "none"; $("fpPane").style.display = t === "fp" ? "block" : "none"; $("deltaPane").style.display = t === "delta" ? "block" : "none"; $("sndPane").style.display = t === "snd" ? "block" : "none";
  $("abPane").style.display = t === "ab" ? "block" : "none"; $("heatPane").style.display = t === "heat" ? "block" : "none";
  renderBook(); renderTrades(); renderFpInfo(); pollBook(); pollTape(); pollFp(); pollDelta(); renderDeltaWidget(); renderAbInfo(); renderHeatInfo();
}
$("tabBook").onclick = () => setTab("book"); $("tabTrades").onclick = () => setTab("trades"); $("tabFp").onclick = () => setTab("fp"); $("tabDelta").onclick = () => setTab("delta"); $("tabSnd").onclick = () => setTab("snd"); $("tabAb").onclick = () => setTab("ab"); $("tabHeat").onclick = () => setTab("heat");
$("flowBtn").onclick = () => { toggleWin("flow"); if (flowOpen()) setTab(flow.tab); };
$("flowClose").onclick = () => closeWin("flow");
$("flowMin").value = flow.min || "";
$("flowMinQ").value = flow.minq || "";
$("flowMinQ").onchange = () => { const v = parseFloat($("flowMinQ").value.replace(",", ".")); flow.minq = v > 0 ? v : 0; save("flowminq", flow.minq); flow.tape.symbol = ""; pollTape(); };
$("flowMin").onchange = () => {
  const v = parseFloat($("flowMin").value.replace(",", "."));
  flow.min = v > 0 ? v : 0; save("flowmin", flow.min); flow.tape.symbol = ""; pollTape();
};

function deltaCard(title, value, cls) {
  const card = el("div", null, "delta-card"), name = el("span", title), val = el("b", value);
  if (cls) val.className = cls;
  card.append(name, val); return card;
}
function renderDeltaWidget() {
  if (!flowOpen() || flow.tab !== "delta") return;
  const D = deltaWidget.data;
  $("deltaWindow").value = String(deltaWidget.window); $("deltaLevels").value = String(deltaWidget.levels);
  if (!D || D.symbol !== state.symbol) {
    $("deltaStatus").textContent = deltaWidget.err || "Chargement du Delta et du carnet Bid/Ask…";
    $("deltaCards").replaceChildren(); $("deltaBookCards").replaceChildren(); $("deltaDepth").replaceChildren(); return;
  }
  const q = v => qty(Number(v || 0)), currency = D.quote || D.book_unit || D.unit || "";
  const deltaClass = D.delta_value >= 0 ? "up" : "down", imbClass = D.imbalance_pct == null ? "" : D.imbalance_pct >= 0 ? "up" : "down";
  const notes = [];
  if (D.trade_error) notes.push("Delta : " + D.trade_error);
  if (D.book_error) notes.push("Bid/Ask : " + D.book_error);
  if (D.filling) notes.push("Historique des transactions en cours de chargement.");
  $("deltaStatus").textContent = notes.join(" · ") || `Données actualisées · ${D.minutes} min · ${D.levels} niveaux`;
  $("deltaCards").replaceChildren(
    deltaCard("Achats agressifs", q(D.buy_value) + (currency ? " " + currency : ""), "up"),
    deltaCard("Ventes agressives", q(D.sell_value) + (currency ? " " + currency : ""), "down"),
    deltaCard("Delta net", (D.delta_value >= 0 ? "+" : "−") + q(Math.abs(D.delta_value)) + (currency ? " " + currency : ""), deltaClass),
    deltaCard("Delta %", (D.delta_pct >= 0 ? "+" : "") + Number(D.delta_pct || 0).toFixed(1) + " %", deltaClass),
    deltaCard("Volume exécuté", q(D.total_qty) + (D.unit ? " " + D.unit : "")),
    deltaCard("Nombre d'exécutions", String(D.trade_count || 0))
  );
  const bidAskClass = D.imbalance_pct == null ? "" : imbClass;
  $("deltaBookCards").replaceChildren(
    deltaCard("Meilleur Bid", D.best_bid == null ? "—" : fmt(D.best_bid), "up"),
    deltaCard("Meilleur Ask", D.best_ask == null ? "—" : fmt(D.best_ask), "down"),
    deltaCard("Spread", D.spread == null ? "—" : fmt(D.spread) + (D.spread_pct == null ? "" : ` · ${D.spread_pct.toFixed(3)} %`)),
    deltaCard("Déséquilibre Bid/Ask", D.imbalance_pct == null ? "—" : (D.imbalance_pct >= 0 ? "+" : "") + D.imbalance_pct.toFixed(1) + " %", bidAskClass),
    deltaCard("Liquidité Bid", q(D.bid_qty) + (D.book_unit ? " " + D.book_unit : ""), "up"),
    deltaCard("Liquidité Ask", q(D.ask_qty) + (D.book_unit ? " " + D.book_unit : ""), "down")
  );
  const rows = [], max = Math.max(D.bid_qty || 0, D.ask_qty || 0, 1);
  const head = el("div", null, "bk"); head.append(el("small", "Côté"), el("small", "Prix"), el("small", "Quantité")); rows.push(head);
  for (const [side, levels] of [["Ask", D.asks || []], ["Bid", D.bids || []]]) {
    for (const level of levels.slice(0, Math.min(deltaWidget.levels, 12))) {
      const row = el("div", null, "bk"), px = el("span", fmt(level[0])), amount = el("span", q(level[1]));
      px.className = side === "Bid" ? "up" : "down"; row.append(el("span", side), px, amount);
      row.style.background = `linear-gradient(to left, ${side === "Bid" ? "#26a69a" : "#ef5350"}22 ${Math.max(1, level[1] / max * 100)}%, transparent 0)`;
      rows.push(row);
    }
  }
  $("deltaDepth").replaceChildren(...rows);
}
async function pollDelta() {
  if (!(state.on.totals || flowOpen() && flow.tab === "delta") || deltaWidget.busy || !data) { renderTotalsPanel(); return; }
  const sym = state.symbol, minutes = deltaWidget.window, levels = deltaWidget.levels;
  deltaWidget.busy = true;
  try {
    const j = await fetchJson("/api/delta?" + new URLSearchParams({symbol:sym, minutes, levels}));
    if (sym === state.symbol) { deltaWidget.data = j; deltaWidget.err = ""; }
  } catch (e) { if (sym === state.symbol) { deltaWidget.data = null; deltaWidget.err = e.message; } }
  finally { deltaWidget.busy = false; }
  renderDeltaWidget(); renderTotalsPanel();
}
function renderTotalsPanel() {
  const box = $("totalsPanel"), btn = $("totalsBtn"), enabled = !!state.on.totals;
  box.classList.toggle("open", enabled); document.body.classList.toggle("totals-on", enabled);
  btn.classList.toggle("on", enabled);
  if (!enabled) { box.replaceChildren(); return; }
  const D = deltaWidget.data;
  const title = el("span", `TOTALS · ${deltaWidget.window} min`, "totals-label");
  const item = (name, value, cls) => { const w = el("div", null, "total-item"); w.append(el("span", name)); const b = el("b", value); if (cls) b.className = cls; w.append(b); return w; };
  const close = el("button", "×"); close.title = "Masquer Totals"; close.onclick = () => setTotals(false);
  if (!D || D.symbol !== state.symbol) { box.replaceChildren(title, el("span", deltaWidget.err || "Chargement des données…"), close); return; }
  const unit = D.quote || "";
  box.replaceChildren(title,
    item("Buy", qTotals(D.buy_value, unit), "up"),
    item("Sell", qTotals(D.sell_value, unit), "down"),
    item("Delta", (D.delta_value >= 0 ? "+" : "−") + qTotals(Math.abs(D.delta_value), unit), D.delta_value >= 0 ? "up" : "down"),
    item("Volume", qTotals(D.total_value, unit)),
    item("Bid / Ask", D.imbalance_pct == null ? "N/D" : `${D.imbalance_pct >= 0 ? "+" : ""}${D.imbalance_pct.toFixed(1)} %`, D.imbalance_pct == null ? "" : D.imbalance_pct >= 0 ? "up" : "down"),
    close);
}
function qTotals(v, unit) { return qty(Number(v || 0)) + (unit ? " " + unit : ""); }
function setTotals(enabled) {
  state.on.totals = !!enabled; save("on", state.on); renderIndicatorMenu(); renderTotalsPanel();
  if (enabled) pollDelta();
}
$("totalsBtn").onclick = () => setTotals(!state.on.totals);
$("deltaWindow").value = String(deltaWidget.window);
$("deltaLevels").value = String(deltaWidget.levels);
$("deltaWindow").onchange = () => { deltaWidget.window = Math.max(1, Math.min(1440, +$("deltaWindow").value || 15)); save("deltaWindow", deltaWidget.window); deltaWidget.data = null; pollDelta(); };
$("deltaLevels").onchange = () => { deltaWidget.levels = Math.max(1, Math.min(50, +$("deltaLevels").value || 10)); save("deltaLevels", deltaWidget.levels); deltaWidget.data = null; pollDelta(); };
setInterval(pollDelta, 3000);

/* ---------- sons : gros ordres et murs du carnet ---------- */
const KINDS = [["buy", "Achat"], ["sell", "Vente"], ["bigbuy", "Gros achat"], ["bigsell", "Gros vente"]];
const snd = Object.assign({mode:"voice", lang:"en", rate:16, qty:false, on:false, vol:60, t:true, b:true, ts:0, tb:0, bw:6, bg:15,
  tk:{buy:true, sell:true, bigbuy:true, bigsell:true}, bk:{buy:true, sell:true, bigbuy:true, bigsell:true}}, load("sound", {}));
const sndActive = () => snd.on && !document.body.classList.contains("cell");
const saveSnd = () => save("sound", snd);
let actx = null;
function audio() {
  try { if (!actx) actx = new (window.AudioContext || window.webkitAudioContext)(); if (actx.state === "suspended") actx.resume(); } catch (e) { actx = null; }
  return actx;
}
document.addEventListener("pointerdown", () => { audio(); if ($("sndNote")) $("sndNote").style.display = actx && actx.state === "running" ? "none" : ""; });
/* chaque son est une courte suite de notes : achat monte, vente descend, « gros » = plus grave/long et en accord */
const VOICES = {
  buy:     {notes:[660, 880], step:.07, len:.12, type:"sine", gain:.5},
  sell:    {notes:[440, 330], step:.07, len:.12, type:"triangle", gain:.55},
  bigbuy:  {notes:[523, 659, 784, 1047], step:.08, len:.2, type:"square", gain:.3},
  bigsell: {notes:[247, 196, 165, 123], step:.09, len:.24, type:"sawtooth", gain:.32}};
const WORDS = {en:{buy:"Buy", sell:"Sell", bigbuy:"Big buy", bigsell:"Big sell", wall:"wall"}, fr:{buy:"Achat", sell:"Vente", bigbuy:"Gros achat", bigsell:"Gros vente", wall:"mur"}};
let voiceQ = 0;
function say(kind, source, q) {
  const ss = window.speechSynthesis; if (!ss) return false;
  const W = WORDS[snd.lang] || WORDS.en;
  if (voiceQ >= 14) { ss.cancel(); voiceQ = 0; }                // vraiment trop de retard : on repart sur l'instant présent
  if (voiceQ >= 5 && !kind.startsWith("big")) return true;      // file chargée : les ordres normaux sautent, les gros sont toujours dits
  const u = new SpeechSynthesisUtterance(W[kind] + (source === "b" ? " " + W.wall : "") + (snd.qty && q ? " " + q : ""));
  u.lang = snd.lang === "fr" ? "fr-FR" : "en-US"; u.rate = snd.rate / 10; u.volume = snd.vol / 100;
  u.pitch = kind.startsWith("big") ? .8 : kind.endsWith("sell") ? .9 : 1.1;
  const v = ss.getVoices().find(x => x.lang.replace("_", "-").startsWith(snd.lang === "fr" ? "fr" : "en")); if (v) u.voice = v;
  voiceQ++; u.onend = u.onerror = () => { voiceQ = Math.max(0, voiceQ - 1); };
  ss.speak(u); return true;
}
function play(kind, source, q) {
  const set = source === "b" ? snd.bk : snd.tk;
  if (!sndActive() || !set[kind]) return;
  if (snd.mode === "voice" && say(kind, source, q)) return;
  const ac = audio(); if (!ac || ac.state !== "running") return;
  const v = VOICES[kind], bell = source === "b", t0 = ac.currentTime + .01, vol = snd.vol / 100;
  v.notes.forEach((f, i) => {
    const t = t0 + i * v.step;
    for (const [mul, g] of bell ? [[1, 1], [2.01, .35]] : [[1, 1]]) {      // le carnet sonne comme une cloche, les exécutions comme un bip
      const o = ac.createOscillator(), a = ac.createGain();
      o.type = bell ? "sine" : v.type; o.frequency.value = f * (bell ? 1.5 : 1) * mul;
      a.gain.setValueAtTime(0.0001, t); a.gain.exponentialRampToValueAtTime(Math.max(.0002, v.gain * g * vol), t + .01);
      a.gain.exponentialRampToValueAtTime(.0001, t + v.len * (bell ? 2 : 1));
      o.connect(a).connect(ac.destination); o.start(t); o.stop(t + v.len * (bell ? 2 : 1) + .05);
    }
  });
}
const passes = (x, small) => flow.minq > 0 ? x.q >= flow.minq : x.value >= small;
function tradeSound(T, fresh) {
  if (!sndActive() || !snd.t) return;
  if (!T.armed) { T.armed = true; T.soundFrom = Date.now() - 1500; return; }
  const small = snd.ts || 10000, big = snd.tb || 50000, voice = snd.mode === "voice";
  if (voice) {                                              // voix : CHAQUE ordre est annoncé, dans l'ordre
    const list = fresh.filter(x => x.t >= T.soundFrom && Date.now() - x.t < 12000 && passes(x, small)).sort((a, b) => a.t - b.t || a.id - b.id);
    for (const x of list) play((x.value >= big ? "big" : "") + x.side, "t", compact(x.q));
    return;
  }
  let buy = null, sell = null;
  for (const x of fresh) {
    if (x.t < T.soundFrom || !passes(x, small)) continue;
    if (x.side === "buy") { if (!buy || x.value > buy.value) buy = x; } else if (!sell || x.value > sell.value) sell = x;
  }
  const kind = x => (x.value >= big ? "big" : "") + x.side;
  if (buy) play(kind(buy), "t");
  if (sell) setTimeout(() => play(kind(sell), "t"), buy ? 260 : 0);
}
function bookSound(j) {
  if (!sndActive() || !snd.b) { flow.prevWalls = null; return; }
  const walls = (levels, side) => {
    if (!levels.length) return [];
    const avg = levels.reduce((s, l) => s + l[1], 0) / levels.length;
    return levels.filter(l => l[1] >= snd.bw * avg).map(l => ({k:side + l[0], side, size:l[1], big:l[1] >= snd.bg * avg}));
  };
  const cur = [...walls(j.bids, "buy"), ...walls(j.asks, "sell")], prev = flow.prevWalls;
  flow.prevWalls = {sym:j.symbol, keys:new Set(cur.map(w => w.k))};
  if (!prev || prev.sym !== j.symbol) return;
  const fresh = cur.filter(w => !prev.keys.has(w.k)), best = side => fresh.filter(w => w.side === side).sort((a, b) => b.size - a.size)[0];
  const buy = best("buy"), sell = best("sell"), kind = w => (w.big ? "big" : "") + w.side;
  if (snd.mode === "voice") { for (const w of [buy, sell]) if (w) play(kind(w), "b"); return; }
  if (buy) play(kind(buy), "b");
  if (sell) setTimeout(() => play(kind(sell), "b"), buy ? 260 : 0);
}
(() => {
  const box = (id, set, source) => { const row = $(id); for (const [k, label] of KINDS) {
    const l = el("label"), c = el("input"), b = el("button", "▶"); c.type = "checkbox"; c.checked = !!set[k]; c.onchange = () => { set[k] = c.checked; saveSnd(); };
    b.title = "Écouter"; b.onclick = () => { const was = snd.on; snd.on = true; audio(); setTimeout(() => { play(k, source, "12.5"); snd.on = was; }, 80); };
    l.style.cssText = "display:flex;gap:4px;align-items:center;font-size:11px"; l.append(c, label, b); row.append(l); } row.style.flexWrap = "wrap"; };
  box("sndTk", snd.tk, "t"); box("sndBk", snd.bk, "b");
  const bind = (id, key, num) => { const e = $(id); e.type === "checkbox" ? e.checked = !!snd[key] : e.value = snd[key] || ""; e.onchange = () => { snd[key] = e.type === "checkbox" ? e.checked : num ? Math.max(0, parseFloat(String(e.value).replace(",", ".")) || 0) : +e.value; saveSnd(); if (key === "on" || key === "t" || key === "b") { pollTape(); pollBook(); } }; };
  for (const [id, key, num] of [["sndMode", "mode"], ["sndLang", "lang"]]) { $(id).value = snd[key]; $(id).onchange = () => { snd[key] = $(id).value; saveSnd(); }; }
  $("sndRate").value = snd.rate; $("sndRate").oninput = () => { snd.rate = +$("sndRate").value; saveSnd(); };
  $("sndQty").checked = !!snd.qty; $("sndQty").onchange = () => { snd.qty = $("sndQty").checked; saveSnd(); };
  bind("sndOn", "on"); bind("sndT", "t"); bind("sndB", "b"); bind("sndTs", "ts", true); bind("sndTb", "tb", true); bind("sndBw", "bw", true); bind("sndBg", "bg", true);
  $("sndVol").value = snd.vol; $("sndVol").oninput = () => { snd.vol = +$("sndVol").value; saveSnd(); };
  $("sndOn").addEventListener("change", () => { if ($("sndOn").checked) audio(); });
})();
async function pollBook() {
  if (!(state.on.bookwalls || flowOpen() && flow.tab === "book" || sndActive() && snd.b) || flow.busyBook || !data) return;
  const sym = state.symbol; flow.busyBook = true;
  try {
    const j = await fetchJson("/api/book?symbol=" + encodeURIComponent(sym));
    if (sym === state.symbol) {
      flow.book = j; flow.bookErr = ""; bookSound(j);
      const wall = (levels, side) => {
        if (!levels.length) return null;
        const avg = levels.reduce((s, l) => s + l[1], 0) / levels.length, m = levels.reduce((x, y) => y[1] > x[1] ? y : x);
        return m[1] >= 2.5 * avg ? {p:m[0], size:m[1], side} : null;
      };
      flow.walls = [wall(j.bids, "bid"), wall(j.asks, "ask")].filter(Boolean);
    }
  } catch (e) { if (sym === state.symbol) { flow.book = null; flow.walls = []; flow.bookErr = e.message; } }
  finally { flow.busyBook = false; }
  renderBook();
}
function renderBook() {
  if (!flowOpen() || flow.tab !== "book") return;
  const box = $("bookPane"), B = flow.book;
  if (!B) { box.replaceChildren(el("div", flow.bookErr || "Chargement du carnet…", "block")); return; }
  const N = 14, asks = B.asks.slice(0, N), bids = B.bids.slice(0, N);
  const cum = list => { let s = 0; return list.map(l => (s += l[1])); };
  const ca = cum(asks), cb = cum(bids), top = Math.max(ca[ca.length - 1] || 0, cb[cb.length - 1] || 0) || 1;
  const avg = list => list.reduce((s, l) => s + l[1], 0) / (list.length || 1);
  const row = (l, c, side, big) => {
    const r = el("div", null, "bk"), pct = c / top * 100, rgb = side === "ask" ? "239,83,80" : "38,166,154";
    r.style.background = `linear-gradient(to left, rgba(${rgb},.28) ${pct}%, transparent ${pct}%)`;
    const p = el("span", fmt(l[0])); p.className = side === "ask" ? "down" : "up";
    const s = el("span", qty(l[1]) + (big ? " ◀ mur" : "")); if (big) s.style.fontWeight = "700";
    r.append(p, s, el("span", qty(c))); return r;
  };
  const sa = ca[ca.length - 1] || 0, sb = cb[cb.length - 1] || 0, aa = avg(asks), ab = avg(bids);
  const mid = el("div", `Écart ${fmt(B.asks[0][0] - B.bids[0][0])} · acheteurs ${(sb / ((sa + sb) || 1) * 100).toFixed(0)} %`, "block");
  const head = el("div", null, "bk"); head.append(el("small", "Prix"), el("small", "Taille (" + B.unit + ")"), el("small", "Cumul"));
  box.replaceChildren(head, ...asks.map((l, i) => row(l, ca[i], "ask", l[1] >= 2.5 * aa)).reverse(), mid, ...bids.map((l, i) => row(l, cb[i], "bid", l[1] >= 2.5 * ab)));
}
async function pollTape() {
  if (!(state.on.bigtrades || flowOpen() && flow.tab === "trades" || sndActive() && snd.t) || flow.busyTape || !data) return;
  const sym = state.symbol;
  if (flow.tape.symbol !== sym) flow.tape = {symbol:sym, map:new Map(), trades:[], since:0, quote:"", unit:"", threshold:0, auto:true, err:"", from:null, filling:false};
  const T = flow.tape; flow.busyTape = true;
  try {
    const rng = chart.timeScale().getVisibleLogicalRange();
    const back = rng ? Math.min(1440, Math.max(15, Math.ceil((Date.now() / 1000 - timeOf(Math.max(rng.from, 0))) / 60) + 5)) : 60;
    const j = await fetchJson("/api/trades?" + new URLSearchParams({symbol:sym, since:T.since, min:flow.min || 0, back, minq:flow.minq || 0, soundmin:sndActive() && snd.t ? snd.ts || 10000 : 0}));
    if (T === flow.tape) {
      const deeper = T.from != null && j.from != null && j.from < T.from - 500;
      T.err = j.err || ""; T.quote = j.quote; T.unit = j.unit; T.threshold = j.threshold; T.auto = j.auto; T.from = j.from; T.filling = j.filling;
      const fresh = []; for (const x of j.trades) { if (!T.map.has(x.id)) fresh.push(x); T.map.set(x.id, x); }
      tradeSound(T, fresh);
      T.trades = [...T.map.values()].sort((a, b) => a.t - b.t || a.id - b.id);
      if (T.trades.length > 1500) for (const x of T.trades.splice(0, T.trades.length - 1500)) T.map.delete(x.id);
      T.since = deeper || !T.trades.length ? 0 : T.trades[T.trades.length - 1].t - 5000;
    }
  } catch (e) { if (T === flow.tape) T.err = e.message; }
  finally { flow.busyTape = false; }
  renderTrades();
}
const clock = t => { const d = new Date(t); return d.toLocaleTimeString("fr-FR") + "." + String(d.getMilliseconds()).padStart(3, "0"); };
function renderTrades() {
  if (!flowOpen() || flow.tab !== "trades") return;
  const T = flow.tape, shown = T.trades.filter(x => flow.minq > 0 ? x.q >= flow.minq : x.value >= T.threshold);
  $("minLabel").textContent = `Seuil en ${T.quote || "USDT"} (vide = auto)`; $("minqLabel").textContent = `Quantité minimale (${T.unit || "unité"})`;
  if (T.err && !shown.length) { $("tradesSum").textContent = T.err; $("tradesList").replaceChildren(); return; }
  let buy = 0, sell = 0; for (const x of shown) x.side === "buy" ? buy += x.value : sell += x.value;
  const sum = el("div"); sum.append(el("div", flow.minq > 0 ? `Filtre : quantité ≥ ${qty(flow.minq)} ${T.unit}` : `Seuil : ${qty(T.threshold)} ${T.quote}${T.auto ? " (auto : les 1 % les plus gros)" : ""}`),
    Object.assign(el("div", `Achats ${qty(buy)}`), {className:"up"}), Object.assign(el("div", `Ventes ${qty(sell)}`), {className:"down"}),
    Object.assign(el("div", `Net ${buy >= sell ? "+" : "−"}${qty(Math.abs(buy - sell))}`), {className:buy >= sell ? "up" : "down"}),
    el("small", T.from ? `Ordres exacts depuis ${clock(T.from).slice(0, 8)}${T.filling ? " · historique en cours de chargement…" : ""}` : "Chargement…"),
    el("small", "Un ordre = toutes les exécutions du même sens à moins de 30 ms (balayage du carnet). Survole une ligne pour le détail."));
  $("tradesSum").replaceChildren(sum);
  $("tradesList").replaceChildren(...shown.slice(-60).reverse().map(x => {
    const r = el("div", null, "bk"), s = el("span", fmt(x.p)); s.className = x.side === "buy" ? "up" : "down";
    r.title = `${x.side === "buy" ? "ACHAT" : "VENTE"} agressif · ${qty(x.q)} ${T.unit} · ${x.n} exécution(s) · de ${fmt(x.lo)} à ${fmt(x.hi)}`;
    r.append(el("span", clock(x.t)), s, el("span", qty(x.value))); return r;
  }));
}
function wallsSvg(W) {
  if (!state.on.bookwalls || !flow.book || flow.book.symbol !== data.symbol) return "";
  return flow.walls.map(w => {
    const y = yAt(w.p), col = w.side === "bid" ? (state.colors.bookwalls || "#26a69a") : (state.colors.bookwallsAsk || S.down);
    return y == null ? "" : `<line x1="0" x2="${W}" y1="${y}" y2="${y}" stroke="${col}" stroke-width="2" stroke-opacity=".6"/><text x="6" y="${y - 4}" fill="${col}" font-size="${state.indicatorFonts.bookwalls || 11}">Mur ${w.side === "bid" ? "acheteur" : "vendeur"} ${qty(w.size)} ${flow.book.unit}</text>`;
  }).join("");
}
const bub = {mode:load("bubmode", "candle"), data:null, busy:false, err:"", scale:load("bubscale", 1), alpha:load("bubalpha", 35)};
const bubHex = () => Math.round(bub.alpha / 100 * 255).toString(16).padStart(2, "0");
$("bubMode").value = bub.mode;
$("bubMode").onchange = () => { bub.mode = $("bubMode").value; save("bubmode", bub.mode); bub.data = null; if (data) buildChart(true); pollBb(); };
async function pollBb() {
  if (!state.on.bigtrades || bub.mode !== "candle" || bub.busy || !data || !chart) return;
  const sym = state.symbol, tf = state.tf; bub.busy = true;
  try {
    const rng = chart.timeScale().getVisibleLogicalRange(), n = data.candles.length;
    const bars = rng ? Math.min(120, Math.max(5, n - Math.floor(Math.max(rng.from, 0)))) : 60;
    const j = await fetchJson("/api/footprint?" + new URLSearchParams({symbol:sym, tf, bars, mult:1}));
    if (sym === state.symbol && tf === state.tf) { bub.data = j; bub.err = ""; }
  } catch (e) { if (sym === state.symbol && tf === state.tf) { bub.data = null; bub.err = e.message; } }
  finally { bub.busy = false; }
}
setInterval(pollBb, 2000);
function candleBubSvg(W, H) {
  const B = bub.data, S = state.style, font = state.indicatorFonts.bigtrades || 11, note = t => `<text x="${W - 8}" y="14" text-anchor="end" fill="${S.text}" font-size="${font}">${esc(t)}</text>`;
  if (!B || B.symbol !== state.symbol || B.tf !== state.tf) return note(bub.err || "Bulles : chargement des exécutions…");
  const bars = B.bars.filter(b => b.lv.length); if (!bars.length) return "";
  const max = Math.max(...bars.map(b => Math.abs(b.delta))) || 1;
  let svg = "";
  for (const b of bars) {
    const cx = xAt(b.t), cy = yAt((b.poc + .5) * B.step);
    if (cx == null || cy == null || cx < -40 || cx > W + 40 || cy < 0 || cy > H) continue;
    const r = (6 + Math.sqrt(Math.abs(b.delta) / max) * 26) * bub.scale, col = b.delta >= 0 ? S.bigBuy : S.bigSell, old = B.from && b.t * 1000 < B.from;
    svg += `<g opacity="${old ? .4 : 1}"><circle cx="${cx}" cy="${cy}" r="${r}" fill="${col}${bubHex()}" stroke="${col}" stroke-width="1.5"/>` +
      (r >= 12 ? `<text x="${cx}" y="${cy + 3.5}" text-anchor="middle" fill="#fff" font-size="${Math.min(state.indicatorFonts.bigtrades || 11, r * .6)}" font-weight="700">${b.delta >= 0 ? "+" : "−"}${compact(Math.abs(b.delta))}</text>` : "") + `</g>`;
  }
  return svg + note("Bulles : delta de chaque bougie, placé au POC");
}
function tapeSvg(W, H) {
  if (state.on.bigtrades && bub.mode === "candle") return candleBubSvg(W, H);
  const T = flow.tape;
  if (!state.on.bigtrades || T.symbol !== state.symbol || !T.threshold) return "";
  let svg = "";
  for (const x of T.trades.slice(-400)) {
    if (flow.minq > 0 ? x.q < flow.minq : x.value < T.threshold) continue;
    const cx = xAt(x.t / 1000), cy = yAt(x.p);
    if (cx == null || cy == null || cx < 0 || cx > W || cy < 0 || cy > H) continue;
    const r = Math.min(5 + Math.sqrt(x.value / T.threshold) * 4, 34) * bub.scale, col = x.side === "buy" ? state.style.bigBuy : state.style.bigSell;
    svg += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${col}${bubHex()}" stroke="${col}" stroke-width="1.5"/>`;
    if (r >= 12) svg += `<text x="${cx}" y="${cy + 3.5}" text-anchor="middle" fill="#fff" font-size="${Math.min(state.indicatorFonts.bigtrades || 11, r * .62)}" font-weight="700">${compact(x.value)}</text>`;
  }
  return svg;
}


/* profil delta : delta (achats - ventes) cumulé par prix sur les bougies visibles, collé au bord droit */
const dp = {mult:load("dpmult", 3), data:null, busy:false, err:""};
async function pollDp() {
  $("dpX").style.display = state.on.dprofile ? "" : "none";
  if (!state.on.dprofile || dp.busy || !data || !chart) return;
  const sym = state.symbol, tf = state.tf; dp.busy = true;
  try {
    const rng = chart.timeScale().getVisibleLogicalRange(), n = data.candles.length;
    const bars = rng ? Math.min(120, Math.max(5, n - Math.floor(Math.max(rng.from, 0)))) : 60;
    const j = await fetchJson("/api/footprint?" + new URLSearchParams({symbol:sym, tf, bars, mult:dp.mult}));
    if (sym === state.symbol && tf === state.tf) {
      const rows = new Map();
      for (const b of j.bars) for (const [i, sell, buy] of b.lv) { const r = rows.get(i) || [0, 0]; r[0] += sell; r[1] += buy; rows.set(i, r); }
      dp.data = {symbol:sym, tf, step:j.step, from:j.from, unit:j.unit, rows:[...rows].map(([i, r]) => ({i, sell:r[0], buy:r[1]})).sort((a, b) => a.i - b.i)}; dp.err = "";
    }
  } catch (e) { if (sym === state.symbol && tf === state.tf) { dp.data = null; dp.err = e.message; } }
  finally { dp.busy = false; }
  renderDpInfo();
}
function renderDpInfo() {
  $("dpX").style.display = state.on.dprofile ? "" : "none";
  if (!$("dpOn")) return;
  $("dpOn").textContent = state.on.dprofile ? "Supprimer le profil delta" : "Activer le profil delta"; $("dpMult").value = String(dp.mult);
  $("dpInfo").textContent = !state.on.dprofile ? "Profil désactivé." : dp.err || (dp.data ? `Cellule ${dp.data.step} · ${dp.data.rows.length} niveaux · exécutions depuis ${dp.data.from ? clock(dp.data.from).slice(0, 8) : "…"}` : "Chargement…");
}
function toggleDp() { state.on.dprofile = !state.on.dprofile; save("on", state.on); renderIndicatorMenu(); if (data) buildChart(true); renderDpInfo(); pollDp(); }
$("dpOn").onclick = toggleDp; $("dpX").onclick = toggleDp;
$("dpMult").onchange = () => { dp.mult = +$("dpMult").value; save("dpmult", dp.mult); dp.data = null; pollDp(); };
setInterval(pollDp, 2000);
function dpSvg(W, H) {
  if (!state.on.dprofile) return "";
  const D = dp.data, S = state.style, font = state.indicatorFonts.dprofile || 11, note = t => `<text x="${W - 8}" y="28" text-anchor="end" fill="${S.text}" font-size="${font}">${esc(t)}</text>`;
  if (!D || D.symbol !== state.symbol || D.tf !== state.tf) return note(dp.err || "Profil delta : chargement…");
  if (!D.rows.length) return note("Profil delta : aucune exécution");
  const width = Math.min(210, W * .22), x0 = W - 2;
  let max = 0, tot = 0, vmax = 0, best = null;
  for (const r of D.rows) { r.d = r.buy - r.sell; tot += r.d; max = Math.max(max, Math.abs(r.d)); vmax = Math.max(vmax, r.buy + r.sell); if (!best || Math.abs(r.d) > Math.abs(best.d)) best = r; }
  let svg = `<rect x="${x0 - width}" y="0" width="${width}" height="${H}" fill="${S.bg}66"/>`;
  for (const r of D.rows) {
    const y1 = yAt((r.i + 1) * D.step), y0 = yAt(r.i * D.step); if (y1 == null || y0 == null || y0 < 0 || y1 > H) continue;
    const h = Math.max(y0 - y1 - 1, 1), tl = (r.buy + r.sell) / vmax * width, dl = Math.abs(r.d) / max * width, col = r.d >= 0 ? (state.colors.dprofile || S.up) : (state.colors.dprofileDown || S.down);
    svg += `<rect x="${x0 - tl}" y="${y1}" width="${tl}" height="${h}" fill="${S.text}" fill-opacity=".12"/>` +
           `<rect x="${x0 - dl}" y="${y1}" width="${dl}" height="${h}" fill="${col}" fill-opacity="${r === best ? .95 : .6}"/>`;
    if (h >= 11 && dl > 34) svg += `<text x="${x0 - dl + 3}" y="${y1 + h / 2 + 3.5}" fill="#fff" font-size="${Math.max(9, font - 1)}">${r.d >= 0 ? "+" : "−"}${compact(Math.abs(r.d))}</text>`;
  }
  svg += `<text x="${x0 - width + 6}" y="14" fill="${tot >= 0 ? S.up : S.down}" font-size="${font}" font-weight="700">Δ profil ${tot >= 0 ? "+" : "−"}${compact(Math.abs(tot))} ${esc(D.unit || "")}</text>`;
  return svg;
}

/* footprint : volume vendu (gauche) et acheté (droite) à chaque prix, bougie par bougie */
async function pollFp() {
  if (!state.on.footprint || fp.busy || !data || !chart) return;
  const sym = state.symbol, tf = state.tf; fp.busy = true;
  try {
    const rng = chart.timeScale().getVisibleLogicalRange(), n = data.candles.length;
    const bars = rng ? Math.min(120, Math.max(10, n - Math.floor(Math.max(rng.from, 0)))) : 40;
    const j = await fetchJson("/api/footprint?" + new URLSearchParams({symbol:sym, tf, bars, mult:fp.mult}));
    if (sym === state.symbol && tf === state.tf) { fp.data = j; fp.err = ""; }
  } catch (e) { if (sym === state.symbol && tf === state.tf) { fp.data = null; fp.err = e.message; } }
  finally { fp.busy = false; }
  renderFpInfo();
}
function renderFpInfo() {
  if (!flowOpen() || flow.tab !== "fp") return;
  $("fpOn").textContent = state.on.footprint ? "Désactiver le footprint" : "Activer le footprint";
  $("fpMult").value = String(fp.mult); $("fpRatio").value = String(fp.ratio);
  const F = fp.data, box = el("div");
  if (!state.on.footprint) box.append(el("div", "Le footprint est désactivé."));
  else if (fp.err) box.append(el("div", fp.err));
  else if (!F) box.append(el("div", "Chargement des exécutions…"));
  else box.append(el("div", `Cellule : ${F.step} ${data ? short(data.symbol).replace(/USDT$/, "") : ""}`), el("div", F.from ? `Exécutions réelles depuis ${clock(F.from).slice(0, 8)}${F.filling ? " · historique en cours de chargement…" : ""}` : "Chargement…"));
  box.append(el("small", "Chaque prix montre le volume vendu (gauche, rouge) et acheté (droite, vert) par les agresseurs. Jaune : déséquilibre diagonal. Cadre jaune : POC de la bougie. Zoome pour lire les chiffres."));
  $("fpInfo").replaceChildren(box);
}
$("fpOn").onclick = () => { state.on.footprint = !state.on.footprint; save("on", state.on); renderIndicatorMenu(); if (data) buildChart(true); pollFp(); renderFpInfo(); };
$("fpMult").onchange = () => { fp.mult = +$("fpMult").value; save("fpmult", fp.mult); fp.data = null; pollFp(); };
$("fpRatio").onchange = () => { fp.ratio = +$("fpRatio").value; save("fpratio", fp.ratio); };
function fpSvg(W, H) {
  if (!state.on.footprint) return "";
  const F = fp.data, S = state.style, font = state.indicatorFonts.footprint || 10,
    note = t => `<text x="${W - 8}" y="14" text-anchor="end" fill="${S.text}" font-size="${font + 1}">${esc(t)}</text>`;
  if (!F || F.symbol !== state.symbol || F.tf !== state.tf) return note(fp.err || "Footprint : chargement des exécutions…");
  const c = data.candles, n = c.length, xa = xAt(c[n - 1].time), xb = xAt(c[n - 2].time);
  if (xa == null || xb == null) return "";
  const cw = Math.abs(xa - xb), half = cw * .46, text = cw >= 56, step = F.step;
  let max = 0; for (const b of F.bars) for (const r of b.lv) max = Math.max(max, r[1] + r[2]);
  if (!max) return note("Footprint : aucune exécution pour ces bougies");
  const dec = max >= 100 ? 0 : max >= 10 ? 1 : max >= 1 ? 2 : max >= .1 ? 3 : 4;
  const q = v => v <= 0 ? "·" : v >= 10000 ? compact(v) : v.toFixed(dec);
  const up = state.colors.footprint || S.up, down = state.colors.footprintDown || S.down, ratio = fp.ratio;
  let svg = "", partial = false;
  for (const b of F.bars) {
    const cx = xAt(b.t); if (cx == null || cx < -cw || cx > W + cw || !b.lv.length) continue;
    const old = F.from && b.t * 1000 < F.from; if (old) partial = true;
    const byIdx = new Map(b.lv.map(r => [r[0], r])), barMax = Math.max(...b.lv.map(r => r[1] + r[2]));
    const top = yAt((b.lv[0][0] + 1) * step), bottom = yAt(b.lv[b.lv.length - 1][0] * step);
    if (top == null || bottom == null) continue;
    svg += `<g opacity="${old ? .4 : 1}"><rect x="${cx - half - 1}" y="${top}" width="${half * 2 + 2}" height="${Math.max(bottom - top, 1)}" fill="${S.bg}d9"/>`;
    let runB = 0, runS = 0, botB = 0, botS = 0;
    for (const r of [...b.lv].reverse()) {           // du bas vers le haut
      const [idx, sell, buy] = r, y1 = yAt((idx + 1) * step), y0 = yAt(idx * step); if (y1 == null || y0 == null) continue;
      const h = Math.max(y0 - y1 - 1, 1);
      const lower = byIdx.get(idx - 1), upper = byIdx.get(idx + 1), floor = barMax * .08;
      const impB = buy >= floor && buy >= ratio * (lower ? lower[1] : 0), impS = sell >= floor && sell >= ratio * (upper ? upper[2] : 0);
      if (impB) { if (!runB) botB = y0; runB++; } else runB = 0;
      if (impS) { if (!runS) botS = y0; runS++; } else runS = 0;
      svg += `<rect x="${cx - half}" y="${y1}" width="${half - 1}" height="${h}" fill="${down}" fill-opacity="${.1 + .6 * sell / max}"/>` +
             `<rect x="${cx + 1}" y="${y1}" width="${half - 1}" height="${h}" fill="${up}" fill-opacity="${.1 + .6 * buy / max}"/>`;
      if (runB >= 3) svg += `<rect x="${cx + half + 1}" y="${y1}" width="3" height="${botB - y1}" fill="${up}"/>`;
      if (runS >= 3) svg += `<rect x="${cx - half - 4}" y="${y1}" width="3" height="${botS - y1}" fill="${down}"/>`;
      if (idx === b.poc) svg += `<rect x="${cx - half}" y="${y1}" width="${half * 2 - 1}" height="${h}" fill="none" stroke="#ffd54f" stroke-width="1.5"/>`;
      if (text && h >= 9) {
        const fs = Math.min(font + 1, h * .85), ty = y1 + h / 2 + fs * .35;
        svg += `<text x="${cx - 3}" y="${ty}" text-anchor="end" fill="${impS ? "#ffd54f" : S.text}" font-size="${fs}" font-weight="${impS ? 700 : 400}">${q(sell)}</text>` +
               `<text x="${cx + 3}" y="${ty}" fill="${impB ? "#ffd54f" : S.text}" font-size="${fs}" font-weight="${impB ? 700 : 400}">${q(buy)}</text>`;
      }
    }
    if (text) {
      const col = b.delta >= 0 ? up : down, halo = `stroke="${S.bg}" stroke-width="3" paint-order="stroke"`;
      svg += `<text x="${cx}" y="${H - 20}" text-anchor="middle" fill="${S.text}" font-size="${font}" ${halo}>V ${q(b.vol)}</text>` +
             `<text x="${cx}" y="${H - 7}" text-anchor="middle" fill="${col}" font-size="${font}" font-weight="700" ${halo}>Δ ${b.delta >= 0 ? "+" : "−"}${q(Math.abs(b.delta))}</text>`;
    }
    svg += "</g>";
  }
  const label = `Footprint · cellule ${step} · ${F.from ? "exact depuis " + clock(F.from).slice(0, 8) : ""}${F.filling ? " · chargement de l'historique…" : ""}${partial ? " · bougies grisées = historique incomplet" : ""}${text ? "" : " · zoome pour lire les chiffres"}`;
  return svg + note(label);
}
setInterval(pollBook, 1000); setInterval(pollTape, 800); setInterval(pollFp, 1500);

/* ---------- trading MetaTrader 5 ---------- */
const tradeSig = {v:""}, tradeForm = {vol:load("tradevol", 0.01), sl:"", tp:""};
const num = v => { const x = parseFloat(String(v).replace(/\s/g, "").replace(",", ".")); return x > 0 ? x : null; };
async function sendTrade(url, body) {
  const r = await fetch(url, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || "Erreur");
  return j;
}
async function tradeAction(label, url, body, ask) {
  if (ask && !confirm(ask)) return;
  try { const j = await sendTrade(url, body); toast("✔ " + (j.message || label), 6000); }
  catch (e) { toast("✖ " + e.message, 9000); }
  accountsLast = ""; refreshAccounts();
}
function buildTrade() {
  const mt = mt5Info, box = $("tradeBody"), T = mt.trading || {enabled:false, allow_live:false}, nodes = [];
  nodes.push(el("div", mt.demo ? "Compte DÉMO " + mt.login : "⚠ Compte RÉEL " + mt.login, "block " + (mt.demo ? "up" : "down")));
  const toggle = (text, on, apply) => { const l = el("label"), c = el("input"); c.type = "checkbox"; c.checked = on; c.onchange = () => apply(c.checked); l.style.cssText = "display:flex;gap:8px;padding:4px 0"; l.append(c, el("span", text)); return l; };
  const send = (enabled, live) => tradeAction("Réglage enregistré", "/api/trade/enable", {enabled, allow_live:live});
  nodes.push(toggle("Activer le trading (les ordres partent vraiment chez ton broker)", T.enabled, v => send(v, T.allow_live)));
  if (!mt.demo) nodes.push(toggle("Autoriser aussi ce compte RÉEL", T.allow_live, v => send(T.enabled, v)));
  if (!T.enabled) { nodes.push(el("small", "Trading désactivé : aucun ordre ne peut partir. Il faut le mot de passe principal du compte (pas le mot de passe investisseur).")); box.replaceChildren(...nodes); return; }
  const name = state.symbol.startsWith("MT5:") ? state.symbol.slice(4) : "";
  nodes.push(el("h4", "Nouvel ordre au marché"));
  if (!name) nodes.push(el("small", "Ce graphique n'est pas un symbole MetaTrader 5. Tape le symbole dans la recherche (ex. XAUUSD) : le terminal prend celui de ton broker."));
  else {
    const input = (ph, key) => { const i = el("input"); i.placeholder = ph; i.value = tradeForm[key]; i.inputMode = "decimal"; i.oninput = () => { tradeForm[key] = i.value; if (key === "vol") save("tradevol", i.value); }; i.className = "wide"; return i; };
    const vol = input("Volume (lots)", "vol"), sl = input("Stop loss (prix, vide = aucun)", "sl"), tp = input("Take profit (prix, vide = aucun)", "tp");
    const go = side => {
      const v = num(vol.value); if (!v) return toast("Volume invalide");
      const stop = num(sl.value), take = num(tp.value);
      tradeAction(side, "/api/trade/order", {symbol:name, side, volume:v, sl:stop, tp:take},
        `${side === "buy" ? "ACHETER" : "VENDRE"} ${v} lot(s) ${name} au marché ?\nSL : ${stop || "aucun"} · TP : ${take || "aucun"}\nCompte ${mt.demo ? "DÉMO" : "RÉEL"} ${mt.login}`);
    };
    const buy = el("button", "ACHETER", "on"), sell = el("button", "VENDRE");
    sell.style.cssText = "background:#ef5350;border-color:#ef5350;color:#fff"; buy.onclick = () => go("buy"); sell.onclick = () => go("sell");
    const row = el("div", null, "field"); row.append(buy, sell);
    nodes.push(el("b", name), vol, sl, tp, row);
  }
  nodes.push(el("h4", "Positions ouvertes"));
  if (!mt.positions.length) nodes.push(el("small", "Aucune position."));
  for (const p of mt.positions) {
    const card = el("div", null, "block"), head = el("div", null, "kv");
    const pl = el("span", money(p.profit), p.profit >= 0 ? "up" : "down"); pl.id = "pl" + p.ticket;
    head.append(el("span", `${short(p.symbol)} · ${p.side.toUpperCase()} ${p.volume} @ ${p.open}`), pl);
    const sl = el("input"), tp = el("input"); sl.placeholder = "SL"; tp.placeholder = "TP"; sl.value = p.sl || ""; tp.value = p.tp || ""; sl.className = tp.className = "wide";
    const bar = el("div", null, "field"), save_ = el("button", "Modifier SL/TP"), be = el("button", "SL = ouverture"), close = el("button", "Fermer");
    save_.onclick = () => tradeAction("SL/TP modifiés", "/api/trade/modify", {ticket:p.ticket, sl:num(sl.value), tp:num(tp.value)}, `Modifier SL/TP de la position ${p.ticket} ?`);
    be.onclick = () => tradeAction("SL placé à l'ouverture", "/api/trade/modify", {ticket:p.ticket, sl:p.open, tp:p.tp || null}, `Placer le SL à ${p.open} (ouverture) ?`);
    close.onclick = () => tradeAction("Position fermée", "/api/trade/close", {ticket:p.ticket}, `FERMER la position ${p.ticket} (${short(p.symbol)} ${p.volume}) au marché ?`);
    bar.append(save_, be, close); card.append(head, sl, tp, bar); nodes.push(card);
  }
  box.replaceChildren(...nodes);
}
function renderTrade() {
  if (!$("trade").classList.contains("open")) return;
  const mt = mt5Info;
  if (!mt.connected) { $("tradeBody").replaceChildren(el("div", "Connecte d'abord MetaTrader 5 (bouton « Comptes »).", "block")); tradeSig.v = ""; return; }
  const sig = JSON.stringify([mt.trading, mt.demo, state.symbol, mt.positions.map(p => [p.ticket, p.volume, p.sl, p.tp])]);
  if (sig !== tradeSig.v) { tradeSig.v = sig; buildTrade(); }
  for (const p of mt.positions) { const s = $("pl" + p.ticket); if (s) { s.textContent = money(p.profit); s.className = p.profit >= 0 ? "up" : "down"; } }
}
$("tradeBtn").onclick = () => { toggleWin("trade"); tradeSig.v = ""; renderTrade(); };
$("tradeClose").onclick = () => closeWin("trade");
$("gridMenu").replaceChildren(...[[1, "1 graphique"], [2, "2 graphiques"], [4, "4 graphiques"], [6, "6 graphiques"], [8, "8 graphiques"]].map(([n, t]) => {
  const row = el("div", t); row.onclick = () => { location.href = n === 1 ? "/" : "/grid?n=" + n; }; return row;
}));
$("gridBtn").onclick = () => $("gridMenu").classList.toggle("open");


/* ---------- compte démo et bot scalper ---------- */
const bt = {acc:load("paperacc", ""), data:null, bot:null, selSig:""};
const botOpen = () => $("bot").classList.contains("open");
const BOT_FIELDS = {botSyms:"syms", botTf:"tf", botRisk:"risk", botRr:"rr", botAtr:"atr", botPos:"pos", botLoss:"loss"};
(() => { const saved = load("botcfg", {}); for (const [id, k] of Object.entries(BOT_FIELDS)) { if (saved[k] != null) $(id).value = saved[k]; $(id).onchange = saveBotCfg; } if (saved.be != null) $("botBe").checked = saved.be; $("botBe").onchange = saveBotCfg; })();
function saveBotCfg() { const o = {be:$("botBe").checked}; for (const [id, k] of Object.entries(BOT_FIELDS)) o[k] = $(id).value; save("botcfg", o); }
$("botBtn").onclick = () => { toggleWin("bot"); if (botOpen()) { if (!$("botSyms").value) $("botSyms").value = short(state.symbol); pollBot(); } };
$("botClose").onclick = () => closeWin("bot");
async function paper(label, url, body, then) {
  try { const j = await sendTrade(url, body); toast("✔ " + (j.message || label), 6000); if (then) then(j); pollBot(); return j; }
  catch (e) { toast("✖ " + e.message, 9000); }
}
async function pollBot() {
  if (!botOpen()) return;
  try {
    const [p, b] = await Promise.all([fetchJson("/api/paper?account=" + encodeURIComponent(bt.acc)), fetchJson("/api/bot")]);
    bt.data = p; bt.bot = b; if (!p.accounts.some(a => a.id === bt.acc)) { bt.acc = p.selected; save("paperacc", bt.acc); }
  } catch (e) { bt.data = null; bt.err = e.message; }
  renderBot();
}
setInterval(pollBot, 2000);
async function chipBot() { try { const b = await fetchJson("/api/bot"); $("botBtn").textContent = b.enabled ? "🤖 Bot ● ACTIF" : "🤖 Bot / Démo"; } catch (e) {} }
if (!document.body.classList.contains("cell")) { chipBot(); setInterval(chipBot, 4000); }
$("paNew").onclick = () => $("paNewBox").style.display = $("paNewBox").style.display === "none" ? "block" : "none";
$("paCreate").onclick = async () => {
  await paper("Compte créé", "/api/paper/create", {name:$("paName").value, balance:+String($("paBal").value).replace(",", "."), leverage:+$("paLev").value},
    j => { bt.acc = j.id; save("paperacc", bt.acc); $("paNewBox").style.display = "none"; });
};
$("paSel").onchange = () => { bt.acc = $("paSel").value; save("paperacc", bt.acc); pollBot(); };
$("paReset").onclick = () => { if (bt.acc && confirm("Remettre ce compte démo à son solde de départ ? Positions et historique seront effacés.")) paper("Remis à zéro", "/api/paper/reset", {account:bt.acc}); };
$("paDel").onclick = () => { if (bt.acc && confirm("Supprimer ce compte démo ?")) paper("Supprimé", "/api/paper/delete", {account:bt.acc}); };
for (const [id, side] of [["paBuy", "buy"], ["paSell", "sell"]]) $(id).onclick = () => {
  const v = num($("paVol").value); if (!v) return toast("Volume invalide");
  if (!bt.acc) return toast("Crée d'abord un compte démo");
  paper("Ordre passé", "/api/paper/order", {account:bt.acc, symbol:state.symbol, side, volume:v, sl:num($("paSl").value), tp:num($("paTp").value)});
};
$("botGoTop").onclick = () => $("botGo").onclick();
$("botGo").onclick = async () => {
  if (bt.bot && bt.bot.enabled) return paper("Bot arrêté", "/api/bot/stop", {});
  if (!bt.acc) return toast("Crée d'abord un compte démo");
  const f = id => $(id).value.replace(",", ".");
  paper("Bot démarré", "/api/bot/start", {account:bt.acc, symbols:$("botSyms").value, tf:$("botTf").value, risk:+f("botRisk"), rr:+f("botRr"), atr_mult:+f("botAtr"), max_pos:+f("botPos"), max_loss:+f("botLoss"), be:$("botBe").checked});
};
$("botTest").onclick = async () => {
  const box = $("botBack"), f = id => $(id).value.replace(",", ".");
  box.style.display = "block"; box.textContent = "Calcul…";
  try {
    const sym = $("botSyms").value.split(/[,\s;]+/).filter(Boolean)[0] || short(state.symbol);
    const r = await fetchJson("/api/bot/backtest?" + new URLSearchParams({symbol:sym, tf:$("botTf").value, risk:f("botRisk"), rr:f("botRr"), atr_mult:f("botAtr"), be:$("botBe").checked ? 1 : 0}));
    const d = new Date(r.from * 1000).toLocaleString("fr-FR", {day:"2-digit", month:"2-digit", hour:"2-digit", minute:"2-digit"}), e = new Date(r.to * 1000).toLocaleString("fr-FR", {day:"2-digit", month:"2-digit", hour:"2-digit", minute:"2-digit"});
    const good = r.net_r > 0, n = el("div");
    n.append(el("b", `Backtest ${short(r.symbol)} ${r.tf} · ${r.bars} bougies (${d} → ${e})`),
      el("div", `${r.trades} trades · gagnants ${r.winrate.toFixed(0)} %`),
      Object.assign(el("div", `Résultat ${r.net_r >= 0 ? "+" : "−"}${Math.abs(r.net_r).toFixed(1)} R (≈ ${r.return_pct >= 0 ? "+" : "−"}${Math.abs(r.return_pct).toFixed(1)} % du compte)`), {className:good ? "up" : "down"}),
      el("div", `R moyen ${r.avg_r.toFixed(2)} · facteur de profit ${r.profit_factor == null ? "—" : r.profit_factor.toFixed(2)} · pire creux −${r.drawdown_r.toFixed(1)} R`),
      el("small", "Spread simulé inclus, stop avant cible si les deux sont touchés dans la même bougie. Un bon backtest ne garantit pas le futur : teste aussi plusieurs jours en démo."));
    box.replaceChildren(n);
  } catch (err) { box.textContent = err.message; }
};
const clk = t => new Date(t * 1000).toLocaleTimeString("fr-FR");
function renderBot() {
  if (!botOpen()) return;
  const P = bt.data, B = bt.bot, A = P && P.account;
  if (P) {
    const sig = P.accounts.map(a => a.id + a.name).join("|") + "|" + P.selected;
    if (sig !== bt.selSig) { bt.selSig = sig; $("paSel").replaceChildren(...(P.accounts.length ? P.accounts.map(a => { const o = el("option", `${a.name} (${a.id})`); o.value = a.id; return o; }) : [el("option", "Aucun compte")])); $("paSel").value = P.selected; }
  }
  const st = el("div");
  if (!A) st.append(el("div", P ? "Aucun compte démo : clique sur « + Nouveau » pour en créer un." : (bt.err || "Chargement…")));
  else {
    const total = A.equity - A.start, row = (k, v, cls) => { const d = el("div", null, "kv"); d.append(el("span", k), el("span", v, cls)); return d; };
    st.append(row("Compte", `${A.name} · 1:${A.leverage}`), row("Solde", money(A.balance) + " $"), row("Capital (avec positions)", money(A.equity) + " $"),
      row("Gain / perte total", `${total >= 0 ? "+" : "−"}${money(Math.abs(total))} $ (${(total / A.start * 100).toFixed(2)} %)`, total >= 0 ? "up" : "down"),
      row("Marge utilisée / libre", `${money(A.margin)} / ${money(A.free)} $`));
  }
  $("paStats").replaceChildren(st);
  $("paPos").replaceChildren(...(A && A.positions.length ? A.positions.map(p => {
    const card = el("div", null, "block"), head = el("div", null, "kv"), pl = el("span", p.pnl == null ? "—" : `${p.pnl >= 0 ? "+" : "−"}${money(Math.abs(p.pnl))} $`, p.pnl >= 0 ? "up" : "down");
    head.append(el("span", `#${p.ticket} ${short(p.symbol)} ${p.side === "buy" ? "ACHAT" : "VENTE"} ${p.volume} @ ${p.open.toPrecision(7)}${p.bot ? " 🤖" : ""}`), pl);
    const info = el("small", `SL ${p.sl == null ? "—" : +p.sl.toPrecision(7)} · TP ${p.tp == null ? "—" : +p.tp.toPrecision(7)}${p.error ? " · " + p.error : p.rt === false ? " · prix différé" : ""}`);
    const bar = el("div", null, "field"), edit = el("button", "SL/TP"), close = el("button", "Fermer");
    edit.onclick = () => { const sl = prompt("Nouveau stop loss (vide = aucun)", p.sl ?? ""); if (sl === null) return; const tp = prompt("Nouveau take profit (vide = aucun)", p.tp ?? ""); if (tp === null) return; paper("SL/TP modifiés", "/api/paper/modify", {account:A.id, ticket:p.ticket, sl:num(sl), tp:num(tp)}); };
    close.onclick = () => paper("Position fermée", "/api/paper/close", {account:A.id, ticket:p.ticket});
    bar.append(edit, close); card.append(head, info, bar); return card;
  }) : [el("small", "Aucune position.")]));
  $("paHist").replaceChildren(...(A && A.history.length ? A.history.slice(-8).reverse().map(h => {
    const r = el("div", null, "kv"); r.append(el("span", `#${h.ticket} ${short(h.symbol)} ${h.side === "buy" ? "A" : "V"} · ${h.reason}${h.bot ? " 🤖" : ""}`), el("span", `${h.pnl >= 0 ? "+" : "−"}${money(Math.abs(h.pnl))}`, h.pnl >= 0 ? "up" : "down")); return r;
  }) : [el("small", "Aucune clôture.")]));
  if (B) {
    $("botGo").textContent = $("botGoTop").textContent = B.enabled ? "Arrêter le bot" : (B === bt.bot && $("botGo") === document.activeElement ? "Démarrer le bot" : "Activer le bot");
    $("botTopState").textContent = B.enabled ? "● Bot scalper ACTIF" : "○ Bot scalper arrêté";
    const s = el("div"); s.append(el("div", B.enabled ? "● Bot actif" : "○ Bot arrêté", B.enabled ? "up" : ""),
      el("div", `Aujourd'hui : ${B.trades_today} entrée(s) · bot au total : ${B.closed} clôturé(s), ${B.wins} gagnant(s), ${B.pnl >= 0 ? "+" : "−"}${money(Math.abs(B.pnl))} $`));
    if (B.paused) s.append(Object.assign(el("div", B.paused), {className:"down"}));
    $("botState").replaceChildren(s);
    $("botLog").replaceChildren(...(B.log.length ? B.log.slice(-14).reverse().map(l => { const r = el("div", `${clk(l.t)}  ${l.text}`); r.style.cssText = "font-size:11px;padding:2px 0;border-bottom:1px solid var(--line)"; return r; }) : [el("small", "Le journal du bot apparaîtra ici.")]));
  }
}

/* ---------- barre du haut et recherche ---------- */
function renderTimeframes() {
  $("tfs").replaceChildren(...TFS.map(tf => {
    const b = el("button", tf, tf === state.tf ? "on" : "");
    b.onclick = () => { state.tf = tf; save("tf", tf); resetDrawing(); renderTimeframes(); reload(); };
    return b;
  }));
}
$("type").value = state.type;
$("type").onchange = e => { state.type = e.target.value; save("type", state.type); if (data) buildChart(true); };
function renderColorMenu() {
  const menu = $("colorMenu"); menu.replaceChildren(...Object.entries(THEMES).map(([name, theme]) => {
    const b = el("button", name); b.style.display="flex"; b.style.width="100%"; b.style.alignItems="center"; b.style.gap="8px";
    const swatches = el("span"); swatches.style.cssText="display:inline-flex;gap:3px;margin-left:auto";
    for (const color of [theme.up,theme.down]) { const dot=el("i"); dot.style.cssText=`display:inline-block;width:12px;height:12px;border-radius:50%;background:${color}`; swatches.append(dot); }
    b.append(swatches); b.onclick=()=>{Object.assign(state.style,theme,{borderUp:theme.up,borderDown:theme.down,wickUp:theme.up,wickDown:theme.down});save("style",state.style);menu.classList.remove("open");applyTheme();if(data)buildChart(true);}; return b;
  }));
  const custom=el("button","Ouvrir les couleurs personnalisées…"); custom.style.width="100%"; custom.onclick=()=>{$("colorMenu").classList.remove("open");toggleWin("settings");}; menu.append(custom);
}
renderColorMenu();
$("colorBtn").onclick=()=>$("colorMenu").classList.toggle("open");
$("logBtn").classList.toggle("on", state.log);
$("logBtn").onclick = () => { state.log = !state.log; save("log", state.log); $("logBtn").classList.toggle("on", state.log); if (data) buildChart(true); };
const INDICATOR_PERIOD_FIELDS = {
  sma20:[{key:"sma20", title:"Période", min:2, max:500, step:1}],
  sma50:[{key:"sma50", title:"Période", min:2, max:500, step:1}],
  sma200:[{key:"sma200", title:"Période", min:2, max:500, step:1}],
  ema9:[{key:"ema9", title:"Période", min:2, max:500, step:1}],
  ema21:[{key:"ema21", title:"Période", min:2, max:500, step:1}],
  bb:[{key:"bb", title:"Période", min:2, max:500, step:1}, {key:"bbm", title:"Écart-type", min:0.5, max:5, step:0.1}],
  rsi:[{key:"rsi", title:"Période", min:2, max:500, step:1}],
  macd:[{key:"macd_fast", title:"Rapide", min:2, max:500, step:1}, {key:"macd_slow", title:"Lente", min:2, max:500, step:1}, {key:"macd_signal", title:"Signal", min:2, max:500, step:1}],
  vol_ma:[{key:"vol_ma", title:"Période", min:2, max:500, step:1}],
  mfi:[{key:"mfi", title:"Période", min:2, max:500, step:1}],
  cmf:[{key:"cmf", title:"Période", min:2, max:500, step:1}],
  force:[{key:"force", title:"Période", min:2, max:500, step:1}]
};
let activeIndicatorSettings = null;
function closeIndicatorSettings() {
  if (activeIndicatorSettings) activeIndicatorSettings.remove();
  activeIndicatorSettings = null;
}
function showIndicatorSettings(key, anchor) {
  closeIndicatorSettings();
  const pop = el("div", null, "indicator-settings-popover");
  activeIndicatorSettings = pop;
  const head = el("div", null, "isp-head");
  head.append(el("span", "⚙ " + label(key)));
  const close = el("button", "✕"); close.title = "Fermer"; close.onclick = closeIndicatorSettings; head.append(close);
  pop.append(head);

  const addField = (title, input) => {
    const row = el("div", null, "isp-row"); row.append(el("span", title), input); pop.append(row); return input;
  };
  const addColor = (title, getter, setter) => {
    const input = el("input"); input.type = "color"; input.value = getter() || "#90a4ae";
    input.oninput = () => { setter(input.value); legend(); redraw(); };
    addField(title, input);
  };
  const addNumber = (title, value, min, max, step, apply, invalidFallback) => {
    const input = el("input"); input.type = "number"; input.min = min; input.max = max; input.step = step; input.value = value;
    input.onchange = () => {
      const n = step < 1 ? parseFloat(input.value) : parseInt(input.value, 10);
      if (!Number.isFinite(n) || n < min || n > max) { input.value = invalidFallback; return; }
      apply(n);
    };
    addField(title, input);
  };

  // Couleurs propres à chaque indicateur ; les éléments directionnels ont deux couleurs.
  const directional = {
    bigtrades:[
      ["Achats", () => state.style.bigBuy, v => {state.style.bigBuy=v; save("style",state.style);} ],
      ["Ventes", () => state.style.bigSell, v => {state.style.bigSell=v; save("style",state.style);} ]
    ],
    delta:[
      ["Delta positif", () => state.colors.delta, v => {state.colors.delta=v; save("colors",state.colors);} ],
      ["Delta négatif", () => state.colors.deltaDown, v => {state.colors.deltaDown=v; save("colors",state.colors);} ]
    ],
    macd:[
      ["Histogramme positif", () => state.colors.macd_hist, v => {state.colors.macd_hist=v; save("colors",state.colors);} ],
      ["Histogramme négatif", () => state.colors.deltaDown, v => {state.colors.deltaDown=v; save("colors",state.colors);} ]
    ],
    footprint:[
      ["Achats", () => state.colors.footprint, v => {state.colors.footprint=v; save("colors",state.colors);} ],
      ["Ventes", () => state.colors.footprintDown || state.style.down, v => {state.colors.footprintDown=v; save("colors",state.colors);} ]
    ],
    dprofile:[
      ["Delta positif", () => state.colors.dprofile, v => {state.colors.dprofile=v; save("colors",state.colors);} ],
      ["Delta négatif", () => state.colors.dprofileDown || state.style.down, v => {state.colors.dprofileDown=v; save("colors",state.colors);} ]
    ],
    bookwalls:[
      ["Bid (acheteurs)", () => state.colors.bookwalls, v => {state.colors.bookwalls=v; save("colors",state.colors);} ],
      ["Ask (vendeurs)", () => state.colors.bookwallsAsk || state.style.down, v => {state.colors.bookwallsAsk=v; save("colors",state.colors);} ]
    ],
    absorb:[
      ["Absorption acheteuse", () => state.colors.absorb, v => {state.colors.absorb=v; save("colors",state.colors);} ],
      ["Absorption vendeuse", () => state.colors.absorbSell || "#ff4081", v => {state.colors.absorbSell=v; save("colors",state.colors);} ]
    ]
  };
  if (directional[key]) {
    for (const [title, getter, setter] of directional[key]) addColor(title, getter, setter);
  } else {
    addColor("Couleur", () => state.colors[key], v => { state.colors[key]=v; save("colors",state.colors); });
  }

  addNumber("Taille du texte", state.indicatorFonts[key] || 12, 9, 24, 1, n => {
    state.indicatorFonts[key]=n; save("indicatorFonts",state.indicatorFonts); legend();
  }, state.indicatorFonts[key] || 12);

  for (const field of INDICATOR_PERIOD_FIELDS[key] || []) {
    addNumber(field.title, state.periods[field.key], field.min, field.max, field.step, n => {
      state.periods[field.key]=n; save("periods",state.periods);
      const labelNode = anchor.closest(".ind-row")?.querySelector(".ind-label");
      if (labelNode) labelNode.textContent = label(key);
      reload(true);
    }, state.periods[field.key]);
  }
  if (key === "fvg") {
    const tf = el("select");
    for (const [v,t] of [["","Aucune"],["15m","15 min"],["1h","1 h"],["4h","4 h"],["1d","1 jour"],["1w","1 semaine"]]) { const o=el("option",t); o.value=v; tf.append(o); }
    tf.value=state.style.fvgTf; tf.onchange=()=>{state.style.fvgTf=tf.value;save("style",state.style);if(data)redraw();}; addField("Unité supérieure",tf);
    addNumber("Taille minimale",state.style.fvgMin,0,5,0.1,n=>{state.style.fvgMin=n;save("style",state.style);if(data)redraw();},state.style.fvgMin);
    const filled=el("input");filled.type="checkbox";filled.checked=!!state.style.fvgFilled;filled.onchange=()=>{state.style.fvgFilled=filled.checked;save("style",state.style);if(data)redraw();};addField("Afficher les comblés",filled);
  }
  if (key === "po3") {
    const tf=el("select");
    for (const [v,t] of [["1h","1 heure"],["4h","4 heures"],["1d","1 jour"],["1w","1 semaine"]]) {const o=el("option",t);o.value=v;tf.append(o);}
    tf.value=state.style.po3Tf;tf.onchange=()=>{state.style.po3Tf=tf.value;save("style",state.style);if(data)redraw();};addField("Unité supérieure",tf);
  }
  pop.append(el("small", "Ces réglages ne modifient que cet indicateur. Ils sont mémorisés automatiquement.", "isp-note"));
  document.body.append(pop);
  const r = anchor.getBoundingClientRect(), w = 278, h = Math.min(pop.scrollHeight, Math.floor(innerHeight * 0.76));
  const left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8));
  const top = Math.max(8, Math.min(r.bottom + 5, innerHeight - h - 8));
  pop.style.left = left + "px"; pop.style.top = top + "px";
}
function renderIndicatorMenu() {
  closeIndicatorSettings();
  const menu = $("indMenu");
  menu.replaceChildren(...INDICATOR_GROUPS.flatMap(([title, keys]) => [el("div", title, "mh"), ...keys.map(key => {
    const row = el("div", null, "ind-row"), toggle = el("label", null, "ind-toggle"), box = el("input");
    box.type = "checkbox"; box.checked = !!state.on[key];
    box.onchange = () => {
      state.on[key] = box.checked; save("on", state.on);
      if (data) buildChart(true);
      pollBook(); pollTape(); pollFp(); pollDp(); pollBb(); pollAb(); pollHeat(); pollDelta(); renderTotalsPanel(); renderAbInfo(); renderHeatInfo(); syncZBar();
    };
    toggle.append(box, el("span", label(key), "ind-label"));
    const gear = el("button", "⚙", "ind-gear"); gear.type = "button"; gear.title = "Réglages de " + label(key);
    gear.onclick = e => { e.preventDefault(); e.stopPropagation(); showIndicatorSettings(key, gear); };
    row.append(toggle, gear); return row;
  })]));
}
$("indBtn").onclick = () => $("indMenu").classList.toggle("open");
function searchBox(input, menu, onPick) {
  let timer;
  const done = (s, explicit) => { clearTimeout(timer); input.value = ""; menu.classList.remove("open"); onPick(s, explicit); };
  input.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const q = input.value.trim();
      if (!q) return menu.classList.remove("open");
      try {
        const list = await fetchJson("/api/search?q=" + encodeURIComponent(q));
        if (q !== input.value.trim()) return;
        menu.replaceChildren(...list.map(r => { const d = el("div"); d.append(el("b", short(r.symbol)), el("small", r.name)); d.onclick = e => { e.stopPropagation(); done(r.symbol, true); }; return d; }));
        menu.classList.toggle("open", list.length > 0);
      } catch {}
    }, 300);
  });
  input.addEventListener("keydown", e => { if (e.key === "Enter" && input.value.trim()) done(input.value.trim(), false); });
}
searchBox($("search"), $("results"), async (s, explicit) => {
  $("search").blur();
  try { setSymbol(explicit ? s : await resolve(s)); } catch (e) { toast(e.message); }
});
searchBox($("addInput"), $("addResults"), addSymbol);
$("addBtn").onclick = () => { $("addBox").classList.toggle("open"); $("addInput").focus(); };
document.addEventListener("click", e => {
  if (!e.target.closest(".indicator-settings-popover") && !e.target.closest(".ind-gear")) closeIndicatorSettings();
  if (!e.target.closest(".drop") && !e.target.closest(".indicator-settings-popover")) document.querySelectorAll(".menu").forEach(m => m.classList.remove("open"));
});
setInterval(() => $("clock").textContent = new Date().toLocaleTimeString("fr-FR") + " (heure locale)", 1000);

/* =====================================================================================================
   v13 : zoom et agrandissement, panneau Scalp (ordres sur le graphique), absorptions, heatmap de liquidité
   ===================================================================================================== */

/* ---------- zoom, retour à l'échelle initiale, agrandissement ---------- */
function resetView() {
  if (!chart || !data) return;
  try { main.priceScale().applyOptions({autoScale:true}); } catch {}
  chart.timeScale().setVisibleLogicalRange({from:data.candles.length - 140, to:data.candles.length + 8});
}
function zoomX(f) {                                   // f < 1 : zoom avant ; ancré au bord droit comme sur TradingView
  if (!chart) return;
  const ts = chart.timeScale(), r = ts.getVisibleLogicalRange(); if (!r) return;
  const w = Math.min(Math.max((r.to - r.from) * f, 6), 6000);
  ts.setVisibleLogicalRange({from:r.to - w, to:r.to});
}
function zoomY(f) {                                   // f < 1 : zoom vertical avant (centré sur le milieu visible)
  if (!chart || !main) return;
  const ps = main.priceScale(), r = ps.getVisibleRange(); if (!r) return;
  const mid = (r.from + r.to) / 2, half = Math.max((r.to - r.from) / 2 * f, Math.abs(mid) * 1e-7);
  ps.applyOptions({autoScale:false});
  ps.setVisibleRange({from:mid - half, to:mid + half});
}
function setMaxi(on) {
  document.body.classList.toggle("maxi", on);
  $("zMax").classList.toggle("on", on);
  save("maxi", on);
}
async function toggleMaxi() {
  const on = !document.body.classList.contains("maxi");
  setMaxi(on);
  try {
    if (on && !document.fullscreenElement && document.documentElement.requestFullscreen) await document.documentElement.requestFullscreen();
    else if (!on && document.fullscreenElement) await document.exitFullscreen();
  } catch {}
}
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement && document.body.classList.contains("maxi")) setMaxi(false); });
$("zOut").onclick = () => zoomX(1.35); $("zIn").onclick = () => zoomX(1 / 1.35);
$("zYOut").onclick = () => zoomY(1.3); $("zYIn").onclick = () => zoomY(1 / 1.3);
$("zReset").onclick = resetView; $("zMax").onclick = toggleMaxi;
$("zHeat").onclick = () => toggleFlag("heatmap"); $("zAbs").onclick = () => toggleFlag("absorb");
if (!CELL && load("maxi", false)) document.body.classList.add("maxi");
$("zMax").classList.toggle("on", document.body.classList.contains("maxi"));
document.addEventListener("keydown", e => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT" || e.target.tagName === "TEXTAREA" || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "+" || e.key === "=") { zoomX(1 / 1.35); e.preventDefault(); }
  else if (e.key === "-" || e.key === "_") { zoomX(1.35); e.preventDefault(); }
  else if (e.key === "Home") { resetView(); e.preventDefault(); }
  else if (e.key === "f" || e.key === "F") { if (!e.shiftKey) { toggleMaxi(); e.preventDefault(); } }
});
function toggleFlag(key) {
  state.on[key] = !state.on[key]; save("on", state.on); renderIndicatorMenu();
  if (data) buildChart(true);
  pollAb(); pollHeat(); renderAbInfo(); renderHeatInfo(); syncZBar();
}
function syncZBar() { $("zHeat").classList.toggle("on", !!state.on.heatmap); $("zAbs").classList.toggle("on", !!state.on.absorb); $("zVp").classList.toggle("on", !!state.on.vpmtf); $("zBub").style.display = state.on.bigtrades ? "" : "none"; }
syncZBar();

/* ---------- panneau Scalp : ordres au marché, lignes d'ordres déplaçables sur le graphique ---------- */
const scalp = Object.assign({open:false, mode:"demo", vol:"0.10", sl:"", tp:"", hot:false, conf:true}, load("scalp", {}));
scalp.err = ""; scalp.px = null;
const saveScalp = () => save("scalp", {open:scalp.open, mode:scalp.mode, vol:scalp.vol, sl:scalp.sl, tp:scalp.tp, hot:scalp.hot, conf:scalp.conf});
const A_ = () => bt.data && bt.data.account;
const confirmNeeded = () => !mt5Info.demo || scalp.conf;
const lastClose = () => data && data.candles.length ? data.candles[data.candles.length - 1].close : null;
function atrNow(n = 14) {
  const c = data ? data.candles : []; if (c.length < n + 2) return null;
  let s = 0; for (let i = c.length - n; i < c.length; i++) s += Math.max(c[i].high - c[i].low, Math.abs(c[i].high - c[i - 1].close), Math.abs(c[i].low - c[i - 1].close));
  return s / n;
}
const roundP = p => +p.toFixed(Math.min(digits(p) + 1, 10));

let paperBusy = false, paperNotes = {};
async function pollPaper() {
  if (CELL || paperBusy || document.hidden) return;
  if (!scalp.open && !bt.acc) return;
  paperBusy = true;
  try {
    const sym = state.symbol;
    const p = await fetchJson("/api/paper?" + new URLSearchParams({account:bt.acc || "", symbol:sym}));
    bt.data = p; scalp.px = p.px ? {sym, ...p.px} : null;
    if (!p.accounts.some(a => a.id === bt.acc)) { bt.acc = p.selected; save("paperacc", bt.acc); }
    const A = p.account;
    if (A) {
      const last = paperNotes[A.id];
      for (const n of (A.notes || [])) if (last != null && n.n > last) toast("🔔 " + n.text, 9000);
      paperNotes[A.id] = A.nn || 0;
    }
    scalp.err = "";
  } catch (e) { scalp.err = e.message; }
  finally { paperBusy = false; }
  drawTradeLines(); renderScalp();
}
(function loop() { pollPaper().finally(() => setTimeout(loop, scalp.open ? 1000 : 3000)); })();

function chartItems() {
  const out = [], sym = state.symbol, A = A_();
  if (A) {
    for (const p of A.positions.filter(p => p.symbol === sym)) {
      out.push({id:"d" + p.ticket + "e", src:"demo", type:"pos", pos:p, price:p.open, color:p.side === "buy" ? "#2962ff" : "#e91e63"});
      if (p.sl != null) out.push({id:"d" + p.ticket + "s", src:"demo", type:"sl", pos:p, price:p.sl, color:"#ef5350"});
      if (p.tp != null) out.push({id:"d" + p.ticket + "t", src:"demo", type:"tp", pos:p, price:p.tp, color:"#26a69a"});
    }
    for (const o of (A.orders || []).filter(o => o.symbol === sym))
      out.push({id:"d" + o.ticket + "o", src:"demo", type:"ord", ord:o, price:o.price, color:"#ff9800"});
  }
  if (mt5Info.connected) {
    for (const p of mt5Info.positions.filter(p => p.symbol === sym)) {
      out.push({id:"m" + p.ticket + "e", src:"mt5", type:"pos", pos:p, price:p.open, color:p.side === "buy" ? "#2962ff" : "#e91e63"});
      if (p.sl > 0) out.push({id:"m" + p.ticket + "s", src:"mt5", type:"sl", pos:p, price:p.sl, color:"#ef5350"});
      if (p.tp > 0) out.push({id:"m" + p.ticket + "t", src:"mt5", type:"tp", pos:p, price:p.tp, color:"#26a69a"});
    }
    mt5Info.orders.filter(o => o.symbol === sym).forEach((o, i) => out.push({id:"m" + i + "o", src:"mt5", type:"ord", ord:o, price:o.price, color:"#ff9800"}));
  }
  return out;
}
// gain ou perte (en monnaie du compte) si le prix atteint `price`
function pnlAt(it, price) {
  const p = it.pos, dir = p.side === "buy" ? 1 : -1;
  if (it.src === "demo") return p.cs == null ? null : (price - p.open) * dir * p.volume * p.cs * p.conv;
  const cur = lastClose(), d = cur == null ? 0 : (cur - p.open) * dir;
  return Math.abs(d) > 1e-9 && Math.abs(p.profit) > 1e-9 ? p.profit / d * (price - p.open) * dir : null;
}
const signed = v => (v >= 0 ? "+" : "−") + money(Math.abs(v));
function itemText(it) {
  const cur = it.src === "mt5" ? " " + (mt5Info.currency || "") : " $";
  if (it.type === "pos") {
    const p = it.pos, pl = it.src === "demo" ? p.pnl : p.profit;
    return `${p.side === "buy" ? "ACHAT" : "VENTE"} ${p.volume}${p.bot ? " 🤖" : ""}${pl == null ? "" : " · " + signed(pl) + cur}`;
  }
  if (it.type === "ord") return `${it.src === "mt5" ? it.ord.type : (it.ord.kind === "limit" ? "LIMITE " : "STOP ") + (it.ord.side === "buy" ? "ACHAT" : "VENTE")} ${it.src === "mt5" ? it.ord.volume : it.ord.volume}`;
  const v = pnlAt(it, it.price);
  return `${it.type === "sl" ? "SL" : "TP"}${v == null ? "" : " " + signed(v) + cur}`;
}

const itemLines = new Map(); let itemSig = "", chipDrag = null;
function drawTradeLines(force) {
  if (!main || !data) return;
  const items = chartItems(), sig = items.map(i => i.id + ":" + i.price).join("|");
  if (!force && sig === itemSig) return;
  if (chipDrag) return;
  itemSig = sig;
  tradeLines.forEach(l => { try { main.removePriceLine(l); } catch {} }); tradeLines = []; itemLines.clear();
  for (const it of items) {
    if (!(it.price > 0)) continue;
    const line = main.createPriceLine({price:it.price, color:it.color, lineWidth:1, lineStyle:it.type === "pos" ? 0 : it.type === "ord" ? 1 : 2, axisLabelVisible:true, title:""});
    tradeLines.push(line); itemLines.set(it.id, line);
  }
}

/* étiquettes cliquables posées sur les lignes d'ordres */
const chips = new Map(); let chipSig = "", lastItems = [];
function chipButton(text, title, fn) { const b = el("button", text); b.title = title; b.onclick = e => { e.stopPropagation(); fn(); }; return b; }
async function mtConfirmed(label, url, body, ask) { return tradeAction(label, url, body, confirmNeeded() ? ask : null); }
async function closeItem(it) {
  if (it.src === "demo") { await paper("Position fermée", "/api/paper/close", {account:A_().id, ticket:it.pos.ticket}); pollPaper(); }
  else await mtConfirmed("Position fermée", "/api/trade/close", {ticket:it.pos.ticket}, `FERMER la position ${it.pos.ticket} (${short(it.pos.symbol)} ${it.pos.volume}) au marché ?`);
}
async function setLevel(it, kind, price) {      // kind : "sl" | "tp" ; price null = supprimer
  const p = it.pos, sl = kind === "sl" ? price : (it.src === "demo" ? p.sl : p.sl || null), tp = kind === "tp" ? price : (it.src === "demo" ? p.tp : p.tp || null);
  if (it.src === "demo") { await paper(kind === "sl" ? "SL modifié" : "TP modifié", "/api/paper/modify", {account:A_().id, ticket:p.ticket, sl, tp}); pollPaper(); }
  else await mtConfirmed("SL/TP modifiés", "/api/trade/modify", {ticket:p.ticket, sl, tp}, `Modifier ${kind.toUpperCase()} de la position ${p.ticket} à ${price == null ? "aucun" : price} ?`);
  drawTradeLines(true);
}
function defaultDist(kind) {
  const a = atrNow(), user = num(kind === "sl" ? scalp.sl : scalp.tp);
  return user || (a ? a * (kind === "sl" ? 1 : 1.5) : (lastClose() || 1) * 0.001);
}
function addLevel(it, kind) {
  const p = it.pos, dir = p.side === "buy" ? 1 : -1, d = defaultDist(kind);
  setLevel(it, kind, roundP(p.open + (kind === "tp" ? 1 : -1) * dir * d));
}
async function commitMove(it, price) {
  price = roundP(price);
  if (it.type === "sl" || it.type === "tp") return setLevel(it, it.type, price);
  if (it.type === "ord" && it.src === "demo") {
    const o = it.ord, delta = price - o.price;
    await paper("Ordre déplacé", "/api/paper/ordermove", {account:A_().id, ticket:o.ticket, price, sl:o.sl == null ? null : roundP(o.sl + delta), tp:o.tp == null ? null : roundP(o.tp + delta)});
    pollPaper(); drawTradeLines(true);
  }
}
function buildChip(it) {
  const chip = el("div", null, "oc"); chip.dataset.id = it.id; chip.style.background = it.color;
  chip.append(el("span", "")); chip.firstChild.className = "t";
  if (it.type === "pos") {
    if (!(it.src === "demo" ? it.pos.sl != null : it.pos.sl > 0)) chip.append(chipButton("SL", "Placer un stop loss", () => addLevel(it, "sl")));
    if (!(it.src === "demo" ? it.pos.tp != null : it.pos.tp > 0)) chip.append(chipButton("TP", "Placer un take profit", () => addLevel(it, "tp")));
    chip.append(chipButton("✕", "Fermer la position au marché", () => { const cur = lastItems.find(i => i.id === it.id); if (cur) closeItem(cur); }));
    chip.style.cursor = "default";
  } else if (it.type === "sl" || it.type === "tp") {
    chip.append(chipButton("✕", "Retirer", () => { const cur = lastItems.find(i => i.id === it.id); if (cur) setLevel(cur, cur.type, null); }));
  } else if (it.src === "demo") {
    chip.append(chipButton("✕", "Annuler l'ordre", async () => { const cur = lastItems.find(i => i.id === it.id); if (cur) { await paper("Ordre annulé", "/api/paper/ordercancel", {account:A_().id, ticket:cur.ord.ticket}); pollPaper(); drawTradeLines(true); } }));
  } else chip.style.cursor = "default";
  if ((it.type === "sl" || it.type === "tp" || (it.type === "ord" && it.src === "demo"))) {
    chip.title = "Glisse pour déplacer";
    chip.addEventListener("pointerdown", e => {
      if (e.target.closest("button")) return;
      const cur = lastItems.find(i => i.id === it.id); if (!cur) return;
      e.preventDefault(); e.stopPropagation(); chip.setPointerCapture(e.pointerId);
      const y0 = yAt(cur.price);
      chipDrag = {id:it.id, startY:e.clientY, y0, y:y0, price:cur.price, moved:false};
    });
    chip.addEventListener("pointermove", e => {
      if (!chipDrag || chipDrag.id !== it.id) return;
      const dy = e.clientY - chipDrag.startY; if (Math.abs(dy) > 3) chipDrag.moved = true;
      if (!chipDrag.moved) return;
      chipDrag.y = chipDrag.y0 + dy; const p = main.coordinateToPrice(chipDrag.y); if (p == null) return;
      chipDrag.price = p; const ln = itemLines.get(it.id); if (ln) ln.applyOptions({price:p});
    });
    const end = async e => {
      const d = chipDrag; if (!d || d.id !== it.id) return; chipDrag = null;
      try { chip.releasePointerCapture(e.pointerId); } catch {}
      const cur = lastItems.find(i => i.id === it.id);
      if (!d.moved || !cur) { drawTradeLines(true); return; }
      await commitMove(cur, d.price); drawTradeLines(true);
    };
    chip.addEventListener("pointerup", end); chip.addEventListener("pointercancel", end);
  }
  return chip;
}
function renderChips() {
  const layer = $("ordLayer");
  if (CELL || !ready()) { if (layer.firstChild) { layer.replaceChildren(); chips.clear(); chipSig = ""; } return; }
  const W = $("chart").clientWidth - chart.priceScale("right").width(), H = chart.panes()[0].getHeight();
  if (!(W > 0 && H > 0)) return;
  layer.style.width = W + "px"; layer.style.height = H + "px";
  const items = chartItems(); lastItems = items;
  const sig = items.map(i => i.id + (i.type === "pos" ? (i.src === "demo" ? [i.pos.sl != null, i.pos.tp != null] : [i.pos.sl > 0, i.pos.tp > 0]).join("") : "")).join("|");
  if (sig !== chipSig) {
    chipSig = sig; chips.clear(); layer.replaceChildren();
    for (const it of items) { const c = buildChip(it); chips.set(it.id, c); layer.append(c); }
  }
  for (const it of items) {
    const c = chips.get(it.id); if (!c) continue;
    const y = chipDrag && chipDrag.id === it.id ? chipDrag.y : yAt(it.price);
    const shown = y != null && y >= 0 && y <= H;
    if (!shown) { if (c.style.display !== "none") c.style.display = "none"; continue; }
    if (c.style.display !== "flex") c.style.display = "flex";
    c.style.top = y + "px";
    const text = itemText(it); if (c.firstChild.textContent !== text) c.firstChild.textContent = text;
  }
}

/* panneau */
function quoteNow() {
  const q = scalp.px && scalp.px.sym === state.symbol && scalp.mode === "demo" ? scalp.px : null, c = lastClose();
  return {bid:q ? q.bid : c, ask:q ? q.ask : c};
}
function renderScalp() {
  $("scalp").style.display = scalp.open && !CELL ? "block" : "none";
  $("scalpBtn").classList.toggle("on", scalp.open);
  if (!scalp.open || CELL) return;
  const A = A_(), q = quoteNow();
  $("scBid").textContent = q.bid == null ? "" : fmt(q.bid); $("scAsk").textContent = q.ask == null ? "" : fmt(q.ask);
  $("scConfWrap").style.display = scalp.mode === "mt5" && mt5Info.demo ? "flex" : "none";
  const box = $("scInfo"), nodes = [];
  if (scalp.mode === "demo") {
    if (!A) nodes.push(el("div", scalp.err || "Aucun compte démo."), Object.assign(el("button", "Créer un compte démo (10 000 $)", "on"), {onclick: async () => { await paper("Compte créé", "/api/paper/create", {name:"Démo scalp", balance:10000, leverage:100}, j => { bt.acc = j.id; save("paperacc", bt.acc); }); pollPaper(); }}));
    else {
      const mine = A.positions.filter(p => p.symbol === state.symbol), total = mine.reduce((s, p) => s + (p.pnl || 0), 0);
      nodes.push(el("div", `${A.name} · capital ${money(A.equity)} $`, "kv"));
      nodes.push(mine.length ? el("div", `${mine.map(p => (p.side === "buy" ? "▲" : "▼") + p.volume).join(" ")} · ${signed(total)} $`, total >= 0 ? "up" : "down") : el("div", "Pas de position sur ce marché."));
      const n = (A.orders || []).filter(o => o.symbol === state.symbol).length; if (n) nodes.push(el("small", `${n} ordre(s) en attente`));
    }
  } else {
    if (!mt5Info.connected) nodes.push(el("div", "MetaTrader 5 non connecté (bouton « Comptes »).", "down"));
    else {
      nodes.push(el("div", `${mt5Info.demo ? "DÉMO" : "⚠ RÉEL"} ${mt5Info.login} · équité ${money(mt5Info.equity)} ${mt5Info.currency}`, mt5Info.demo ? "up" : "down"));
      if (!(mt5Info.trading || {}).enabled) nodes.push(el("small", "Trading désactivé : active-le dans « 💱 Trader »."));
      if (!state.symbol.startsWith("MT5:")) nodes.push(el("small", "Ce graphique n'est pas un symbole MT5 (tape XAUUSD : le terminal prend celui de ton broker)."));
      const mine = mt5Info.positions.filter(p => p.symbol === state.symbol), total = mine.reduce((s, p) => s + p.profit, 0);
      if (mine.length) nodes.push(el("div", `${mine.map(p => (p.side === "buy" ? "▲" : "▼") + p.volume).join(" ")} · ${signed(total)} ${mt5Info.currency}`, total >= 0 ? "up" : "down"));
    }
  }
  const sig = nodes.map(n => n.outerHTML).join("");
  if (box.dataset.sig !== sig) { box.dataset.sig = sig; box.replaceChildren(...nodes); }
}
async function scalpOrder(side) {
  const vol = num(scalp.vol); if (!vol) return toast("Volume invalide");
  const sl = num(scalp.sl), tp = num(scalp.tp);
  if (scalp.mode === "demo") {
    const A = A_(); if (!A) return toast("Crée d'abord un compte démo (bouton dans le panneau).");
    await paper("Ordre passé", "/api/paper/order", {account:A.id, symbol:state.symbol, side, volume:vol, sl_dist:sl, tp_dist:tp});
    return pollPaper();
  }
  if (!mt5Info.connected) return toast("MetaTrader 5 n'est pas connecté (bouton « Comptes »).");
  if (!(mt5Info.trading || {}).enabled) return toast("Active d'abord le trading dans « 💱 Trader ».");
  if (!state.symbol.startsWith("MT5:")) return toast("Ce graphique n'est pas un symbole MT5 : tape XAUUSD dans la recherche.");
  const buy = side === "buy", last = lastClose(), name = state.symbol.slice(4);
  const slp = sl ? roundP(last + (buy ? -sl : sl)) : null, tpp = tp ? roundP(last + (buy ? tp : -tp)) : null;
  await mtConfirmed(side, "/api/trade/order", {symbol:name, side, volume:vol, sl:slp, tp:tpp},
    `${buy ? "ACHETER" : "VENDRE"} ${vol} lot(s) ${name} au marché ?\nSL : ${slp || "aucun"} · TP : ${tpp || "aucun"}\nCompte ${mt5Info.demo ? "DÉMO" : "RÉEL"} ${mt5Info.login}`);
}
const mineItems = () => chartItems().filter(i => i.type === "pos");
async function scalpCloseAll() {
  if (scalp.mode === "demo") {
    const A = A_(); if (!A) return;
    await paper("Tout fermé", "/api/paper/closeall", {account:A.id, symbol:state.symbol}); return pollPaper();
  }
  const mine = mt5Info.positions.filter(p => p.symbol === state.symbol); if (!mine.length) return toast("Aucune position sur ce marché.");
  if (confirmNeeded() && !confirm(`FERMER ${mine.length} position(s) ${short(state.symbol)} au marché ?`)) return;
  for (const p of mine) await tradeAction("Position fermée", "/api/trade/close", {ticket:p.ticket}, null);
}
async function scalpBreakEven() {
  const mine = mineItems().filter(i => i.src === scalp.mode || (scalp.mode === "demo" && i.src === "demo"));
  if (!mine.length) return toast("Aucune position sur ce marché.");
  for (const it of mine) await setLevel(it, "sl", roundP(it.pos.open));
}
async function scalpReverse() {
  const mine = mineItems().filter(i => i.src === (scalp.mode === "demo" ? "demo" : "mt5"));
  if (!mine.length) return toast("Aucune position à inverser.");
  const net = mine.reduce((s, i) => s + (i.pos.side === "buy" ? 1 : -1) * i.pos.volume, 0);
  if (!net) return scalpCloseAll();
  const side = net > 0 ? "sell" : "buy", vol = Math.abs(net);
  if (scalp.mode === "mt5" && confirmNeeded() && !confirm(`INVERSER : fermer ${mine.length} position(s) puis ${side === "buy" ? "acheter" : "vendre"} ${vol} lot(s) ?`)) return;
  if (scalp.mode === "demo") {
    await paper("Fermé", "/api/paper/closeall", {account:A_().id, symbol:state.symbol});
    await paper("Position inversée", "/api/paper/order", {account:A_().id, symbol:state.symbol, side, volume:vol, sl_dist:num(scalp.sl), tp_dist:num(scalp.tp)});
    return pollPaper();
  }
  for (const it of mine) await tradeAction("Position fermée", "/api/trade/close", {ticket:it.pos.ticket}, null);
  const last = lastClose(), buy = side === "buy", sl = num(scalp.sl), tp = num(scalp.tp);
  await tradeAction(side, "/api/trade/order", {symbol:state.symbol.slice(4), side, volume:vol, sl:sl ? roundP(last + (buy ? -sl : sl)) : null, tp:tp ? roundP(last + (buy ? tp : -tp)) : null}, null);
}
function setupScalp() {
  const fields = {scVol:"vol", scSl:"sl", scTp:"tp"};
  for (const [id, k] of Object.entries(fields)) { $(id).value = scalp[k]; $(id).oninput = () => { scalp[k] = $(id).value; saveScalp(); }; }
  $("scMode").value = scalp.mode; $("scMode").onchange = () => { scalp.mode = $("scMode").value; saveScalp(); $("scInfo").dataset.sig = ""; renderScalp(); };
  $("scHot").checked = scalp.hot; $("scHot").onchange = () => { scalp.hot = $("scHot").checked; saveScalp(); };
  $("scConf").checked = scalp.conf; $("scConf").onchange = () => { scalp.conf = $("scConf").checked; saveScalp(); };
  const step = d => { const v = num(scalp.vol) || 0.1, s = v >= 1 ? 1 : v >= 0.1 ? 0.1 : 0.01; scalp.vol = String(Math.max(0.01, +(v + d * s).toFixed(2))); $("scVol").value = scalp.vol; saveScalp(); };
  $("scLm").onclick = () => step(-1); $("scLp").onclick = () => step(1);
  $("scAtr").onclick = () => { const a = atrNow(); if (!a) return toast("Pas assez de bougies pour l'ATR."); scalp.sl = String(roundP(a)); scalp.tp = String(roundP(a * 1.5)); $("scSl").value = scalp.sl; $("scTp").value = scalp.tp; saveScalp(); };
  $("scBuy").onclick = () => scalpOrder("buy"); $("scSell").onclick = () => scalpOrder("sell");
  $("scAll").onclick = scalpCloseAll; $("scBe").onclick = scalpBreakEven; $("scRev").onclick = scalpReverse;
  $("scX").onclick = () => { scalp.open = false; saveScalp(); renderScalp(); };
  $("scalpBtn").onclick = () => { scalp.open = !scalp.open; saveScalp(); renderScalp(); pollPaper(); };
  renderScalp();
}
if (!CELL) setupScalp(); else $("scalpBtn").style.display = "none";
document.addEventListener("keydown", e => {
  if (CELL || !scalp.open || !scalp.hot || !e.shiftKey || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT" || e.target.tagName === "TEXTAREA") return;
  const k = e.key.toLowerCase();
  if (k === "b") { e.preventDefault(); scalpOrder("buy"); } else if (k === "s") { e.preventDefault(); scalpOrder("sell"); } else if (k === "x") { e.preventDefault(); scalpCloseAll(); }
});

/* clic droit sur le graphique : ordre limite / stop (compte démo) */
function hideCtx() { $("ctx").style.display = "none"; }
document.addEventListener("pointerdown", e => { if (!e.target.closest("#ctx")) hideCtx(); });
$("stage").addEventListener("contextmenu", e => {
  if (CELL || !scalp.open || tool || !ready()) return;
  const at = local(e); if (!inPane(at)) return;
  const price = main.coordinateToPrice(at.y); if (price == null) return;
  e.preventDefault();
  const P = roundP(price), cur = lastClose(), menu = $("ctx"), items = [];
  const kind = side => (side === "buy" ? P < cur : P > cur) ? "limite" : "stop";
  for (const side of ["buy", "sell"]) {
    const row = el("div", `${side === "buy" ? "Acheter" : "Vendre"} ${kind(side)} @ ${fmt(P)}`);
    row.onclick = async () => {
      hideCtx();
      if (scalp.mode !== "demo") return toast("Ordres en attente : disponibles sur le compte démo. Sur MT5, passe l'ordre au marché.");
      const A = A_(); if (!A) return toast("Crée d'abord un compte démo.");
      const vol = num(scalp.vol); if (!vol) return toast("Volume invalide");
      const sl = num(scalp.sl), tp = num(scalp.tp), dir = side === "buy" ? 1 : -1;
      await paper("Ordre placé", "/api/paper/pending", {account:A.id, symbol:state.symbol, side, volume:vol, price:P, sl:sl ? roundP(P - dir * sl) : null, tp:tp ? roundP(P + dir * tp) : null});
      pollPaper(); drawTradeLines(true);
    };
    items.push(row);
  }
  menu.replaceChildren(...items);
  const r = $("stage").getBoundingClientRect();
  Object.assign(menu.style, {display:"block", left:Math.min(e.clientX - r.left, r.width - 230) + "px", top:Math.min(e.clientY - r.top, r.height - 90) + "px"});
});

/* ---------- absorptions (order flow) ---------- */
const ab = {sens:load("absens", "normale"), lines:load("ablines", true), alert:load("abalert", true), data:null, found:[], busy:false, err:"", seen:new Set(), primed:false, key:""};
const AB_PARAMS = {faible:{vm:2, sh:.35, ra:3, rej:.5, dl:.5}, normale:{vm:1.5, sh:.28, ra:2, rej:.45, dl:.4}, forte:{vm:1.2, sh:.2, ra:1.5, rej:.4, dl:.3}};
async function pollAb() {
  if (!state.on.absorb || ab.busy || !data || !chart) return;
  const sym = state.symbol, tf = state.tf; ab.busy = true;
  try {
    const rng = chart.timeScale().getVisibleLogicalRange(), n = data.candles.length;
    const bars = rng ? Math.min(120, Math.max(30, n - Math.floor(Math.max(rng.from, 0)))) : 60;
    const j = await fetchJson("/api/footprint?" + new URLSearchParams({symbol:sym, tf, bars, mult:1}));
    if (sym === state.symbol && tf === state.tf) { ab.data = j; ab.err = ""; ab.found = abDetect(j); abNotify(sym, tf); }
  } catch (e) { if (sym === state.symbol && tf === state.tf) { ab.data = null; ab.found = []; ab.err = e.message; } }
  finally { ab.busy = false; }
  renderAbInfo();
}
setInterval(pollAb, 2000);
function abDetect(F) {
  const P = AB_PARAMS[ab.sens] || AB_PARAMS.normale, out = [], step = F.step, cmap = new Map(data.candles.map((c, i) => [c.time, [c, i]]));
  const lastT = data.candles[data.candles.length - 1].time, vols = [], rngs = [];
  for (const b of F.bars) {
    const hit = cmap.get(b.t); if (!b.lv.length || !hit) continue;
    const [c, ci] = hit, exact = !(F.from && b.t * 1000 < F.from), prev = vols.slice(-20), prevR = rngs.slice(-20);
    if (exact) { vols.push(b.vol); rngs.push(c.high - c.low); }
    if (!exact || prev.length < 5 || !b.vol) continue;
    const avg = prev.reduce((s, v) => s + v, 0) / prev.length, avgR = prevR.reduce((s, v) => s + v, 0) / prevR.length;
    if (b.vol < P.vm * avg) continue;
    const lv = b.lv, zone = Math.max(2, Math.ceil(lv.length * .25)), low = lv.slice(-zone), high = lv.slice(0, zone);
    const sum = (a, k) => a.reduce((s, r) => s + r[k], 0);
    const sellLow = sum(low, 1), buyLow = sum(low, 2), buyHigh = sum(high, 2), sellHigh = sum(high, 1);
    const range = Math.max(c.high - c.low, step), loc = (c.close - c.low) / range;
    const cand = [];
    // 1) vendeurs agressifs absorbés par des acheteurs passifs en bas de bougie : le prix refuse de descendre (haussier)
    if (sellLow >= P.sh * b.vol && sellLow >= P.ra * Math.max(buyLow, 1e-12) && loc >= P.rej) {
      const top = low.reduce((m, r) => r[1] > m[1] ? r : m, low[0]);
      cand.push({side:"buy", price:(top[0] + .5) * step, absorbed:sellLow, kind:"niveau"});
    } else if (b.delta <= -P.dl * b.vol && c.close >= c.open && range <= 1.2 * avgR) {      // 2) gros delta vendeur mais bougie verte et petite
      cand.push({side:"buy", price:c.low, absorbed:Math.abs(b.delta), kind:"delta"});
    }
    if (buyHigh >= P.sh * b.vol && buyHigh >= P.ra * Math.max(sellHigh, 1e-12) && (1 - loc) >= P.rej) {
      const top = high.reduce((m, r) => r[2] > m[2] ? r : m, high[0]);
      cand.push({side:"sell", price:(top[0] + .5) * step, absorbed:buyHigh, kind:"niveau"});
    } else if (b.delta >= P.dl * b.vol && c.close <= c.open && range <= 1.2 * avgR) {
      cand.push({side:"sell", price:c.high, absorbed:b.delta, kind:"delta"});
    }
    if (!cand.length) continue;
    const best = cand.reduce((m, x) => x.absorbed > m.absorbed ? x : m, cand[0]);
    let broken = null;
    for (let k = ci + 1; k < data.candles.length; k++) {
      const x = data.candles[k];
      if (best.side === "buy" ? x.close < best.price - step : x.close > best.price + step) { broken = x.time; break; }
    }
    out.push({...best, t:b.t, vol:b.vol, delta:b.delta, strength:b.vol / avg, closed:b.t < lastT, broken, low:c.low, high:c.high});
  }
  return out;
}
function abNotify(sym, tf) {
  const key = sym + ":" + tf; if (ab.key !== key) { ab.key = key; ab.seen = new Set(); ab.primed = false; }
  for (const f of ab.found) {
    if (!f.closed) continue;
    const id = f.t + f.side; if (ab.seen.has(id)) continue; ab.seen.add(id);
    if (ab.primed && ab.alert) toast(`◎ Absorption ${f.side === "buy" ? "haussière (vendeurs absorbés)" : "baissière (acheteurs absorbés)"} · ${short(sym)} ${tf} @ ${fmt(f.price)} · ${qty(f.absorbed)}`, 9000);
  }
  ab.primed = true;
}
function absSvg(W, H) {
  if (!state.on.absorb) return "";
  const S = state.style, font = state.indicatorFonts.absorb || 10, note = t => `<text x="${W - 8}" y="42" text-anchor="end" fill="${S.text}" font-size="${font + 1}">${esc(t)}</text>`;
  const F = ab.data;
  if (!F || F.symbol !== state.symbol || F.tf !== state.tf) return note(ab.err ? "Absorptions : " + ab.err : "Absorptions : chargement des exécutions…");
  let svg = "";
  for (const f of ab.found) {
    const x = xAt(f.t); if (x == null || x < -30 || x > W + 30) continue;
    const bull = f.side === "buy", col = bull ? (state.colors.absorb || "#00e5ff") : (state.colors.absorbSell || "#ff4081"), y = yAt(bull ? f.low : f.high), yl = yAt(f.price); if (y == null) continue;
    const op = f.closed ? 1 : .55, dir = bull ? 1 : -1, ty = y + dir * 14;
    if (ab.lines && yl != null) {
      const xEnd = f.broken ? xAt(f.broken) : W; if (xEnd != null && xEnd > x)
        svg += `<line x1="${x}" x2="${xEnd}" y1="${yl}" y2="${yl}" stroke="${col}" stroke-width="1.2" stroke-dasharray="5 4" stroke-opacity="${f.broken ? .25 : .75}"/>`;
    }
    svg += `<g opacity="${op}"><path d="M${x} ${y + dir * 4} l-6 ${dir * 9} h12 z" fill="${col}"/>` +
      `<text x="${x}" y="${ty + dir * 12}" text-anchor="middle" fill="${col}" font-size="${font}" font-weight="700" stroke="${S.bg}" stroke-width="3" paint-order="stroke">ABS${f.closed ? "" : "?"} ${qty(f.absorbed)}</text></g>`;
  }
  return svg + note(`Absorptions (${ab.sens}) : ◎ cyan = vendeurs absorbés (haussier), rose = acheteurs absorbés (baissier)${F.from ? "" : ""}`);
}
function renderAbInfo() {
  if (!$("abOn")) return;
  $("abOn").textContent = state.on.absorb ? "Désactiver les absorptions" : "Activer les absorptions";
  $("abSens").value = ab.sens; $("abLines").checked = ab.lines; $("abAlert").checked = ab.alert;
  const box = el("div");
  if (!state.on.absorb) box.append(el("div", "Les absorptions sont désactivées."));
  else if (ab.err) box.append(el("div", ab.err));
  else if (!ab.data) box.append(el("div", "Chargement des exécutions…"));
  else {
    box.append(el("div", `${ab.found.length} absorption(s) sur les ${ab.data.bars.length} dernières bougies`));
    for (const f of ab.found.slice(-8).reverse()) {
      const r = el("div", `${timeText(f.t, true)} · ${f.side === "buy" ? "▲ vendeurs absorbés" : "▼ acheteurs absorbés"} @ ${fmt(f.price)} · ${qty(f.absorbed)} (×${f.strength.toFixed(1)} vol.)${f.broken ? " · niveau cassé" : ""}${f.closed ? "" : " · en cours"}`, f.side === "buy" ? "up" : "down");
      r.style.cssText = "font-size:11px;padding:2px 0"; box.append(r);
    }
  }
  $("abInfo").replaceChildren(box);
}
$("abOn").onclick = () => toggleFlag("absorb");
$("abSens").onchange = () => { ab.sens = $("abSens").value; save("absens", ab.sens); if (ab.data) ab.found = abDetect(ab.data); renderAbInfo(); };
$("abLines").onchange = () => { ab.lines = $("abLines").checked; save("ablines", ab.lines); };
$("abAlert").onchange = () => { ab.alert = $("abAlert").checked; save("abalert", ab.alert); };

/* ---------- heatmap de liquidité (carnet d'ordres dans le temps, derrière les bougies) ---------- */
const heat = {deep:load("heatdeep", 1), gain:load("heatgain", 1.6), cut:load("heatcut", 4), snaps:[], step:null, interval:2, since:0, symbol:"", loaded:0, busy:false, err:"", unit:"", from:null, ver:0, grid:null, sig:"", vmax:1};
async function pollHeat() {
  if (!state.on.heatmap || heat.busy || !data) return;
  const sym = state.symbol;
  if (heat.symbol !== sym || heat.loaded !== heat.deep) { Object.assign(heat, {symbol:sym, loaded:heat.deep, snaps:[], since:0, step:null, grid:null, ver:heat.ver + 1}); }
  heat.busy = true;
  try {
    const j = await fetchJson("/api/heat?" + new URLSearchParams({symbol:sym, deep:heat.deep, since:heat.since}));
    if (sym !== state.symbol) return;
    heat.err = j.err || "";
    if (j.step) { if (heat.step && heat.step !== j.step) heat.snaps = []; heat.step = j.step; }
    heat.interval = j.interval; heat.unit = j.unit; heat.from = j.from;
    if (j.snaps.length) { heat.snaps.push(...j.snaps); heat.since = j.snaps[j.snaps.length - 1].t; if (heat.snaps.length > 2400) heat.snaps = heat.snaps.slice(-2400); heat.grid = null; heat.ver++; }
  } catch (e) { heat.err = e.message; }
  finally { heat.busy = false; }
  renderHeatInfo();
}
setInterval(pollHeat, 2000);
const HEAT_LUT = (() => {
  const stops = [[0, 0, 0, 0, 0], [.06, 25, 35, 150, 70], [.22, 30, 100, 225, 140], [.42, 0, 195, 205, 185], [.62, 70, 220, 90, 210], [.80, 255, 225, 40, 230], [1, 255, 70, 40, 250]], lut = new Uint8ClampedArray(256 * 4);
  for (let i = 0; i < 256; i++) {
    const t = i / 255; let k = 1; while (k < stops.length - 1 && t > stops[k][0]) k++;
    const a = stops[k - 1], b = stops[k], u = (t - a[0]) / (b[0] - a[0] || 1);
    for (let c = 0; c < 4; c++) lut[i * 4 + c] = a[c + 1] + (b[c + 1] - a[c + 1]) * u;
  }
  return lut;
})();
function heatGrid() {            // grille de quantités (lignes = prix, colonnes = temps)
  if (heat.grid && heat.grid.ver === heat.ver) return heat.grid;
  const S = heat.snaps; if (!S.length || !heat.step) return null;
  const dt = heat.interval * 1000, t0 = S[0].t, t1 = S[S.length - 1].t, W = Math.min(Math.floor((t1 - t0) / dt) + 1, 3000);
  let lo = Infinity, hi = -Infinity;
  for (const s of S) for (const b of s.bins) { if (b[0] < lo) lo = b[0]; if (b[0] > hi) hi = b[0]; }
  const mid = Math.floor(S[S.length - 1].mid / heat.step); lo = Math.max(lo, mid - 1200); hi = Math.min(hi, mid + 1200);
  const H = hi - lo + 1; if (H <= 0 || W <= 0) return null;
  const q = new Float32Array(W * H);
  for (const s of S) {
    const x = Math.min(W - 1, Math.round((s.t - t0) / dt));
    for (const [idx, v] of s.bins) { if (idx < lo || idx > hi) continue; const i = (hi - idx) * W + x; if (v > q[i]) q[i] = v; }
  }
  const sample = []; const stride = Math.max(1, Math.floor(q.length / 20000));
  for (let i = 0; i < q.length; i += stride) if (q[i] > 0) sample.push(q[i]);
  sample.sort((a, b) => a - b);
  const vmax = sample.length ? sample[Math.min(sample.length - 1, Math.floor(sample.length * .97))] : 1;
  heat.grid = {ver:heat.ver, q, W, H, lo, hi, t0, dt, vmax, canvas:document.createElement("canvas"), paint:""};
  heat.grid.canvas.width = W; heat.grid.canvas.height = H;
  return heat.grid;
}
function heatPaint(g) {          // colorie la grille selon l'intensité et le seuil choisis
  const key = heat.gain + "|" + heat.cut; if (g.paint === key) return; g.paint = key;
  const ctx = g.canvas.getContext("2d"), img = ctx.createImageData(g.W, g.H), d = img.data, cut = heat.cut / 100;
  for (let i = 0; i < g.q.length; i++) {
    const v = g.q[i] / g.vmax; if (v <= cut) continue;
    const n = Math.min(1, Math.pow(v, .6) * heat.gain * .62), k = Math.round(n * 255) * 4;
    d[i * 4] = HEAT_LUT[k]; d[i * 4 + 1] = HEAT_LUT[k + 1]; d[i * 4 + 2] = HEAT_LUT[k + 2]; d[i * 4 + 3] = HEAT_LUT[k + 3];
  }
  ctx.putImageData(img, 0, 0);
}
let heatDrawn = "";
function drawHeat() {
  const cv = $("heat"), on = state.on.heatmap && chart && main && data && ready();
  if (!on) { if (cv.style.display !== "none") { cv.style.display = "none"; heatDrawn = ""; } return; }
  const sw = $("stage").clientWidth, sh = $("stage").clientHeight, pw = chart.priceScale("right").width(), W = sw - pw, H = chart.panes()[0].getHeight();
  if (!(W > 0 && H > 0)) return;
  const rng = chart.timeScale().getVisibleLogicalRange(), p0 = main.coordinateToPrice(0), p1 = main.coordinateToPrice(H);
  const sig = [sw, sh, W, H, heat.ver, heat.gain, heat.cut, state.style.bg, rng && rng.from, rng && rng.to, p0, p1, state.log].join("|");
  if (sig === heatDrawn && cv.style.display === "block") return;
  heatDrawn = sig; cv.style.display = "block";
  const dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(sw * dpr) || cv.height !== Math.round(sh * dpr)) { cv.width = Math.round(sw * dpr); cv.height = Math.round(sh * dpr); }
  const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, sw, sh);
  ctx.fillStyle = state.style.bg; ctx.fillRect(0, 0, sw, sh);
  const g = heatGrid(); if (!g) return;
  heatPaint(g);
  const ts = chart.timeScale(), xOf = ms => {      // logicalToCoordinate n'accepte que des entiers : on interpole
    const l = indexOf(ms / 1000) - .5, b = Math.floor(l), a = ts.logicalToCoordinate(b), c = ts.logicalToCoordinate(b + 1);
    return a == null || c == null ? null : a + (l - b) * (c - a);
  };
  const x0 = xOf(g.t0 - g.dt / 2), x1 = xOf(g.t0 + (g.W - .5) * g.dt), yTop = yAt((g.hi + 1) * heat.step), yBot = yAt(g.lo * heat.step);
  if (x0 == null || x1 == null || yTop == null || yBot == null || x1 <= x0 || yBot <= yTop) return;
  const cx0 = Math.max(0, x0), cx1 = Math.min(W, x1), cy0 = Math.max(0, yTop), cy1 = Math.min(H, yBot);
  if (cx1 <= cx0 || cy1 <= cy0) return;
  const sx = (cx0 - x0) / (x1 - x0) * g.W, sw2 = (cx1 - cx0) / (x1 - x0) * g.W, sy = (cy0 - yTop) / (yBot - yTop) * g.H, sh2 = (cy1 - cy0) / (yBot - yTop) * g.H;
  ctx.imageSmoothingEnabled = false;
  ctx.save(); ctx.beginPath(); ctx.rect(0, 0, W, H); ctx.clip();
  ctx.drawImage(g.canvas, sx, sy, sw2, sh2, cx0, cy0, cx1 - cx0, cy1 - cy0);
  ctx.restore();
}
function renderHeatInfo() {
  if (!$("heatOn")) return;
  $("heatOn").textContent = state.on.heatmap ? "Retirer la heatmap" : "Activer la heatmap";
  $("heatDeep").value = String(heat.deep); $("heatGain").value = heat.gain; $("heatCut").value = heat.cut;
  const box = el("div");
  if (!state.on.heatmap) box.append(el("div", "La heatmap est désactivée."));
  else if (heat.err && !heat.snaps.length) box.append(el("div", heat.err));
  else if (!heat.snaps.length) box.append(el("div", "Enregistrement du carnet en cours…"));
  else {
    const S = heat.snaps, since = new Date(S[0].t).toLocaleTimeString("fr-FR");
    box.append(el("div", `${S.length} instantanés depuis ${since} · case de prix ${heat.step} · ${heat.unit || ""}`));
    if (heat.err) box.append(el("div", "⚠ " + heat.err, "down"));
  }
  $("heatInfo").replaceChildren(box);
}
$("heatOn").onclick = () => toggleFlag("heatmap");
$("heatDeep").onchange = () => { heat.deep = +$("heatDeep").value; save("heatdeep", heat.deep); pollHeat(); renderHeatInfo(); };
$("heatGain").oninput = () => { heat.gain = +$("heatGain").value; save("heatgain", heat.gain); };
$("heatCut").oninput = () => { heat.cut = +$("heatCut").value; save("heatcut", heat.cut); };
$("heatClear").onclick = () => { heat.snaps = []; heat.grid = null; heat.since = Date.now(); heat.ver++; renderHeatInfo(); };
renderAbInfo(); renderHeatInfo();

/* =====================================================================================================
   v13b : profils de volume MTF (un profil par bougie M30, H1, H4, jour…), watchlist réductible, taille des bulles
   ===================================================================================================== */

/* ---------- profils de volume MTF ---------- */
const VPM_DEFAULT = [
  {on:true,  per:"1h", n:6, res:"auto", bins:48, va:70, width:85, color:"#2962ff", side:"left", poc:true, vah:true, ext:true, labels:true, sep:true},
  {on:false, per:"4h", n:4, res:"auto", bins:56, va:70, width:85, color:"#ff9800", side:"left", poc:true, vah:true, ext:true, labels:true, sep:true},
  {on:false, per:"1d", n:3, res:"auto", bins:64, va:70, width:85, color:"#ab47bc", side:"left", poc:true, vah:true, ext:true, labels:true, sep:true}];
const vpm = (() => { const s = load("vpm", {}); return {per0:s.per0 || "1h", layers:VPM_DEFAULT.map((l, i) => ({...l, ...((s.layers || [])[i] || {})}))}; })();
const saveVpm = () => save("vpm", {per0:vpm.per0, layers:vpm.layers});
const VPM_PERIODS = [["5m", "M5 (5 min)"], ["15m", "M15 (15 min)"], ["30m", "M30 (30 min)"], ["1h", "H1 (1 heure)"], ["4h", "H4 (4 heures)"], ["1d", "Jour"], ["1w", "Semaine"]];
const VPM_RES = ["1m", "5m", "15m", "30m", "1h", "4h"];
const periodStart = (t, per) => { const s = SECONDS[per]; return per === "1w" ? Math.floor((t - 345600) / s) * s + 345600 : Math.floor(t / s) * s; };
function vpmSource(per, res, need) {                   // bougies fines qui servent à construire le profil
  const ps = SECONDS[per]; let tf = null;
  if (res === "chart") tf = state.tf;
  else if (res && res !== "auto") tf = res;
  else {
    for (const f of VPM_RES) if (SECONDS[f] * 4 <= ps && need / SECONDS[f] <= 950) { tf = f; break; }
    if (!tf) for (const f of VPM_RES) if (SECONDS[f] < ps && need / SECONDS[f] <= 950) { tf = f; break; }
    if (!tf) tf = state.tf;
  }
  if (SECONDS[tf] >= ps) tf = state.tf;
  return {tf, list: tf === state.tf ? data.candles : ohlc(tf)};
}
const vpmCache = new Map();
function vpmProfile(key, sel, bins, va) {
  if (!vpmCache.has(key)) { vpmCache.set(key, profileOf(sel, bins, va / 100)); if (vpmCache.size > 400) vpmCache.delete(vpmCache.keys().next().value); }
  return vpmCache.get(key);
}
function vpmLayer(L) {                                  // profils des n dernières bougies de la période choisie
  const ps = SECONDS[L.per], c = data.candles, lastT = c[c.length - 1].time;
  if (!ps) return {err:"période inconnue"};
  if (ps <= SECONDS[state.tf]) return {err:`bougies ${L.per} ≤ unité du graphique (${state.tf}) : choisis une unité plus petite`};
  const src = vpmSource(L.per, L.res, L.n * ps + (lastT - periodStart(lastT, L.per)));
  if (!src.list || !src.list.length) return {loading:true, tf:src.tf};
  const st = SECONDS[src.tf], groups = new Map();
  for (const k of src.list) { const s0 = periodStart(k.time, L.per); if (!groups.has(s0)) groups.set(s0, []); groups.get(s0).push(k); }
  const starts = [...groups.keys()].sort((a, b) => a - b).slice(-L.n), first = src.list[0].time, items = [];
  for (const s0 of starts) {
    const sel = groups.get(s0), l = sel[sel.length - 1];
    const key = [state.symbol, L.per, s0, src.tf, L.bins, L.va, sel.length, l.close, l.volume].join("|");
    const vp = vpmProfile(key, sel, L.bins, L.va); if (vp) items.push({start:s0, vp, partial:first > s0 + st});
  }
  return {tf:src.tf, items};
}
function vpmDraw(vp, start, per, o, W, H, isLast, partial) {
  const ps = SECONDS[per], x1 = xAt(start), x2r = xAt(start + ps);
  if (x1 == null || x2r == null) return "";
  const span = Math.max(x2r - x1, 10);
  if (x1 + span < -10 || x1 > W + 10) return "";
  const room = span * o.width / 100, max = Math.max(...vp.rows) || 1, col = o.color, S = state.style;
  let svg = `<g opacity="${partial ? .55 : 1}">`;
  if (o.sep) svg += `<line x1="${x1}" x2="${x1}" y1="0" y2="${H}" stroke="${col}" stroke-opacity=".35" stroke-dasharray="2 5"/>`;
  vp.rows.forEach((v, i) => {
    const top = yAt(vp.low + (i + 1) * vp.step), bot = yAt(vp.low + i * vp.step); if (top == null || bot == null || bot < 0 || top > H) return;
    const mid = vp.low + (i + .5) * vp.step, len = v / max * room, x = o.side === "right" ? x1 + span - len : x1, inVa = mid >= vp.val && mid <= vp.vah;
    svg += `<rect x="${x}" y="${top}" width="${len}" height="${Math.max(bot - top - .6, 1)}" fill="${col}" fill-opacity="${inVa ? .5 : .2}"/>`;
  });
  const line = (p, name, dash, endX) => {
    const y = yAt(p); if (y == null || y < -2 || y > H + 2) return;
    svg += `<line x1="${x1}" x2="${endX}" y1="${y}" y2="${y}" stroke="${col}" stroke-width="${name === "POC" ? 1.6 : 1}" ${dash ? 'stroke-dasharray="5 4"' : ""} stroke-opacity="${name === "POC" ? 1 : .8}"/>`;
    if (o.labels && isLast) svg += `<text x="${Math.min(endX, W - 4)}" y="${y - 3}" text-anchor="end" fill="${col}" font-size="10" font-weight="700" stroke="${S.bg}" stroke-width="3" paint-order="stroke">${name} ${fmt(p)}</text>`;
  };
  if (o.vah) { line(vp.vah, "VAH", true, x1 + span); line(vp.val, "VAL", true, x1 + span); }
  if (o.poc) {
    let end = x1 + span;
    if (o.ext) {                                         // POC « vierge » : prolongé vers la droite jusqu'à ce que le prix le touche
      end = W; const cs = data.candles, t2 = start + ps;
      for (let k = 0; k < cs.length; k++) if (cs[k].time >= t2 && cs[k].low <= vp.poc && vp.poc <= cs[k].high) { const x = xAt(cs[k].time); if (x != null) end = Math.min(Math.max(x, x1 + span), W); break; }
    }
    line(vp.poc, "POC", false, end);
  }
  return svg + "</g>";
}
function vpmSvg(W, H) {
  if (!state.on.vpmtf || !data) return "";
  const S = state.style; let svg = "", row = 0;
  const note = t => `<text x="${W - 8}" y="${56 + 14 * row++}" text-anchor="end" fill="${S.text}" font-size="11">${esc(t)}</text>`;
  for (const L of vpm.layers) {
    if (!L.on) continue;
    const r = vpmLayer(L), name = (VPM_PERIODS.find(p => p[0] === L.per) || [0, L.per])[1].split(" ")[0];
    if (r.err) { svg += note(`VP ${name} : ${r.err}`); continue; }
    if (r.loading) { svg += note(`VP ${name} : chargement des bougies ${r.tf}…`); continue; }
    r.items.forEach((it, k) => { svg += vpmDraw(it.vp, it.start, L.per, L, W, H, k === r.items.length - 1, it.partial); });
    svg += `<text x="${W - 8}" y="${56 + 14 * row++}" text-anchor="end" fill="${L.color}" font-size="11">VP ${name} ×${r.items.length} (données ${r.tf})</text>`;
  }
  return svg;
}
/* outil « profil d'une bougie précise » */
function vpcShape(d, g, W, H) {
  const per = d.per || "1h", ps = SECONDS[per], start = periodStart(d.pts[0].t, per), S = state.style;
  g.handles = [];
  const x1 = xAt(start), x2 = xAt(start + ps), say = t => { g.svg += `<text x="${(x1 || 0) + 6}" y="16" fill="${S.text}" font-size="11">${esc(t)}</text>`; };
  if (x1 == null || x2 == null) return;
  if (ps <= SECONDS[state.tf]) return say(`Profil ${per} : la bougie est plus petite que l'unité du graphique`);
  const src = vpmSource(per, d.res || "auto", ps);
  if (!src.list) return say("Chargement des bougies " + src.tf + "…");
  const st = SECONDS[src.tf], sel = src.list.filter(c => c.time + st > start && c.time < start + ps), l = sel[sel.length - 1];
  if (!sel.length) return say("Pas de données pour cette bougie");
  const vp = vpmProfile(["c", d.id, state.symbol, per, start, src.tf, sel.length, l.close, l.volume].join("|"), sel, 56, .7);
  if (!vp) return say("Pas de volume pour cette bougie");
  g.svg += vpmDraw(vp, start, per, {color:d.color || "#00bcd4", width:100, side:"left", poc:true, vah:true, ext:true, labels:true, sep:false}, W, H, true, false);
  g.svg += `<rect x="${x1}" y="0" width="${Math.max(x2 - x1, 10)}" height="${H}" fill="${d.color || "#00bcd4"}" fill-opacity=".05" stroke="${d.color || "#00bcd4"}" stroke-opacity=".5" stroke-dasharray="3 4"/>`;
  g.svg += `<text x="${x1 + 6}" y="14" fill="${d.color || "#00bcd4"}" font-size="10">Profil ${(VPM_PERIODS.find(p => p[0] === per) || [0, per])[1].split(" ")[0]} · ${sel.length} bougies ${src.tf} · ${timeText(start, true)}</text>`;
  g.segs.push([x1, 0, x1, H], [x2, 0, x2, H]);
  const y = yAt(vp.poc); if (y != null) g.segs.push([x1, y, Math.max(x2, x1 + 10), y]);
}
TOOLS.vpc = {name:"Profil de volume d'une bougie (M30, H1…)", n:1, icon:'<path d="M3 4v16M3 5h9M3 9h14M3 13h7M3 17h12"/><path d="M19 4v16" stroke-dasharray="2 3"/>'};
TOOL_GROUPS[TOOL_GROUPS.length - 1].push("vpc"); buildToolbar();
addVpPresets();      // buildToolbar() vient de reconstruire le menu : on remet les profils jour / semaine / mois

/* panneau de réglages des profils MTF */
function renderVpm() {
  const box = $("vpmBody"), nodes = [];
  const field = (name, ...inputs) => { const r = el("div", null, "field"), g = el("div", null, "inputs"); g.append(...inputs); r.append(el("span", name), g); return r; };
  const mkSelect = (options, value, apply) => { const s = el("select"); for (const [v, t] of options) { const o = el("option", t); o.value = v; s.append(o); } s.value = value; s.onchange = () => { apply(s.value); saveVpm(); }; return s; };
  const mkNum = (value, min, max, apply) => { const i = el("input"); i.type = "number"; i.min = min; i.max = max; i.value = value; i.style.width = "62px"; i.onchange = () => { const v = Math.min(max, Math.max(min, Math.round(+i.value) || min)); i.value = v; apply(v); saveVpm(); }; return i; };
  const mkCheck = (value, apply) => { const i = el("input"); i.type = "checkbox"; i.checked = value; i.onchange = () => { apply(i.checked); saveVpm(); }; return i; };
  const on = el("button", state.on.vpmtf ? "Désactiver les profils MTF" : "Activer les profils MTF", state.on.vpmtf ? "on" : ""); on.onclick = () => { toggleFlag("vpmtf"); renderVpm(); };
  nodes.push(el("div", null, "field"), on);
  nodes.push(el("small", "Un profil de volume est dessiné sur chaque bougie de l'unité choisie (M30, H1, H4, jour…), construit avec les bougies plus fines à l'intérieur. Jusqu'à 3 couches en même temps pour croiser les unités (MTF). Les POC non touchés sont prolongés vers la droite. Pour une seule bougie précise : outil « Profil de volume d'une bougie » dans la barre de gauche ou le menu Dessin."));
  vpm.layers.forEach((L, i) => {
    nodes.push(el("h4", `Couche ${i + 1}`));
    const col = el("input"); col.type = "color"; col.value = L.color; col.oninput = () => { L.color = col.value; saveVpm(); };
    const w = el("input"); w.type = "range"; w.min = 20; w.max = 100; w.value = L.width; w.style.width = "110px"; w.oninput = () => { L.width = +w.value; saveVpm(); };
    nodes.push(field("Afficher cette couche", mkCheck(L.on, v => L.on = v)),
      field("Bougie (période)", mkSelect(VPM_PERIODS, L.per, v => L.per = v)),
      field("Nombre de bougies", mkNum(L.n, 1, 40, v => L.n = v)),
      field("Données utilisées", mkSelect([["auto", "Auto (la plus fine possible)"], ["1m", "1 min"], ["5m", "5 min"], ["15m", "15 min"], ["30m", "30 min"], ["1h", "1 h"], ["chart", "Unité du graphique"]], L.res, v => L.res = v)),
      field("Précision (rangées de prix)", mkNum(L.bins, 12, 160, v => L.bins = v)),
      field("Zone de valeur (%)", mkNum(L.va, 50, 95, v => L.va = v)),
      field("Largeur du profil", w), field("Couleur", col),
      field("Côté", mkSelect([["left", "Début de la bougie"], ["right", "Fin de la bougie"]], L.side, v => L.side = v)),
      field("POC", mkCheck(L.poc, v => L.poc = v)), field("VAH / VAL", mkCheck(L.vah, v => L.vah = v)),
      field("Prolonger le POC tant que non touché", mkCheck(L.ext, v => L.ext = v)),
      field("Étiquettes de prix (dernier profil)", mkCheck(L.labels, v => L.labels = v)), field("Séparateurs de bougies", mkCheck(L.sep, v => L.sep = v)));
  });
  box.replaceChildren(...nodes);
}
$("vpmBtn").onclick = () => { toggleWin("vpm"); renderVpm(); };
$("vpmClose").onclick = () => closeWin("vpm");
$("zVp").onclick = () => { toggleFlag("vpmtf"); if ($("vpm").classList.contains("open")) renderVpm(); };

/* ---------- watchlist : réduire, rouvrir, élargir ---------- */
const wl = {min:load("wlmin", false), w:load("wlw", 290)};
function applyWl() {
  document.body.classList.toggle("wlmin", !CELL && wl.min);
  document.documentElement.style.setProperty("--aside", Math.min(Math.max(wl.w, 200), 600) + "px");
}
$("wlClose").onclick = () => { wl.min = true; save("wlmin", true); applyWl(); };
$("wlOpen").onclick = () => { wl.min = false; save("wlmin", false); applyWl(); };
$("wlSplit").addEventListener("pointerdown", e => {
  e.preventDefault(); $("wlSplit").setPointerCapture(e.pointerId);
  const move = ev => { wl.w = Math.min(Math.max(window.innerWidth - ev.clientX, 200), 600); applyWl(); };
  const up = () => { $("wlSplit").removeEventListener("pointermove", move); $("wlSplit").removeEventListener("pointerup", up); save("wlw", wl.w); };
  $("wlSplit").addEventListener("pointermove", move); $("wlSplit").addEventListener("pointerup", up);
});
document.addEventListener("keydown", e => {
  if (CELL || e.target.tagName === "INPUT" || e.target.tagName === "SELECT" || e.target.tagName === "TEXTAREA" || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
  if (e.key === "w" || e.key === "W") { wl.min = !wl.min; save("wlmin", wl.min); applyWl(); }
});
applyWl();

/* ---------- taille des bulles ---------- */
function setBubScale(v) { bub.scale = v; save("bubscale", v); $("bubScale").value = v; $("zBub").value = v; }
$("bubScale").value = bub.scale; $("zBub").value = bub.scale; $("bubAlpha").value = bub.alpha;
$("bubScale").oninput = () => setBubScale(+$("bubScale").value);
$("zBub").oninput = () => setBubScale(+$("zBub").value);
$("bubAlpha").oninput = () => { bub.alpha = +$("bubAlpha").value; save("bubalpha", bub.alpha); };
syncZBar();

/* ===== v14 : fenêtres flottantes, saisie clavier du timeframe, journal de trading ===== */
(() => {
const WINS = ["settings", "accounts", "flow", "trade", "bot", "vpm", "journal", "scalp"];
const DEF = {settings:[340, 0], accounts:[340, 0], flow:[360, 0], trade:[340, 0], bot:[340, 0], vpm:[340, 0], journal:[600, 0], scalp:[250, 0]};
let zTop = 40;
const vw = () => window.innerWidth, vh = () => window.innerHeight;
const isOpen = id => id === "scalp" ? $("scalp").style.display !== "none" && $("scalp").style.display !== "" : $(id).classList.contains("open");
const geo = {};
function clampGeo(g, id) {
  const minW = id === "scalp" ? 200 : 260, minH = id === "scalp" ? 120 : 140;
  g.w = Math.round(Math.min(Math.max(g.w, minW), vw() - 6));
  if (g.h != null) g.h = Math.round(Math.min(Math.max(g.h, minH), vh() - 6));
  g.x = Math.round(Math.min(Math.max(g.x, 60 - g.w), vw() - 60));
  g.y = Math.round(Math.min(Math.max(g.y, 0), vh() - 36));
  return g;
}
function defaultGeo(id) {
  const [w] = DEF[id];
  if (id === "scalp") return {x:Math.min(80, vw() - w - 10), y:Math.max(60, vh() - 440), w, h:null};
  const n = WINS.indexOf(id);
  return {x:Math.max(6, vw() - w - 14 - (n % 3) * 26), y:56 + (n % 3) * 26, w, h:Math.min(vh() - 100, id === "journal" ? 640 : 560)};
}
function place(id) {
  const w = $(id); let g = geo[id] || load("win_" + id, null) || defaultGeo(id);
  g = clampGeo({...g}, id); geo[id] = g;
  w.style.left = g.x + "px"; w.style.top = g.y + "px"; w.style.width = g.w + "px";
  w.style.height = g.h != null ? g.h + "px" : "auto"; w.style.right = "auto"; w.style.bottom = "auto";
  w._placed = true;
}
const persist = id => save("win_" + id, geo[id]);
function front(id) { const w = $(id); w.style.zIndex = ++zTop; for (const h of handles[id] || []) h.style.zIndex = zTop + 0.5 | 0; }
window.showWin = id => { const w = $(id); w.classList.add("open"); if (!w._placed) place(id); front(id); };
window.closeWin = id => { $(id).classList.remove("open"); syncHandles(); };
window.toggleWin = id => isOpen(id) ? closeWin(id) : showWin(id);
window.openDrawer = id => { if (id) showWin(id); };

/* poignées de redimensionnement (hors de la fenêtre, pour ne pas défiler avec elle) */
const handles = {}, DIRS = ["n", "s", "e", "w", "ne", "nw", "se", "sw"];
for (const id of WINS) {
  handles[id] = DIRS.map(d => {
    const h = document.createElement("div"); h.className = "rz rz-" + d; h.dataset.win = id; h.dataset.dir = d; h.style.display = "none";
    h.addEventListener("pointerdown", e => startDrag(id, e, d)); document.body.append(h); return h;
  });
}
function syncHandles() {
  for (const id of WINS) {
    const w = $(id), show = isOpen(id) && !w.classList.contains("min");
    const r = show ? w.getBoundingClientRect() : null;
    for (const h of handles[id]) {
      if (!show) { h.style.display = "none"; continue; }
      const d = h.dataset.dir, T = 6; h.style.display = "block";
      const x = d.includes("w") ? r.left - T / 2 : d.includes("e") ? r.right - T / 2 : r.left + T / 2;
      const y = d.includes("n") ? r.top - T / 2 : d.includes("s") ? r.bottom - T / 2 : r.top + T / 2;
      const ww = d.length === 2 ? T + 4 : (d === "n" || d === "s") ? r.width - T : T, hh = d.length === 2 ? T + 4 : (d === "e" || d === "w") ? r.height - T : T;
      h.style.left = (d.length === 2 ? x - 2 : x) + "px"; h.style.top = (d.length === 2 ? y - 2 : y) + "px"; h.style.width = ww + "px"; h.style.height = hh + "px";
    }
  }
}
let drag = null;
function startDrag(id, e, dir) {
  if (e.button != null && e.button !== 0) return;
  const w = $(id), r = w.getBoundingClientRect(); front(id);
  geo[id] = {x:r.left, y:r.top, w:r.width, h:dir === "move" ? (geo[id] ? geo[id].h : null) : r.height};
  drag = {id, dir, sx:e.clientX, sy:e.clientY, g:{...geo[id]}};
  w.classList.add("moving"); e.preventDefault(); e.stopPropagation();
}
window.addEventListener("pointermove", e => {
  if (!drag) return;
  const {id, dir, g} = drag, dx = e.clientX - drag.sx, dy = e.clientY - drag.sy, n = {...g};
  const minW = id === "scalp" ? 200 : 260, minH = id === "scalp" ? 120 : 140;
  if (dir === "move") { n.x = g.x + dx; n.y = g.y + dy; }
  else {
    if (dir.includes("e")) n.w = Math.max(minW, g.w + dx);
    if (dir.includes("s")) n.h = Math.max(minH, g.h + dy);
    if (dir.includes("w")) { n.w = Math.max(minW, g.w - dx); n.x = g.x + g.w - n.w; }
    if (dir.includes("n")) { n.h = Math.max(minH, g.h - dy); n.y = g.y + g.h - n.h; }
  }
  geo[id] = clampGeo(n, id); place(id); syncHandles();
});
const endDrag = () => { if (!drag) return; $(drag.id).classList.remove("moving"); persist(drag.id); drag = null; };
window.addEventListener("pointerup", endDrag); window.addEventListener("pointercancel", endDrag);

/* barre de titre = premier enfant (drawers) ou .sh (scalp) */
document.addEventListener("pointerdown", e => {
  const w = e.target.closest(".drawer, #scalp"); if (!w) return;
  front(w.id);
  const bar = w.id === "scalp" ? e.target.closest("#scalp .sh") : (e.target.closest(".drawer > *") === w.firstElementChild ? w.firstElementChild : null);
  if (!bar || e.target.closest("button, input, select, textarea, a, label")) return;
  startDrag(w.id, e, "move");
}, true);
document.addEventListener("dblclick", e => {
  const w = e.target.closest(".drawer"); if (!w || e.target.closest("button, input, select, textarea")) return;
  if (e.target.closest(".drawer > *") !== w.firstElementChild) return;
  w.classList.toggle("min"); syncHandles();
});
window.addEventListener("resize", () => { for (const id of WINS) if (geo[id] && $(id)._placed) { place(id); } syncHandles(); });
setInterval(() => {
  for (const id of WINS) { const w = $(id); if (isOpen(id) && !w._placed) { place(id); front(id); } }
  if (!drag) syncHandles();
}, 120);
for (const id of WINS) { const w = $(id); w.title = w.title; }
// le panneau Scalp : mise en place immédiate quand il s'affiche
if ($("scalp")) $("scalp").style.position = "fixed";

/* ---------- saisie clavier de l'intervalle (comme TradingView) ---------- */
const UNIT = {s:1, m:60, h:3600, d:86400, w:604800};
function tfParse(raw) {
  const s = raw.trim().toLowerCase(); if (!s) return {err:""};
  const m = /^(\d*)([smhdw]?)$/.exec(s); if (!m) return {err:"Format inconnu"};
  const n = m[1] === "" ? 1 : parseInt(m[1], 10), u = m[2] || "m";
  if (!n) return {err:"Format inconnu"};
  const sec = n * UNIT[u], tf = TFS.find(t => SECONDS[t] === sec);
  return tf ? {tf} : {err:"Intervalle indisponible (" + TFS.join(" ") + ")"};
}
let tfBuf = "", tfTimer = 0;
const tfBox = document.createElement("div"); tfBox.id = "tfBox"; document.body.append(tfBox);
function tfShow() {
  const p = tfParse(tfBuf);
  tfBox.replaceChildren();
  const a = el("div", "Intervalle"), b = el("div", tfBuf || "…", "tfv"), c = el("div", p.tf ? "→ " + p.tf + "   (Entrée)" : (p.err || "Entrée pour valider · Échap annuler"), p.err ? "tfe" : "tfh");
  tfBox.append(a, b, c); tfBox.style.display = "block";
  clearTimeout(tfTimer); tfTimer = setTimeout(tfClose, 6000);
}
function tfClose() { tfBuf = ""; tfBox.style.display = "none"; clearTimeout(tfTimer); }
function tfApply() {
  const p = tfParse(tfBuf);
  if (p.tf) { const tf = p.tf; tfClose(); if (tf !== state.tf) { state.tf = tf; save("tf", tf); resetDrawing(); renderTimeframes(); reload(); } }
  else tfShow();
}
document.addEventListener("keydown", e => {
  const t = e.target.tagName;
  if (t === "INPUT" || t === "SELECT" || t === "TEXTAREA" || e.ctrlKey || e.metaKey || e.altKey) return;
  const open = tfBox.style.display === "block", k = e.key;
  const stop = () => { e.preventDefault(); e.stopImmediatePropagation(); };
  if (open) {
    if (k === "Enter") { stop(); tfApply(); }
    else if (k === "Escape") { stop(); tfClose(); }
    else if (k === "Backspace") { stop(); tfBuf = tfBuf.slice(0, -1); tfBuf ? tfShow() : tfClose(); }
    else if (/^[0-9]$/.test(k) || /^[smhdwSMHDW]$/.test(k)) { stop(); tfBuf += k.length === 1 && /[smhdw]/i.test(k) ? k.toLowerCase() : k; if (tfBuf.length > 8) tfBuf = tfBuf.slice(0, 8); tfShow(); }
    else if (k.length === 1) { stop(); }
    return;
  }
  if (/^[0-9]$/.test(k)) { stop(); tfBuf = k; tfShow(); }
  else if (e.shiftKey && /^[dwhDWH]$/.test(k)) { stop(); tfBuf = k.toLowerCase(); tfShow(); }
}, true);

/* ---------- journal de trading ---------- */
const jr = {acc:load("jracc", ""), accounts:[], entries:[], per:load("jrper", "30"), sym:"", open:"", err:"", form:"", busy:false};
const J = id => $(id);
const MOODS = ["", "Calme", "Confiant", "Hésitant", "Stressé", "FOMO", "Revanche", "Impatient", "Fatigué"];
const fmt = v => (v >= 0 ? "+" : "") + money(v);
const jt = e => e.t_close || e.t || 0;
const dstr = t => t ? new Date(t * 1000).toLocaleString("fr-FR", {day:"2-digit", month:"2-digit", hour:"2-digit", minute:"2-digit"}) : "";
function jrSince() {
  if (jr.per === "all") return 0;
  if (jr.per === "today") { const d = new Date(); d.setHours(0, 0, 0, 0); return d.getTime() / 1000; }
  return Date.now() / 1000 - parseInt(jr.per, 10) * 86400;
}
function jrRows() {
  const since = jrSince(), q = jr.sym.trim().toLowerCase();
  return jr.entries.filter(e => jt(e) >= since && (!q || (e.symbol || "").toLowerCase().includes(q) || (e.tags || []).some(t => t.toLowerCase().includes(q)) || (e.setup || "").toLowerCase().includes(q)));
}
function jrStats(tr) {
  const asc = [...tr].sort((a, b) => jt(a) - jt(b)); let eq = 0, peak = 0, dd = 0;
  const wins = asc.filter(t => t.pnl > 0), loss = asc.filter(t => t.pnl < 0), gw = wins.reduce((s, t) => s + t.pnl, 0), gl = -loss.reduce((s, t) => s + t.pnl, 0);
  const curve = [0]; for (const t of asc) { eq += t.pnl; curve.push(eq); peak = Math.max(peak, eq); dd = Math.max(dd, peak - eq); }
  const rs = asc.filter(t => typeof t.r === "number" && isFinite(t.r));
  return {n:asc.length, wr:asc.length ? wins.length / asc.length : 0, net:eq, pf:gl ? gw / gl : (gw ? Infinity : 0), aw:wins.length ? gw / wins.length : 0, al:loss.length ? -gl / loss.length : 0,
    ex:asc.length ? eq / asc.length : 0, best:asc.length ? Math.max(...asc.map(t => t.pnl)) : 0, worst:asc.length ? Math.min(...asc.map(t => t.pnl)) : 0, dd, ar:rs.length ? rs.reduce((s, t) => s + t.r, 0) / rs.length : null, curve};
}
function jrEditing() { const a = document.activeElement; return a && J("journal").contains(a) && /INPUT|TEXTAREA|SELECT/.test(a.tagName) && a.id !== "jrSym"; }
async function jrLoad(force) {
  if (!J("journal").classList.contains("open") || jr.busy) return;
  if (!force && jrEditing()) return;
  jr.busy = true;
  try {
    const j = await fetchJson("/api/journal" + (jr.acc ? "?" + new URLSearchParams({account:jr.acc}) : ""));
    jr.acc = j.account; save("jracc", jr.acc); jr.accounts = j.accounts; jr.entries = j.entries; jr.err = j.sync_error || "";
  } catch (e) { jr.err = e.message; }
  jr.busy = false; if (force || !jrEditing()) jrRender();
}
async function jrPost(path, body) {
  try { const r = await postJson("/api/journal/" + path, {account:jr.acc, ...body}); return r; }
  catch (e) { toast(e.message); return null; }
}
function jrChips(box, items) { for (const [k, v, c] of items) { const d = el("div", null, "jk"); d.append(el("span", k), el("b", v, c)); box.append(d); } }
function jrRender() {
  const sel = J("jrAcc"); sel.replaceChildren();
  for (const a of jr.accounts) { const o = el("option", a.label + (a.count ? ` · ${a.count}` : "")); o.value = a.key; sel.append(o); }
  sel.value = jr.acc; J("jrPer").value = jr.per;
  const acc = jr.accounts.find(a => a.key === jr.acc);
  const msgs = [];
  if (!jr.accounts.length) msgs.push("Aucun compte : crée un compte démo (« Bot / Démo ») ou connecte MetaTrader 5 / Binance (« Comptes »).");
  if (acc && acc.kind === "binance") msgs.push("Binance : journal manuel (les achats / ventes spot n'ont pas de gain calculable). Ajoute tes trades avec « + Trade ».");
  if (acc && acc.kind === "mt5") msgs.push("MetaTrader 5 : les trades clôturés des 90 derniers jours s'ajoutent tout seuls.");
  if (jr.err) msgs.push("⚠ " + jr.err);
  J("jrErr").replaceChildren(...msgs.map(m => el("div", m)));
  const rows = jrRows(), tr = rows.filter(e => e.kind === "trade"), S = jrStats(tr);
  const st = J("jrStats"); st.replaceChildren();
  jrChips(st, [["Trades", String(S.n)], ["Réussite", S.n ? (S.wr * 100).toFixed(0) + " %" : "–"], ["Net", S.n ? fmt(S.net) + " $" : "–", S.net >= 0 ? "up" : "down"],
    ["Profit factor", S.n ? (isFinite(S.pf) ? S.pf.toFixed(2) : "∞") : "–"], ["Gain moyen", S.n ? fmt(S.aw) : "–", "up"], ["Perte moyenne", S.n ? fmt(S.al) : "–", "down"],
    ["Espérance", S.n ? fmt(S.ex) : "–", S.ex >= 0 ? "up" : "down"], ["Meilleur", S.n ? fmt(S.best) : "–", "up"], ["Pire", S.n ? fmt(S.worst) : "–", "down"],
    ["Drawdown max", S.n ? "-" + money(S.dd) : "–", "down"], ["R moyen", S.ar == null ? "–" : S.ar.toFixed(2) + " R"]]);
  const svg = J("jrEq"); svg.replaceChildren();
  if (S.curve.length > 1) {
    const W = 400, H = 70, min = Math.min(...S.curve), max = Math.max(...S.curve), span = (max - min) || 1, P = i => `${(i / (S.curve.length - 1) * W).toFixed(1)},${(H - 4 - (S.curve[i] - min) / span * (H - 8)).toFixed(1)}`;
    const pts = S.curve.map((_, i) => P(i)).join(" "), y0 = (H - 4 - (0 - min) / span * (H - 8)).toFixed(1), col = S.net >= 0 ? "var(--up)" : "var(--down)";
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("preserveAspectRatio", "none");
    svg.innerHTML = `<line x1="0" x2="${W}" y1="${y0}" y2="${y0}" stroke="var(--line)" stroke-dasharray="3 3"/><polyline points="${pts}" fill="none" stroke="${col}" stroke-width="1.6" vector-effect="non-scaling-stroke"/>`;
    svg.style.display = "block";
  } else svg.style.display = "none";
  jrList(rows);
}
function jrList(rows) {
  const box = J("jrList"); box.replaceChildren();
  if (!rows.length) { box.append(el("small", "Aucune entrée sur cette période. Les trades clôturés du compte arrivent ici automatiquement.")); return; }
  for (const e of rows) {
    const card = el("div", null, "je" + (jr.open === e.id ? " open" : ""));
    const head = el("div", null, "jh");
    if (e.kind === "trade") {
      head.append(el("span", dstr(jt(e)), "jd"), el("b", (e.symbol || "").replace(/^MT5:/, "")), el("span", e.side === "buy" ? "ACHAT" : "VENTE", "jsd " + (e.side === "buy" ? "up" : "down")),
        el("span", (e.volume || 0) + " lot"), el("b", fmt(e.pnl) + " $", e.pnl >= 0 ? "up" : "down"), el("span", typeof e.r === "number" ? e.r.toFixed(2) + " R" : "", "jd"));
    } else head.append(el("span", dstr(e.t), "jd"), el("b", "📝 " + (e.title || "Note")));
    const star = "★".repeat(e.rating || 0); if (star) head.append(el("span", star, "jstar"));
    head.onclick = () => { jr.open = jr.open === e.id ? "" : e.id; jrList(rows); };
    card.append(head);
    const sub = [e.setup, e.emotion, e.followed === "yes" ? "plan ✓" : e.followed === "no" ? "plan ✗" : "", ...(e.tags || []).map(t => "#" + t)].filter(Boolean).join(" · ");
    if (sub) card.append(el("div", sub, "jsub"));
    if (jr.open === e.id) card.append(jrEditor(e, rows));
    box.append(card);
  }
}
function jrEditor(e, rows) {
  const box = el("div", null, "jed"), patch = async (p) => { Object.assign(e, p); await jrPost("update", {id:e.id, ...p}); };
  const row = (name, node) => { const r = el("label", null, "jf"); r.append(el("span", name), node); return r; };
  const text = (key, ph) => { const i = el("input"); i.value = e[key] || ""; i.placeholder = ph || ""; i.onchange = () => patch({[key]:i.value}); return i; };
  const info = [];
  if (e.kind === "trade") {
    info.push(`Entrée ${e.open ?? "–"} → sortie ${e.close ?? "–"}`); if (e.sl) info.push("SL " + e.sl); if (e.tp) info.push("TP " + e.tp);
    if (e.reason) info.push(e.reason); if (e.bot) info.push("bot"); if (e.t_open) info.push("ouvert " + dstr(e.t_open));
    box.append(el("small", info.join(" · ")));
  }
  box.append(row("Titre", text("title", "ex. cassure du range Londres")), row("Setup", text("setup", "ex. sweep + retour")));
  const mood = el("select"); for (const m of MOODS) { const o = el("option", m || "—"); o.value = m; mood.append(o); } mood.value = e.emotion || ""; mood.onchange = () => patch({emotion:mood.value});
  const fol = el("select"); for (const [v, t] of [["", "—"], ["yes", "Plan respecté"], ["no", "Plan non respecté"]]) { const o = el("option", t); o.value = v; fol.append(o); } fol.value = e.followed || ""; fol.onchange = () => patch({followed:fol.value});
  const stars = el("div", null, "jstars");
  const paint = () => { stars.replaceChildren(); for (let n = 1; n <= 5; n++) { const b = el("button", n <= (e.rating || 0) ? "★" : "☆"); b.onclick = async () => { await patch({rating:(e.rating === n ? 0 : n)}); paint(); }; stars.append(b); } };
  paint();
  const tags = el("input"); tags.value = (e.tags || []).join(", "); tags.placeholder = "tendance, news, A+"; tags.onchange = () => patch({tags:tags.value});
  const notes = el("textarea"); notes.value = e.notes || ""; notes.rows = 4; notes.placeholder = "Ce que tu as vu, ce que tu referais…"; notes.onchange = () => patch({notes:notes.value});
  box.append(row("Émotion", mood), row("Plan", fol), row("Note", stars), row("Étiquettes", tags), notes);
  const del = el("button", "Supprimer cette entrée"); del.onclick = async () => { if (!confirm("Supprimer cette entrée du journal ?")) return; if (await jrPost("delete", {id:e.id})) { jr.entries = jr.entries.filter(x => x.id !== e.id); jr.open = ""; jrRender(); } };
  box.append(del); return box;
}
function jrForm(kind) {
  const f = J("jrForm"); f.replaceChildren(); jr.form = kind; if (!kind) { f.style.display = "none"; return; }
  f.style.display = "block";
  const mk = (ph, w) => { const i = el("input"); i.placeholder = ph; if (w) i.style.width = w; return i; };
  const sym = mk("Symbole", "90px"), vol = mk("Lots", "60px"), op = mk("Entrée", "80px"), cl = mk("Sortie", "80px"), pnl = mk("P/L $", "80px"), title = mk("Titre", "100%");
  const side = el("select"); for (const [v, t] of [["buy", "Achat"], ["sell", "Vente"]]) { const o = el("option", t); o.value = v; side.append(o); }
  const ok = el("button", "Ajouter"), no = el("button", "Annuler"); no.onclick = () => jrForm("");
  const line = el("div", null, "jfl");
  if (kind === "trade") line.append(sym, side, vol, op, cl, pnl); else line.append(title);
  ok.onclick = async () => {
    const body = kind === "trade" ? {kind:"trade", symbol:sym.value, side:side.value, volume:vol.value, open:op.value, close:cl.value, pnl:pnl.value} : {kind:"note", title:title.value || "Note"};
    const r = await jrPost("add", body); if (r) { jrForm(""); jr.open = r.id; await jrLoad(true); }
  };
  f.append(line, ok, no);
}
function jrCsv() {
  const safe = v => { if (typeof v === "number") return String(v); let s = v == null ? "" : String(v); if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; return '"' + s.replace(/"/g, '""') + '"'; };
  const head = ["date", "symbole", "sens", "lots", "entree", "sortie", "pl", "r", "raison", "setup", "emotion", "plan", "etoiles", "tags", "titre", "notes"];
  const lines = [head.join(";")];
  for (const e of jrRows()) lines.push([e.kind === "trade" ? new Date(jt(e) * 1000).toISOString() : new Date((e.t || 0) * 1000).toISOString(), e.symbol, e.side, e.volume, e.open, e.close, e.pnl, typeof e.r === "number" ? e.r.toFixed(3) : "", e.reason, e.setup, e.emotion, e.followed, e.rating, (e.tags || []).join(" "), e.title, e.notes].map(safe).join(";"));
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["\ufeff" + lines.join("\n")], {type:"text/csv;charset=utf-8"}));
  a.download = "journal-" + (jr.acc || "compte").replace(/[^A-Za-z0-9_.-]/g, "_") + ".csv"; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
J("jrBtn").onclick = () => { toggleWin("journal"); jrLoad(true); };
J("jrClose").onclick = () => closeWin("journal");
J("jrAcc").onchange = () => { jr.acc = J("jrAcc").value; save("jracc", jr.acc); jr.open = ""; jrLoad(true); };
J("jrPer").onchange = () => { jr.per = J("jrPer").value; save("jrper", jr.per); jrRender(); };
J("jrSym").oninput = () => { jr.sym = J("jrSym").value; jrRender(); };
J("jrNote").onclick = () => jrForm(jr.form === "note" ? "" : "note");
J("jrTrade").onclick = () => jrForm(jr.form === "trade" ? "" : "trade");
J("jrCsv").onclick = jrCsv;
J("jrClear").onclick = async () => { if (!jr.acc || !confirm("Effacer tout le journal de ce compte ? Les trades déjà clôturés d'un compte démo ou MT5 pourront revenir à la prochaine synchronisation.")) return; if (await jrPost("clear", {})) { jr.open = ""; jrLoad(true); } };
setInterval(() => jrLoad(false), 10000);
window.jrDebug = {jr, jrLoad};
})();

if (!window.LightweightCharts) showMessage("Impossible de charger la librairie de graphiques : vérifie ta connexion internet puis recharge la page.");
else {
  applyTheme(); renderTimeframes(); renderIndicatorMenu(); renderSettings(); renderAlerts(); renderWatch(); renderAccounts(); renderTotalsPanel();
  refreshAccounts().finally(() => {
    if (state.symbol.startsWith("MT5:") && !mt5Info.connected) state.symbol = FIRST[0];
    reload(); if (!CELL) refreshQuotes(); accountsLoop();
  });
  renderOverlay();
}
</script>
</body>
</html>
"""

# --------------------------------------------------------------------------- compte démo (virtuel) et bot scalper
DATA_DIR = os.environ.get("CHAKROUNVIEW_DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
os.makedirs(DATA_DIR, exist_ok=True)
DEMO_FILE = os.path.join(DATA_DIR, "chakrounview_demo.json")
LEVERAGES = (1, 5, 10, 20, 30, 50, 100, 200, 500)


def pair_of(symbol):
    name = (symbol[4:] if symbol.startswith("MT5:") else symbol).replace("=X", "").upper()
    m = re.match(r"([A-Z]{3})([A-Z]{3})", name)
    return (m.group(1), m.group(2), name) if m and m.group(1) in (CURRENCIES | {"XAU", "XAG"}) and m.group(2) in CURRENCIES else None


def contract_size(symbol):
    pair = pair_of(symbol)
    if not pair:
        return 1.0
    return {"XAU": 100.0, "XAG": 5000.0}.get(pair[0], 100000.0)


def spread_of(symbol):
    """Spread relatif simulé (le terminal n'a pas le vrai spread des comptes démo virtuels)."""
    pair = pair_of(symbol)
    if is_crypto(symbol.replace("MT5:", "")):
        return 2e-5
    if pair and pair[0] in ("XAU", "XAG"):
        return 6e-5
    return 5e-5 if pair else 1e-4


def swiss_mid(base, quote):
    def load():
        r = http.get(LiveForex.URL.format(base, quote), timeout=5)
        r.raise_for_status()
        e = r.json()[0]
        pr = e["spreadProfilePrices"][0]
        return (float(pr["bid"]) + float(pr["ask"])) / 2 if time.time() - e["ts"] / 1000 < 120 else None
    return cached(("sq", base, quote), 1.0, load)


def paper_price(symbol):
    """(prix milieu, temps réel ?). Le forex sans MT5 passe par les cours publics Swissquote."""
    source = source_of(symbol)
    if source == "yahoo" and re.fullmatch(r"[A-Z]{6}=X", symbol):
        try:
            v = swiss_mid(symbol[:3], symbol[3:6])
            if v:
                return v, True
        except Exception:
            pass
    q = one_quote(symbol)
    if not q or q.get("price") is None:
        raise ConnectionError("Prix indisponible pour " + short_name(symbol))
    return float(q["price"]), source in ("binance", "okx", "mt5") and not q.get("stale")


def short_name(symbol):
    return symbol.replace("MT5:", "").replace("=X", "")


def px(symbol):
    mid, rt = paper_price(symbol)
    half = mid * spread_of(symbol) / 2
    return {"mid": mid, "bid": mid - half, "ask": mid + half, "rt": rt}


def usd_per_quote(symbol):
    """Valeur en dollars d'une unité de la devise de cotation (pour convertir le gain en USD)."""
    pair = pair_of(symbol)
    if pair:
        quote = pair[1]
    else:
        m = re.search(r"(USDT|USDC|FDUSD|EUR|BTC)$", symbol)
        quote = m.group(1) if m else "USD"
        if quote in ("USDT", "USDC", "FDUSD"):
            return 1.0
        if quote == "BTC":
            return paper_price("BTCUSDT")[0]
    if quote == "USD":
        return 1.0
    if quote in ("EUR", "GBP", "AUD", "NZD"):
        return paper_price(quote + "USD=X")[0]
    return 1.0 / paper_price("USD" + quote + "=X")[0]


def pnl_usd(symbol, side, volume, entry, exit_, conv):
    direction = 1 if side == "buy" else -1
    return (exit_ - entry) * direction * volume * contract_size(symbol) * conv


JOURNAL_FILE = os.path.join(DATA_DIR, "chakrounview_journal.json")


class Journal:
    """Journal de trading : un journal par compte (démo D1, MT5 12345, Binance…), enregistré dans un fichier local.
    Les trades clôturés y entrent tout seuls (démo, MT5) ; les notes, étiquettes et émotions sont à toi."""
    MAXLEN = {"title": 120, "setup": 60, "emotion": 30, "notes": 4000, "symbol": 30}

    def __init__(self, path=JOURNAL_FILE):
        self.path, self.lock, self.accounts = path, threading.RLock(), {}
        try:
            with open(path, encoding="utf-8") as f:
                self.accounts = json.load(f).get("accounts", {})
        except Exception:
            pass

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"accounts": self.accounts}, f)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def _acc(self, key, label=None):
        a = self.accounts.setdefault(key, {"label": label or key, "entries": {}})
        if label:
            a["label"] = label
        return a

    def add_trade(self, key, trade, label=None, save=True):
        with self.lock:
            a = self._acc(key, label)
            eid = f"{key}:{trade['ticket']}"
            if eid in a["entries"]:
                return False
            a["entries"][eid] = {"id": eid, "kind": "trade", **trade, "title": "", "setup": "", "emotion": "", "followed": "",
                                 "rating": 0, "tags": [], "notes": ""}
            if save:
                self.save()
            return True

    def merge(self, key, trades, label=None):
        with self.lock:
            added = sum(self.add_trade(key, t, label, save=False) for t in trades)
            if label:
                self._acc(key, label)
            if added:
                self.save()
            return added

    @staticmethod
    def _clean(data):
        out = {}
        for k, n in Journal.MAXLEN.items():
            if k in data:
                out[k] = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(data[k] or ""))[:n].strip() if k != "notes" else re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(data[k] or ""))[:n]
        if "followed" in data:
            out["followed"] = data["followed"] if data["followed"] in ("", "yes", "no") else ""
        if "rating" in data:
            try:
                out["rating"] = min(max(int(data["rating"]), 0), 5)
            except (TypeError, ValueError):
                out["rating"] = 0
        if "tags" in data:
            raw = data["tags"] if isinstance(data["tags"], list) else str(data["tags"] or "").split(",")
            out["tags"] = [t for t in dict.fromkeys(re.sub(r"\s+", " ", str(t)).strip()[:24] for t in raw) if t][:10]
        return out

    def entries(self, key):
        with self.lock:
            rows = [dict(e) for e in self.accounts.get(key, {}).get("entries", {}).values()]
        rows.sort(key=lambda e: e.get("t_close") or e.get("t") or 0, reverse=True)
        return rows

    def add_manual(self, key, data, label=None):
        def num(v, positive=False):
            try:
                x = float(v)
            except (TypeError, ValueError):
                return None
            return x if math.isfinite(x) and (x > 0 or not positive) else None
        now = int(time.time())
        eid = f"n{int(time.time() * 1000)}{os.urandom(2).hex()}"
        entry = {"id": eid, "kind": "note", "t": int(num(data.get("t")) or now), "setup": "", "emotion": "", "followed": "", "rating": 0,
                 "tags": [], "notes": "", "title": ""}
        if data.get("kind") == "trade":
            pnl = num(data.get("pnl"))
            if pnl is None:
                raise TradeError("Gain ou perte invalide.")
            side = data.get("side") if data.get("side") in ("buy", "sell") else "buy"
            entry.update(kind="trade", ticket=eid, symbol=str(data.get("symbol") or "")[:30], side=side, volume=num(data.get("volume"), True) or 0,
                         open=num(data.get("open"), True), close=num(data.get("close"), True), pnl=pnl, reason="manuel", source="manuel",
                         t_open=int(num(data.get("t_open")) or entry["t"]), t_close=entry["t"], bot=False)
        entry.update(self._clean(data))
        with self.lock:
            self._acc(key, label)["entries"][eid] = entry
            self.save()
        return eid

    def update(self, key, eid, data):
        with self.lock:
            e = self.accounts.get(key, {}).get("entries", {}).get(eid)
            if not e:
                raise TradeError("Entrée introuvable.")
            e.update(self._clean(data))
            self.save()

    def delete(self, key, eid):
        with self.lock:
            if self.accounts.get(key, {}).get("entries", {}).pop(eid, None) is None:
                raise TradeError("Entrée introuvable.")
            self.save()

    def clear(self, key):
        with self.lock:
            if key in self.accounts:
                self.accounts[key]["entries"] = {}
                self.save()

    def stored(self):
        with self.lock:
            return [(k, a.get("label", k), len(a.get("entries", {}))) for k, a in self.accounts.items()]


journal = Journal()


class PaperBroker:
    """Comptes démo virtuels : ordres aux vrais prix du marché, spread simulé, SL / TP, marge. Rien ne part chez un broker."""

    def __init__(self, path=DEMO_FILE):
        self.path, self.lock, self.accounts = path, threading.RLock(), {}
        try:
            with open(path, encoding="utf-8") as f:
                self.accounts = json.load(f).get("accounts", {})
        except Exception:
            pass

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"accounts": self.accounts}, f)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def create(self, name, balance, leverage):
        name = re.sub(r"\s+", " ", str(name or "")).strip()[:30] or "Compte démo"
        if not (math.isfinite(balance) and 100 <= balance <= 10_000_000):
            raise TradeError("Solde de départ : entre 100 et 10 000 000.")
        if leverage not in LEVERAGES:
            raise TradeError("Levier invalide.")
        with self.lock:
            n = 1
            while f"D{n}" in self.accounts:
                n += 1
            acc = {"id": f"D{n}", "name": name, "start": balance, "balance": balance, "leverage": leverage,
                   "created": int(time.time()), "positions": [], "history": [], "next": 1}
            self.accounts[acc["id"]] = acc
            self.save()
            return acc["id"]

    def get(self, acc_id):
        acc = self.accounts.get(acc_id)
        if not acc:
            raise TradeError("Compte démo introuvable : crée-en un.")
        return acc

    def delete(self, acc_id):
        with self.lock:
            self.get(acc_id)
            del self.accounts[acc_id]
            self.save()

    def reset(self, acc_id):
        with self.lock:
            acc = self.get(acc_id)
            acc.update(balance=acc["start"], positions=[], history=[], next=1)
            self.save()

    def _quotes(self, symbols):
        out = {}
        for sym in set(symbols):
            try:
                out[sym] = {**px(sym), "conv": usd_per_quote(sym)}
            except Exception as e:
                out[sym] = {"error": str(e)}
        return out

    def view(self, acc_id):
        with self.lock:
            acc = json.loads(json.dumps(self.get(acc_id)))
        quotes = self._quotes([p["symbol"] for p in acc["positions"]] + [o["symbol"] for o in acc.get("orders", [])])
        acc.setdefault("orders", [])
        floating = margin = 0.0
        for p in acc["positions"]:
            q = quotes[p["symbol"]]
            if "error" in q:
                p.update(pnl=None, price=None, error=q["error"])
                margin += p["margin"]
                continue
            price = q["bid"] if p["side"] == "buy" else q["ask"]
            p.update(price=price, pnl=pnl_usd(p["symbol"], p["side"], p["volume"], p["open"], price, q["conv"]), rt=q["rt"],
                     cs=contract_size(p["symbol"]), conv=q["conv"])
            floating += p["pnl"]
            margin += p["margin"]
        equity = acc["balance"] + floating
        acc.update(floating=floating, equity=equity, margin=margin, free=equity - margin)
        return acc

    def _note(self, acc, text):
        """Petit journal des événements automatiques (SL / TP touché, ordre en attente exécuté), lu par l'interface."""
        acc["nn"] = acc.get("nn", 0) + 1
        notes = acc.setdefault("notes", [])
        notes.append({"n": acc["nn"], "t": int(time.time()), "text": text})
        del notes[:-30]

    def order(self, acc_id, symbol, side, volume, sl=None, tp=None, sl_dist=None, tp_dist=None, bot=False, risk=None, fill=None):
        if side not in ("buy", "sell"):
            raise TradeError("Sens invalide.")
        volume = round(float(volume), 2)
        if not (math.isfinite(volume) and 0.01 <= volume <= 1000):
            raise TradeError("Volume : entre 0,01 et 1000 lots.")
        q = {**px(symbol), "conv": usd_per_quote(symbol)}
        fill = fill or (q["ask"] if side == "buy" else q["bid"])
        if sl_dist:
            sl = fill - sl_dist if side == "buy" else fill + sl_dist
        if tp_dist:
            tp = fill + tp_dist if side == "buy" else fill - tp_dist
        if sl is not None and not (sl < fill if side == "buy" else sl > fill):
            raise TradeError(f"Stop loss du mauvais côté du prix ({fill:.5g}).")
        if tp is not None and not (tp > fill if side == "buy" else tp < fill):
            raise TradeError(f"Take profit du mauvais côté du prix ({fill:.5g}).")
        with self.lock:
            acc = self.get(acc_id)
        view = self.view(acc_id)
        margin = volume * contract_size(symbol) * fill * q["conv"] / acc["leverage"]
        if margin > view["free"]:
            raise TradeError(f"Marge insuffisante : il faut {margin:,.2f} $, libre {view['free']:,.2f} $.".replace(",", " "))
        with self.lock:
            acc = self.get(acc_id)
            pos = {"ticket": acc["next"], "symbol": symbol, "side": side, "volume": volume, "open": fill, "sl": sl, "tp": tp,
                   "t": int(time.time()), "margin": margin, "bot": bot, "r": sl_dist or (abs(fill - sl) if sl else None),
                   "be": False, "risk": risk}
            acc["next"] += 1
            acc["positions"].append(pos)
            self.save()
        return pos

    def _close(self, acc, pos, price, conv, reason):
        pnl = pnl_usd(pos["symbol"], pos["side"], pos["volume"], pos["open"], price, conv)
        acc["balance"] += pnl
        acc["positions"].remove(pos)
        acc["history"].append({"ticket": pos["ticket"], "symbol": pos["symbol"], "side": pos["side"], "volume": pos["volume"],
                               "open": pos["open"], "close": price, "pnl": pnl, "reason": reason, "t_open": pos["t"],
                               "t_close": int(time.time()), "bot": pos["bot"], "risk": pos.get("risk")})
        del acc["history"][:-300]
        try:
            risk = (pos.get("r") or 0) * pos["volume"] * contract_size(pos["symbol"]) * conv
            journal.add_trade("demo:" + acc["id"], {
                "ticket": pos["ticket"], "symbol": pos["symbol"], "side": pos["side"], "volume": pos["volume"], "open": pos["open"],
                "close": price, "pnl": pnl, "reason": reason, "t_open": pos["t"], "t_close": int(time.time()), "bot": bool(pos["bot"]),
                "sl": pos["sl"], "tp": pos["tp"], "r": (pnl / risk) if risk > 0 else None, "source": "demo"},
                label=f"Démo · {acc['name']} ({acc['id']})")
        except Exception:
            pass
        if reason != "manuel":
            self._note(acc, f"{short_name(pos['symbol'])} #{pos['ticket']} fermée ({reason}) : {pnl:+.2f} $")
        return pnl

    def close(self, acc_id, ticket, reason="manuel"):
        with self.lock:
            pos = next((p for p in self.get(acc_id)["positions"] if p["ticket"] == ticket), None)
        if not pos:
            raise TradeError("Position introuvable.")
        q = {**px(pos["symbol"]), "conv": usd_per_quote(pos["symbol"])}
        with self.lock:
            acc = self.get(acc_id)
            if pos not in acc["positions"]:
                raise TradeError("Position déjà fermée.")
            pnl = self._close(acc, pos, q["bid"] if pos["side"] == "buy" else q["ask"], q["conv"], reason)
            self.save()
        return pnl

    def modify(self, acc_id, ticket, sl, tp):
        with self.lock:
            pos = next((p for p in self.get(acc_id)["positions"] if p["ticket"] == ticket), None)
        if not pos:
            raise TradeError("Position introuvable.")
        q = px(pos["symbol"])
        cur = q["bid"] if pos["side"] == "buy" else q["ask"]
        if sl is not None and not (sl < cur if pos["side"] == "buy" else sl > cur):
            raise TradeError(f"Stop loss du mauvais côté du prix actuel ({cur:.5g}).")
        if tp is not None and not (tp > cur if pos["side"] == "buy" else tp < cur):
            raise TradeError(f"Take profit du mauvais côté du prix actuel ({cur:.5g}).")
        with self.lock:
            pos["sl"], pos["tp"] = sl, tp
            self.save()

    # ----- ordres en attente (limite / stop) et gestion rapide pour le scalping
    @staticmethod
    def _levels(side, price, sl, tp):
        if sl is not None and not (sl < price if side == "buy" else sl > price):
            raise TradeError("Stop loss du mauvais côté du prix de l'ordre.")
        if tp is not None and not (tp > price if side == "buy" else tp < price):
            raise TradeError("Take profit du mauvais côté du prix de l'ordre.")

    @staticmethod
    def _kind(side, price, q):
        ref = q["ask"] if side == "buy" else q["bid"]
        if abs(price - ref) / ref < 2e-6:
            raise TradeError("Prix trop proche du marché : passe plutôt un ordre au marché.")
        if side == "buy":
            return "limit" if price < ref else "stop"
        return "limit" if price > ref else "stop"

    def pending(self, acc_id, symbol, side, price, volume, sl=None, tp=None):
        if side not in ("buy", "sell"):
            raise TradeError("Sens invalide.")
        volume = round(float(volume), 2)
        if not (math.isfinite(volume) and 0.01 <= volume <= 1000):
            raise TradeError("Volume : entre 0,01 et 1000 lots.")
        if not (price and math.isfinite(price) and price > 0):
            raise TradeError("Prix invalide.")
        self._levels(side, price, sl, tp)
        kind = self._kind(side, price, px(symbol))
        with self.lock:
            acc = self.get(acc_id)
            orders = acc.setdefault("orders", [])
            if len(orders) >= 50:
                raise TradeError("50 ordres en attente maximum.")
            o = {"ticket": acc["next"], "symbol": symbol, "side": side, "kind": kind, "price": price, "volume": volume,
                 "sl": sl, "tp": tp, "t": int(time.time())}
            acc["next"] += 1
            orders.append(o)
            self.save()
        return o

    def _order(self, acc_id, ticket):
        acc = self.get(acc_id)
        o = next((x for x in acc.setdefault("orders", []) if x["ticket"] == ticket), None)
        if not o:
            raise TradeError("Ordre introuvable (déjà exécuté ou annulé).")
        return acc, o

    def move_order(self, acc_id, ticket, price, sl, tp):
        with self.lock:
            acc, o = self._order(acc_id, ticket)
            side, symbol = o["side"], o["symbol"]
        if not (price and math.isfinite(price) and price > 0):
            raise TradeError("Prix invalide.")
        self._levels(side, price, sl, tp)
        kind = self._kind(side, price, px(symbol))
        with self.lock:
            acc, o = self._order(acc_id, ticket)
            o.update(price=price, kind=kind, sl=sl, tp=tp)
            self.save()

    def cancel_order(self, acc_id, ticket):
        with self.lock:
            acc, o = self._order(acc_id, ticket)
            acc["orders"].remove(o)
            self.save()

    def close_all(self, acc_id, symbol=None):
        with self.lock:
            acc = self.get(acc_id)
            tickets = [p["ticket"] for p in acc["positions"] if symbol in (None, p["symbol"])]
            canceled = [o for o in acc.setdefault("orders", []) if symbol in (None, o["symbol"])]
            for o in canceled:
                acc["orders"].remove(o)
            self.save()
        total = 0.0
        for t in tickets:
            total += self.close(acc_id, t)
        return total, len(tickets), len(canceled)

    def evaluate(self):
        """Ferme les positions dont le SL ou le TP est touché (au niveau exact, sans glissement) et exécute les ordres en attente."""
        with self.lock:
            todo = [(a["id"], p["symbol"]) for a in self.accounts.values() for p in a["positions"]]
            todo += [(a["id"], o["symbol"]) for a in self.accounts.values() for o in a.get("orders", [])]
        if not todo:
            return
        quotes = self._quotes(sym for _, sym in todo)
        fills = []
        with self.lock:
            changed = False
            for acc in self.accounts.values():
                for o in list(acc.get("orders", [])):
                    q = quotes.get(o["symbol"])
                    if not q or "error" in q:
                        continue
                    ask, bid, limit = q["ask"], q["bid"], o["kind"] == "limit"
                    if o["side"] == "buy":
                        hit, fill = (ask <= o["price"], min(o["price"], ask)) if limit else (ask >= o["price"], ask)
                    else:
                        hit, fill = (bid >= o["price"], max(o["price"], bid)) if limit else (bid <= o["price"], bid)
                    if hit:
                        acc["orders"].remove(o)
                        fills.append((acc["id"], o, fill))
                        changed = True
                for pos in list(acc["positions"]):
                    q = quotes.get(pos["symbol"])
                    if not q or "error" in q:
                        continue
                    long_ = pos["side"] == "buy"
                    price = q["bid"] if long_ else q["ask"]
                    hit = None
                    if pos["sl"] is not None and (price <= pos["sl"] if long_ else price >= pos["sl"]):
                        hit = (pos["sl"], "stop loss" if not pos["be"] else "stop (point mort)")
                    elif pos["tp"] is not None and (price >= pos["tp"] if long_ else price <= pos["tp"]):
                        hit = (pos["tp"], "take profit")
                    if hit:
                        self._close(acc, pos, hit[0], q["conv"], hit[1])
                        changed = True
            if changed:
                self.save()
        for acc_id, o, fill in fills:
            try:
                self.order(acc_id, o["symbol"], o["side"], o["volume"], o["sl"], o["tp"], fill=fill)
                text = f"Ordre {o['kind']} exécuté : {'achat' if o['side'] == 'buy' else 'vente'} {o['volume']} {short_name(o['symbol'])} @ {fill:.6g}"
            except Exception as e:
                text = f"Ordre {o['kind']} {short_name(o['symbol'])} annulé : {e}"
            with self.lock:
                if acc_id in self.accounts:
                    self._note(self.accounts[acc_id], text)
                    self.save()


broker = PaperBroker()


def paper_loop():
    while True:
        try:
            broker.evaluate()
        except Exception:
            pass
        time.sleep(1.0)


# ---- stratégie : scalping « repli dans la tendance » sur bougies fermées
def atr(candles, n=14):
    trs = [max(c["high"] - c["low"], abs(c["high"] - p["close"]), abs(c["low"] - p["close"])) for p, c in zip(candles, candles[1:])]
    if len(trs) < n:
        return None
    a = sum(trs[:n]) / n
    for tr in trs[n:]:
        a = (a * (n - 1) + tr) / n
    return a


def scalp_signal(candles, cfg, symbol):
    """candles = bougies FERMÉES. Retourne None ou {side, sl_dist, tp_dist, why}.
    Achat : EMA9 > EMA21 en pente haussière, la bougie précédente a clôturé sous l'EMA9 (repli), la dernière
    la reprend en haussier, RSI(7) entre 45 et 80. Vente : l'inverse. Le stop vaut atr_mult x ATR(14), la cible rr x le stop."""
    if len(candles) < 60:
        return None
    closes = [c["close"] for c in candles]
    e9, e21, r7, a = ema(closes, 9), ema(closes, 21), rsi(closes, 7), atr(candles)
    if a is None or None in (e9[-1], e9[-2], e21[-1], e21[-6], r7[-1]):
        return None
    last, prev, price = candles[-1], candles[-2], closes[-1]
    spread = price * spread_of(symbol)
    sl_dist = max(a * cfg["atr_mult"], 0.0)
    if sl_dist < 6 * spread:
        return None                                    # le spread mangerait le trade
    up = e9[-1] > e21[-1] and e21[-1] > e21[-6] and prev["close"] <= e9[-2] and last["close"] > e9[-1] and last["close"] > last["open"] and 45 < r7[-1] < 80
    down = e9[-1] < e21[-1] and e21[-1] < e21[-6] and prev["close"] >= e9[-2] and last["close"] < e9[-1] and last["close"] < last["open"] and 20 < r7[-1] < 55
    if not (up or down):
        return None
    return {"side": "buy" if up else "sell", "sl_dist": sl_dist, "tp_dist": sl_dist * cfg["rr"],
            "why": f"tendance {'haussière' if up else 'baissière'}, reprise de l'EMA9, RSI7 {r7[-1]:.0f}"}


BOT_DEFAULT = {"account": "", "symbols": [], "tf": "1m", "risk": 0.5, "rr": 1.5, "atr_mult": 1.0, "max_pos": 3,
               "max_loss": 3.0, "max_trades": 30, "cooldown": 3, "be": True}


def bot_config(raw):
    cfg = dict(BOT_DEFAULT)

    def num(key, lo, hi):
        try:
            v = float(raw.get(key, cfg[key]))
        except (TypeError, ValueError):
            raise TradeError(f"Réglage invalide : {key}")
        if not (math.isfinite(v) and lo <= v <= hi):
            raise TradeError(f"{key} doit être entre {lo} et {hi}.")
        return v

    cfg["risk"], cfg["rr"], cfg["atr_mult"] = num("risk", 0.1, 2.0), num("rr", 0.5, 5.0), num("atr_mult", 0.5, 3.0)
    cfg["max_pos"], cfg["max_loss"] = int(num("max_pos", 1, 10)), num("max_loss", 0.5, 10.0)
    cfg["max_trades"], cfg["cooldown"] = int(num("max_trades", 1, 200)), int(num("cooldown", 0, 20))
    cfg["tf"] = raw.get("tf", "1m")
    if cfg["tf"] not in ("1m", "5m", "15m"):
        raise TradeError("Le bot travaille en 1m, 5m ou 15m.")
    cfg["be"] = bool(raw.get("be", True))
    cfg["account"] = str(raw.get("account", ""))
    symbols = raw.get("symbols", [])
    if isinstance(symbols, str):
        symbols = re.split(r"[,\s;]+", symbols)
    cfg["symbols"] = []
    for sym in [x for x in symbols if x][:5]:
        try:
            n = normalize(sym)
        except UnknownSymbol as e:
            raise TradeError(str(e))
        if source_of(n) not in ("binance", "okx", "mt5"):
            raise TradeError(f"{short_name(n)} : le bot a besoin de bougies en temps réel (crypto Binance, or/argent OKX, ou MT5 connecté).")
        if n not in cfg["symbols"]:
            cfg["symbols"].append(n)
    if not cfg["symbols"]:
        raise TradeError("Indique au moins un symbole (ex. BTCUSDT, XAUUSD).")
    return cfg


class ScalperBot:
    def __init__(self, book):
        self.book, self.cfg, self.enabled = book, dict(BOT_DEFAULT), False
        self.log, self.seen, self.cool, self.thread = [], {}, {}, None
        self.day, self.day_equity, self.paused, self.trades_today = "", 0.0, "", 0
        self.lock = threading.Lock()

    def say(self, text):
        with self.lock:
            self.log.append({"t": int(time.time()), "text": text})
            del self.log[:-80]

    def start(self, cfg):
        self.book.get(cfg["account"])
        if self.enabled:
            raise TradeError("Le bot tourne déjà : arrête-le d'abord.")
        self.cfg, self.enabled, self.seen, self.cool = cfg, True, {}, {}
        self.day, self.paused, self.trades_today = "", "", 0
        self.say(f"Bot démarré sur {', '.join(short_name(s) for s in cfg['symbols'])} ({cfg['tf']}), risque {cfg['risk']} % par trade, compte démo {cfg['account']}.")
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def stop(self, why="Bot arrêté."):
        if self.enabled:
            self.enabled = False
            self.say(why)

    def run(self):
        while self.enabled:
            for sym in list(self.cfg["symbols"]):
                try:
                    self.step(sym)
                except TradeError as e:
                    self.say(f"{short_name(sym)} : {e}")
                except Exception as e:
                    self.say(f"{short_name(sym)} : erreur {type(e).__name__} : {e}")
            time.sleep(2.0)

    def step(self, sym):
        cfg = self.cfg
        acc = self.book.view(cfg["account"])
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self.day:
            self.day, self.day_equity, self.paused, self.trades_today = today, acc["equity"], "", 0
        if not self.paused and acc["equity"] <= self.day_equity * (1 - cfg["max_loss"] / 100):
            self.paused = f"Perte maximale du jour atteinte ({cfg['max_loss']} %) : plus de nouvelles entrées jusqu'à demain."
            self.say(self.paused)
        mine = [p for p in acc["positions"] if p["bot"] and p["symbol"] == sym]
        if cfg["be"]:
            for p in mine:                                    # point mort à +1R
                if p["be"] or not p.get("r") or p.get("price") is None:
                    continue
                gain = p["price"] - p["open"] if p["side"] == "buy" else p["open"] - p["price"]
                if gain >= p["r"]:
                    with self.book.lock:
                        real = next((x for x in self.book.get(cfg["account"])["positions"] if x["ticket"] == p["ticket"]), None)
                        if real:
                            real["sl"], real["be"] = p["open"], True
                            self.book.save()
                    self.say(f"{short_name(sym)} #{p['ticket']} : stop placé au prix d'entrée (+1R atteint).")
        candles = get_candles(sym, cfg["tf"])
        if len(candles) < 62:
            return
        closed = candles[:-1]
        key = closed[-1]["time"]
        if self.seen.get(sym) == key:
            return
        first = sym not in self.seen
        self.seen[sym] = key
        self.cool[sym] = max(self.cool.get(sym, 0) - 1, 0)
        if first or self.paused:
            return
        if mine or self.cool[sym] or self.trades_today >= cfg["max_trades"] or len([p for p in acc["positions"] if p["bot"]]) >= cfg["max_pos"]:
            return
        sig = scalp_signal(closed, cfg, sym)
        if not sig:
            return
        conv = usd_per_quote(sym)
        per_lot = sig["sl_dist"] * contract_size(sym) * conv
        risk_usd = acc["equity"] * cfg["risk"] / 100
        volume = math.floor(risk_usd / per_lot / 0.01 + 1e-9) * 0.01
        price = px(sym)["mid"]
        max_by_margin = acc["free"] * 0.9 * acc["leverage"] / (contract_size(sym) * price * conv)
        volume = round(min(volume, math.floor(max_by_margin / 0.01) * 0.01), 2)
        if volume < 0.01:
            self.say(f"{short_name(sym)} : signal ignoré, 0,01 lot risquerait déjà plus que {cfg['risk']} % du compte (ou marge insuffisante).")
            return
        pos = self.book.order(cfg["account"], sym, sig["side"], volume, sl_dist=sig["sl_dist"], tp_dist=sig["tp_dist"], bot=True, risk=risk_usd)
        self.trades_today += 1
        self.cool[sym] = cfg["cooldown"]
        self.say(f"{'ACHAT' if sig['side'] == 'buy' else 'VENTE'} {short_name(sym)} {volume} lot @ {pos['open']:.5g} · SL {pos['sl']:.5g} · TP {pos['tp']:.5g} · risque {risk_usd:.2f} $ · {sig['why']}")

    def status(self):
        acc = self.book.accounts.get(self.cfg["account"]) if self.cfg.get("account") else None
        hist = [h for h in (acc["history"] if acc else []) if h["bot"]]
        wins = [h for h in hist if h["pnl"] > 0]
        with self.lock:
            log = list(self.log[-40:])
        return {"enabled": self.enabled, "cfg": self.cfg, "log": log, "paused": self.paused, "trades_today": self.trades_today,
                "closed": len(hist), "wins": len(wins), "pnl": sum(h["pnl"] for h in hist)}


bot = ScalperBot(broker)


def backtest(candles, cfg, symbol):
    """Rejoue la stratégie sur l'historique : entrée à l'ouverture de la bougie suivante, spread inclus, stop avant cible si les deux sont touchés."""
    half = lambda price: price * spread_of(symbol) / 2
    trades, pos = [], None
    for i in range(60, len(candles) - 1):
        c = candles[i + 1]
        if pos:
            long_, h = pos["side"] == "buy", half(c["open"])
            if cfg["be"] and not pos["be"]:
                pos_gain = (c["high"] - h - pos["open"]) if long_ else (pos["open"] - (c["low"] + h))
            hit_sl = (c["low"] - h <= pos["sl"]) if long_ else (c["high"] + h >= pos["sl"])
            hit_tp = (c["high"] - h >= pos["tp"]) if long_ else (c["low"] + h <= pos["tp"])
            if hit_sl or hit_tp:
                exit_ = pos["sl"] if hit_sl else pos["tp"]
                r = ((exit_ - pos["open"]) if long_ else (pos["open"] - exit_)) / pos["r"]
                trades.append({"t": pos["t"], "side": pos["side"], "r": r, "be": pos["be"]})
                pos = None
            elif cfg["be"] and not pos["be"] and pos_gain >= pos["r"]:
                pos["sl"], pos["be"] = pos["open"], True
            continue
        sig = scalp_signal(candles[:i + 1], cfg, symbol)
        if sig:
            h = half(c["open"])
            fill = c["open"] + h if sig["side"] == "buy" else c["open"] - h
            sgn = 1 if sig["side"] == "buy" else -1
            pos = {"side": sig["side"], "open": fill, "sl": fill - sgn * sig["sl_dist"], "tp": fill + sgn * sig["tp_dist"],
                   "r": sig["sl_dist"], "be": False, "t": c["time"]}
    rs = [t["r"] for t in trades]
    wins, losses = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    equity = peak = dd = 0.0
    for r in rs:
        equity += r
        peak = max(peak, equity)
        dd = max(dd, peak - equity)
    return {"trades": len(rs), "wins": len(wins), "winrate": len(wins) / len(rs) * 100 if rs else 0.0,
            "net_r": sum(rs), "avg_r": sum(rs) / len(rs) if rs else 0.0, "drawdown_r": dd,
            "profit_factor": (sum(wins) / -sum(losses)) if losses and sum(losses) < 0 else None,
            "bars": len(candles), "from": candles[0]["time"] if candles else None, "to": candles[-1]["time"] if candles else None,
            "return_pct": sum(rs) * cfg["risk"]}


def paper_summary(acc):
    return {"id": acc["id"], "name": acc["name"], "balance": acc["balance"], "start": acc["start"], "leverage": acc["leverage"]}


@app.get("/api/paper")
def api_paper():
    accounts = [paper_summary(a) for a in broker.accounts.values()]
    wanted = request.args.get("account", "")
    if wanted not in broker.accounts:
        wanted = accounts[0]["id"] if accounts else ""
    quote = None
    if request.args.get("symbol"):
        try:
            quote = px(normalize(request.args["symbol"]))
        except Exception:
            quote = None
    return jsonify({"accounts": accounts, "selected": wanted, "account": broker.view(wanted) if wanted else None, "px": quote})


def paper_call(fn):
    try:
        return jsonify({"ok": True, **(fn() or {})})
    except (TradeError, UnknownSymbol) as e:
        return error(str(e), 400)
    except Exception as e:
        return error(f"Erreur : {e}", 500)


def _opt(v):
    return _number(v) if v not in (None, "") else None


@app.post("/api/paper/create")
def api_paper_create():
    b = json_body()
    def run():
        try:
            balance, lev = float(b.get("balance", 10000)), int(b.get("leverage", 100))
        except (TypeError, ValueError):
            raise TradeError("Solde ou levier invalide.")
        acc_id = broker.create(b.get("name"), balance, lev)
        return {"id": acc_id, "message": f"Compte démo {acc_id} créé avec {balance:,.0f} $ (levier 1:{lev}).".replace(",", " ")}
    return paper_call(run)


@app.post("/api/paper/order")
def api_paper_order():
    b = json_body()
    def run():
        symbol = normalize(str(b.get("symbol", "")))
        try:
            volume = float(b.get("volume"))
        except (TypeError, ValueError):
            raise TradeError("Volume invalide.")
        pos = broker.order(str(b.get("account", "")), symbol, b.get("side"), volume, _opt(b.get("sl")), _opt(b.get("tp")),
                           sl_dist=_opt(b.get("sl_dist")), tp_dist=_opt(b.get("tp_dist")))
        return {"message": f"{'Achat' if pos['side'] == 'buy' else 'Vente'} {pos['volume']} lot {short_name(symbol)} @ {pos['open']:.5g} (compte démo)"}
    return paper_call(run)


@app.post("/api/paper/modify")
def api_paper_modify():
    b = json_body()
    return paper_call(lambda: broker.modify(str(b.get("account", "")), int(b.get("ticket", 0)), _opt(b.get("sl")), _opt(b.get("tp"))) or {"message": "SL/TP modifiés"})


@app.post("/api/paper/close")
def api_paper_close():
    b = json_body()
    return paper_call(lambda: {"message": f"Position fermée : {broker.close(str(b.get('account', '')), int(b.get('ticket', 0))):+.2f} $"})


@app.post("/api/paper/pending")
def api_paper_pending():
    b = json_body()
    def run():
        symbol = normalize(str(b.get("symbol", "")))
        try:
            volume = float(b.get("volume"))
        except (TypeError, ValueError):
            raise TradeError("Volume invalide.")
        o = broker.pending(str(b.get("account", "")), symbol, b.get("side"), _number(b.get("price")), volume, _opt(b.get("sl")), _opt(b.get("tp")))
        return {"message": f"Ordre {o['kind']} {'achat' if o['side'] == 'buy' else 'vente'} {o['volume']} {short_name(symbol)} @ {o['price']:.6g}"}
    return paper_call(run)


@app.post("/api/paper/ordermove")
def api_paper_ordermove():
    b = json_body()
    return paper_call(lambda: broker.move_order(str(b.get("account", "")), int(b.get("ticket", 0)), _number(b.get("price")), _opt(b.get("sl")), _opt(b.get("tp"))) or {"message": "Ordre déplacé"})


@app.post("/api/paper/ordercancel")
def api_paper_ordercancel():
    b = json_body()
    return paper_call(lambda: broker.cancel_order(str(b.get("account", "")), int(b.get("ticket", 0))) or {"message": "Ordre annulé"})


@app.post("/api/paper/closeall")
def api_paper_closeall():
    b = json_body()
    def run():
        symbol = normalize(str(b["symbol"])) if b.get("symbol") else None
        total, n, canceled = broker.close_all(str(b.get("account", "")), symbol)
        return {"message": f"{n} position(s) fermée(s) : {total:+.2f} $" + (f" · {canceled} ordre(s) annulé(s)" if canceled else "")}
    return paper_call(run)


@app.post("/api/paper/reset")
def api_paper_reset():
    b = json_body()
    def run():
        if bot.enabled and bot.cfg.get("account") == str(b.get("account", "")):
            bot.stop("Bot arrêté : compte remis à zéro.")
        broker.reset(str(b.get("account", "")))
        return {"message": "Compte remis à son solde de départ."}
    return paper_call(run)


@app.post("/api/paper/delete")
def api_paper_delete():
    b = json_body()
    def run():
        if bot.enabled and bot.cfg.get("account") == str(b.get("account", "")):
            bot.stop("Bot arrêté : compte supprimé.")
        broker.delete(str(b.get("account", "")))
        return {"message": "Compte démo supprimé."}
    return paper_call(run)


def journal_accounts():
    """Tous les comptes qui peuvent avoir un journal : démo, MT5 connecté, Binance connecté, et ceux déjà enregistrés."""
    out, seen = [], set()
    def add(key, label, kind):
        if key not in seen:
            seen.add(key)
            out.append({"key": key, "label": label, "kind": kind, "count": counts.get(key, 0)})
    counts = {k: n for k, _, n in journal.stored()}
    for a in list(broker.accounts.values()):
        add("demo:" + a["id"], f"Démo · {a['name']} ({a['id']})", "demo")
    mt = bridge.account()
    if mt.get("connected"):
        add(f"mt5:{mt['login']}", f"MT5 · {mt['login']} · {mt['broker']} · {'DÉMO' if mt['demo'] else 'RÉEL'}", "mt5")
    bn = binance_account.account()
    if bn.get("connected") and bn.get("id"):
        add("binance:" + bn["id"], f"Binance · clé {bn['id']}", "binance")
    for key, label, _ in journal.stored():
        add(key, label + " (hors connexion)", key.split(":")[0])
    return out


def journal_sync(key):
    """Complète le journal avec les trades déjà clôturés. Renvoie un message d'erreur de synchronisation (ou '')."""
    if key.startswith("demo:") and key[5:] in broker.accounts:
        acc = broker.accounts[key[5:]]
        with broker.lock:
            rows = [{"ticket": h["ticket"], "symbol": h["symbol"], "side": h["side"], "volume": h["volume"], "open": h["open"],
                     "close": h["close"], "pnl": h["pnl"], "reason": h["reason"], "t_open": h["t_open"], "t_close": h["t_close"],
                     "bot": h.get("bot", False), "source": "demo"} for h in acc["history"]]
        journal.merge(key, rows, f"Démo · {acc['name']} ({acc['id']})")
    elif key.startswith("mt5:"):
        mt = bridge.account()
        if not mt.get("connected") or key != f"mt5:{mt['login']}":
            return ""
        try:
            rows = cached(("mt5-history", key), 30.0, lambda: bridge.history(90))
        except Exception as e:
            return str(e)
        for r in rows:
            r["source"] = "mt5"
        journal.merge(key, rows, f"MT5 · {mt['login']} · {mt['broker']} · {'DÉMO' if mt['demo'] else 'RÉEL'}")
    return ""


@app.get("/api/journal")
def api_journal():
    accounts = journal_accounts()
    key = request.args.get("account", "")
    if key not in {a["key"] for a in accounts}:
        key = next((a["key"] for a in accounts if a["kind"] == "mt5"), accounts[0]["key"] if accounts else "")
    sync_error = journal_sync(key) if key else ""
    return jsonify({"account": key, "accounts": journal_accounts(), "entries": journal.entries(key) if key else [], "sync_error": sync_error})


def _journal_key(b):
    key = str(b.get("account", ""))
    if not re.fullmatch(r"(demo|mt5|binance):[A-Za-z0-9_.-]{1,40}", key):
        raise TradeError("Compte inconnu.")
    return key


@app.post("/api/journal/add")
def api_journal_add():
    b = json_body()
    def run():
        key = _journal_key(b)
        label = next((a["label"] for a in journal_accounts() if a["key"] == key), None)
        return {"id": journal.add_manual(key, b, label), "message": "Ajouté au journal"}
    return paper_call(run)


@app.post("/api/journal/update")
def api_journal_update():
    b = json_body()
    return paper_call(lambda: journal.update(_journal_key(b), str(b.get("id", "")), b) or {})


@app.post("/api/journal/delete")
def api_journal_delete():
    b = json_body()
    return paper_call(lambda: journal.delete(_journal_key(b), str(b.get("id", ""))) or {"message": "Entrée supprimée"})


@app.post("/api/journal/clear")
def api_journal_clear():
    b = json_body()
    return paper_call(lambda: journal.clear(_journal_key(b)) or {"message": "Journal effacé"})


@app.get("/api/bot")
def api_bot():
    return jsonify(bot.status())


@app.post("/api/bot/start")
def api_bot_start():
    b = json_body()
    def run():
        bot.start(bot_config(b))
        return {"message": "Bot démarré sur le compte démo."}
    return paper_call(run)


@app.post("/api/bot/stop")
def api_bot_stop():
    json_body()
    bot.stop()
    return jsonify({"ok": True, "message": "Bot arrêté. Les positions ouvertes gardent leur SL et TP."})


@app.get("/api/bot/backtest")
def api_bot_backtest():
    try:
        raw = {k: request.args.get(k) for k in ("tf", "risk", "rr", "atr_mult") if request.args.get(k)}
        raw.update(symbols=[request.args.get("symbol", "")], be=request.args.get("be", "1") != "0")
        cfg = bot_config(raw)
        symbol = cfg["symbols"][0]
        res = backtest(get_candles(symbol, cfg["tf"]), cfg, symbol)
    except (TradeError, UnknownSymbol) as e:
        return error(str(e), 400)
    except Exception as e:
        return error(f"Backtest impossible : {e}", 502)
    return jsonify({"symbol": symbol, "tf": cfg["tf"], **res})


_workers_lock = threading.Lock()
_workers_started = False


def start_background_workers():
    """Démarre une seule fois les tâches de fond, aussi sous Gunicorn/WSGI."""
    global _workers_started
    with _workers_lock:
        if _workers_started:
            return
        _workers_started = True
        threading.Thread(target=paper_loop, name="chakrounview-paper-loop", daemon=True).start()
        threading.Thread(target=okx_refresh, name="chakrounview-okx-refresh", daemon=True).start()


# Gunicorn importe main:app sans passer par le bloc __main__.
start_background_workers()


if __name__ == "__main__":
    if PUBLIC_DEPLOY:
        print(f"\n  Chakrounview : service public sur le port {PORT}\n")
        app.run(host="0.0.0.0", port=PORT, threaded=True)
    else:
        print(f"\n  Chakrounview : http://127.0.0.1:{PORT}   (Ctrl+C pour arrêter)\n")
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()
        app.run(host="127.0.0.1", port=PORT, threaded=True)
