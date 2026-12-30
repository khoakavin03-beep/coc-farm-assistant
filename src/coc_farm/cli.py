"""Command-line interface for Clash of Clans Farming Assistant (Multi-Account Official API & OpenCV)."""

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
    resolve_and_persist_account_tags,
    send_notifications,
    update_history_files,
    update_multi_account_entry,
    write_accounts_index,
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
    """Sync one or multiple Clash of Clans accounts into docs/data/ for GitHub Pages."""
    data_dir = Path(args.data_dir)
    env_tags = (os.getenv("COC_PLAYER_TAGS") or os.getenv("COC_PLAYER_TAG") or "").strip()
    tags = resolve_and_persist_account_tags(
        data_dir=data_dir,
        cli_input=args.player_tag,
        env_tags=env_tags,
    )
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

    records: list[dict] = []
    errors: list[dict[str, str]] = []
    sent_all: list[str] = []

    if tags and has_credentials and not args.demo:
        client = CoCApiClient(config=cfg)
        for idx, tag in enumerate(tags):
            try:
                player_payload = client.get_player(tag)
                snapshot = build_snapshot(player_payload, source_mode="live")
                rec = update_multi_account_entry(
                    data_dir=data_dir,
                    snapshot=snapshot,
                    planner_overrides=planner_overrides,
                )
                records.append(rec)
                if idx == 0:
                    update_history_files(
                        data_dir=data_dir,
                        snapshot=snapshot,
                        planner_overrides=planner_overrides,
                    )
            except CoCApiError as exc:
                errors.append({"tag": tag, "error": str(exc)})

        if not records and errors:
            raise CoCApiError(f"All configured tags failed to sync: {errors}")
    else:
        if args.strict_live:
            raise CoCApiError(
                "Strict live sync requested, but player tags or API credentials are missing."
            )
        demo_tags = tags or ["#GUULR822P"]
        now = datetime.now(timezone.utc).replace(microsecond=0)
        for idx, dtag in enumerate(demo_tags):
            current_demo = build_demo_player_payload(dtag)
            if idx > 0:
                current_demo["name"] = f"Chief Alt #{idx + 1} (Demo)"
                current_demo["townHallLevel"] = max(9, 14 - idx * 2)
                current_demo["trophies"] = max(1600, 3120 - idx * 550)
            snapshot = build_snapshot(current_demo, source_mode="demo", timestamp_iso=now.isoformat())
            rec = update_multi_account_entry(
                data_dir=data_dir,
                snapshot=snapshot,
                planner_overrides=planner_overrides,
            )
            records.append(rec)
            if idx == 0:
                history_file = data_dir / "farming_history.json"
                if not history_file.exists():
                    for hours_ago, dg, de, dde in [(12, -4_100_000, -3_850_000, -35_500), (6, -1_950_000, -1_820_000, -16_200)]:
                        past = build_demo_player_payload(dtag)
                        for ach in past["achievements"]:
                            if ach["name"] == "Gold Grab":
                                ach["value"] += dg
                            elif ach["name"] == "Elixir Escapade":
                                ach["value"] += de
                            elif ach["name"] == "Heroic Heist":
                                ach["value"] += dde
                        ts_iso = (now - timedelta(hours=hours_ago)).isoformat()
                        update_history_files(
                            data_dir,
                            build_snapshot(past, source_mode="demo", timestamp_iso=ts_iso),
                            planner_overrides=planner_overrides,
                        )
                update_history_files(
                    data_dir=data_dir,
                    snapshot=snapshot,
                    planner_overrides=planner_overrides,
                )

    write_accounts_index(data_dir, records)

    for rec in records:
        sent = send_notifications(
            {"player": rec["player"], "analytics": rec["analytics"]},
            discord_webhook_url=(os.getenv("DISCORD_WEBHOOK_URL") or "").strip() or None,
            telegram_bot_token=(os.getenv("TELEGRAM_BOT_TOKEN") or "").strip() or None,
            telegram_chat_id=(os.getenv("TELEGRAM_CHAT_ID") or "").strip() or None,
        )
        sent_all.extend(sent)

    print(
        json.dumps(
            {
                "status": "ok",
                "accountsSynced": [
                    {
                        "name": r["player"]["name"],
                        "tag": r["player"]["tag"],
                        "th": r["player"]["townHallLevel"],
                        "sourceMode": r["player"]["sourceMode"],
                    }
                    for r in records
                ],
                "errors": errors,
                "notificationsSent": sorted(set(sent_all)),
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
        description="Clash of Clans Farming Assistant — Multi-Account Official API Tracker & OpenCV Dead Base / Loot Filter",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Sync one or multiple Official Clash of Clans API accounts")
    p_sync.add_argument(
        "--player-tag",
        default=None,
        help="Single tag (#TAG), comma-separated tags (#TAG1,#TAG2), or +#NEW_TAG / -#OLD_TAG",
    )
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
