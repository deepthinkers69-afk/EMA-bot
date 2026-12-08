import ccxt
import pandas as pd
from pingme_ntfy import ping
import time
import os
from datetime import datetime

# Setup Exchange
exchange = ccxt.okx({
    'enableRateLimit': True, 
    'options': {'defaultType': 'swap'}
})

JOURNAL_FILE = 'trade_journal.csv'

def get_candidates():
    for attempt in range(3):
        try:
            tickers = exchange.fetch_tickers()
            candidates = []
            for symbol, t in tickers.items():
                if not symbol.endswith('-USDT-SWAP'): continue
                vol = t.get('quoteVolume', 0) or 0
                if vol > 5000000: 
                    candidates.append(symbol)
            return candidates
        except Exception as e:
            time.sleep(3)
    return []

def analyze_5m(symbol):
    try:
        ohlcv = exchange.fetch_ohlcv(symbol, '5m', limit=50)
    except: 
        return None
    
    if len(ohlcv) < 30: return None
        
    df = pd.DataFrame(ohlcv, columns=['ts','o','h','l','c','v'])
    df['e9'] = df['c'].ewm(span=9, adjust=False).mean()
    df['e15'] = df['c'].ewm(span=15, adjust=False).mean()
    
    df['tr'] = pd.concat([df['h'] - df['l'], (df['h'] - df['c'].shift()).abs(), (df['l'] - df['c'].shift()).abs()], axis=1).max(axis=1)
    df['atr'] = df['tr'].rolling(window=14).mean()
    
    last = df.iloc[-1]
    prev = df.iloc[-2]
    
    candle_body = abs(prev['c'] - prev['o'])
    is_big_candle = candle_body > (prev['atr'] * 1.2)
    
    ema9_slope = prev['e9'] - df['e9'].iloc[-3]
    ema15_slope = prev['e15'] - df['e15'].iloc[-3]
    
    is_bullish = (prev['e9'] > prev['e15']) and (ema9_slope > 0) and (prev['c'] > prev['e9']) and (prev['c'] > prev['o'])
    is_bearish = (prev['e9'] < prev['e15']) and (ema9_slope < 0) and (prev['c'] < prev['e9']) and (prev['c'] < prev['o'])
    
    if not is_big_candle: return None

    direction = None
    if is_bullish: direction = "LONG"
    elif is_bearish: direction = "SHORT"
    else: return None

    if 'LONG' in direction:
        recent_low = df['l'].iloc[-10:-1].min()
        stop_loss = recent_low
        risk = prev['c'] - stop_loss
        target = prev['c'] + (risk * 1.5)
    else:
        recent_high = df['h'].iloc[-10:-1].max()
        stop_loss = recent_high
        risk = stop_loss - prev['c']
        target = prev['c'] - (risk * 1.5)
        
    avg_vol = df['v'].iloc[-21:-1].mean()
    rvol = prev['v'] / avg_vol if avg_vol > 0 else 0

    return {
        'symbol': symbol.replace('-USDT-SWAP', ''),
        'dir': direction,
        'price': prev['c'],
        'sl': stop_loss,
        'tp': target,
        'rvol': rvol,
    }

def check_previous_trades():
    """Checks if past trades hit TP or SL and updates the Excel file."""
    if not os.path.exists(JOURNAL_FILE):
        return pd.DataFrame()
        
    df = pd.read_csv(JOURNAL_FILE)
    if df.empty:
        return df
        
    updated = False
    # Look only at PENDING trades
    pending = df[df['Status'] == 'PENDING']
    
    for index, row in pending.iterrows():
        symbol_full = f"{row['Symbol']}-USDT-SWAP"
        try:
            # Fetch latest price
            ticker = exchange.fetch_ticker(symbol_full)
            current_price = ticker['last']
            
            # Check if it hit TP or SL
            if row['Direction'] == 'LONG':
                if current_price >= row['TP']:
                    df.at[index, 'Status'] = 'WIN'
                    df.at[index, 'Result_Pct'] = 1.5
                    updated = True
                elif current_price <= row['SL']:
                    df.at[index, 'Status'] = 'LOSS'
                    df.at[index, 'Result_Pct'] = -1.0
                    updated = True
            elif row['Direction'] == 'SHORT':
                if current_price <= row['TP']:
                    df.at[index, 'Status'] = 'WIN'
                    df.at[index, 'Result_Pct'] = 1.5
                    updated = True
                elif current_price >= row['SL']:
                    df.at[index, 'Status'] = 'LOSS'
                    df.at[index, 'Result_Pct'] = -1.0
                    updated = True
        except:
            pass # Skip if error fetching price
            
    if updated:
        df.to_csv(JOURNAL_FILE, index=False)
        print("Journal updated with recent WIN/LOSS results.")
        
    return df

def generate_stats(df):
    """Calculates win rate and total R."""
    if df.empty: return "No trades logged yet."
    
    closed_trades = df[df['Status'].isin(['WIN', 'LOSS'])]
    if closed_trades.empty: return "No closed trades yet."
    
    total_wins = len(closed_trades[closed_trades['Status'] == 'WIN'])
    total_losses = len(closed_trades[closed_trades['Status'] == 'LOSS'])
    total = total_wins + total_losses
    
    win_rate = (total_wins / total) * 100 if total > 0 else 0
    total_r = closed_trades['Result_Pct'].sum()
    
    return f"Win Rate: {win_rate:.1f}% ({total_wins}W / {total_losses}L)\nTotal Profit: {total_r:.1f} R"

def main():
    print("Checking previous trades...")
    journal_df = check_previous_trades()
    stats_msg = generate_stats(journal_df)

    print("Scanning for Perfect EMA Trend...")
    candidates = get_candidates()
    signals = []
    
    for s in candidates:
        res = analyze_5m(s)
        if res:
            signals.append(res)
        time.sleep(0.1)

    signals.sort(key=lambda x: -x['rvol'])
    top_10 = signals[:10]

    new_trades = []
    if top_10:
        msg_lines = []
        # Add the Stats to the top of the message!
        msg_lines.append(f"📊 {stats_msg}\n-------------------")
        
        for s in top_10:
            line = f"{s['symbol']} | {s['dir']} 🚀\nPrice: {s['price']} | Vol: {s['rvol']:.1f}x\nSL: {s['sl']:.5f} | TP: {s['tp']:.5f}\n"
            msg_lines.append(line)
            
            # Prepare data for CSV
            new_trades.append({
                'Date': datetime.now().strftime("%Y-%m-%d %H:%M"),
                'Symbol': s['symbol'],
                'Direction': s['dir'],
                'Entry': s['price'],
                'SL': s['sl'],
                'TP': s['tp'],
                'Status': 'PENDING',
                'Result_Pct': 0.0
            })
            
        final_message = "\n".join(msg_lines)
        ping(final_message, title="🔥 EMA Signals + Stats")
        print("Signals sent!")
    else:
        ping(f"{stats_msg}\n\nNo perfect EMA setups right now.", title="5m Scan Complete")

    # Save new trades to CSV
    if new_trades:
        new_df = pd.DataFrame(new_trades)
        if os.path.exists(JOURNAL_FILE) and not journal_df.empty:
            # Combine old and new
            combined = pd.concat([journal_df, new_df], ignore_index=True)
            combined.to_csv(JOURNAL_FILE, index=False)
        else:
            # Create new file
            new_df.to_csv(JOURNAL_FILE, index=False)
        print("New trades saved to journal.")

if __name__ == "__main__":
    main()
