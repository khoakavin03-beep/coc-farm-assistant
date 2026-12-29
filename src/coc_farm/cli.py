"""Command-line interface for Clash of Clans Farming Assistant (GitHub Actions & Local CLI)."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import cv2

from coc_farm.api_client import (
    CoCApiClient,
    CoCApiConfig,
    CoCApiError,
    build_demo_player_payload,
)
from coc_farm.dead_base import (
    analysis_to_dict,
    analyze_base_screenshot,
    render_annotated_analysis,
    save_annotated_image,
)
from coc_farm.loot_ocr import LootFilterConfig
from coc_farm.sample_generator import generate_demo_sample_files
from coc_farm.tracker import (
    build_snapshot,
    send_notifications,
    update_history_files,
)


def _env_int(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw.replace("_", "").replace(",", ""))
    except ValueError:
        return default


def cmd_sync(args: argparse.Namespace) -> int:
    """Sync Official Clash of Clans API telemetry into docs/data/ for GitHub Pages."""
    data_dir = Path(args.data_dir)
    player_tag = (args.player_tag or os.getenv("COC_PLAYER_TAG") or "").strip()
    cfg = CoCApiConfig.from_env()
    has_credentials = bool(cfg.api_token or (cfg.dev_email and cfg.dev_password))

    planner_overrides = {
        "target_gold": _env_int("FARM_TARGET_GOLD", 18_000_000),
        "target_elixir": _env_int("FARM_TARGET_ELIXIR", 18_000_000),
        "target_dark": _env_int("FARM_TARGET_DARK", 220_000),
        "filter_min_gold": _env_int("FILTER_MIN_GOLD", 650_000),
        "filter_min_elixir": _env_int("FILTER_MIN_ELIXIR", 650_000),
        "filter_min_dark": _env_int("FILTER_MIN_DARK", 6_000),
    }

    if player_tag and has_credentials and not args.demo:
        client = CoCApiClient(config=cfg)
        player_payload = client.get_player(player_tag)
        snapshot = build_snapshot(player_payload, source_mode="live")
        payload = update_history_files(
            data_dir=data_dir,
            snapshot=snapshot,
            planner_overrides=planner_overrides,
        )
    else:
        if args.strict_live:
            raise CoCApiError(
                "Strict live sync requested, but COC_PLAYER_TAG or API credentials are missing."
            )
        # Seed realistic multi-point demo history if history is empty so Dashboard charts look great out-of-the-box
        demo_tag = player_tag or "#DEMO88VN"
        history_file = data_dir / "farming_history.json"
        now = datetime.now(timezone.utc).replace(microsecond=0)
        if not history_file.exists():
            offsets = [
                (18, -6_400_000, -6_100_000, -54_000, -45),
                (12, -4_100_000, -3_850_000, -35_500, -28),
                (6, -1_950_000, -1_820_000, -16_200, -12),
            ]
            for hours_ago, dg, de, dde, dt in offsets:
                past_payload = build_demo_player_payload(demo_tag)
                past_payload["trophies"] += dt
                for ach in past_payload["achievements"]:
                    if ach["name"] == "Gold Grab":
                        ach["value"] += dg
                    elif ach["name"] == "Elixir Escapade":
                        ach["value"] += de
                    elif ach["name"] == "Heroic Heist":
                        ach["value"] += dde
                ts_iso = (now - timedelta(hours=hours_ago)).isoformat()
                snap = build_snapshot(past_payload, source_mode="demo", timestamp_iso=ts_iso)
                update_history_files(data_dir, snap, planner_overrides=planner_overrides)

        current_demo = build_demo_player_payload(demo_tag)
        snapshot = build_snapshot(current_demo, source_mode="demo", timestamp_iso=now.isoformat())
        payload = update_history_files(
            data_dir=data_dir,
            snapshot=snapshot,
            planner_overrides=planner_overrides,
        )

    sent = send_notifications(
        payload,
        discord_webhook_url=(os.getenv("DISCORD_WEBHOOK_URL") or "").strip() or None,
        telegram_bot_token=(os.getenv("TELEGRAM_BOT_TOKEN") or "").strip() or None,
        telegram_chat_id=(os.getenv("TELEGRAM_CHAT_ID") or "").strip() or None,
    )

    print(
        json.dumps(
            {
                "status": "ok",
                "sourceMode": payload["player"]["sourceMode"],
                "player": payload["player"]["name"],
                "tag": payload["player"]["tag"],
                "trophies": payload["player"]["trophies"],
                "trophyStatus": payload["analytics"]["trophyStatus"],
                "notificationsSent": sent,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    """Analyze a Clash of Clans base screenshot for HUD Loot thresholds and Dead Base collectors."""
    image_path = Path(args.image)
    bgr = cv2.imread(str(image_path))
    if bgr is None:
        print(f"Error: Could not read image at {image_path}", file=sys.stderr)
        return 1

    cfg = LootFilterConfig(
        min_gold=args.min_gold,
        min_elixir=args.min_elixir,
        min_dark_elixir=args.min_dark,
        mode=args.mode,
        require_dark_in_or=args.require_dark,
    )
    analysis = analyze_base_screenshot(
        bgr,
        filter_config=cfg,
        min_full_collectors=args.min_collectors,
        min_dead_score=args.min_dead_score,
    )

    if args.output_image:
        annotated = render_annotated_analysis(bgr, analysis)
        save_annotated_image(Path(args.output_image), annotated)

    result_dict = analysis_to_dict(analysis)
    if args.output_json:
        out_json = Path(args.output_json)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(result_dict, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps(result_dict, indent=2, ensure_ascii=False))
    return 0


def cmd_generate_samples(args: argparse.Namespace) -> int:
    """Generate sample Dead Base and Active Base screenshots into docs/data/samples/."""
    out_dir = Path(args.output_dir)
    paths = generate_demo_sample_files(out_dir)
    for label, img_path in paths.items():
        bgr = cv2.imread(str(img_path))
        analysis = analyze_base_screenshot(bgr)
        annotated = render_annotated_analysis(bgr, analysis)
        save_annotated_image(out_dir / f"{label}_annotated.png", annotated)
    print(json.dumps({k: str(v) for k, v in paths.items()}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="coc-farm",
        description="Clash of Clans Farming Assistant — Official API Tracker & OpenCV Dead Base / Loot Filter",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Sync Official Clash of Clans API data for GitHub Pages")
    p_sync.add_argument("--player-tag", default=None, help="Player tag (e.g. #2PP), or set COC_PLAYER_TAG")
    p_sync.add_argument("--data-dir", default="docs/data", help="Output JSON directory for GitHub Pages")
    p_sync.add_argument("--demo", action="store_true", help="Force demo telemetry output")
    p_sync.add_argument("--strict-live", action="store_true", help="Fail if live API credentials are missing")
    p_sync.set_defaults(func=cmd_sync)

    p_an = sub.add_parser("analyze", help="Analyze base screenshot via OCR/Template Loot & OpenCV Dead Base")
    p_an.add_argument("image", help="Path to Clash of Clans battle/scout screenshot")
    p_an.add_argument("--min-gold", type=int, default=600_000, help="Minimum Gold threshold")
    p_an.add_argument("--min-elixir", type=int, default=600_000, help="Minimum Elixir threshold")
    p_an.add_argument("--min-dark", type=int, default=5_000, help="Minimum Dark Elixir threshold")
    p_an.add_argument("--mode", choices=["OR", "AND", "COMBINED"], default="OR", help="Threshold filter logic")
    p_an.add_argument("--require-dark", action="store_true", help="Require Dark Elixir threshold even in OR mode")
    p_an.add_argument("--min-collectors", type=int, default=4, help="Minimum full outer collectors for Dead Base")
    p_an.add_argument("--min-dead-score", type=float, default=55.0, help="Minimum Dead Base score (0-100)")
    p_an.add_argument("--output-image", default=None, help="Optional path to save annotated screenshot PNG")
    p_an.add_argument("--output-json", default=None, help="Optional path to save JSON report")
    p_an.set_defaults(func=cmd_analyze)

    p_gen = sub.add_parser("generate-samples", help="Generate synthetic Dead Base & Active Base sample images")
    p_gen.add_argument("--output-dir", default="docs/data/samples", help="Directory to write sample PNGs")
    p_gen.set_defaults(func=cmd_generate_samples)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
