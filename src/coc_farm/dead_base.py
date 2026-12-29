"""OpenCV Dead Base detector — identifies full outer-ring resource collectors and annotates bases."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any
import cv2
import numpy as np

from coc_farm.loot_ocr import (
    LootFilterConfig,
    LootFilterResult,
    LootValues,
    evaluate_loot_filter,
    extract_loot_from_image,
)


@dataclass(frozen=True)
class CollectorDetection:
    """Bounding box and classification for a detected full outer collector."""

    kind: str  # "full_elixir_collector" | "full_gold_mine" | "full_dark_drill"
    x: int
    y: int
    w: int
    h: int
    ring_zone: str  # "outer_ring" | "inner_core"
    confidence: float


@dataclass(frozen=True)
class DeadBaseResult:
    """Dead Base analysis summary from OpenCV collector fullness segmentation."""

    is_dead_base: bool
    dead_base_score: float
    outer_full_elixir_count: int
    outer_full_gold_count: int
    outer_full_dark_count: int
    inner_storage_signals: int
    outer_to_inner_ratio: float
    detections: list[CollectorDetection]
    summary: str


@dataclass(frozen=True)
class FullBaseAnalysis:
    """Combined Loot OCR + OpenCV Dead Base verdict for a base screenshot."""

    recommendation: str  # "ATTACK_DEAD_BASE" | "ATTACK_ACTIVE_HIGH_LOOT" | "SKIP_LOW_LOOT"
    recommendation_label: str
    loot: LootValues
    loot_filter: LootFilterResult
    dead_base: DeadBaseResult


def _build_playfield_masks(width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    """Return (valid_playfield_mask, outer_ring_mask) excluding HUD corners and troop bar."""
    playfield = np.full((height, width), 255, dtype=np.uint8)

    # Mask out Clash of Clans HUD elements
    playfield[0 : int(height * 0.255), 0 : int(width * 0.255)] = 0  # Top-left Available Loot
    playfield[0 : int(height * 0.190), int(width * 0.760) : width] = 0  # Top-right defender HUD
    playfield[int(height * 0.805) : height, :] = 0  # Bottom troop deployment bar
    playfield[int(height * 0.675) : height, int(width * 0.775) : width] = 0  # Next button
    playfield[int(height * 0.695) : height, 0 : int(width * 0.175)] = 0  # End Battle button

    # Isometric village diamond distance around map center
    ys, xs = np.ogrid[:height, :width]
    cx = width * 0.50
    cy = height * 0.445
    d_iso = np.abs(xs - cx) / (width * 0.45) + np.abs(ys - cy) / (height * 0.39)

    outer_ring = ((d_iso >= 0.40) & (d_iso <= 1.14)).astype(np.uint8) * 255
    outer_ring = cv2.bitwise_and(outer_ring, playfield)

    valid_diamond = (d_iso <= 1.14).astype(np.uint8) * 255
    playfield = cv2.bitwise_and(playfield, valid_diamond)
    return playfield, outer_ring


def _nms_detections(items: list[CollectorDetection], iou_thresh: float = 0.35) -> list[CollectorDetection]:
    """Merge overlapping collector contours via Non-Maximum Suppression."""
    if not items:
        return []
    ordered = sorted(items, key=lambda d: d.confidence, reverse=True)
    kept: list[CollectorDetection] = []
    for cand in ordered:
        overlap = False
        cx1, cy1, cx2, cy2 = cand.x, cand.y, cand.x + cand.w, cand.y + cand.h
        c_area = max(1, cand.w * cand.h)
        for prev in kept:
            px1, py1, px2, py2 = prev.x, prev.y, prev.x + prev.w, prev.y + prev.h
            ix1, iy1 = max(cx1, px1), max(cy1, py1)
            ix2, iy2 = min(cx2, px2), min(cy2, py2)
            if ix2 > ix1 and iy2 > iy1:
                inter = (ix2 - ix1) * (iy2 - iy1)
                union = c_area + max(1, prev.w * prev.h) - inter
                if inter / float(union) >= iou_thresh:
                    overlap = True
                    break
        if not overlap:
            kept.append(cand)
    return kept


def detect_dead_base(
    bgr_image: np.ndarray,
    min_full_collectors: int = 4,
    min_dead_score: float = 55.0,
) -> DeadBaseResult:
    """Detect full outer-ring Elixir Collectors, Gold Mines, and Dark Drills using OpenCV HSV + spatial geometry."""
    if bgr_image is None or bgr_image.size == 0:
        raise ValueError("Input image is empty.")

    h, w = bgr_image.shape[:2]
    screen_area = float(w * h)
    playfield_mask, outer_ring_mask = _build_playfield_masks(w, h)

    hsv = cv2.cvtColor(bgr_image, cv2.COLOR_BGR2HSV)
    val_channel = hsv[:, :, 2]

    # 1. Full Elixir Collectors: vivid magenta/pink/rose glass reservoir
    elixir_mask = cv2.inRange(hsv, np.array([140, 115, 135]), np.array([177, 255, 255]))
    elixir_mask = cv2.bitwise_and(elixir_mask, playfield_mask)
    elixir_mask = cv2.morphologyEx(
        elixir_mask,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)),
    )
    elixir_mask = cv2.morphologyEx(
        elixir_mask,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)),
    )

    # 2. Full Gold Mines: warm saturated golden-amber ore pile inside dark wooden ore cart
    gold_mask = cv2.inRange(hsv, np.array([15, 145, 170]), np.array([31, 255, 255]))
    gold_mask = cv2.bitwise_and(gold_mask, playfield_mask)
    gold_mask = cv2.morphologyEx(
        gold_mask,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)),
    )

    # 3. Full Dark Elixir Drills: compact dark reservoir surrounded by metallic frame on outer ring
    dark_mask = cv2.inRange(hsv, np.array([115, 45, 25]), np.array([148, 195, 105]))
    dark_mask = cv2.bitwise_and(dark_mask, outer_ring_mask)
    dark_mask = cv2.morphologyEx(
        dark_mask,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)),
    )

    min_blob_area = max(36.0, screen_area * 0.00012)
    max_blob_area = screen_area * 0.0048

    detections: list[CollectorDetection] = []

    def _collect_candidates(mask: np.ndarray, kind: str, require_cart_contrast: bool = False) -> None:
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if not (min_blob_area <= area <= max_blob_area):
                continue
            bx, by, bw, bh = cv2.boundingRect(cnt)
            aspect = bw / float(max(1, bh))
            if not (0.38 <= aspect <= 2.35):
                continue
            hull = cv2.convexHull(cnt)
            hull_area = max(1.0, cv2.contourArea(hull))
            solidity = area / hull_area
            if solidity < 0.42:
                continue

            if require_cart_contrast:
                pad = max(4, int(min(bw, bh) * 0.35))
                x0, y0 = max(0, bx - pad), max(0, by - pad)
                x1, y1 = min(w, bx + bw + pad), min(h, by + bh + pad)
                neighborhood = val_channel[y0:y1, x0:x1]
                dark_frame_ratio = float(np.mean(neighborhood < 105)) if neighborhood.size else 0.0
                if dark_frame_ratio < 0.10:
                    continue

            cx = min(w - 1, bx + bw // 2)
            cy = min(h - 1, by + bh // 2)
            zone = "outer_ring" if outer_ring_mask[cy, cx] > 0 else "inner_core"
            conf = round(min(0.99, 0.55 + 0.35 * solidity + min(0.10, area / max_blob_area)), 2)
            detections.append(
                CollectorDetection(
                    kind=kind,
                    x=int(bx),
                    y=int(by),
                    w=int(bw),
                    h=int(bh),
                    ring_zone=zone,
                    confidence=conf,
                )
            )

    _collect_candidates(elixir_mask, "full_elixir_collector", require_cart_contrast=False)
    _collect_candidates(gold_mask, "full_gold_mine", require_cart_contrast=True)
    _collect_candidates(dark_mask, "full_dark_drill", require_cart_contrast=True)

    detections = _nms_detections(detections)

    outer_elixir = sum(1 for d in detections if d.kind == "full_elixir_collector" and d.ring_zone == "outer_ring")
    outer_gold = sum(1 for d in detections if d.kind == "full_gold_mine" and d.ring_zone == "outer_ring")
    outer_dark = sum(1 for d in detections if d.kind == "full_dark_drill" and d.ring_zone == "outer_ring")
    inner_signals = sum(1 for d in detections if d.ring_zone == "inner_core")

    total_outer_primary = outer_elixir + outer_gold
    total_outer_all = total_outer_primary + outer_dark
    outer_to_inner = round(total_outer_all / float(max(1, inner_signals)), 2)

    # Compute 0-100 Dead Base confidence score
    raw_score = (
        outer_elixir * 12.5
        + outer_gold * 11.5
        + min(2, outer_dark) * 7.0
        + (12.0 if total_outer_primary >= 4 and outer_to_inner >= 1.5 else 0.0)
        - min(18.0, inner_signals * 4.5 if total_outer_primary < 3 else 0.0)
    )
    dead_score = round(float(max(0.0, min(100.0, raw_score))), 1)
    is_dead = (total_outer_all >= min_full_collectors) and (dead_score >= min_dead_score)

    if is_dead:
        summary = (
            f"Phát hiện Dead Base ({dead_score}/100): {outer_elixir} mỏ Elixir đầy, "
            f"{outer_gold} mỏ Gold đầy, {outer_dark} mũi khoan Dark Elixir ở vòng ngoài."
        )
    else:
        summary = (
            f"Active Base / Mỏ ngoài ít tài nguyên ({dead_score}/100): chỉ thấy "
            f"{total_outer_all} mỏ đầy ở vòng ngoài (yêu cầu >= {min_full_collectors})."
        )

    return DeadBaseResult(
        is_dead_base=is_dead,
        dead_base_score=dead_score,
        outer_full_elixir_count=outer_elixir,
        outer_full_gold_count=outer_gold,
        outer_full_dark_count=outer_dark,
        inner_storage_signals=inner_signals,
        outer_to_inner_ratio=outer_to_inner,
        detections=detections,
        summary=summary,
    )


def analyze_base_screenshot(
    bgr_image: np.ndarray,
    filter_config: LootFilterConfig | None = None,
    min_full_collectors: int = 4,
    min_dead_score: float = 55.0,
    prefer_ocr: bool = True,
) -> FullBaseAnalysis:
    """Run complete Loot OCR + Threshold Filter + OpenCV Dead Base detection on an image."""
    loot = extract_loot_from_image(bgr_image, prefer_ocr=prefer_ocr)
    loot_filter = evaluate_loot_filter(loot, filter_config)
    dead_base = detect_dead_base(
        bgr_image,
        min_full_collectors=min_full_collectors,
        min_dead_score=min_dead_score,
    )

    if loot_filter.passed and dead_base.is_dead_base:
        rec = "ATTACK_DEAD_BASE"
        label = "TẤN CÔNG NGAY — DEAD BASE MỎ ĐẦY (Dùng Sneaky Goblins / Barch vòng ngoài)"
    elif loot_filter.passed and not dead_base.is_dead_base:
        rec = "ATTACK_ACTIVE_HIGH_LOOT"
        label = "CÂN NHẮC TẤN CÔNG — NHIỀU LOOT TRONG KHO (Cần Jump/Wall Breaker đục kho)"
    else:
        rec = "SKIP_LOW_LOOT"
        label = "BỎ QUA (NEXT) — Tài nguyên chưa đạt ngưỡng mục tiêu"

    return FullBaseAnalysis(
        recommendation=rec,
        recommendation_label=label,
        loot=loot,
        loot_filter=loot_filter,
        dead_base=dead_base,
    )


def render_annotated_analysis(bgr_image: np.ndarray, analysis: FullBaseAnalysis) -> np.ndarray:
    """Draw HUD Loot ROIs, detected outer-ring full collectors, and verdict banner onto image."""
    canvas = bgr_image.copy()
    h, w = canvas.shape[:2]

    # Draw subtle isometric outer-ring boundary diamond
    cx, cy = int(w * 0.50), int(h * 0.445)
    rx, ry = int(w * 0.45 * 1.05), int(h * 0.39 * 1.05)
    diamond_pts = np.array([[cx, cy - ry], [cx + rx, cy], [cx, cy + ry], [cx - rx, cy]], dtype=np.int32)
    cv2.polylines(canvas, [diamond_pts], isClosed=True, color=(180, 200, 180), thickness=1, lineType=cv2.LINE_AA)

    # Draw HUD Loot ROIs
    roi_colors = {
        "gold": (45, 195, 245),
        "elixir": (130, 85, 235),
        "dark_elixir": (165, 150, 130),
    }
    for key, (rx0, ry0, rw0, rh0) in analysis.loot.rois.items():
        cv2.rectangle(canvas, (rx0, ry0), (rx0 + rw0, ry0 + rh0), roi_colors.get(key, (255, 255, 255)), 2)

    # Draw detected collectors
    box_styles = {
        "full_elixir_collector": ((125, 75, 235), "Elixir Full"),
        "full_gold_mine": ((35, 190, 245), "Gold Full"),
        "full_dark_drill": ((180, 165, 140), "DE Drill"),
    }
    for det in analysis.dead_base.detections:
        if det.ring_zone != "outer_ring":
            continue
        color, tag = box_styles.get(det.kind, ((80, 220, 120), det.kind))
        cv2.rectangle(canvas, (det.x, det.y), (det.x + det.w, det.y + det.h), color, 2)
        cv2.putText(
            canvas,
            tag,
            (det.x, max(16, det.y - 5)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.44,
            color,
            1,
            cv2.LINE_AA,
        )

    # Draw bottom status banner
    banner_h = 46
    overlay = canvas.copy()
    banner_bg = (
        (36, 98, 52)
        if analysis.recommendation == "ATTACK_DEAD_BASE"
        else (32, 92, 138)
        if analysis.recommendation == "ATTACK_ACTIVE_HIGH_LOOT"
        else (38, 42, 54)
    )
    cv2.rectangle(overlay, (0, h - banner_h), (w, h), banner_bg, -1)
    cv2.addWeighted(overlay, 0.88, canvas, 0.12, 0, canvas)

    summary_line = (
        f"[{analysis.recommendation}] Gold: {analysis.loot.gold:,} | "
        f"Elixir: {analysis.loot.elixir:,} | DE: {analysis.loot.dark_elixir:,} | "
        f"DeadScore: {analysis.dead_base.dead_base_score}/100 "
        f"(Outer Full: {analysis.dead_base.outer_full_elixir_count}E + {analysis.dead_base.outer_full_gold_count}G)"
    )
    cv2.putText(
        canvas,
        summary_line,
        (16, h - 16),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (245, 245, 240),
        2,
        cv2.LINE_AA,
    )
    return canvas


def analysis_to_dict(analysis: FullBaseAnalysis) -> dict[str, Any]:
    return {
        "recommendation": analysis.recommendation,
        "recommendationLabel": analysis.recommendation_label,
        "loot": asdict(analysis.loot),
        "lootFilter": asdict(analysis.loot_filter),
        "deadBase": asdict(analysis.dead_base),
    }


def save_annotated_image(output_path: Path, annotated: np.ndarray) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(output_path), annotated)
