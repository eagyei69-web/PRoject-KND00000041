"""
kalshi_market_scanner.py
========================
Scans Kalshi's open sports markets and matches them to live ESPN game data.
Used by kalshi_bot.py to find tradeable sports opportunities.
"""

import re
import logging
from typing import Optional
from kalshi_trader import KalshiTrader
from sports_data import SportsDataFetcher, GameState

logger = logging.getLogger(__name__)


# ── Team name normalisation ───────────────────────────────────────────────────

# Map common abbreviations / nicknames to canonical names
TEAM_ALIASES = {
    # NBA
    "golden state": "warriors", "gsw": "warriors",
    "los angeles lakers": "lakers", "lal": "lakers",
    "los angeles clippers": "clippers", "lac": "clippers",
    "boston": "celtics", "bos": "celtics",
    "new york": "knicks", "nyk": "knicks",
    "miami": "heat", "mia": "heat",
    "chicago": "bulls", "chi": "bulls",
    "denver": "nuggets", "den": "nuggets",
    "milwaukee": "bucks", "mil": "bucks",
    "phoenix": "suns", "phx": "suns",
    "philadelphia": "76ers", "phi": "76ers",
    "oklahoma city": "thunder", "okc": "thunder",
    "minnesota": "timberwolves", "min": "timberwolves",
    "dallas": "mavericks", "dal": "mavericks",
    "new orleans": "pelicans", "nop": "pelicans",
    "memphis": "grizzlies", "mem": "grizzlies",
    "indiana": "pacers", "ind": "pacers",
    "cleveland": "cavaliers", "cle": "cavaliers",
    "brooklyn": "nets", "bkn": "nets",
    "toronto": "raptors", "tor": "raptors",
    "sacramento": "kings", "sac": "kings",
    "portland": "blazers", "por": "blazers",
    "utah": "jazz", "uta": "jazz",
    "san antonio": "spurs", "sas": "spurs",
    "houston": "rockets", "hou": "rockets",
    "atlanta": "hawks", "atl": "hawks",
    "charlotte": "hornets", "cha": "hornets",
    "washington": "wizards", "was": "wizards",
    "detroit": "pistons", "det": "pistons",
    "orlando": "magic", "orl": "magic",
    # NFL
    "new england": "patriots", "ne": "patriots",
    "kansas city": "chiefs", "kc": "chiefs",
    "green bay": "packers", "gb": "packers",
    "san francisco": "49ers", "sf": "49ers",
    "buffalo": "bills", "buf": "bills",
    "baltimore": "ravens", "bal": "ravens",
    "cincinnati": "bengals", "cin": "bengals",
    "las vegas": "raiders", "lv": "raiders",
    "seattle": "seahawks", "sea": "seahawks",
    "tampa bay": "buccaneers", "tb": "buccaneers",
    "jacksonville": "jaguars", "jax": "jaguars",
    "tennessee": "titans", "ten": "titans",
    "pittsburgh": "steelers", "pit": "steelers",
    "los angeles rams": "rams", "lar": "rams",
    "los angeles chargers": "chargers", "lac_nfl": "chargers",
    "arizona": "cardinals", "ari": "cardinals",
    "new york giants": "giants", "nyg": "giants",
    "new york jets": "jets", "nyj": "jets",
    # MLB
    "new york yankees": "yankees", "nyy": "yankees",
    "new york mets": "mets", "nym": "mets",
    "los angeles dodgers": "dodgers", "lad": "dodgers",
    "los angeles angels": "angels", "laa": "angels",
    "chicago cubs": "cubs", "chc": "cubs",
    "chicago white sox": "white sox", "cws": "white sox",
    "boston red sox": "red sox", "bos_mlb": "red sox",
    "san francisco giants": "giants_mlb", "sfg": "giants_mlb",
    "st louis": "cardinals_mlb", "stl": "cardinals_mlb",
    "houston astros": "astros", "hou_mlb": "astros",
    "atlanta braves": "braves", "atl_mlb": "braves",
    "toronto blue jays": "blue jays", "tor_mlb": "blue jays",
    "seattle mariners": "mariners", "sea_mlb": "mariners",
    "minnesota twins": "twins", "min_mlb": "twins",
    "philadelphia phillies": "phillies", "phi_mlb": "phillies",
}


def _normalise(text: str) -> str:
    """Lowercase, strip punctuation, expand aliases."""
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9 ]", "", text)
    return TEAM_ALIASES.get(text, text)


def _team_in_title(team_name: str, title: str) -> bool:
    """Check if a team name (or alias) appears in a market title."""
    norm_title = _normalise(title)
    norm_team = _normalise(team_name)
    # Direct match
    if norm_team in norm_title:
        return True
    # Word-level partial match (last word of team name)
    last_word = norm_team.split()[-1] if norm_team.split() else norm_team
    if len(last_word) >= 4 and last_word in norm_title:
        return True
    return False


# ── Scanner ───────────────────────────────────────────────────────────────────

