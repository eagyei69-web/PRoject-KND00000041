# 🌙 MoonDev Polymarket Trading Bot - Setup Guide

## Quick Start (5 Steps)

### Step 1: Install Python Dependencies
```bash
pip install -r requirements.txt
```

### Step 2: Create Your .env File
```bash
cp .env.example .env
```
Then open `.env` and fill in your credentials (see below).

### Step 3: Get Your Polymarket API Keys
1. Go to **https://polymarket.com/settings**
2. Click **"API Keys"** tab
3. Click **"Create New Key"**
4. Copy your **API Key**, **Secret**, and **Passphrase** into `.env`

### Step 4: Add Your Wallet Private Key
- Open **MetaMask** → click the 3 dots → **Account Details** → **Export Private Key**
- Paste it into `.env` as `PRIVATE_KEY`
- Also add your wallet address as `WALLET_ADDRESS`

### Step 5: Run the Bot
```bash
# Test mode first (no real trades)
python bot.py --scan-only

# Dry run (scans + logs trades but doesn't execute)
python bot.py

# Go live (real money - make sure you're ready!)
python bot.py --live
```

---

## File Structure

```
Algorithmic Trade BOT/
├── bot.py            ← Main runner (start here)
├── strategy.py       ← MoonDev momentum strategy logic
├── market_scanner.py ← Fetches & filters Polymarket markets
├── trader.py         ← Places orders via Polymarket API
├── config.py         ← All settings & parameters
├── .env              ← Your secret credentials (never share!)
├── .env.example      ← Template for .env
├── requirements.txt  ← Python dependencies
└── bot.log           ← Auto-generated trade log
```

---

## Strategy Overview (MoonDev Style)

The bot uses **momentum-based trading**:

1. **Scans** all active Polymarket markets every 5 minutes
2. **Filters** for markets with sufficient volume and probabilities not at extremes
3. **Calculates momentum** — is the YES probability trending up or down?
4. **Finds edge** — how strong and consistent is the trend?
5. **Sizes position** using a fractional Kelly criterion (conservative)
6. **Places trade** in the direction of momentum if edge > 5%

---

## Safety Features

- `DRY_RUN=True` by default — won't place real trades until you explicitly enable live mode
- `MAX_DAILY_LOSS=$50` — bot stops trading if you lose more than this in a day
- `MAX_BET_SIZE=$10` — no single bet larger than this
- `MAX_RISK_PCT=5%` — never risk more than 5% of balance per trade
- Emergency stop on Ctrl+C cancels all open orders automatically

---

## Tuning Parameters (config.py / .env)

| Parameter | Default | Description |
|-----------|---------|-------------|
| `MAX_BET_SIZE` | $10 | Max per trade |
| `MIN_EDGE` | 5% | Min edge to trade |
| `MIN_VOLUME` | $1000 | Min market volume |
| `MOMENTUM_THRESHOLD` | 0.6 | Min momentum score (0-1) |
| `SCAN_INTERVAL` | 300s | How often to scan |
| `MAX_DAILY_LOSS` | $50 | Daily loss limit |

---

## Adding the MoonDev API Key (when you have it)

Once you get your MoonDev API key (from moondev.com live stream), add it to `.env`:
```
MOONDEV_API_KEY=your_key_here
```
This unlocks premium data feeds that can improve signal quality.

---

## ⚠️ Disclaimer
This bot is for educational purposes. Prediction market trading involves risk.
Always start with small amounts and never trade more than you can afford to lose.
