"""
kalshi_weather.py
=================
Weather edge strategy for Kalshi prediction markets.

Strategy:
  - Fetch real-time weather forecasts from Open-Meteo (free, no API key)
  - Compare model probability to Kalshi's market price
  - Fire a trade when the gap (edge) exceeds MIN_WEATHER_EDGE (default 8%)

Kalshi weather market types:
  - Temperature: "Will the high in [city] be above X°F today?"
  - Rain: "Will it rain in [city] today?"
  - Snow: "Will it snow in [city] today?"

Markets settle using official NWS (National Weather Service) data.
Open-Meteo uses GFS/HRRR/ECMWF models — very close to NWS sources.
"""

import logging
import requests
from dataclasses import dataclass
from typing import Optional
from kalshi_trader import KalshiTrader

logger = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────

MIN_WEATHER_EDGE = 0.08    # 8% minimum edge to trade
MAX_WEATHER_BET  = 10.00  # Max $10 per weather trade
MIN_VOLUME       = 50     # Minimum Kalshi market volume

# ── City coordinates (Open-Meteo uses lat/lon) ────────────────────────────────

CITIES = {
    # City name           lat       lon     tz
    "new york":        (40.7128, -74.0060, "America/New_York"),
    "los angeles":     (34.0522, -118.2437, "America/Los_Angeles"),
    "chicago":         (41.8781, -87.6298, "America/Chicago"),
    "houston":         (29.7604, -95.3698, "America/Chicago"),
    "dallas":          (32.7767, -96.7970, "America/Chicago"),
    "miami":           (25.7617, -80.1918, "America/New_York"),
    "phoenix":         (33.4484, -112.0740, "America/Phoenix"),
    "philadelphia":    (39.9526, -75.1652, "America/New_York"),
    "san antonio":     (29.4241, -98.4936, "America/Chicago"),
    "san diego":       (32.7157, -117.1611, "America/Los_Angeles"),
    "san francisco":   (37.7749, -122.4194, "America/Los_Angeles"),
    "seattle":         (47.6062, -122.3321, "America/Los_Angeles"),
    "denver":          (39.7392, -104.9903, "America/Denver"),
    "boston":          (42.3601, -71.0589, "America/New_York"),
    "atlanta":         (33.7490, -84.3880, "America/New_York"),
    "minneapolis":     (44.9778, -93.2650, "America/Chicago"),
    "detroit":         (42.3314, -83.0458, "America/New_York"),
    "nashville":       (36.1627, -86.7816, "America/Chicago"),
    "portland":        (45.5051, -122.6750, "America/Los_Angeles"),
    "las vegas":       (36.1699, -115.1398, "America/Los_Angeles"),
    "charlotte":       (35.2271, -80.8431, "America/New_York"),
    "baltimore":       (39.2904, -76.6122, "America/New_York"),
    "kansas city":     (39.0997, -94.5786, "America/Chicago"),
    "pittsburgh":      (40.4406, -79.9959, "America/New_York"),
    "cincinnati":      (39.1031, -84.5120, "America/New_York"),
    "cleveland":       (41.4993, -81.6944, "America/New_York"),
    "indianapolis":    (39.7684, -86.1581, "America/Indiana/Indianapolis"),
    "new orleans":     (29.9511, -90.0715, "America/Chicago"),
    "oklahoma city":   (35.4676, -97.5164, "America/Chicago"),
    "memphis":         (35.1495, -90.0490, "America/Chicago"),
}


# ── Weather data ──────────────────────────────────────────────────────────────

@dataclass
class WeatherForecast:
    city: str
    high_temp_f: float          # Forecasted daily high temperature (°F)
    precip_prob_pct: float      # Precipitation probability (0–100)
    snowfall_mm: float          # Expected snowfall (mm)
    rain_mm: float              # Expected rainfall (mm)
    weather_code: int           # WMO weather code


def celsius_to_fahrenheit(c: float) -> float:
    return c * 9 / 5 + 32


def fetch_forecast(city: str) -> Optional[WeatherForecast]:
    """
    Fetch today's weather forecast for a city from Open-Meteo (free, no key).
    Returns WeatherForecast or None on failure.
    """
    city_lower = city.lower().strip()
    coords = CITIES.get(city_lower)
    if not coords:
        logger.debug(f"City not in database: {city}")
        return None

    lat, lon, tz = coords
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": [
            "temperature_2m_max",
            "precipitation_probability_max",
            "precipitation_sum",
            "snowfall_sum",
            "weathercode",
        ],
        "temperature_unit": "celsius",
        "timezone": tz,
        "forecast_days": 1,
    }

    try:
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        daily = data.get("daily", {})

        high_c = (daily.get("temperature_2m_max") or [20])[0]
        precip_prob = (daily.get("precipitation_probability_max") or [0])[0]
        precip_sum = (daily.get("precipitation_sum") or [0])[0]
        snow_sum = (daily.get("snowfall_sum") or [0])[0]
        wx_code = (daily.get("weathercode") or [0])[0]

        return WeatherForecast(
            city=city_lower,
            high_temp_f=celsius_to_fahrenheit(high_c),
            precip_prob_pct=precip_prob or 0,
            snowfall_mm=snow_sum or 0,
            rain_mm=precip_sum or 0,
            weather_code=wx_code or 0,
        )
    except Exception as e:
        logger.error(f"Open-Meteo fetch failed for {city}: {e}")
        return None


