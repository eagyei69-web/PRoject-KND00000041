"""
Live Sports Data Fetcher
Uses ESPN's public API (free, no key required) to get real-time scores.
Supports: MLB, NBA, NFL, MLS/Soccer, NHL
"""

import requests
import logging
import re
from typing import List, Optional
from strategy import GameState

logger = logging.getLogger(__name__)

ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports"

LEAGUES = {
    "baseball":   f"{ESPN_BASE}/baseball/mlb/scoreboard",
    "basketball": f"{ESPN_BASE}/basketball/nba/scoreboard",
    "football":   f"{ESPN_BASE}/football/nfl/scoreboard",
    "soccer":     f"{ESPN_BASE}/soccer/usa.1/scoreboard",   # MLS
    "hockey":     f"{ESPN_BASE}/hockey/nhl/scoreboard",
}


class SportsDataFetcher:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "Mozilla/5.0"})

    def get_live_games(self, sport: str) -> List[GameState]:
        """Fetch all currently live games for a sport."""
        url = LEAGUES.get(sport)
        if not url:
            logger.warning(f"Unknown sport: {sport}")
            return []

        try:
            resp = self.session.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            logger.error(f"Failed to fetch {sport} data: {e}")
            return []

        games = []
        for event in data.get("events", []):
            game = self._parse_event(event, sport)
            if game:
                games.append(game)

        live = [g for g in games if not g.is_final]
        logger.info(f"🏟  {sport.title()}: {len(live)} live games found")
        return games

    def get_all_live_games(self) -> List[GameState]:
        """Fetch live games across all supported sports."""
        all_games = []
        for sport in LEAGUES:
            all_games.extend(self.get_live_games(sport))
        return all_games

    def _parse_event(self, event: dict, sport: str) -> Optional[GameState]:
        """Parse an ESPN event into a GameState object."""
        try:
            competitions = event.get("competitions", [])
            if not competitions:
                return None

            comp        = competitions[0]
            competitors = comp.get("competitors", [])
            if len(competitors) < 2:
                return None

            # Identify home and away
            home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
            away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

            home_team  = home.get("team", {}).get("displayName", "Home")
            away_team  = away.get("team", {}).get("displayName", "Away")
            home_score = int(home.get("score", 0) or 0)
            away_score = int(away.get("score", 0) or 0)

            # Game status
            status     = event.get("status", {})
            status_type = status.get("type", {})
            is_final   = status_type.get("completed", False)
            period_str = status.get("period", "")
            clock_str  = status.get("displayClock", "0:00")

            # Parse time remaining in seconds
            secs_remaining = self._parse_clock(clock_str, sport)

            # Format period label
            period_label = self._format_period(sport, period_str, status)

            return GameState(
                sport               = sport,
                home_team           = home_team,
                away_team           = away_team,
                home_score          = home_score,
                away_score          = away_score,
                period              = period_label,
                time_remaining      = clock_str,
                time_remaining_secs = secs_remaining,
                is_final            = is_final,
                game_id             = event.get("id", ""),
            )

        except Exception as e:
            logger.debug(f"Error parsing event: {e}")
            return None

    def _parse_clock(self, clock_str: str, sport: str) -> int:
        """Convert a clock string like '1:45' to total seconds remaining."""
        try:
            if ":" in clock_str:
                parts = clock_str.split(":")
                minutes = int(parts[0])
                seconds = int(parts[1])
                return minutes * 60 + seconds
            elif clock_str.isdigit():
                # Soccer: clock shows elapsed minutes
                elapsed = int(clock_str)
                if sport == "soccer":
                    return max((90 - elapsed) * 60, 0)
                return int(clock_str) * 60
        except Exception:
            pass
        return 0

    def _format_period(self, sport: str, period: int, status: dict) -> str:
        """Return a human-readable period string."""
        period_names = {
            "baseball":   {1:"1st",2:"2nd",3:"3rd",4:"4th",5:"5th",
                           6:"6th",7:"7th",8:"8th",9:"9th",10:"10th",11:"11th"},
            "basketball": {1:"Q1",2:"Q2",3:"Q3",4:"Q4"},
            "football":   {1:"Q1",2:"Q2",3:"Q3",4:"Q4"},
            "hockey":     {1:"P1",2:"P2",3:"P3"},
            "soccer":     {},
        }

        names = period_names.get(sport, {})
        if sport == "soccer":
            clock = status.get("displayClock", "0")
            mins  = re.findall(r"\d+", clock)
            return f"{mins[0]}'" if mins else "?"

        return names.get(period, str(period))

    def print_live_games(self):
        """Print a summary of all live games (for testing)."""
        games = self.get_all_live_games()
        if not games:
            print("No live games right now.")
            return

        print(f"\n{'─'*60}")
        print(f"{'LIVE GAMES':^60}")
        print(f"{'─'*60}")
        for g in games:
            if not g.is_final:
                lead = abs(g.home_score - g.away_score)
                status = "🔒" if lead >= 3 else "  "
                print(
                    f"{status} [{g.sport[:4].upper()}] "
                    f"{g.away_team} {g.away_score} @ "
                    f"{g.home_team} {g.home_score} | "
                    f"{g.period} {g.time_remaining}"
                )
        print(f"{'─'*60}\n")


if __name__ == "__main__":
    # Test: print all live games
    fetcher = SportsDataFetcher()
    fetcher.print_live_games()
