"""
Late-Game Lock Strategy for Polymarket Sports Markets
------------------------------------------------------
Core idea (Sandrine's strategy):
  Wait until a game is essentially decided, then buy the winning team's
  market on Polymarket before the odds fully catch up.

Triggers:
  ⚾ Baseball  — Lead >= 3 runs, inning >= 7 (or lead >= 5, inning >= 6)
  🏀 Basketball — Lead >= 15 pts, time <= 2 min remaining in 4th quarter
  🏈 Football   — Lead >= 14 pts, time <= 4 min remaining in 4th quarter
  ⚽ Soccer     — Lead >= 2 goals, time >= 75 min
  🏒 Hockey     — Lead >= 2 goals, period = 3rd, time <= 5 min remaining

The edge: Polymarket odds often lag real-time game state.
A team that's 95% likely to win may only be priced at 80% on Polymarket.
That 15% gap is our profit opportunity.
"""

import logging
from dataclasses import dataclass
from typing import Optional
import config

logger = logging.getLogger(__name__)


@dataclass
class GameState:
    """Current state of a live sports game."""
    sport: str              # 'baseball', 'basketball', 'football', 'soccer', 'hockey'
    home_team: str
    away_team: str
    home_score: int
    away_score: int
    period: str             # '7th', 'Q4', '4th', '75th', '3rd', etc.
    time_remaining: str     # e.g. '1:45', '2:00', '4th' etc.
    time_remaining_secs: int  # seconds left in the period/game
    is_final: bool
    game_id: str


@dataclass
class TradeSignal:
    """A trade opportunity identified by the strategy."""
    market_id: str
    question: str
    side: str               # 'YES' or 'NO'
    token_id: str
    current_price: float    # Current Polymarket odds (0.0 - 1.0)
    true_win_prob: float    # Our calculated true win probability
    edge: float             # true_win_prob - current_price
    bet_size: float         # USDC amount to bet
    reason: str
    game_state: Optional[GameState] = None


# ─── WIN PROBABILITY MODELS ────────────────────────────────────────────────────

def baseball_win_prob(lead: int, inning: int, is_home: bool, outs: int = 0) -> float:
    """
    Estimate win probability based on run lead and inning.
    Uses simplified historical MLB win probability data.
    Home team has slight advantage.
    """
    if lead <= 0:
        return 0.0  # Only calculate for teams that are winning

    # Base probabilities: (lead, inning) -> win probability
    # Based on historical MLB data
    prob_table = {
        # (min_lead, inning): win_prob
        (1, 7): 0.72, (1, 8): 0.78, (1, 9): 0.85,
        (2, 7): 0.82, (2, 8): 0.88, (2, 9): 0.93,
        (3, 7): 0.90, (3, 8): 0.94, (3, 9): 0.97,
        (4, 6): 0.87, (4, 7): 0.93, (4, 8): 0.96, (4, 9): 0.98,
        (5, 6): 0.91, (5, 7): 0.95, (5, 8): 0.97, (5, 9): 0.99,
    }

    # Find best matching entry
    best_prob = 0.0
    for (min_lead, min_inning), prob in prob_table.items():
        if lead >= min_lead and inning >= min_inning:
            best_prob = max(best_prob, prob)

    # Home team slight edge
    if is_home and best_prob > 0:
        best_prob = min(best_prob + 0.02, 0.99)

    return best_prob


def basketball_win_prob(lead: int, seconds_remaining: int) -> float:
    """
    Estimate win probability based on point lead and time remaining.
    Rule of thumb: 1 point per ~3 seconds remaining is 'safe'
    """
    if lead <= 0 or seconds_remaining <= 0:
        return 0.0

    # Points needed to catch up vs time available
    # Based on ~2.0 points per minute scoring rate for the trailing team
    points_possible = (seconds_remaining / 60.0) * 2.2

    if lead >= points_possible * 1.5:
        return 0.99
    elif lead >= points_possible * 1.2:
        return 0.97
    elif lead >= points_possible:
        return 0.94
    elif lead >= points_possible * 0.8:
        return 0.89
    elif lead >= points_possible * 0.6:
        return 0.82
    elif lead >= points_possible * 0.4:
        return 0.72
    else:
        return 0.0  # Not locked enough


