from pathlib import Path
import os

# This value is not configurable. AISCALPER cannot route to a live Alpaca host.
PAPER_TRADING_URL = "https://paper-api.alpaca.markets"
MARKET_DATA_URL = "https://data.alpaca.markets"

BOT_PREFIX = "aiscalper-"
ENTRY_PREFIX = BOT_PREFIX + "entry-"
STOP_PREFIX = BOT_PREFIX + "stop-"
EMERGENCY_PREFIX = BOT_PREFIX + "emergency-"

# 4 entries/day is a research target, never a quota. The bot may take zero trades
# when the high-impact-news and market-confirmation gates do not pass.
TARGET_DAILY_ENTRIES = 4
MAX_DAILY_ENTRIES = 4
MAX_CONCURRENT_POSITIONS = 4
MAX_POSITION_NOTIONAL = 2_000.0
TRAIL_PERCENT = 3.0
RISK_FRACTION = 0.001  # At most 0.10% equity risk per position at the configured trail distance.
MAX_NEWS_AGE_HOURS = 24
MIN_IMPACT_SCORE = 8

# Independent price/volume discovery path for market movers.
MOVER_TOP = 50
MIN_MOVER_CHANGE_PCT = 1.5
MAX_MOVER_CHANGE_PCT = 15.0
MIN_MOVER_SCORE = 6
MAX_VWAP_EXTENSION_PCT = 2.5

MIN_PRICE = 5.0
MIN_AVG_DOLLAR_VOLUME = 25_000_000.0
MAX_SPREAD_FRACTION = 0.002
ENTRY_BUFFER_FRACTION = 0.001

ENTRY_FILL_WAIT_SECONDS = 30
ENTRY_POLL_SECONDS = 5
STATE_PATH = Path(os.getenv("AISCALPER_STATE_PATH", "trading/state/trades.enc"))

BUFFER_API_URL = "https://api.buffer.com"
BUFFER_X_CHANNEL_ID = "6b0be0dc8541f09ecbe183a2"  # Buffer channel: amorder11 (X/Twitter)
DAILY_REPORT_AFTER_HOUR_NY = 16
DAILY_REPORT_AFTER_MINUTE_NY = 5
