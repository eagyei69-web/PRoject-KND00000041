"""
kalshi_trader.py
================
Kalshi API client using RSA-PSS authentication.
Handles authentication, balance checks, and order execution.

Authentication setup:
1. Generate RSA key pair (run: python kalshi_trader.py --generate-keys)
2. Upload public key at: https://kalshi.com/profile/api-keys
3. Add KALSHI_API_KEY_ID and KALSHI_PRIVATE_KEY_PATH to your .env
"""

import os
import json
import time
import base64
import logging
import argparse
import requests
from datetime import datetime, timezone
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.backends import default_backend
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

# ── Kalshi API base URL ───────────────────────────────────────────────────────
KALSHI_BASE_URL = "https://trading-api.kalshi.com/trade-api/v2"


class KalshiTrader:
    """
    Authenticated Kalshi trading client.
    Uses RSA-PSS signing for every request (Kalshi v2 API).
    """

    def __init__(self, dry_run: bool = True):
        self.dry_run = dry_run
        self.base_url = KALSHI_BASE_URL
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})

        # Load credentials from env
        self.api_key_id = os.getenv("KALSHI_API_KEY_ID", "")
        private_key_path = os.getenv("KALSHI_PRIVATE_KEY_PATH", "kalshi_private_key.pem")

        self.private_key = None
        if self.api_key_id and os.path.exists(private_key_path):
            self._load_private_key(private_key_path)
        else:
            logger.warning("Kalshi credentials not found. Running in unauthenticated mode.")

    # ── Key management ────────────────────────────────────────────────────────

    def _load_private_key(self, path: str):
        """Load RSA private key from PEM file."""
        with open(path, "rb") as f:
            self.private_key = serialization.load_pem_private_key(
                f.read(), password=None, backend=default_backend()
            )
        logger.info("Kalshi private key loaded.")

    @staticmethod
    def generate_key_pair(save_dir: str = "."):
        """
        Generate an RSA-2048 key pair and save to disk.
        Upload the public key at: https://kalshi.com/profile/api-keys
        """
        from cryptography.hazmat.primitives.asymmetric import rsa

        private_key = rsa.generate_private_key(
            public_exponent=65537, key_size=2048, backend=default_backend()
        )
        # Save private key
        priv_path = os.path.join(save_dir, "kalshi_private_key.pem")
        with open(priv_path, "wb") as f:
            f.write(
                private_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.PKCS8,
                    encryption_algorithm=serialization.NoEncryption(),
                )
            )
        # Save public key
        pub_path = os.path.join(save_dir, "kalshi_public_key.pem")
        with open(pub_path, "wb") as f:
            f.write(
                private_key.public_key().public_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PublicFormat.SubjectPublicKeyInfo,
                )
            )
        print(f"✅ Private key saved to: {priv_path}")
        print(f"✅ Public key saved to:  {pub_path}")
        print("\n👉 Upload kalshi_public_key.pem at: https://kalshi.com/profile/api-keys")
        print("   Then copy the Key ID shown and add it to your .env as KALSHI_API_KEY_ID")

    # ── Request signing ───────────────────────────────────────────────────────

    def _sign_request(self, method: str, path: str, timestamp_ms: int) -> str:
        """
        Create RSA-PSS signature for Kalshi API authentication.
        Message format: "{timestamp_ms}{method}{path}"
        """
        message = f"{timestamp_ms}{method}{path}".encode("utf-8")
        signature = self.private_key.sign(
            message,
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=padding.PSS.DIGEST_LENGTH,
            ),
            hashes.SHA256(),
        )
        return base64.b64encode(signature).decode("utf-8")

    def _auth_headers(self, method: str, path: str) -> dict:
        """Build authenticated headers for a Kalshi API request."""
        if not self.private_key or not self.api_key_id:
            return {}
        timestamp_ms = int(time.time() * 1000)
        sig = self._sign_request(method.upper(), path, timestamp_ms)
        return {
            "KALSHI-ACCESS-KEY": self.api_key_id,
            "KALSHI-ACCESS-SIGNATURE": sig,
            "KALSHI-ACCESS-TIMESTAMP": str(timestamp_ms),
        }

    def _request(self, method: str, endpoint: str, **kwargs) -> dict:
        """Make an authenticated request to the Kalshi API."""
        path = f"/trade-api/v2{endpoint}"
        headers = self._auth_headers(method, path)
        url = f"{self.base_url}{endpoint}"
        resp = self.session.request(method, url, headers=headers, **kwargs)
        if resp.status_code != 200:
            logger.error(f"Kalshi API error {resp.status_code}: {resp.text}")
            return {}
        return resp.json()

    # ── Account ───────────────────────────────────────────────────────────────

    def get_balance(self) -> float:
        """Return available balance in USD."""
        data = self._request("GET", "/portfolio/balance")
        # Kalshi returns cents
        cents = data.get("balance", 0)
        usd = cents / 100
        logger.info(f"Kalshi balance: ${usd:.2f}")
        return usd

    # ── Market data ───────────────────────────────────────────────────────────

    def get_markets(self, status: str = "open", limit: int = 200, cursor: str = None,
                    series_ticker: str = None, event_ticker: str = None) -> list:
        """Fetch markets from Kalshi. Returns list of market dicts."""
        params = {"status": status, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        if series_ticker:
            params["series_ticker"] = series_ticker
        if event_ticker:
            params["event_ticker"] = event_ticker
        data = self._request("GET", "/markets", params=params)
        return data.get("markets", [])

    def get_market(self, ticker: str) -> dict:
        """Get a single market by its ticker."""
        data = self._request("GET", f"/markets/{ticker}")
        return data.get("market", {})

    def get_orderbook(self, ticker: str) -> dict:
        """Get orderbook for a market."""
        data = self._request("GET", f"/markets/{ticker}/orderbook")
        return data.get("orderbook", {})

    def get_yes_price(self, ticker: str) -> float:
        """
        Return the current YES ask price (0–1 scale) for a market.
        Kalshi prices are in cents (0–99).
        """
        market = self.get_market(ticker)
        # yes_ask is in cents
        yes_ask = market.get("yes_ask", 50)
        return yes_ask / 100

    # ── Order execution ───────────────────────────────────────────────────────

    def place_order(self, ticker: str, side: str, count: int, price_cents: int,
                    order_type: str = "limit") -> dict:
        """
        Place a Kalshi order.

        Args:
            ticker:       Market ticker, e.g. "NBA-2024-GSW-BOS-GT"
            side:         "yes" or "no"
            count:        Number of contracts (each contract = $1 max payout)
            price_cents:  Limit price in cents (1–99)
            order_type:   "limit" or "market"

        Returns:
            Order dict from API or empty dict in dry-run mode.
        """
        if self.dry_run:
            logger.info(
                f"[DRY RUN] Would place {order_type} order: "
                f"{side.upper()} {count} contracts of {ticker} @ {price_cents}¢"
            )
            return {
                "dry_run": True,
                "ticker": ticker,
                "side": side,
                "count": count,
                "price_cents": price_cents,
            }

        body = {
            "ticker": ticker,
            "client_order_id": f"bot_{int(time.time())}",
            "type": order_type,
            "action": "buy",
            "side": side,
            "count": count,
            "yes_price": price_cents if side == "yes" else (100 - price_cents),
            "no_price": price_cents if side == "no" else (100 - price_cents),
        }
        logger.info(f"Placing order: {body}")
        return self._request("POST", "/portfolio/orders", json=body)

    def place_market_order(self, ticker: str, side: str, dollars: float) -> dict:
        """
        Place a market (immediate) order spending up to `dollars`.
        Kalshi uses contracts; each contract costs `price_cents` cents.
        We estimate contract count from current price.
        """
        market = self.get_market(ticker)
        if not market:
            logger.error(f"Market not found: {ticker}")
            return {}

        yes_ask = market.get("yes_ask", 50)   # cents
        no_ask = market.get("no_ask", 50)     # cents

        price_cents = yes_ask if side == "yes" else no_ask
        if price_cents <= 0:
            price_cents = 50

        max_contracts = int((dollars * 100) / price_cents)
        if max_contracts < 1:
            logger.warning(f"Not enough funds for even 1 contract at {price_cents}¢")
            return {}

        return self.place_order(ticker, side, max_contracts, price_cents, order_type="market")

    def cancel_all_orders(self) -> int:
        """Cancel all open orders. Returns number cancelled."""
        data = self._request("GET", "/portfolio/orders", params={"status": "resting"})
        orders = data.get("orders", [])
        cancelled = 0
        for order in orders:
            order_id = order.get("order_id")
            if order_id:
                self._request("DELETE", f"/portfolio/orders/{order_id}")
                cancelled += 1
        logger.info(f"Cancelled {cancelled} orders.")
        return cancelled


# ── CLI helper ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="Kalshi Trader Utilities")
    parser.add_argument("--generate-keys", action="store_true",
                        help="Generate RSA key pair for Kalshi authentication")
    parser.add_argument("--balance", action="store_true",
                        help="Check Kalshi account balance")
    args = parser.parse_args()

    if args.generate_keys:
        KalshiTrader.generate_key_pair()
    elif args.balance:
        trader = KalshiTrader(dry_run=True)
        bal = trader.get_balance()
        print(f"Balance: ${bal:.2f}")
    else:
        parser.print_help()
