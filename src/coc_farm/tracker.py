"""Farming telemetry tracker, Dead-Base trophy recommender, and schedule planner."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import json
import math
import requests


@dataclass(frozen=True)
class FarmZoneRecommendation:
    """Optimal trophy range and army recommendation for finding Dead Bases by Town Hall."""

    town_hall: int
    min_trophies: int
    max_trophies: int
    league_label: str
    recommended_army: str
    avg_dead_base_gold: int
    avg_dead_base_elixir: int
    avg_dead_base_dark: int


FARM_ZONES_BY_TH: dict[int, FarmZoneRecommendation] = {
    2: FarmZoneRecommendation(2, 0, 250, "Unranked – Bronze III", "Barbarians", 15_000, 15_000, 0),
    3: FarmZoneRecommendation(3, 100, 400, "Bronze III – Bronze I", "Barbarians + Archers", 45_000, 45_000, 0),
    4: FarmZoneRecommendation(4, 250, 600, "Bronze II – Silver III", "Barch + Giants", 90_000, 90_000, 0),
    5: FarmZoneRecommendation(5, 450, 850, "Bronze I – Silver II", "Barch + Wall Breakers", 150_000, 150_000, 0),
    6: FarmZoneRecommendation(6, 700, 1150, "Silver III – Silver I", "Barch + Giants + Healers", 220_000, 220_000, 0),
    7: FarmZoneRecommendation(7, 1100, 1450, "Silver II – Gold III", "Barch (Barbarians + Archers)", 300_000, 300_000, 1_200),
    8: FarmZoneRecommendation(8, 1350, 1750, "Gold III – Gold I", "Barch + Wall Breakers", 400_000, 400_000, 2_200),
    9: FarmZoneRecommendation(9, 1650, 2150, "Gold II – Crystal III", "Baby Dragons / Goblin Knife", 500_000, 500_000, 3_500),
    10: FarmZoneRecommendation(10, 1900, 2450, "Crystal III – Crystal I", "Mass Baby Dragons", 600_000, 600_000, 4_800),
    11: FarmZoneRecommendation(11, 2000, 2700, "Crystal III – Master III", "Sneaky Goblins + Jump/Haste", 700_000, 700_000, 6_000),
    12: FarmZoneRecommendation(12, 2200, 2900, "Crystal II – Master II", "Sneaky Goblins + Super Wall Breakers", 750_000, 750_000, 6_800),
    13: FarmZoneRecommendation(13, 2550, 3200, "Crystal I – Champion III", "Sneaky Goblins + Jump + Haste", 850_000, 850_000, 7_800),
    14: FarmZoneRecommendation(14, 2750, 3450, "Master II – Champion II", "Sneaky Goblins + Super Wall Breakers", 900_000, 900_000, 8_500),
    15: FarmZoneRecommendation(15, 3000, 3850, "Master I – Champion I", "Sneaky Goblins + Eternal Tome", 980_000, 980_000, 9_500),
    16: FarmZoneRecommendation(16, 3200, 4300, "Champion III – Titan III", "Sneaky Goblins + Root/Haste", 1_050_000, 1_050_000, 10_500),
    17: FarmZoneRecommendation(17, 3400, 4700, "Champion II – Titan II", "Sneaky Goblins + Hero Equipment", 1_150_000, 1_150_000, 11_500),
}


def get_farm_zone_for_th(town_hall: int) -> FarmZoneRecommendation:
    clamped = max(2, min(17, int(town_hall or 11)))
    return FARM_ZONES_BY_TH[clamped]


def extract_achievement_value(player_data: dict[str, Any], name: str) -> int:
    for item in player_data.get("achievements") or []:
        if str(item.get("name", "")).lower() == name.lower():
            return int(item.get("value", 0))
    return 0


def build_snapshot(
    player_data: dict[str, Any],
    source_mode: str = "live",
    timestamp_iso: str | None = None,
) -> dict[str, Any]:
    """Convert an Official API player response into a compact farming snapshot."""
    ts = timestamp_iso or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    heroes = [
        {
            "name": h.get("name"),
            "level": h.get("level"),
            "maxLevel": h.get("maxLevel"),
        }
        for h in (player_data.get("heroes") or [])
        if h.get("village") == "home"
    ]
    return {
        "timestamp": ts,
        "sourceMode": source_mode,
        "tag": player_data.get("tag", "#UNKNOWN"),
        "name": player_data.get("name", "Unknown Chief"),
        "townHallLevel": int(player_data.get("townHallLevel", 11)),
        "expLevel": int(player_data.get("expLevel", 1)),
        "trophies": int(player_data.get("trophies", 0)),
        "attackWins": int(player_data.get("attackWins", 0)),
        "leagueName": (player_data.get("league") or {}).get("name", "Unranked"),
        "clanName": (player_data.get("clan") or {}).get("name", "No Clan"),
        "goldGrab": extract_achievement_value(player_data, "Gold Grab"),
        "elixirEscapade": extract_achievement_value(player_data, "Elixir Escapade"),
        "heroicHeist": extract_achievement_value(player_data, "Heroic Heist"),
        "totalMultiplayerWins": extract_achievement_value(player_data, "Conqueror"),
        "heroes": heroes,
    }


def compute_farming_analytics(
    history: list[dict[str, Any]],
    target_gold: int = 18_000_000,
    target_elixir: int = 18_000_000,
    target_dark: int = 220_000,
    filter_min_gold: int = 650_000,
    filter_min_elixir: int = 650_000,
    filter_min_dark: int = 6_000,
) -> dict[str, Any]:
    """Compute hourly/daily farming velocity, trophy zone status, and raid schedule."""
    if not history:
        raise ValueError("History must contain at least one snapshot.")

    latest = history[-1]
    th = int(latest.get("townHallLevel", 12))
    trophies = int(latest.get("trophies", 0))
    zone = get_farm_zone_for_th(th)

    if trophies < zone.min_trophies:
        trophy_status = "TOO_LOW"
        trophy_advice = (
            f"Cúp hiện tại ({trophies}) thấp hơn vùng Dead Base tối ưu cho TH{th} "
            f"({zone.min_trophies}–{zone.max_trophies}). Nên đẩy thêm +{zone.min_trophies - trophies} cúp."
        )
    elif trophies > zone.max_trophies:
        trophy_status = "TOO_HIGH"
        trophy_advice = (
            f"Cúp hiện tại ({trophies}) cao hơn vùng Dead Base tối ưu cho TH{th} "
            f"({zone.min_trophies}–{zone.max_trophies}). Nên hạ bớt -{trophies - zone.max_trophies} cúp bằng Sneaky Goblins."
        )
    else:
        trophy_status = "OPTIMAL"
        trophy_advice = (
            f"Đang nằm đúng vùng Dead Base vàng cho TH{th} "
            f"({zone.league_label}: {zone.min_trophies}–{zone.max_trophies} cúp)."
        )

    # Calculate rolling velocity over oldest sample within last 24h (or earliest available)
    latest_dt = datetime.fromisoformat(latest["timestamp"].replace("Z", "+00:00"))
    baseline = history[0]
    for snap in history:
        snap_dt = datetime.fromisoformat(snap["timestamp"].replace("Z", "+00:00"))
        hours_diff = (latest_dt - snap_dt).total_seconds() / 3600.0
        if hours_diff <= 24.5:
            baseline = snap
            break

    base_dt = datetime.fromisoformat(baseline["timestamp"].replace("Z", "+00:00"))
    elapsed_hours = max(0.0, (latest_dt - base_dt).total_seconds() / 3600.0)

    delta_gold = max(0, int(latest["goldGrab"]) - int(baseline["goldGrab"]))
    delta_elixir = max(0, int(latest["elixirEscapade"]) - int(baseline["elixirEscapade"]))
    delta_dark = max(0, int(latest["heroicHeist"]) - int(baseline["heroicHeist"]))

    if elapsed_hours >= 0.25:
        gold_per_hour = int(round(delta_gold / elapsed_hours))
        elixir_per_hour = int(round(delta_elixir / elapsed_hours))
        dark_per_hour = int(round(delta_dark / elapsed_hours))
    else:
        gold_per_hour = 0
        elixir_per_hour = 0
        dark_per_hour = 0

    eff_raid_gold = max(filter_min_gold, zone.avg_dead_base_gold)
    eff_raid_elixir = max(filter_min_elixir, zone.avg_dead_base_elixir)
    eff_raid_dark = max(filter_min_dark, zone.avg_dead_base_dark)

    raids_for_gold = math.ceil(target_gold / max(1, eff_raid_gold))
    raids_for_elixir = math.ceil(target_elixir / max(1, eff_raid_elixir))
    raids_for_dark = math.ceil(target_dark / max(1, eff_raid_dark))
    estimated_raids = max(raids_for_gold, raids_for_elixir, raids_for_dark)

    # With Sneaky Goblins (~4–5 raids per 15-min session, or ~12 raids/hour with Training Potion)
    sessions_without_boost = math.ceil(estimated_raids / 4)
    hours_with_training_potion = round(estimated_raids / 12.0, 1)

    return {
        "updatedAt": latest["timestamp"],
        "trophyStatus": trophy_status,
        "trophyAdvice": trophy_advice,
        "recommendedZone": asdict(zone),
        "windowHours": round(elapsed_hours, 2),
        "windowDelta": {
            "gold": delta_gold,
            "elixir": delta_elixir,
            "darkElixir": delta_dark,
        },
        "velocityPerHour": {
            "gold": gold_per_hour,
            "elixir": elixir_per_hour,
            "darkElixir": dark_per_hour,
        },
        "planner": {
            "targetGold": target_gold,
            "targetElixir": target_elixir,
            "targetDarkElixir": target_dark,
            "filterMinGold": filter_min_gold,
            "filterMinElixir": filter_min_elixir,
            "filterMinDarkElixir": filter_min_dark,
            "estimatedRaidsTotal": estimated_raids,
            "raidsBreakdown": {
                "gold": raids_for_gold,
                "elixir": raids_for_elixir,
                "darkElixir": raids_for_dark,
            },
            "sessions15Min": sessions_without_boost,
            "boostedHours": hours_with_training_potion,
        },
    }


def update_history_files(
    data_dir: Path,
    snapshot: dict[str, Any],
    max_entries: int = 336,
    planner_overrides: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Persist snapshot history and computed analytics JSON for GitHub Pages."""
    data_dir.mkdir(parents=True, exist_ok=True)
    history_path = data_dir / "farming_history.json"
    latest_path = data_dir / "latest_player.json"

    history: list[dict[str, Any]] = []
    if history_path.exists():
        try:
            loaded = json.loads(history_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                history = loaded
        except json.JSONDecodeError:
            history = []

    # Avoid mixing demo history with live player tag history
    if history and history[-1].get("tag") != snapshot.get("tag"):
        history = []

    history.append(snapshot)
    history = history[-max_entries:]

    overrides = planner_overrides or {}
    analytics = compute_farming_analytics(history, **overrides)

    payload = {
        "player": snapshot,
        "analytics": analytics,
    }
    history_path.write_text(
        json.dumps(history, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    latest_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return payload


def send_notifications(
    payload: dict[str, Any],
    discord_webhook_url: str | None = None,
    telegram_bot_token: str | None = None,
    telegram_chat_id: str | None = None,
) -> list[str]:
    """Send optional farming sync summary to Discord and/or Telegram."""
    sent: list[str] = []
    player = payload["player"]
    analytics = payload["analytics"]
    delta = analytics["windowDelta"]
    plan = analytics["planner"]

    summary_text = (
        f"⚔️ CoC Farm Sync — {player['name']} ({player['tag']} | TH{player['townHallLevel']})\n"
        f"🏆 Cúp: {player['trophies']} ({analytics['trophyStatus']})\n"
        f"💰 Farm 24h gần nhất: +{delta['gold']:,} Gold | +{delta['elixir']:,} Elixir | +{delta['darkElixir']:,} DE\n"
        f"🎯 Kế hoạch mục tiêu: ~{plan['estimatedRaidsTotal']} trận Dead Base (~{plan['boostedHours']}h bật Bình Huấn Luyện)\n"
        f"💡 {analytics['trophyAdvice']}"
    )

    if discord_webhook_url:
        resp = requests.post(
            discord_webhook_url,
            json={"content": summary_text},
            timeout=15,
        )
        resp.raise_for_status()
        sent.append("discord")

    if telegram_bot_token and telegram_chat_id:
        tg_url = f"https://api.telegram.org/bot{telegram_bot_token}/sendMessage"
        resp = requests.post(
            tg_url,
            json={"chat_id": telegram_chat_id, "text": summary_text},
            timeout=15,
        )
        resp.raise_for_status()
        sent.append("telegram")

    return sent


def sanitize_tag_filename(tag: str) -> str:
    """Convert '#GUULR822P' -> 'GUULR822P' for safe JSON filenames."""
    return "".join(ch for ch in tag.upper() if ch.isalnum()) or "UNKNOWN"


def parse_tag_tokens(raw: str) -> list[str]:
    """Split comma/space/newline-separated player tags into normalized '#TAG' strings."""
    tokens: list[str] = []
    for part in raw.replace(";", ",").replace("\n", ",").split(","):
        for piece in part.strip().split():
            cleaned = piece.strip().upper()
            if not cleaned:
                continue
            if cleaned[0] in {"+", "-"}:
                prefix = cleaned[0]
                body = cleaned[1:].lstrip("#")
                if body:
                    tokens.append(f"{prefix}#{body}")
            else:
                body = cleaned.lstrip("#")
                if body:
                    tokens.append(f"#{body}")
    return tokens


def resolve_and_persist_account_tags(
    data_dir: Path,
    cli_input: str | None = None,
    env_tags: str | None = None,
) -> list[str]:
    """Load saved multi-account tags from accounts_config.json and apply +ADD / -REMOVE / list updates."""
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = data_dir / "accounts_config.json"
    saved_tags: list[str] = []
    if cfg_path.exists():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            for t in loaded.get("tags") or []:
                for parsed in parse_tag_tokens(str(t)):
                    if not parsed.startswith(("+", "-")) and parsed not in saved_tags:
                        saved_tags.append(parsed)
        except json.JSONDecodeError:
            saved_tags = []

    if env_tags:
        for parsed in parse_tag_tokens(env_tags):
            if not parsed.startswith(("+", "-")) and parsed not in saved_tags:
                saved_tags.append(parsed)

    if cli_input and cli_input.strip():
        ops = parse_tag_tokens(cli_input)
        has_plain_replacement = any(not op.startswith(("+", "-")) for op in ops)
        if has_plain_replacement:
            new_list: list[str] = []
            for op in ops:
                if not op.startswith(("+", "-")) and op not in new_list:
                    new_list.append(op)
            saved_tags = new_list
        else:
            for op in ops:
                if op.startswith("+#"):
                    t = op[1:]
                    if t not in saved_tags:
                        saved_tags.append(t)
                elif op.startswith("-#"):
                    t = op[1:]
                    saved_tags = [x for x in saved_tags if x != t]

    if saved_tags:
        cfg_path.write_text(
            json.dumps({"tags": saved_tags}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return saved_tags


def update_multi_account_entry(
    data_dir: Path,
    snapshot: dict[str, Any],
    max_entries: int = 336,
    planner_overrides: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Persist per-account history under docs/data/accounts/<TAG>.json and return payload."""
    accounts_dir = data_dir / "accounts"
    accounts_dir.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_tag_filename(str(snapshot.get("tag", "#UNKNOWN")))
    acc_path = accounts_dir / f"{safe_name}.json"

    history: list[dict[str, Any]] = []
    if acc_path.exists():
        try:
            loaded = json.loads(acc_path.read_text(encoding="utf-8"))
            if isinstance(loaded.get("history"), list):
                history = loaded["history"]
        except json.JSONDecodeError:
            history = []

    if history and history[-1].get("sourceMode") != snapshot.get("sourceMode"):
        history = []

    history.append(snapshot)
    history = history[-max_entries:]

    analytics = compute_farming_analytics(history, **(planner_overrides or {}))
    record = {
        "player": snapshot,
        "analytics": analytics,
        "history": history,
    }
    acc_path.write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return record


def write_accounts_index(data_dir: Path, records: list[dict[str, Any]]) -> dict[str, Any]:
    """Write docs/data/accounts_index.json summarizing all tracked accounts for the Multi-Acc UI."""
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    index_payload = {
        "updatedAt": now_iso,
        "count": len(records),
        "accounts": [
            {
                "tag": r["player"]["tag"],
                "fileKey": sanitize_tag_filename(r["player"]["tag"]),
                "player": r["player"],
                "analytics": r["analytics"],
            }
            for r in records
        ],
    }
    (data_dir / "accounts_index.json").write_text(
        json.dumps(index_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return index_payload