def football_win_prob(lead: int, seconds_remaining: int) -> float:
    """
    NFL/college football win probability.
    Roughly: 1 score (8 pts) per ~2 minutes is dangerous.
    """
    if lead <= 0 or seconds_remaining <= 0:
        return 0.0

    # Scores possible: roughly 1 score per 2 minutes
    scores_possible = (seconds_remaining / 120.0)
    points_possible = scores_possible * 8

    if lead > points_possible * 2:
        return 0.99
    elif lead > points_possible * 1.5:
        return 0.97
    elif lead > points_possible:
        return 0.93
    elif lead > points_possible * 0.75:
        return 0.85
    elif lead > points_possible * 0.5:
        return 0.75
    else:
        return 0.0


def soccer_win_prob(lead: int, minute: int) -> float:
    """
    Soccer win probability based on goal lead and match time.
    A 2-goal lead with 15 min left is very strong.
    """
    if lead <= 0:
        return 0.0

    minutes_remaining = max(90 - minute, 0)

    if lead >= 3:
        return 0.98
    elif lead == 2 and minutes_remaining <= 10:
        return 0.97
    elif lead == 2 and minutes_remaining <= 20:
        return 0.93
    elif lead == 2 and minutes_remaining <= 30:
        return 0.87
    elif lead == 1 and minutes_remaining <= 5:
        return 0.88
    elif lead == 1 and minutes_remaining <= 10:
        return 0.82
    else:
        return 0.0


def hockey_win_prob(lead: int, seconds_remaining: int, period: int) -> float:
    """
    NHL win probability based on goal lead, period and time remaining.
    """
    if lead <= 0 or period < 3:
        return 0.0

    if period == 3:
        if lead >= 2 and seconds_remaining <= 300:   # 2+ goals, last 5 min
            return 0.98
        elif lead >= 2 and seconds_remaining <= 600:  # 2+ goals, last 10 min
            return 0.95
        elif lead == 1 and seconds_remaining <= 120:  # 1 goal, last 2 min
            return 0.88
        elif lead >= 2:
            return 0.90
    return 0.0


# ─── LOCK DETECTION ────────────────────────────────────────────────────────────