# ── Kalshi weather market detection ──────────────────────────────────────────

def detect_weather_market_type(title: str):
    """
    Parse a Kalshi weather market title to determine type and threshold.
    Returns (market_type, city, threshold) or None.

    Examples:
      "Will the high temperature in Chicago exceed 75°F today?" → ("temp_above", "chicago", 75)
      "Will it rain in Dallas today?"                           → ("rain", "dallas", None)
      "Will there be snowfall in Denver today?"                 → ("snow", "denver", None)
    """
    title_lower = title.lower()

    # ── Temperature markets ──
    # "high temperature in [city] exceed/above/over X°F"
    import re
    temp_match = re.search(
        r"(high|low)?\s*temp[erature]*\s+in\s+([a-z ]+?)\s+"
        r"(?:exceed|above|over|reach|at least|be above|be at least)\s+(\d+)",
        title_lower
    )
    if temp_match:
        city_raw = temp_match.group(2).strip().rstrip(" ,")
        threshold = float(temp_match.group(3))
        return ("temp_above", city_raw, threshold)

    # "temperature in [city] below/under X"
    temp_below = re.search(
        r"temp[erature]*\s+in\s+([a-z ]+?)\s+"
        r"(?:below|under|less than|not reach)\s+(\d+)",
        title_lower
    )
    if temp_below:
        city_raw = temp_below.group(1).strip().rstrip(" ,")
        threshold = float(temp_below.group(2))
        return ("temp_below", city_raw, threshold)

    # ── Rain markets ──
    rain_match = re.search(r"rain\s+in\s+([a-z ]+?)(?:\s+today|\s*\?)", title_lower)
    if rain_match or ("will it rain" in title_lower or "any rain" in title_lower):
        city_match = re.search(r"in\s+([a-z ]+?)(?:\s+today|\?)", title_lower)
        if city_match:
            city_raw = city_match.group(1).strip()
            return ("rain", city_raw, None)

    # ── Snow markets ──
    snow_match = re.search(r"snow(?:fall)?\s+in\s+([a-z ]+?)(?:\s+today|\s*\?)", title_lower)
    if snow_match or ("will it snow" in title_lower or "any snow" in title_lower):
        city_match = re.search(r"in\s+([a-z ]+?)(?:\s+today|\?)", title_lower)
        if city_match:
            city_raw = city_match.group(1).strip()
            return ("snow", city_raw, None)

    return None


def model_probability(forecast: WeatherForecast, market_type: str, threshold) -> float:
    """
    Return model's YES probability (0–1) for a Kalshi weather market type.
    """
    if market_type == "temp_above":
        # Simple logistic-style estimate around the threshold
        diff = forecast.high_temp_f - threshold
        if diff >= 5:
            return 0.92
        elif diff >= 2:
            return 0.75
        elif diff >= 0:
            return 0.55
        elif diff >= -2:
            return 0.30
        elif diff >= -5:
            return 0.12
        else:
            return 0.04

    elif market_type == "temp_below":
        # Inverse of temp_above
        prob_above = model_probability(forecast, "temp_above", threshold)
        return 1 - prob_above

    elif market_type == "rain":
        return forecast.precip_prob_pct / 100

    elif market_type == "snow":
        if forecast.snowfall_mm >= 10:
            return 0.90
        elif forecast.snowfall_mm >= 2:
            return 0.70
        elif forecast.snowfall_mm > 0:
            return 0.40
        else:
            # Use precipitation prob as a proxy
            return min(forecast.precip_prob_pct / 100 * 0.3, 0.15)

    return 0.5


# ── Weather signal ─────────────────────────────────────────────────────────────

@dataclass
class WeatherSignal:
    ticker: str
    market_title: str
    city: str
    market_type: str
    threshold: Optional[float]
    model_prob: float      # Open-Meteo model's YES probability
    kalshi_price: float    # Kalshi YES price
    edge: float            # model_prob - kalshi_price (positive = bet YES)
    side: str              # "yes" or "no"
    bet_size_usd: float
    forecast: WeatherForecast


