"""
sauceBot v0.2 — Kalshi Authentication
RSA-PSS signing for authenticated API requests (trading, balance, portfolio).
"""

import base64
import datetime
import requests

from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.backends import default_backend

import config


class KalshiAuth:
    """Handles RSA-PSS authentication for Kalshi API."""

    def __init__(self):
        self.api_key_id = config.KALSHI_API_KEY_ID
        self.private_key = None
        self.base_url = config.get_kalshi_url()
        self.session = requests.Session()

        if self.api_key_id and config.KALSHI_PRIVATE_KEY_PATH:
            self._load_private_key()

    def _load_private_key(self):
        """Load RSA private key from PEM file."""
        try:
            with open(config.KALSHI_PRIVATE_KEY_PATH, "rb") as f:
                self.private_key = serialization.load_pem_private_key(
                    f.read(),
                    password=None,
                    backend=default_backend(),
                )
            return True
        except FileNotFoundError:
            print(f"  ⚠ Private key not found: {config.KALSHI_PRIVATE_KEY_PATH}")
            return False
        except Exception as e:
            print(f"  ⚠ Failed to load private key: {e}")
            return False

    def is_authenticated(self) -> bool:
        """Check if we have valid credentials loaded."""
        return self.private_key is not None and bool(self.api_key_id)

    def _sign_request(self, timestamp: str, method: str, path: str) -> str:
        """
        Create RSA-PSS signature for a Kalshi API request.

        Signature = RSA-PSS-Sign(timestamp + method + /trade-api/v2 + path)
        """
        # Strip query params from path before signing
        path_clean = path.split("?")[0]
        # Kalshi requires the FULL path including /trade-api/v2 prefix
        full_path = f"/trade-api/v2{path_clean}"
        message = f"{timestamp}{method}{full_path}".encode("utf-8")

        signature = self.private_key.sign(
            message,
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=padding.PSS.DIGEST_LENGTH,
            ),
            hashes.SHA256(),
        )

        return base64.b64encode(signature).decode("utf-8")

    def _get_headers(self, method: str, path: str) -> dict:
        """Build authenticated headers for a request."""
        timestamp = str(int(datetime.datetime.now().timestamp() * 1000))
        signature = self._sign_request(timestamp, method, path)

        return {
            "KALSHI-ACCESS-KEY": self.api_key_id,
            "KALSHI-ACCESS-SIGNATURE": signature,
            "KALSHI-ACCESS-TIMESTAMP": timestamp,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def get(self, path: str, params: dict = None) -> dict:
        """Authenticated GET request."""
        if not self.is_authenticated():
            raise RuntimeError("Not authenticated. Set KALSHI_API_KEY_ID and KALSHI_PRIVATE_KEY_PATH in .env")

        headers = self._get_headers("GET", path)
        url = f"{self.base_url}{path}"

        try:
            resp = self.session.get(url, headers=headers, params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as e:
            print(f"  ⚠ Kalshi auth GET error: {e.response.status_code} — {e.response.text[:200]}")
            return {}
        except requests.exceptions.RequestException as e:
            print(f"  ⚠ Kalshi connection error: {e}")
            return {}

    def post(self, path: str, data: dict) -> dict:
        """Authenticated POST request."""
        if not self.is_authenticated():
            raise RuntimeError("Not authenticated. Set KALSHI_API_KEY_ID and KALSHI_PRIVATE_KEY_PATH in .env")

        headers = self._get_headers("POST", path)
        url = f"{self.base_url}{path}"

        try:
            resp = self.session.post(url, headers=headers, json=data, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as e:
            print(f"  ⚠ Kalshi auth POST error: {e.response.status_code} — {e.response.text[:200]}")
            return {"error": e.response.status_code, "detail": e.response.text[:200]}
        except requests.exceptions.RequestException as e:
            print(f"  ⚠ Kalshi connection error: {e}")
            return {"error": str(e)}

    def delete(self, path: str) -> dict:
        """Authenticated DELETE request."""
        if not self.is_authenticated():
            raise RuntimeError("Not authenticated.")

        headers = self._get_headers("DELETE", path)
        url = f"{self.base_url}{path}"

        try:
            resp = self.session.delete(url, headers=headers, timeout=30)
            resp.raise_for_status()
            return resp.json() if resp.text else {}
        except requests.exceptions.HTTPError as e:
            return {"error": e.response.status_code}
        except requests.exceptions.RequestException as e:
            return {"error": str(e)}

    # ============================================
    # CONVENIENCE METHODS
    # ============================================

    def get_balance(self) -> dict:
        """Get account balance. Returns {"balance": cents}."""
        return self.get("/portfolio/balance")

    def get_positions(self) -> dict:
        """Get all open positions."""
        return self.get("/portfolio/positions")

    def get_orders(self, status: str = "resting") -> dict:
        """Get orders by status (resting, canceled, executed)."""
        return self.get("/portfolio/orders", params={"status": status})


if __name__ == "__main__":
    from rich.console import Console
    console = Console()

    auth = KalshiAuth()

    if not auth.is_authenticated():
        console.print("[red]❌ Not authenticated. Set up your .env file:[/red]")
        console.print("  1. Go to https://kalshi.com → Settings → API")
        console.print("  2. Generate a new key pair")
        console.print("  3. Save private key as kalshi_private_key.pem")
        console.print("  4. Copy Key ID to .env as KALSHI_API_KEY_ID")
    else:
        console.print("[green]✅ Authentication loaded![/green]")
        balance = auth.get_balance()
        if "balance" in balance:
            console.print(f"  💰 Balance: ${balance['balance'] / 100:.2f}")
        else:
            console.print(f"  ⚠ Could not fetch balance: {balance}")
