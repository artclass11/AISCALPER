from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import requests

from .config import (
    MARKET_DATA_URL,
    PAPER_TRADING_URL,
    MAX_NEWS_AGE_HOURS,
)

LOG = logging.getLogger("aiscalper.broker")
NY = ZoneInfo("America/New_York")


class BrokerError(RuntimeError):
    pass


class AlpacaPaperClient:
    """Small REST client pinned to Alpaca's paper-trading host."""

    def __init__(self, key: str, secret: str):
        if not key or not secret:
            raise BrokerError("Missing APCA_API_KEY_ID or APCA_API_SECRET_KEY.")
        self.trade = requests.Session()
        self.data = requests.Session()
        headers = {
            "APCA-API-KEY-ID": key,
            "APCA-API-SECRET-KEY": secret,
        }
        self.trade.headers.update(headers)
        self.data.headers.update(headers)
        self.trade.headers["Content-Type"] = "application/json"

    @staticmethod
    def _decode(response: requests.Response) -> Any:
        if response.status_code == 204:
            return {}
        if not response.ok:
            # Do not log request headers or credentials.
            raise BrokerError(
                f"Alpaca request failed ({response.status_code}): {response.text[:400]}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise BrokerError("Alpaca returned invalid JSON.") from exc

    def trade_request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        body: dict | None = None,
    ) -> Any:
        response = self.trade.request(
            method,
            PAPER_TRADING_URL + path,
            params=params,
            json=body,
            timeout=(5, 20),
        )
        return self._decode(response)

    def data_request(
        self, method: str, path: str, params: dict | None = None
    ) -> Any:
        response = self.data.request(
            method,
            MARKET_DATA_URL + path,
            params=params,
            timeout=(5, 20),
        )
        return self._decode(response)

    def account(self) -> dict[str, Any]:
        account = self.trade_request("GET", "/v2/account")
        if account.get("status") != "ACTIVE" or account.get("trading_blocked") is True:
            raise BrokerError("Alpaca paper account is not ACTIVE or trading is blocked.")
        return account

    def clock(self) -> dict[str, Any]:
        return self.trade_request("GET", "/v2/clock")

    def positions(self) -> list[dict[str, Any]]:
        return self.trade_request("GET", "/v2/positions")

    def open_orders(self) -> list[dict[str, Any]]:
        return self.trade_request(
            "GET", "/v2/orders", {"status": "open", "limit": 500}
        )

    def today_orders(self) -> list[dict[str, Any]]:
        now_ny = datetime.now(timezone.utc).astimezone(NY)
        midnight = now_ny.replace(hour=0, minute=0, second=0, microsecond=0)
        after = midnight.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        return self.trade_request(
            "GET",
            "/v2/orders",
            {"status": "all", "limit": 500, "after": after, "direction": "asc"},
        )

    def news(self) -> list[dict[str, Any]]:
        end = datetime.now(timezone.utc)
        start = end - timedelta(hours=MAX_NEWS_AGE_HOURS)
        result = self.data_request(
            "GET",
            "/v1beta1/news",
            {
                "start": start.isoformat().replace("+00:00", "Z"),
                "end": end.isoformat().replace("+00:00", "Z"),
                "sort": "desc",
                "limit": 50,
                "include_content": "true",
                "exclude_contentless": "true",
            },
        )
        return result.get("news", [])

    def market_movers(self, top: int = 50) -> dict[str, Any]:
        if not 1 <= top <= 50:
            raise ValueError("Market-movers top must be between 1 and 50.")
        return self.data_request(
            "GET", "/v1beta1/screener/stocks/movers", {"top": top}
        )

    def most_actives(self, top: int = 50, by: str = "volume") -> dict[str, Any]:
        if not 1 <= top <= 100 or by not in {"volume", "trades"}:
            raise ValueError("Invalid most-active screener parameters.")
        return self.data_request(
            "GET", "/v1beta1/screener/stocks/most-actives",
            {"top": top, "by": by},
        )

    def daily_bars_batch(
        self, symbols: list[str], start: datetime, limit: int = 5000
    ) -> dict[str, list[dict[str, Any]]]:
        unique = list(dict.fromkeys(
            str(symbol).strip().upper() for symbol in symbols if str(symbol).strip()
        ))
        output: dict[str, list[dict[str, Any]]] = {}
        for offset in range(0, len(unique), 100):
            batch = unique[offset:offset + 100]
            result = self.data_request(
                "GET",
                "/v2/stocks/bars",
                {
                    "symbols": ",".join(batch),
                    "timeframe": "1Day",
                    "start": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "limit": limit,
                    "feed": "iex",
                    "adjustment": "split",
                    "sort": "asc",
                },
            )
            for symbol, rows in (result.get("bars", {}) or {}).items():
                output[symbol] = rows
        return output

    def quote(self, symbol: str) -> dict[str, Any]:
        result = self.data_request(
            "GET", f"/v2/stocks/{symbol}/quotes/latest", {"feed": "iex"}
        )
        return result.get("quote", result)

    def bars(
        self, symbol: str, timeframe: str, start: datetime, limit: int
    ) -> list[dict[str, Any]]:
        result = self.data_request(
            "GET",
            f"/v2/stocks/{symbol}/bars",
            {
                "timeframe": timeframe,
                "start": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "limit": limit,
                "feed": "iex",
                "adjustment": "split",
                "sort": "asc",
            },
        )
        return result.get("bars", [])

    def asset(self, symbol: str) -> dict[str, Any]:
        return self.trade_request("GET", f"/v2/assets/{symbol}")

    def create_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.trade_request("POST", "/v2/orders", body=payload)

    def get_order(self, order_id: str) -> dict[str, Any]:
        return self.trade_request("GET", f"/v2/orders/{order_id}")

    def get_order_by_client_id(self, client_order_id: str) -> dict[str, Any]:
        return self.trade_request(
            "GET",
            "/v2/orders:by_client_order_id",
            {"client_order_id": client_order_id},
        )

    def cancel_order(self, order_id: str) -> None:
        self.trade_request("DELETE", f"/v2/orders/{order_id}")
