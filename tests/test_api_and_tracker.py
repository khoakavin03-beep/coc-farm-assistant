"""Unit tests for Official Clash of Clans API client, dynamic IP key provisioning, and farming tracker."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock
import pytest

from coc_farm.api_client import (
    CoCApiClient,
    CoCApiConfig,
    CoCApiError,
    ROYALEAPI_PROXY_BASE,
    build_demo_player_payload,
    encode_tag,
    normalize_tag,
)
from coc_farm.tracker import (
    build_snapshot,
    compute_farming_analytics,
    get_farm_zone_for_th,
    update_history_files,
)


def test_normalize_and_encode_tag() -> None:
    assert normalize_tag(" 2pp ") == "#2PP"
    assert normalize_tag("#9y8g") == "#9Y8G"
    assert encode_tag("2pp") == "%232PP"
    with pytest.raises(ValueError):
        normalize_tag("   ")


def test_api_client_static_token_and_proxy() -> None:
    session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = build_demo_player_payload("#2PP")
    session.get.return_value = mock_resp

    cfg = CoCApiConfig(api_token="secret-jwt", base_url=ROYALEAPI_PROXY_BASE)
    client = CoCApiClient(config=cfg, session=session)
    data = client.get_player("2pp")

    assert data["tag"] == "#2PP"
    session.get.assert_called_once()
    called_url = session.get.call_args[0][0]
    assert called_url == f"{ROYALEAPI_PROXY_BASE}/players/%232PP"


def test_api_client_403_helpful_error() -> None:
    session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 403
    mock_resp.text = '{"reason":"accessDenied.invalidIp"}'
    session.get.return_value = mock_resp

    client = CoCApiClient(config=CoCApiConfig(api_token="bad-ip-token"), session=session)
    with pytest.raises(CoCApiError, match="45.79.218.79"):
        client.get_player("#2PP")


def test_dynamic_ip_token_provisioning() -> None:
    session = MagicMock()

    ip_resp = MagicMock(status_code=200)
    ip_resp.json.return_value = {"ip": "20.45.100.12"}

    player_resp = MagicMock(status_code=200)
    player_resp.json.return_value = build_demo_player_payload("#99AA")

    session.get.side_effect = [ip_resp, player_resp]

    login_resp = MagicMock(status_code=200)
    list_resp = MagicMock(status_code=200)
    list_resp.json.return_value = {"keys": []}
    create_resp = MagicMock(status_code=200)
    create_resp.json.return_value = {"key": {"key": "fresh-dynamic-token"}}

    session.post.side_effect = [login_resp, list_resp, create_resp]

    cfg = CoCApiConfig(dev_email="chief@example.com", dev_password="pw")
    client = CoCApiClient(config=cfg, session=session)
    player = client.get_player("#99AA")

    assert player["tag"] == "#99AA"
    assert client.get_token() == "fresh-dynamic-token"


def test_farming_velocity_and_trophy_zones(tmp_path: Path) -> None:
    p1 = build_demo_player_payload("#CHIEF1")
    p1["townHallLevel"] = 14
    p1["trophies"] = 3100
    s1 = build_snapshot(p1, timestamp_iso="2026-12-29T00:00:00+00:00")

    p2 = build_demo_player_payload("#CHIEF1")
    p2["townHallLevel"] = 14
    p2["trophies"] = 3100
    for ach in p2["achievements"]:
        if ach["name"] == "Gold Grab":
            ach["value"] += 3_600_000
        elif ach["name"] == "Elixir Escapade":
            ach["value"] += 3_000_000
        elif ach["name"] == "Heroic Heist":
            ach["value"] += 24_000
    s2 = build_snapshot(p2, timestamp_iso="2026-12-29T03:00:00+00:00")

    update_history_files(tmp_path, s1)
    result = update_history_files(tmp_path, s2)

    analytics = result["analytics"]
    assert analytics["trophyStatus"] == "OPTIMAL"
    assert analytics["velocityPerHour"]["gold"] == 1_200_000
    assert analytics["velocityPerHour"]["elixir"] == 1_000_000
    assert analytics["velocityPerHour"]["darkElixir"] == 8_000
    assert analytics["planner"]["estimatedRaidsTotal"] >= 20

    # Verify trophy boundary warnings
    s_low = dict(s2, trophies=1500)
    low_analytics = compute_farming_analytics([s_low])
    assert low_analytics["trophyStatus"] == "TOO_LOW"

    zone_th11 = get_farm_zone_for_th(11)
    assert zone_th11.min_trophies == 2000