class LateGameLockStrategy:
    """
    Identifies games that are essentially locked and generates
    trade signals when Polymarket odds haven't fully caught up.
    """

    def __init__(self):
        self.daily_pnl   = 0.0
        self.trade_count = 0

    def is_game_locked(self, game: GameState) -> tuple[float, str]:
        """
        Determine if a game is 'locked' (outcome nearly certain).
        Returns (win_probability, winning_team_name) or (0.0, '') if not locked.
        """
        lead       = abs(game.home_score - game.away_score)
        home_ahead = game.home_score > game.away_score
        winning    = game.home_team if home_ahead else game.away_team
        secs       = game.time_remaining_secs

        win_prob = 0.0

        if game.sport == "baseball":
            # Parse inning (e.g., "B8" = bottom of 8th, "T7" = top of 7th)
            inning_num = self._parse_inning_number(game.period)
            win_prob = baseball_win_prob(lead, inning_num, home_ahead)

        elif game.sport == "basketball":
            # Only act in 4th quarter
            if "4" in game.period or "Q4" in game.period.upper():
                win_prob = basketball_win_prob(lead, secs)

        elif game.sport == "football":
            # Only act in 4th quarter
            if "4" in game.period:
                win_prob = football_win_prob(lead, secs)

        elif game.sport == "soccer":
            minute = self._parse_soccer_minute(game.period)
            win_prob = soccer_win_prob(lead, minute)

        elif game.sport == "hockey":
            period_num = self._parse_period_number(game.period)
            win_prob = hockey_win_prob(lead, secs, period_num)

        if win_prob >= 0.85:  # Only signal when 85%+ confident
            logger.info(
                f"🔒 LOCK DETECTED: {winning} leading {game.home_score}-{game.away_score} "
                f"({game.period}, {game.time_remaining} left) | Win prob: {win_prob:.0%}"
            )
            return win_prob, winning

        return 0.0, ""

    def generate_signal(
        self,
        game: GameState,
        market: dict,
        current_price: float,
        balance: float = 100.0,
    ) -> Optional[TradeSignal]:
        """
        Generate a trade signal if the game is locked and there's an edge.
        """
        if self.daily_pnl < -config.MAX_DAILY_LOSS:
            logger.warning("🛑 Daily loss limit reached. No more trades today.")
            return None

        win_prob, winning_team = self.is_game_locked(game)

        if win_prob == 0.0:
            return None  # Game not locked yet

        if game.is_final:
            logger.debug("Game already final — too late to trade.")
            return None

        # Determine trade direction
        question = market.get("question", "")
        tokens   = market.get("tokens", [])

        # Figure out if winning team maps to YES or NO in the market
        winning_is_yes = winning_team.lower() in question.lower()
        side     = "YES" if winning_is_yes else "NO"
        token_id = ""
        if tokens:
            token_id = tokens[0].get("token_id", "") if winning_is_yes else (
                tokens[1].get("token_id", "") if len(tokens) > 1 else ""
            )

        trade_price = current_price if winning_is_yes else (1.0 - current_price)
        edge        = win_prob - trade_price

        if edge < config.MIN_EDGE:
            logger.debug(
                f"⏭  Edge too small ({edge:.1%}) for {question[:50]} — "
                f"market already priced in the lock"
            )
            return None

        # Size the bet — bigger edge = bigger bet, but always capped
        bet_size = self._size_bet(edge, win_prob, balance)
        if bet_size < config.MIN_BET_SIZE:
            return None

        lead    = abs(game.home_score - game.away_score)
        reason  = (
            f"{winning_team} leads {game.home_score}-{game.away_score} "
            f"(+{lead}) | {game.period}, {game.time_remaining} left | "
            f"True prob: {win_prob:.0%} | Market: {trade_price:.0%} | "
            f"Edge: {edge:.0%}"
        )

        return TradeSignal(
            market_id    = market.get("id") or market.get("conditionId", ""),
            question     = question,
            side         = side,
            token_id     = token_id,
            current_price= trade_price,
            true_win_prob= win_prob,
            edge         = edge,
            bet_size     = bet_size,
            reason       = reason,
            game_state   = game,
        )

    def _size_bet(self, edge: float, win_prob: float, balance: float) -> float:
        """
        Conservative Kelly-based sizing.
        Higher edge + higher confidence = larger bet (up to MAX_BET_SIZE).
        """
        # Fractional Kelly (25% for safety)
        kelly = (edge / (1 - win_prob + 0.001)) * 0.25
        bet   = min(kelly * balance, config.MAX_BET_SIZE, balance * config.MAX_RISK_PCT)
        return round(max(bet, 0.0), 2)

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _parse_inning_number(self, period_str: str) -> int:
        """Extract inning number from string like 'B8', 'T7', '8th', '7'."""
        import re
        nums = re.findall(r"\d+", period_str)
        return int(nums[0]) if nums else 0

    def _parse_soccer_minute(self, period_str: str) -> int:
        """Extract minute from string like '75', '75th', '75+2'."""
        import re
        nums = re.findall(r"\d+", period_str)
        return int(nums[0]) if nums else 0

    def _parse_period_number(self, period_str: str) -> int:
        """Extract period number from string like '3rd', 'P3', '3'."""
        import re
        nums = re.findall(r"\d+", period_str)
        return int(nums[0]) if nums else 0
