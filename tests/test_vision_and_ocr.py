"""Unit tests for OpenCV Dead Base detector and HUD Loot OCR / Template Matcher."""

from __future__ import annotations

from pathlib import Path
import cv2

from coc_farm.dead_base import (
    analyze_base_screenshot,
    detect_dead_base,
    render_annotated_analysis,
    save_annotated_image,
)
from coc_farm.loot_ocr import (
    LootFilterConfig,
    LootValues,
    evaluate_loot_filter,
    extract_loot_from_image,
)
from coc_farm.sample_generator import create_synthetic_base_image


def test_extract_loot_ocr_and_template_accuracy() -> None:
    img = create_synthetic_base_image(
        gold=876_540,
        elixir=732_100,
        dark_elixir=9_450,
        dead_base=True,
    )
    ocr_loot = extract_loot_from_image(img, prefer_ocr=True)
    assert ocr_loot.gold == 876_540
    assert ocr_loot.elixir == 732_100
    assert ocr_loot.dark_elixir == 9_450

    tmpl_loot = extract_loot_from_image(img, prefer_ocr=False)
    assert tmpl_loot.gold == 876_540
    assert tmpl_loot.elixir == 732_100
    assert tmpl_loot.dark_elixir == 9_450


def test_dead_base_vs_active_base_detection(tmp_path: Path) -> None:
    dead_img = create_synthetic_base_image(
        gold=950_000,
        elixir=910_000,
        dark_elixir=8_500,
        dead_base=True,
    )
    active_img = create_synthetic_base_image(
        gold=210_000,
        elixir=180_000,
        dark_elixir=1_500,
        dead_base=False,
    )

    dead_res = detect_dead_base(dead_img)
    assert dead_res.is_dead_base is True
    assert dead_res.dead_base_score >= 85.0
    assert dead_res.outer_full_elixir_count == 6
    assert dead_res.outer_full_gold_count == 6

    active_res = detect_dead_base(active_img)
    assert active_res.is_dead_base is False
    assert active_res.dead_base_score < 25.0

    # End-to-end decision + annotation export
    full_dead = analyze_base_screenshot(dead_img)
    assert full_dead.recommendation == "ATTACK_DEAD_BASE"

    out_file = tmp_path / "annotated.png"
    annotated = render_annotated_analysis(dead_img, full_dead)
    save_annotated_image(out_file, annotated)
    assert out_file.exists()
    reloaded = cv2.imread(str(out_file))
    assert reloaded is not None and reloaded.shape == dead_img.shape


def test_active_high_loot_verdict() -> None:
    active_rich_img = create_synthetic_base_image(
        gold=1_100_000,
        elixir=1_050_000,
        dark_elixir=10_200,
        dead_base=False,
    )
    verdict = analyze_base_screenshot(
        active_rich_img,
        filter_config=LootFilterConfig(min_gold=700_000, min_elixir=700_000, mode="OR"),
    )
    assert verdict.loot_filter.passed is True
    assert verdict.dead_base.is_dead_base is False
    assert verdict.recommendation == "ATTACK_ACTIVE_HIGH_LOOT"


def test_loot_filter_modes() -> None:
    sample = LootValues(gold=800_000, elixir=400_000, dark_elixir=6_000, method="test", rois={})

    # OR passes because Gold >= 650k
    res_or = evaluate_loot_filter(
        sample,
        LootFilterConfig(min_gold=650_000, min_elixir=650_000, min_dark_elixir=5_000, mode="OR"),
    )
    assert res_or.passed is True

    # AND fails because Elixir < 650k
    res_and = evaluate_loot_filter(
        sample,
        LootFilterConfig(min_gold=650_000, min_elixir=650_000, min_dark_elixir=5_000, mode="AND"),
    )
    assert res_and.passed is False

    # COMBINED passes when Gold + Elixir (1.2M) >= 1.1M and Dark >= 5k
    res_comb = evaluate_loot_filter(
        sample,
        LootFilterConfig(min_gold=550_000, min_elixir=550_000, min_dark_elixir=5_000, mode="COMBINED"),
    )
    assert res_comb.passed is True
