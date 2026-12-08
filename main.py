import ccxt
import pandas as pd
from pingme_ntfy import ping

exchange = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'future'}})

def get_top10():
    tickers = exchange.fetch_tickers()
    candidates = []
    for symbol, t in tickers.items():
        if not symbol.endswith('/USDT:USDT'): continue
        vol = t.get('quoteVolume', 0) or 0
        if vol < 5000000: continue
        candidates.append({'symbol': symbol, 'vol': vol})
    candidates.sort(key=lambda x: -x['vol'])
    return [c['symbol'] for c in candidates[:10]]

def analyze(symbol):
    try:
        ohlcv = exchange.fetch_ohlcv(symbol, '15m', limit=100)
    except: return None
    if len(ohlcv) < 20: return None
    df = pd.DataFrame(ohlcv, columns=['ts','o','h','l','c','v'])
    df['e9'] = df['c'].ewm(span=9, adjust=False).mean()
    df['e15'] = df['c'].ewm(span=15, adjust=False).mean()
    last = df.iloc[-1]
    dist = abs(last['e9'] - last['e15']) / last['e15'] * 100
    if dist < 0.15: return None
    direction = 'LONG' if last['e9'] > last['e15'] else 'SHORT'
    return f"{symbol} {direction} | dist {dist:.2f}% | price {last['c']}"

top10 = get_top10()
signals = [r for s in top10 if (r := analyze(s))]
if signals:
    ping("\n".join(signals), title="15m EMA signal")
else:
    ping("No signal this round", title="15m scan completed")
