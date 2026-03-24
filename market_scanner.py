"""
Sports Market Scanner
Finds live Polymarket sports markets that match active games.
"""

import requests
import logging
from typing import List, Dict, Optional
from strategy import GameState
import config

logger = logging.getLogger(__name__)

GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"

# Keywords to identify sports markets on Polymarket
SPORT_KEYWORDS = [
    # Baseball
    "win", "mlb", "world series", "pennant", "baseball",
    # Basketball
    "nba", "basketball", "playoffs",
    # Football
    "nfl", "super bowl", "football", "touchdown",
    # Soccer
    "mls", "soccer", "football", "premier league", "la liga",
    # Hockey
    "nhl", "hockey", "stanley cup",
    # Generic
    "game", "match", "series",
]


class SportsMarketScanner:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "PolymarketBot/1.0"})

    def get_sports_markets(self, limit: int = 200) -> List[Dict]:
        """Fetch active sports markets from Polymarket."""
        try:
            resp = self.session.get(
                f"{GAMMA_API}/markets",
                params={
                    "active":     "true",
                    "closed":     "false",
                    "limit":      limit,
                    "tag_slug":   "sports",
                },
                timeout=15,
            )
            resp.raise_for_status()
            markets = resp.json()
            logger.info(f"📡 Fetched {len(markets)} sports markets")
            return markets
        except Exception as e:
            logger.error(f"Error fetching markets: {e}")
            return []

    def get_market_price(self, token_id: str) -> float:
        """Get current YES price for a market token."""
        try:
            resp = self.session.get(
                f"{CLOB_API}/midpoint",
                params={"token_id": token_id},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            return float(data.get("mid", 0.5))
        except Exception:
            return 0.5

    def match_game_to_market(
        self, game: GameState, markets: List[Dict]
    ) -> Optional[Dict]:
        """
        Find the Polymarket market that corresponds to a live game.
        Matches by looking for both team names in the market question.
        """
        home = game.home_team.lower()
        away = game.away_team.lower()

        # Also try short team names (e.g. "Lakers" from "Los Angeles Lakers")
        home_short = home.split()[-1]
        away_short = away.split()[-1]

        for market in markets:
            question = market.get("question", "").lower()

            # Check if both teams are mentioned
            home_match = home in question or home_short in question
            away_match = away in question or away_short in question

            if home_match and away_match:
                logger.info(
                    f"✅ Matched: {game.home_team} vs {game.away_team} "
                    f"→ '{market.get('question', '')[:60]}'"
                )
                return market

        logger.debug(f"No market found for {game.away_team} @ {game.home_team}")
        return None

    def get_current_price(self, market: Dict) -> float:
        """Get the current YES probability for a market."""
        # Try from market data first (faster)
        outcome_prices = market.get("outcomePrices", [])
        if outcome_prices:
            try:
                return float(outcome_prices[0])
            except (ValueError, TypeError):
                pass

        # Fall back to CLOB API
        tokens = market.get("tokens", [])
        if tokens:
            token_id = tokens[0].get("token_id", "")
            if token_id:
                return self.get_market_price(token_id)

        return 0.5

    def scan_for_matched_games(
        self, live_games: List[GameState]
    ) -> List[tuple[GameState, Dict, float]]:
        """
        Match live games to Polymarket markets.
        Returns list of (game, market, current_price) tuples.
        """
        if not live_games:
            return []

        markets = self.get_sports_markets()
        if not markets:
            logger.warning("No sports markets found on Polymarket")
            return []

        matched = []
        for game in live_games:
            if game.is_final:
                continue

            market = self.match_game_to_market(game, markets)
            if market:
                price = self.get_current_price(market)
                matched.append((game, market, price))

        logger.info(
            f"🎯 Matched {len(matched)}/{len(live_games)} live games "
            f"to Polymarket markets"
        )
        return matched
