"""
🌙 MoonDev Polymarket Late-Game Lock Bot
=========================================
Strategy: Wait until a sports game is essentially decided,
then buy the winning team on Polymarket before odds fully catch up.

Examples:
  ⚾ Baseball: Team up 3+ runs in the 8th inning
  🏀 Basketball: Team up 15+ pts with 2 min left in Q4

Usage:
  python bot.py              # Dry run (no real trades)
  python bot.py --live       # Real money mode
  python bot.py --scan-only  # Just show live games & signals
  python bot.py --once       # Run one cycle then exit
"""

import logging
import time
import argparse
import sys
from datetime import datetime

import config
from sports_data import SportsDataFetcher
from market_scanner import SportsMarketScanner
from strategy import LateGameLockStrategy
from trader import PolymarketTrader

# ─── LOGGING ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL, logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(config.LOG_FILE),
    ],
)
logger = logging.getLogger(__name__)


def print_banner():
    print("""
╔══════════════════════════════════════════════════════╗
║      🌙 MoonDev Late-Game Lock Bot 🔒                ║
║   Trade when the outcome is already decided           ║
╚══════════════════════════════════════════════════════╝
""")


def print_game_summary(games):
    """Print a clean summary of all live games."""
    if not games:
        print("  No live games right now.\n")
        return

    sports_emoji = {
        "baseball":   "⚾",
        "basketball": "🏀",
        "football":   "🏈",
        "soccer":     "⚽",
        "hockey":     "🏒",
    }

    for g in games:
        if g.is_final:
            continue
        emoji = sports_emoji.get(g.sport, "🏟")
        lead  = abs(g.home_score - g.away_score)
        lock  = " 🔒" if lead >= 3 else ""
        print(
            f"  {emoji} {g.away_team} {g.away_score} @ "
            f"{g.home_team} {g.home_score} | "
            f"{g.period} — {g.time_remaining}{lock}"
        )
    print()


def run_cycle(
    fetcher:    SportsDataFetcher,
    scanner:    SportsMarketScanner,
    strategy:   LateGameLockStrategy,
    trader:     PolymarketTrader,
    scan_only:  bool = False,
):
    """One full scan-analyze-trade cycle."""

    logger.info(f"\n{'─'*55}")
    logger.info(f"🔄 Scan at {datetime.now().strftime('%H:%M:%S')}")

    balance = trader.get_balance() if trader.connected else 100.0
    logger.info(f"💰 Balance: ${balance:.2f} USDC")

    # 1. Get all live games
    live_games = fetcher.get_all_live_games()
    active     = [g for g in live_games if not g.is_final]

    logger.info(f"🏟  {len(active)} active games:")
    print_game_summary(active)

    if not active:
        logger.info("No live games — waiting for next scan.")
        return

    # 2. Match games to Polymarket markets
    matched = scanner.scan_for_matched_games(active)

    if not matched:
        logger.info("No matching Polymarket markets found for live games.")
        return

    # 3. Generate trade signals
    signals = []
    for game, market, price in matched:
        signal = strategy.generate_signal(game, market, price, balance)
        if signal:
            signals.append(signal)

    if not signals:
        logger.info("😴 No lock signals found this cycle — games not decided enough yet.")
        return

    # 4. Print signals
    logger.info(f"\n🎯 LOCK SIGNALS FOUND: {len(signals)}")
    for i, s in enumerate(signals, 1):
        logger.info(
            f"\n  {i}. {s.question[:65]}\n"
            f"     Side: {s.side} | Bet: ${s.bet_size:.2f} | "
            f"Market odds: {s.current_price:.0%} → True prob: {s.true_win_prob:.0%} "
            f"(Edge: {s.edge:.0%})\n"
            f"     📋 {s.reason}"
        )

    if scan_only:
        logger.info("\nℹ️  Scan-only mode: signals found but no trades placed.")
        return

    # 5. Execute best signal
    best = max(signals, key=lambda s: s.edge)
    logger.info(f"\n🚀 Executing best signal (edge: {best.edge:.0%})...")
    success = trader.execute_trade(best)
    if success:
        strategy.trade_count += 1


def main():
    parser = argparse.ArgumentParser(description="🌙 Late-Game Lock Bot")
    parser.add_argument("--live",      action="store_true", help="Enable live trading")
    parser.add_argument("--scan-only", action="store_true", help="Scan only, no trades")
    parser.add_argument("--once",      action="store_true", help="Run one cycle then exit")
    args = parser.parse_args()

    print_banner()

    config.DRY_RUN = not args.live
    mode_label = "🔴 LIVE" if args.live else "🔵 DRY RUN"
    logger.info(f"{mode_label} mode | Max bet: ${config.MAX_BET_SIZE} | "
                f"Min edge: {config.MIN_EDGE:.0%} | "
                f"Scan every: {config.SCAN_INTERVAL}s")

    fetcher  = SportsDataFetcher()
    scanner  = SportsMarketScanner()
    strategy = LateGameLockStrategy()
    trader   = PolymarketTrader()

    if not args.scan_only:
        trader.connect()
        if not trader.connected and args.live:
            logger.error("❌ Cannot go live without a connection. Check your .env credentials.")
            sys.exit(1)

    try:
        while True:
            run_cycle(fetcher, scanner, strategy, trader, scan_only=args.scan_only)

            if args.once:
                logger.info("✅ Done.")
                break

            logger.info(f"⏳ Next scan in {config.SCAN_INTERVAL}s...")
            time.sleep(config.SCAN_INTERVAL)

    except KeyboardInterrupt:
        logger.info("\n👋 Bot stopped.")
        if trader.connected and not config.DRY_RUN:
            trader.cancel_all_orders()

    except Exception as e:
        logger.error(f"💥 Unexpected error: {e}", exc_info=True)
        if trader.connected and not config.DRY_RUN:
            trader.cancel_all_orders()
        raise


if __name__ == "__main__":
    main()
