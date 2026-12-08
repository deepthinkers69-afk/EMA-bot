import ccxt
import pandas as pd
from pingme_ntfy import ping
import time

# We use OKX as it is usually accessible from GitHub US servers
exchange = ccxt.okx({
    'enableRateLimit': True, 
    'options': {'defaultType': 'swap'}
})

def get_top10():
    # Add a retry loop in case the network blips
    for attempt in range(3):
        try:
            tickers = exchange.fetch_tickers()
            candidates = []
            for symbol, t in tickers.items():
                # OKX perpetual symbols end with -USDT-SWAP
                if not symbol.endswith('-USDT-SWAP'): 
                    continue
                vol = t.get('quoteVolume', 0) or 0
                if vol < 5000000: 
                    continue
                candidates.append({'symbol': symbol, 'vol': vol})
            
            candidates.sort(key=lambda x: -x['vol'])
            return [c['symbol'] for c in candidates[:10]]
        except Exception as e:
            print(f"Fetch error: {e}. Retrying in 3 seconds...")
            time.sleep(3)
    return [] # If it fails 3 times, return empty

def analyze(symbol):
    try:
        ohlcv = exchange.fetch_ohlcv(symbol, '15m', limit=100)
    except: 
        return None
    if len(ohlcv) < 20: 
        return None
        
    df = pd.DataFrame(ohlcv, columns=['ts','o','h','l','c','v'])
    df['e9'] = df['c'].ewm(span=9, adjust=False).mean()
    df['e15'] = df['c'].ewm(span=15, adjust=False).mean()
    last = df.iloc[-1]
    dist = abs(last['e9'] - last['e15']) / last['e15'] * 100
    
    if dist < 0.15: 
        return None
        
    direction = 'LONG' if last['e9'] > last['e15'] else 'SHORT'
    return f"{symbol} {direction} | dist {dist:.2f}% | price {last['c']}"

# Run the scan
print("Starting scan...")
top10 = get_top10()
print(f"Found {len(top10)} candidates.")

signals = []
if top10:
    for s in top10:
        res = analyze(s)
        if res:
            signals.append(res)
        time.sleep(0.5) # Be gentle to the API

# Send notification
if signals:
    message = "\n".join(signals)
    ping(message, title="15m EMA Signal (OKX)")
    print("Signal sent!")
else:
    ping("No signal this round (OKX)", title="15m Scan Complete")
    print("No signals found, sent empty notice.")
