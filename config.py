"""
Configuration file for the Polymarket Trading Bot
Based on MoonDev's algorithmic trading approach

HOW TO SET UP:
1. Go to Polymarket -> Settings -> API Keys -> Create New Key
2. You'll get: API Key, API Secret, API Passphrase
3. You also need your wallet Private Key (from MetaMask or your wallet)
4. Fill in the values below OR create a .env file (recommended for security)
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ─── POLYMARKET API CREDENTIALS ───────────────────────────────────────────────
# Get these from: https://polymarket.com/settings (API section)

POLY_API_KEY        = os.getenv("POLY_API_KEY", "")
POLY_API_SECRET     = os.getenv("POLY_API_SECRET", "")
POLY_API_PASSPHRASE = os.getenv("POLY_API_PASSPHRASE", "")

# Your wallet private key (KEEP THIS SECRET - never share or commit to git)
PRIVATE_KEY         = os.getenv("PRIVATE_KEY", "")

# Polymarket wallet address (your public address)
WALLET_ADDRESS      = os.getenv("WALLET_ADDRESS", "")

# ─── MOONDEV API KEY (optional - for premium data feed) ───────────────────────
MOONDEV_API_KEY     = os.getenv("MOONDEV_API_KEY", "")

# ─── TRADING PARAMETERS (MoonDev Style) ───────────────────────────────────────

# Maximum amount to bet per trade (in USDC)
MAX_BET_SIZE        = float(os.getenv("MAX_BET_SIZE", "10.0"))

# Minimum bet size (don't trade below this)
MIN_BET_SIZE        = float(os.getenv("MIN_BET_SIZE", "1.0"))

# Maximum % of total balance to risk on a single trade
MAX_RISK_PCT        = float(os.getenv("MAX_RISK_PCT", "0.05"))   # 5%

# Minimum probability edge required to place a trade
# e.g., 0.05 means the market must be at least 5% mispriced
MIN_EDGE            = float(os.getenv("MIN_EDGE", "0.05"))

# Minimum volume on a market to consider it (avoid low liquidity markets)
MIN_VOLUME          = float(os.getenv("MIN_VOLUME", "1000.0"))   # $1000 min volume

# Minimum probability to trade (avoid near-certain outcomes)
MIN_PROB            = float(os.getenv("MIN_PROB", "0.05"))       # 5%
MAX_PROB            = float(os.getenv("MAX_PROB", "0.95"))       # 95%

# ─── MOMENTUM STRATEGY SETTINGS ───────────────────────────────────────────────

# How many data points to look back for momentum calculation
MOMENTUM_LOOKBACK   = int(os.getenv("MOMENTUM_LOOKBACK", "24"))  # hours

# Minimum momentum score to trigger a trade (0.0 to 1.0)
MOMENTUM_THRESHOLD  = float(os.getenv("MOMENTUM_THRESHOLD", "0.6"))

# How often to scan markets (in seconds)
SCAN_INTERVAL       = int(os.getenv("SCAN_INTERVAL", "300"))     # 5 minutes

# ─── NETWORK SETTINGS ─────────────────────────────────────────────────────────

# Polymarket runs on Polygon network
POLYGON_RPC_URL     = os.getenv("POLYGON_RPC_URL", "https://polygon-rpc.com")

# Chain ID for Polygon mainnet
CHAIN_ID            = 137

# ─── LOGGING ──────────────────────────────────────────────────────────────────
LOG_LEVEL           = os.getenv("LOG_LEVEL", "INFO")
LOG_FILE            = os.getenv("LOG_FILE", "bot.log")

# ─── SAFETY SWITCHES ──────────────────────────────────────────────────────────

# Set to True to run without placing real trades (for testing)
DRY_RUN             = os.getenv("DRY_RUN", "True").lower() == "true"

# Maximum total daily loss before bot stops trading
MAX_DAILY_LOSS      = float(os.getenv("MAX_DAILY_LOSS", "50.0"))  # $50


def validate_config():
    """Check that required credentials are set."""
    missing = []
    if not POLY_API_KEY:
        missing.append("POLY_API_KEY")
    if not POLY_API_SECRET:
        missing.append("POLY_API_SECRET")
    if not POLY_API_PASSPHRASE:
        missing.append("POLY_API_PASSPHRASE")
    if not PRIVATE_KEY:
        missing.append("PRIVATE_KEY")
    if missing:
        print(f"⚠️  Missing credentials: {', '.join(missing)}")
        print("   Add them to your .env file. See .env.example for reference.")
        return False
    return True