class KalshiSportsScanner:
    """
    Matches live ESPN game states to open Kalshi sports markets.
    Returns (game, market_ticker, yes_price) tuples for tradeable opportunities.
    """

    # Kalshi series tickers for each sport
    SPORT_SERIES = {
        "basketball": ["NBA", "NCAAB"],
        "baseball": ["MLB"],
        "football": ["NFL", "NCAAF"],
        "hockey": ["NHL"],
        "soccer": ["MLS", "SOCCER"],
    }

    def __init__(self, trader: KalshiTrader):
        self.trader = trader
        self.fetcher = SportsDataFetcher()
        self._market_cache: list = []
        self._cache_ts: float = 0
        self._cache_ttl: float = 120  # refresh every 2 minutes

    # ── Market fetching ───────────────────────────────────────────────────────

    def _fetch_sports_markets(self) -> list:
        """Fetch open sports markets from Kalshi (cached)."""
        import time
        now = time.time()
        if self._market_cache and (now - self._cache_ts) < self._cache_ttl:
            return self._market_cache

        markets = []
        # Fetch by common sports series tickers
        for sport, series_list in self.SPORT_SERIES.items():
            for series in series_list:
                try:
                    batch = self.trader.get_markets(status="open", series_ticker=series, limit=100)
                    markets.extend(batch)
                except Exception as e:
                    logger.debug(f"No markets for series {series}: {e}")

        # Also try a broader fetch if lists are small
        if len(markets) < 10:
            try:
                broader = self.trader.get_markets(status="open", limit=200)
                # Filter to likely sports markets
                sports_keywords = ["nba", "nfl", "mlb", "nhl", "mls", "win", "game",
                                   "score", "beat", "match", "championship"]
                for m in broader:
                    title = m.get("title", "").lower()
                    if any(kw in title for kw in sports_keywords):
                        if m not in markets:
                            markets.append(m)
            except Exception as e:
                logger.debug(f"Broader market fetch failed: {e}")

        self._market_cache = markets
        self._cache_ts = now
        logger.info(f"Fetched {len(markets)} open Kalshi sports markets")
        return markets

    # ── Game→Market matching ──────────────────────────────────────────────────

    def match_game_to_market(self, game: GameState) -> Optional[dict]:
        """
        Find the best Kalshi market for a live game.
        Returns the market dict or None.
        """
        markets = self._fetch_sports_markets()
        home = game.home_team
        away = game.away_team

        best_market = None
        best_score = 0

        for market in markets:
            title = market.get("title", "")
            score = 0

            home_found = _team_in_title(home, title)
            away_found = _team_in_title(away, title)

            if home_found and away_found:
                score = 2  # perfect match
            elif home_found or away_found:
                score = 1  # partial match

            # Prefer "win" markets over totals/spreads
            if "win" in title.lower() or "beat" in title.lower():
                score += 0.5

            # Must have volume
            volume = market.get("volume", 0) or 0
            if volume < 100:
                continue

            if score > best_score:
                best_score = score
                best_market = market

        if best_market and best_score >= 1.5:
            logger.info(
                f"Matched '{home} vs {away}' → '{best_market.get('title')}' "
                f"(score={best_score})"
            )
            return best_market

        logger.debug(f"No Kalshi market found for {home} vs {away}")
        return None

    # ── Determine trade side ──────────────────────────────────────────────────

    def get_trade_side(self, game: GameState, market: dict) -> str:
        """
        Determine whether to buy YES or NO based on which team is leading
        and which team the market title refers to.

        Returns "yes" or "no".
        """
        title = market.get("title", "").lower()
        leading_team = game.home_team if game.home_score > game.away_score else game.away_team

        # If the leading team appears in the title, bet YES
        if _team_in_title(leading_team, title):
            return "yes"
        # Otherwise the market is about the losing team — bet NO
        return "no"

    # ── Main scan ─────────────────────────────────────────────────────────────

    def scan_for_opportunities(self) -> list:
        """
        Fetch all live games, match to Kalshi markets.
        Returns list of (game, ticker, yes_price, side) tuples.
        """
        opportunities = []
        live_games = self.fetcher.get_all_live_games()

        if not live_games:
            logger.info("No live games right now.")
            return []

        logger.info(f"Scanning {len(live_games)} live games against Kalshi markets...")

        for game in live_games:
            market = self.match_game_to_market(game)
            if not market:
                continue

            ticker = market.get("ticker", "")
            if not ticker:
                continue

            # Get current yes price (0–1 scale)
            yes_ask = market.get("yes_ask", 50)
            yes_price = yes_ask / 100

            side = self.get_trade_side(game, market)

            opportunities.append({
                "game": game,
                "ticker": ticker,
                "market_title": market.get("title", ""),
                "yes_price": yes_price,
                "side": side,
                "volume": market.get("volume", 0),
            })

        logger.info(f"Found {len(opportunities)} matched opportunities.")
        return opportunities


# ── Quick test ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    trader = KalshiTrader(dry_run=True)
    scanner = KalshiSportsScanner(trader)
    opps = scanner.scan_for_opportunities()
    if opps:
        for opp in opps:
            g = opp["game"]
            print(
                f"\n🏆 {g.home_team} {g.home_score} – {g.away_score} {g.away_team} "
                f"| {g.sport} | {g.period} {g.clock}"
            )
            print(f"   📊 Kalshi: {opp['market_title']}")
            print(f"   💰 YES price: {opp['yes_price']:.0%} | Side: {opp['side'].upper()}")
    else:
        print("No matched opportunities right now. Check back during live games.")