class KalshiWeatherStrategy:
    """
    Scans Kalshi weather markets and generates trade signals
    when Open-Meteo forecasts diverge from market prices.
    """

    def __init__(self, trader: KalshiTrader,
                 min_edge: float = MIN_WEATHER_EDGE,
                 max_bet: float = MAX_WEATHER_BET):
        self.trader = trader
        self.min_edge = min_edge
        self.max_bet = max_bet

    def scan(self) -> list[WeatherSignal]:
        """
        Scan all open Kalshi weather markets.
        Returns list of WeatherSignal where edge >= min_edge.
        """
        signals = []

        # Fetch climate/weather markets
        markets = []
        for series in ["WEATHER", "CLIMATE", "TEMP", "SNOW", "RAIN"]:
            try:
                batch = self.trader.get_markets(status="open", series_ticker=series, limit=100)
                markets.extend(batch)
            except Exception:
                pass

        # Also try broader fetch and filter by weather keywords
        if len(markets) < 5:
            try:
                all_markets = self.trader.get_markets(status="open", limit=200)
                wx_keywords = ["temperature", "rain", "snow", "weather", "precip",
                               "fahrenheit", "celsius", "storm", "freeze", "frost"]
                for m in all_markets:
                    title = m.get("title", "").lower()
                    if any(kw in title for kw in wx_keywords):
                        if m not in markets:
                            markets.append(m)
            except Exception:
                pass

        logger.info(f"Scanning {len(markets)} Kalshi weather markets...")

        for market in markets:
            ticker = market.get("ticker", "")
            title = market.get("title", "")
            volume = market.get("volume", 0) or 0

            if not ticker or not title or volume < MIN_VOLUME:
                continue

            parsed = detect_weather_market_type(title)
            if not parsed:
                continue

            market_type, city_raw, threshold = parsed

            # Fetch weather forecast
            forecast = fetch_forecast(city_raw)
            if not forecast:
                logger.debug(f"No forecast for city: {city_raw}")
                continue

            # Model probability
            model_prob = model_probability(forecast, market_type, threshold)

            # Kalshi price
            yes_ask = market.get("yes_ask", 50) or 50
            kalshi_price = yes_ask / 100

            # Edge calculation
            edge = model_prob - kalshi_price
            abs_edge = abs(edge)

            if abs_edge < self.min_edge:
                logger.debug(
                    f"Edge too small for {ticker}: model={model_prob:.0%} "
                    f"kalshi={kalshi_price:.0%} edge={edge:+.0%}"
                )
                continue

            # Determine trade side
            side = "yes" if edge > 0 else "no"
            effective_edge = abs_edge

            # Kelly position sizing (25% Kelly, fractional)
            if side == "yes":
                win_prob = model_prob
                payout = (1 - kalshi_price) / kalshi_price  # profit per dollar risked
            else:
                win_prob = 1 - model_prob
                no_price = 1 - kalshi_price
                payout = (1 - no_price) / no_price

            kelly = (win_prob * payout - (1 - win_prob)) / payout
            quarter_kelly = max(0, kelly * 0.25)
            bet_size = min(quarter_kelly * self.max_bet * 4, self.max_bet)
            bet_size = max(bet_size, 1.0)

            signal = WeatherSignal(
                ticker=ticker,
                market_title=title,
                city=city_raw,
                market_type=market_type,
                threshold=threshold,
                model_prob=model_prob,
                kalshi_price=kalshi_price,
                edge=edge,
                side=side,
                bet_size_usd=bet_size,
                forecast=forecast,
            )
            signals.append(signal)

            logger.info(
                f"⛅ Weather edge: {title[:60]} | "
                f"Model={model_prob:.0%} Kalshi={kalshi_price:.0%} "
                f"Edge={edge:+.0%} → BET {side.upper()} ${bet_size:.2f}"
            )

        signals.sort(key=lambda s: abs(s.edge), reverse=True)
        return signals

    def execute_best(self, signals: list[WeatherSignal]) -> Optional[WeatherSignal]:
        """Execute the highest-edge weather trade."""
        if not signals:
            return None

        best = signals[0]
        logger.info(
            f"Executing weather trade: {best.side.upper()} on {best.ticker} "
            f"(edge={best.edge:+.0%}, ${best.bet_size_usd:.2f})"
        )
        self.trader.place_market_order(best.ticker, best.side, best.bet_size_usd)
        return best


# ── Quick test ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    print("Testing Open-Meteo forecast fetch...")
    test_cities = ["new york", "dallas", "chicago", "miami"]
    for city in test_cities:
        fc = fetch_forecast(city)
        if fc:
            rain_pct = fc.precip_prob_pct
            print(
                f"  {city.title():20} | High: {fc.high_temp_f:.1f}°F | "
                f"Rain prob: {rain_pct:.0f}% | Snow: {fc.snowfall_mm:.1f}mm"
            )

    print("\nScanning Kalshi weather markets for edges...")
    trader = KalshiTrader(dry_run=True)
    strategy = KalshiWeatherStrategy(trader)
    signals = strategy.scan()

    if signals:
        print(f"\nFound {len(signals)} weather edge(s):")
        for sig in signals[:5]:
            print(
                f"  [{sig.side.upper()}] {sig.market_title[:55]} "
                f"| Edge: {sig.edge:+.0%} | Bet: ${sig.bet_size_usd:.2f}"
            )
    else:
        print("No weather edges found (market might be closed or no API credentials).")
