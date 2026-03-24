"""
kalshi_bot.py
=============
Main runner for the Kalshi trading bot.
Runs two strategies simultaneously:

  1. SPORTS  — Late-game lock (ESPN live scores + Kalshi sports markets)
  2. WEATHER — Forecast edge   (Open-Meteo forecasts + Kalshi weather markets)

Usage:
  python kalshi_bot.py              # Run full bot (dry run by default)
  python kalshi_bot.py --live       # Run with real money
  python kalshi_bot.py --once       # Single scan then exit
  python kalshi_bot.py --sports     # Sports strategy only
  python kalshi_bot.py --weather    # Weather strategy only
  python kalshi_bot.py --scan-only  # Print opportunities without trading

Setup:
  1. python kalshi_trader.py --generate-keys
  2. Upload kalshi_public_key.pem at https://kalshi.com/profile/api-keys
  3. Copy Key ID to .env as KALSHI_API_KEY_ID
  4. Set KALSHI_PRIVATE_KEY_PATH in .env (default: kalshi_private_key.pem)
  5. python kalshi_bot.py --scan-only   ← test it first!
"""

import time
import logging
import argparse
from datetime import datetime

from kalshi_trader import KalshiTrader
from kalshi_market_scanner import KalshiSportsScanner
from kalshi_weather import KalshiWeatherStrategy
from strategy import LateGameLockStrategy

# ── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler("kalshi_bot.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("kalshi_bot")

# ── Config ────────────────────────────────────────────────────────────────────
SCAN_INTERVAL_SECONDS = 300    # Run a cycle every 5 minutes
MAX_DAILY_LOSS_USD    = 50.00  # Stop trading if we lose more than this today
MAX_BET_SIZE_USD      = 10.00  # Hard cap per individual bet
MIN_SPORTS_EDGE       = 0.05   # 5% minimum edge for sports trades
MIN_WEATHER_EDGE      = 0.08   # 8% minimum edge for weather trades


# ── Bot class ─────────────────────────────────────────────────────────────────

