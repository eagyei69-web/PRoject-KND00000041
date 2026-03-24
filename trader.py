"""
Trader - Handles order execution on Polymarket
Uses py-clob-client to place trades
"""

import logging
from typing import Optional
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, MarketOrderArgs
from py_clob_client.constants import POLYGON
import config
from strategy import TradeSignal

logger = logging.getLogger(__name__)


class PolymarketTrader:
    def __init__(self):
        self.client = None
        self.connected = False

    def connect(self) -> bool:
        """Connect to Polymarket CLOB API."""
        if not config.validate_config():
            logger.error("❌ Cannot connect: missing credentials in config/.env")
            return False

        try:
            self.client = ClobClient(
                host="https://clob.polymarket.com",
                chain_id=POLYGON,
                key=config.PRIVATE_KEY,
                creds={
                    "apiKey":       config.POLY_API_KEY,
                    "secret":       config.POLY_API_SECRET,
                    "passphrase":   config.POLY_API_PASSPHRASE,
                },
            )
            # Verify connection
            balance = self.get_balance()
            logger.info(f"✅ Connected to Polymarket | Balance: ${balance:.2f} USDC")
            self.connected = True
            return True

        except Exception as e:
            logger.error(f"❌ Failed to connect to Polymarket: {e}")
            return False

    def get_balance(self) -> float:
        """Get current USDC balance."""
        try:
            balance_data = self.client.get_balance()
            return float(balance_data or 0)
        except Exception as e:
            logger.error(f"Error fetching balance: {e}")
            return 0.0

    def get_open_orders(self) -> list:
        """Get list of current open orders."""
        try:
            return self.client.get_orders() or []
        except Exception as e:
            logger.error(f"Error fetching orders: {e}")
            return []

    def execute_trade(self, signal: TradeSignal) -> bool:
        """
        Execute a trade based on a TradeSignal.
        In DRY_RUN mode, just logs the trade without executing.
        """
        logger.info(
            f"\n{'='*60}\n"
            f"{'[DRY RUN] ' if config.DRY_RUN else ''}TRADE SIGNAL\n"
            f"  Market : {signal.question[:70]}\n"
            f"  Side   : {signal.side}\n"
            f"  Price  : {signal.current_price:.4f}\n"
            f"  Size   : ${signal.bet_size:.2f} USDC\n"
            f"  Edge   : {signal.edge:.1%}\n"
            f"  Reason : {signal.reason}\n"
            f"{'='*60}"
        )

        if config.DRY_RUN:
            logger.info("🔵 DRY RUN - trade not placed. Set DRY_RUN=False to go live.")
            return True

        if not self.connected:
            logger.error("Not connected to Polymarket")
            return False

        try:
            # Calculate number of shares to buy
            # price = cost per share, shares = bet_size / price
            shares = round(signal.bet_size / signal.current_price, 4)

            order_args = OrderArgs(
                token_id=signal.token_id,
                price=signal.current_price,
                size=shares,
                side=signal.side,
            )

            resp = self.client.create_and_post_order(order_args)

            if resp and resp.get("success"):
                logger.info(f"✅ Order placed! ID: {resp.get('orderID', 'N/A')}")
                return True
            else:
                logger.error(f"❌ Order failed: {resp}")
                return False

        except Exception as e:
            logger.error(f"❌ Error placing order: {e}")
            return False

    def cancel_order(self, order_id: str) -> bool:
        """Cancel an open order."""
        if config.DRY_RUN:
            logger.info(f"🔵 DRY RUN - would cancel order {order_id}")
            return True
        try:
            self.client.cancel(order_id)
            logger.info(f"🗑  Cancelled order {order_id}")
            return True
        except Exception as e:
            logger.error(f"Error cancelling order {order_id}: {e}")
            return False

    def cancel_all_orders(self):
        """Cancel all open orders (emergency stop)."""
        orders = self.get_open_orders()
        for order in orders:
            order_id = order.get("id") or order.get("orderID")
            if order_id:
                self.cancel_order(order_id)
        logger.info(f"🛑 Cancelled {len(orders)} open orders")
