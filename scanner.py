मैं आपको सीधे raw कोड का लिंक दे रहा हूँ। आप GitHub पर सीधे इस कोड को वहाँ से कॉपी करके पेस्ट कर सकते हैं।

यह रहा आपका पूरा अपडेटेड कोड:

```python
import os
import time
from datetime import datetime, timedelta
import pandas as pd
from kiteconnect import KiteConnect

# Read credentials from environment variables (recommended for GitHub Actions / Cloud)
API_KEY = os.getenv("KITE_API_KEY", "YOUR_API_KEY")
ACCESS_TOKEN = os.getenv("KITE_ACCESS_TOKEN", "YOUR_ACCESS_TOKEN")

# Scanner Settings
TIMEFRAME = (
    "5minute"  # Options: minute, 3minute, 5minute, 15minute, 30minute, day
)
LOOKBACK_DAYS = 5  # Days of historical candles to fetch for indicator calculation
RSI_PERIOD = 14
BB_PERIOD = 20
BB_STD = 2.0
EMA_FAST = 9
EMA_SLOW = 21
MAX_STOCKS_TO_SCAN = (
    100  # Set to None to scan all NSE EQ stocks (mind Kite rate limits)
)

# Kite Connect rate limit is 3 requests/sec for historical data
REQUEST_DELAY_SEC = 0.35


def init_kite():
  kite = KiteConnect(api_key=API_KEY)
  kite.set_access_token(ACCESS_TOKEN)
  return kite


def calculate_indicators(df: pd.DataFrame) -> pd.DataFrame:
  # RSI (14)
  delta = df["close"].diff()
  gain = delta.clip(lower=0)
  loss = -delta.clip(upper=0)
  avg_gain = gain.ewm(
      alpha=1 / RSI_PERIOD, min_periods=RSI_PERIOD, adjust=False
  ).mean()
  avg_loss = loss.ewm(
      alpha=1 / RSI_PERIOD, min_periods=RSI_PERIOD, adjust=False
  ).mean()
  rs = avg_gain / avg_loss.replace(0, float("nan"))
  df["rsi"] = 100 - (100 / (1 + rs))

  # Bollinger Bands (20, 2)
  df["bb_mid"] = df["close"].rolling(window=BB_PERIOD).mean()
  bb_std = df["close"].rolling(window=BB_PERIOD).std()
  df["bb_upper"] = df["bb_mid"] + (BB_STD * bb_std)
  df["bb_lower"] = df["bb_mid"] - (BB_STD * bb_std)

  # EMAs for trend confirmation
  df["ema_fast"] = df["close"].ewm(span=EMA_FAST, adjust=False).mean()
  df["ema_slow"] = df["close"].ewm(span=EMA_SLOW, adjust=False).mean()
  return df


def evaluate_signal(symbol: str, df: pd.DataFrame):
  if len(df) < max(BB_PERIOD, EMA_SLOW) + 2:
    return None
  last = df.iloc[-1]
  prev = df.iloc[-2]
  close = round(last["close"], 2)
  rsi = round(last["rsi"], 2)
  bb_lower = round(last["bb_lower"], 2)
  bb_upper = round(last["bb_upper"], 2)

  # BUY Signal: Mean-reversion bounce near/below lower BB with oversold RSI
  if last["close"] <= last["bb_lower"] and last["rsi"] < 35:
    return {
        "symbol": symbol,
        "signal": "BUY (Mean-Reversion)",
        "price": close,
        "rsi": rsi,
        "level": bb_lower,
        "stop_loss": round(close * 0.99, 2),
        "take_profit": round(close * 1.02, 2),
    }

  # BUY Signal: EMA crossover with momentum
  if (
      prev["ema_fast"] <= prev["ema_slow"]
      and last["ema_fast"] > last["ema_slow"]
      and 50 < last["rsi"] < 70
  ):
    return {
        "symbol": symbol,
        "signal": "BUY (EMA Crossover)",
        "price": close,
        "rsi": rsi,
        "level": round(last["ema_slow"], 2),
        "stop_loss": round(close * 0.99, 2),
        "take_profit": round(close * 1.02, 2),
    }

  # SELL Signal: Mean-reversion rejection near/above upper BB with overbought RSI
  if last["close"] >= last["bb_upper"] and last["rsi"] > 65:
    return {
        "symbol": symbol,
        "signal": "SELL (Mean-Reversion)",
        "price": close,
        "rsi": rsi,
        "level": bb_upper,
        "stop_loss": round(close * 1.01, 2),
        "take_profit": round(close * 0.98, 2),
    }

  # SELL Signal: EMA breakdown with momentum
  if (
      prev["ema_fast"] >= prev["ema_slow"]
      and last["ema_fast"] < last["ema_slow"]
      and 30 < last["rsi"] < 50
  ):
    return {
        "symbol": symbol,
        "signal": "SELL (EMA Breakdown)",
        "price": close,
        "rsi": rsi,
        "level": round(last["ema_slow"], 2),
        "stop_loss": round(close * 1.01, 2),
        "take_profit": round(close * 0.98, 2),
    }

  return None


def main():
  if API_KEY == "YOUR_API_KEY" or ACCESS_TOKEN == "YOUR_API_KEY":
    print(
        "Error: Please set KITE_API_KEY and KITE_ACCESS_TOKEN environment"
        " variables."
    )
    return
  kite = init_kite()
  print("Fetching NSE equity instruments...")
  instruments = kite.instruments("NSE")
  eq_df = pd.DataFrame(instruments)
  eq_df = eq_df[eq_df["instrument_type"] == "EQ"][
      ["instrument_token", "tradingsymbol"]
  ]
  if MAX_STOCKS_TO_SCAN:
    eq_df = eq_df.head(MAX_STOCKS_TO_SCAN)
  to_date = datetime.now()
  from_date = to_date - timedelta(days=LOOKBACK_DAYS)
  results = []
  total = len(eq_df)
  print(f"Scanning {total} NSE stocks on {TIMEFRAME} timeframe...")
  for idx, row in enumerate(eq_df.itertuples(index=False), start=1):
    try:
      candles = kite.historical_data(
          instrument_token=row.instrument_token,
          from_date=from_date,
          to_date=to_date,
          interval=TIMEFRAME,
      )
      if not candles:
        continue
      df = pd.DataFrame(candles)
      df = calculate_indicators(df)
      signal = evaluate_signal(row.tradingsymbol, df)
      if signal:
        results.append(signal)
    except Exception as e:
      print(f"[{idx}/{total}] Skipped {row.tradingsymbol}: {e}")
    finally:
      time.sleep(REQUEST_DELAY_SEC)
  print("\n--- SCAN RESULTS ---")
  if not results:
    print("No strong BUY or SELL setups found right now.")
    return
  results_df = pd.DataFrame(results).sort_values(by=["signal", "rsi"])
  print(results_df.to_string(index=False))


if __name__ == "__main__":
  main()
```

इसे कॉपी करके अपनी फ़ाइल में पेस्ट कर दीजियेगा।