class KalshiBot:

    def __init__(self, dry_run: bool = True,
                 run_sports: bool = True,
                 run_weather: bool = True,
                 scan_only: bool = False):

        self.dry_run    = dry_run
        self.scan_only  = scan_only
        self.run_sports = run_sports
        self.run_weather = run_weather

        # Core modules
        self.trader          = KalshiTrader(dry_run=dry_run)
        self.sports_scanner  = KalshiSportsScanner(self.trader)
        self.sports_strategy = LateGameLockStrategy(
            min_edge=MIN_SPORTS_EDGE,
            max_bet=MAX_DAILY_LOSS_USD
        )
        self.weather_strategy = KalshiWeatherStrategy(
            trader=self.trader,
            min_edge=MIN_WEATHER_EDGE,
            max_bet=MAX_BET_SIZE_USD,
        )

        # Daily tracking
        self.daily_pnl       = 0.0
        self.trades_today    = 0
        self.start_balance   = 0.0
        self.cycle_count     = 0

    # ── Safety checks ─────────────────────────────────────────────────────────

    def _check_daily_loss_limit(self) -> bool:
        """Return True if we're still within the daily loss limit."""
        if self.daily_pnl < -MAX_DAILY_LOSS_USD:
            logger.warning(
                f"Daily loss limit hit: ${self.daily_pnl:.2f}. "
                f"Stopping trades for today."
            )
            return False
        return True

    # ── Sports cycle ──────────────────────────────────────────────────────────

    def run_sports_cycle(self):
        """
        1. Fetch live games from ESPN
        2. Match games to Kalshi markets
        3. Run late-game lock strategy on matches
        4. Execute best signal
        """
        logger.info("── Sports scan ──────────────────────────────")
        opportunities = self.sports_scanner.scan_for_opportunities()

        if not opportunities:
            logger.info("No sports opportunities found.")
            return

        best_signal = None
        best_edge   = 0

        for opp in opportunities:
            game   = opp["game"]
            ticker = opp["ticker"]
            side   = opp["side"]
            yes_price = opp["yes_price"]

            # Determine which price to use based on side
            market_price = yes_price if side == "yes" else (1 - yes_price)

            # Generate late-game lock signal
            signal = self.sports_strategy.generate_signal(game, market_price)
            if not signal:
                continue

            # Signal has its own edge; pick the best one
            if signal.edge > best_edge:
                best_edge = signal.edge
                best_signal = (signal, ticker, side, opp)

        if best_signal:
            signal, ticker, side, opp = best_signal
            g = opp["game"]
            logger.info(
                f"🏆 SPORTS SIGNAL: {g.home_team} {g.home_score}–{g.away_score} "
                f"{g.away_team} | {g.period} {g.clock}"
            )
            logger.info(
                f"   Market: {opp['market_title']}"
            )
            logger.info(
                f"   Win prob: {signal.win_prob:.0%} | "
                f"Kalshi price: {signal.market_price:.0%} | "
                f"Edge: {signal.edge:+.0%} | Bet ${signal.bet_size:.2f} {side.upper()}"
            )

            if not self.scan_only and self._check_daily_loss_limit():
                self.trader.place_market_order(ticker, side, signal.bet_size)
                self.trades_today += 1
        else:
            logger.info("No qualifying sports signals (edge below threshold).")

    # ── Weather cycle ─────────────────────────────────────────────────────────

    def run_weather_cycle(self):
        """
        1. Scan Kalshi weather markets
        2. Compare to Open-Meteo forecasts
        3. Execute highest-edge weather trade
        """
        logger.info("── Weather scan ─────────────────────────────")
        signals = self.weather_strategy.scan()

        if not signals:
            logger.info("No weather edges found.")
            return

        logger.info(f"Found {len(signals)} weather edge(s):")
        for sig in signals[:3]:
            logger.info(
                f"  ⛅ [{sig.side.upper()}] {sig.market_title[:55]} "
                f"| Model={sig.model_prob:.0%} Kalshi={sig.kalshi_price:.0%} "
                f"Edge={sig.edge:+.0%} | ${sig.bet_size_usd:.2f}"
            )

        if not self.scan_only and self._check_daily_loss_limit():
            executed = self.weather_strategy.execute_best(signals)
            if executed:
                self.trades_today += 1

    # ── Main cycle ────────────────────────────────────────────────────────────

    def run_cycle(self):
        self.cycle_count += 1
        now = datetime.now().strftime("%H:%M:%S")
        logger.info(f"\n{'='*55}")
        logger.info(f"Kalshi Bot Cycle #{self.cycle_count} | {now}")
        logger.info(f"Mode: {'DRY RUN' if self.dry_run else '🔴 LIVE'} | "
                    f"Trades today: {self.trades_today} | "
                    f"Daily P&L: ${self.daily_pnl:+.2f}")
        logger.info(f"{'='*55}")

        if self.run_sports:
            try:
                self.run_sports_cycle()
            except Exception as e:
                logger.error(f"Sports cycle error: {e}", exc_info=True)

        if self.run_weather:
            try:
                self.run_weather_cycle()
            except Exception as e:
                logger.error(f"Weather cycle error: {e}", exc_info=True)

    # ── Run loop ──────────────────────────────────────────────────────────────

    def start(self, run_once: bool = False):
        mode = "DRY RUN" if self.dry_run else "LIVE"
        logger.info(f"\n{'#'*55}")
        logger.info(f"  Kalshi Bot Starting — {mode} mode")
        logger.info(f"  Strategies: "
                    f"{'Sports ' if self.run_sports else ''}"
                    f"{'Weather' if self.run_weather else ''}")
        logger.info(f"  Scan interval: {SCAN_INTERVAL_SECONDS}s")
        logger.info(f"  Max daily loss: ${MAX_DAILY_LOSS_USD}")
        logger.info(f"{'#'*55}\n")

        # Get starting balance
        try:
            self.start_balance = self.trader.get_balance()
            logger.info(f"Starting balance: ${self.start_balance:.2f}")
        except Exception as e:
            logger.warning(f"Could not fetch balance: {e}")

        if run_once:
            self.run_cycle()
            return

        while True:
            self.run_cycle()
            logger.info(f"Sleeping {SCAN_INTERVAL_SECONDS}s until next scan...")
            time.sleep(SCAN_INTERVAL_SECONDS)


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Kalshi AI Trading Bot — Sports + Weather strategies"
    )
    parser.add_argument(
        "--live", action="store_true",
        help="Run with real money (default: dry run)"
    )
    parser.add_argument(
        "--once", action="store_true",
        help="Run a single scan cycle then exit"
    )
    parser.add_argument(
        "--scan-only", action="store_true",
        help="Scan and print opportunities without placing orders"
    )
    parser.add_argument(
        "--sports", action="store_true",
        help="Run sports strategy only"
    )
    parser.add_argument(
        "--weather", action="store_true",
        help="Run weather strategy only"
    )
    args = parser.parse_args()

    dry_run     = not args.live
    scan_only   = args.scan_only
    run_sports  = True
    run_weather = True

    # If only one strategy flag set, disable the other
    if args.sports and not args.weather:
        run_weather = False
    if args.weather and not args.sports:
        run_sports = False

    bot = KalshiBot(
        dry_run=dry_run,
        run_sports=run_sports,
        run_weather=run_weather,
        scan_only=scan_only,
    )
    bot.start(run_once=args.once or args.scan_only)


if __name__ == "__main__":
    main()
