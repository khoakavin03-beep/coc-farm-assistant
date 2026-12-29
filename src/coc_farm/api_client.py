"""Official Clash of Clans API client with GitHub Actions dynamic-IP support."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import os
import urllib.parse
import requests

OFFICIAL_API_BASE = "https://api.clashofclans.com/v1"
ROYALEAPI_PROXY_BASE = "https://cocproxy.royaleapi.dev/v1"
DEV_PORTAL_BASE = "https://developer.clashofclans.com/api"
KEY_NAME = "coc-farm-github-actions"


class CoCApiError(RuntimeError):
    """Raised when communicating with the Clash of Clans API fails."""


def normalize_tag(tag: str) -> str:
    """Normalize a Clash of Clans player or clan tag (e.g. '2pp' -> '#2PP')."""
    cleaned = tag.strip().upper().replace("O", "0") if not tag.strip() else tag.strip().upper()
    if not cleaned:
        raise ValueError("Player tag cannot be empty.")
    if not cleaned.startswith("#"):
        cleaned = f"#{cleaned}"
    return cleaned


def encode_tag(tag: str) -> str:
    """URL-encode a normalized Clash of Clans tag for REST API paths."""
    return urllib.parse.quote(normalize_tag(tag), safe="")


@dataclass
class CoCApiConfig:
    """Configuration for connecting to the Official Clash of Clans API."""

    api_token: str | None = None
    base_url: str = OFFICIAL_API_BASE
    dev_email: str | None = None
    dev_password: str | None = None
    timeout_seconds: int = 20

    @classmethod
    def from_env(cls) -> "CoCApiConfig":
        use_proxy = os.getenv("COC_USE_ROYALEAPI_PROXY", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        default_base = ROYALEAPI_PROXY_BASE if use_proxy else OFFICIAL_API_BASE
        base_url = (os.getenv("COC_API_BASE_URL") or default_base).rstrip("/")
        return cls(
            api_token=(os.getenv("COC_API_TOKEN") or "").strip() or None,
            base_url=base_url,
            dev_email=(os.getenv("COC_DEV_EMAIL") or "").strip() or None,
            dev_password=(os.getenv("COC_DEV_PASSWORD") or "").strip() or None,
        )


class CoCApiClient:
    """Read-only client for Supercell's Official Clash of Clans REST API."""

    def __init__(
        self,
        config: CoCApiConfig | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self.config = config or CoCApiConfig.from_env()
        self.session = session or requests.Session()
        self._resolved_token: str | None = self.config.api_token

    def _detect_public_ip(self) -> str:
        resp = self.session.get(
            "https://api.ipify.org",
            params={"format": "json"},
            timeout=self.config.timeout_seconds,
        )
        resp.raise_for_status()
        ip = resp.json().get("ip", "").strip()
        if not ip:
            raise CoCApiError("Could not determine runner public IPv4 address.")
        return ip

    def _provision_dynamic_token(self) -> str:
        """Obtain or rotate a developer key bound to the current runner IP."""
        if not (self.config.dev_email and self.config.dev_password):
            raise CoCApiError(
                "Missing Clash of Clans credentials. Configure COC_API_TOKEN "
                "(recommended with RoyaleAPI proxy IP 45.79.218.79) or "
                "COC_DEV_EMAIL + COC_DEV_PASSWORD in GitHub Secrets."
            )

        current_ip = self._detect_public_ip()
        login_resp = self.session.post(
            f"{DEV_PORTAL_BASE}/login",
            json={"email": self.config.dev_email, "password": self.config.dev_password},
            timeout=self.config.timeout_seconds,
        )
        if login_resp.status_code != 200:
            raise CoCApiError(
                f"Developer portal login failed with HTTP {login_resp.status_code}."
            )

        list_resp = self.session.post(
            f"{DEV_PORTAL_BASE}/apikey/list",
            json={},
            timeout=self.config.timeout_seconds,
        )
        list_resp.raise_for_status()
        keys = list_resp.json().get("keys") or []

        for key in keys:
            if current_ip in (key.get("cidrRanges") or []):
                return str(key["key"])

        # Revoke stale GitHub Actions keys created earlier if needed
        for key in keys:
            if key.get("name") == KEY_NAME:
                self.session.post(
                    f"{DEV_PORTAL_BASE}/apikey/revoke",
                    json={"id": key.get("id")},
                    timeout=self.config.timeout_seconds,
                )

        create_resp = self.session.post(
            f"{DEV_PORTAL_BASE}/apikey/create",
            json={
                "name": KEY_NAME,
                "description": "Automated read-only key for GitHub Actions farming tracker",
                "cidrRanges": [current_ip],
                "scopes": None,
            },
            timeout=self.config.timeout_seconds,
        )
        create_resp.raise_for_status()
        created_key = (create_resp.json().get("key") or {}).get("key")
        if not created_key:
            raise CoCApiError("Failed to create dynamic Clash of Clans API key.")
        return str(created_key)

    def get_token(self) -> str:
        if not self._resolved_token:
            self._resolved_token = self._provision_dynamic_token()
        return self._resolved_token

    def get_player(self, player_tag: str) -> dict[str, Any]:
        """Fetch player profile, achievements, heroes, and village progression."""
        token = self.get_token()
        encoded = encode_tag(player_tag)
        url = f"{self.config.base_url}/players/{encoded}"
        resp = self.session.get(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
            timeout=self.config.timeout_seconds,
        )
        if resp.status_code == 403:
            raise CoCApiError(
                "HTTP 403 Access Denied from Clash of Clans API. If running on "
                "GitHub Actions with a static COC_API_TOKEN, whitelist RoyaleAPI "
                "proxy IP 45.79.218.79 and set COC_USE_ROYALEAPI_PROXY=true, or "
                "use COC_DEV_EMAIL + COC_DEV_PASSWORD."
            )
        if resp.status_code == 404:
            raise CoCApiError(f"Player tag {normalize_tag(player_tag)} was not found.")
        if resp.status_code != 200:
            raise CoCApiError(
                f"Clash of Clans API returned HTTP {resp.status_code}: {resp.text[:240]}"
            )
        return resp.json()


def build_demo_player_payload(player_tag: str = "#DEMO88VN") -> dict[str, Any]:
    """Generate a realistic sample Official CoC API payload for initial setup / CI preview."""
    return {
        "tag": normalize_tag(player_tag),
        "name": "Chief Khoa (Demo)",
        "townHallLevel": 14,
        "townHallWeaponLevel": 5,
        "expLevel": 212,
        "trophies": 3120,
        "bestTrophies": 4820,
        "attackWins": 148,
        "defenseWins": 19,
        "warStars": 1460,
        "clan": {
            "tag": "#2Y89G0V9",
            "name": "VN DeadBase Hunters",
            "clanLevel": 18,
        },
        "league": {
            "id": 29000015,
            "name": "Master League I",
        },
        "heroes": [
            {"name": "Barbarian King", "level": 78, "maxLevel": 80, "village": "home"},
            {"name": "Archer Queen", "level": 80, "maxLevel": 80, "village": "home"},
            {"name": "Grand Warden", "level": 55, "maxLevel": 55, "village": "home"},
            {"name": "Royal Champion", "level": 28, "maxLevel": 30, "village": "home"},
        ],
        "achievements": [
            {
                "name": "Gold Grab",
                "stars": 3,
                "value": 1_845_620_000,
                "target": 2_000_000_000,
                "info": "Steal 2,000,000,000 gold",
                "village": "home",
            },
            {
                "name": "Elixir Escapade",
                "stars": 3,
                "value": 1_792_410_000,
                "target": 2_000_000_000,
                "info": "Steal 2,000,000,000 elixir",
                "village": "home",
            },
            {
                "name": "Heroic Heist",
                "stars": 3,
                "value": 14_820_500,
                "target": 20_000_000,
                "info": "Steal 20,000,000 Dark Elixir",
                "village": "home",
            },
            {
                "name": "Conqueror",
                "stars": 3,
                "value": 6412,
                "target": 5000,
                "info": "Win 5000 Multiplayer Battles",
                "village": "home",
            },
        ],
    }
