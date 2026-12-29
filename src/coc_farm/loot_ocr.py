"""HUD Loot reader (OCR + OpenCV multi-scale digit template matching) and threshold filter."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Literal
import re
import shutil
import cv2
import numpy as np

try:
    import pytesseract
except ImportError:  # pragma: no cover
    pytesseract = None  # type: ignore[assignment]

FilterMode = Literal["OR", "AND", "COMBINED"]


@dataclass(frozen=True)
class LootValues:
    """Extracted Available Loot values from a Clash of Clans battle/scout screenshot."""

    gold: int
    elixir: int
    dark_elixir: int
    method: str
    rois: dict[str, tuple[int, int, int, int]]


@dataclass(frozen=True)
class LootFilterConfig:
    """User-configurable minimum loot thresholds for deciding whether to raid or skip."""

    min_gold: int = 600_000
    min_elixir: int = 600_000
    min_dark_elixir: int = 5_000
    mode: FilterMode = "OR"
    require_dark_in_or: bool = False


@dataclass(frozen=True)
class LootFilterResult:
    """Evaluation outcome of extracted loot against target thresholds."""

    passed: bool
    mode: FilterMode
    gold_ok: bool
    elixir_ok: bool
    dark_ok: bool
    combined_gold_elixir: int
    reason: str


def compute_loot_rois(width: int, height: int) -> dict[str, tuple[int, int, int, int]]:
    """Compute top-left Available Loot digit bounding boxes (x, y, w, h) for 16:9 to 21:9 screens."""
    expected_16_9_w = height * (16.0 / 9.0)
    notch_inset = max(0, int((width - expected_16_9_w) * 0.35)) if width > expected_16_9_w * 1.04 else 0
    eff_w = min(width - notch_inset, int(height * 1.85))

    x = notch_inset + int(eff_w * 0.048)
    w = max(40, int(eff_w * 0.175))

    row_specs = {
        "gold": (0.073, 0.127),
        "elixir": (0.129, 0.183),
        "dark_elixir": (0.185, 0.240),
    }
    rois: dict[str, tuple[int, int, int, int]] = {}
    for key, (y0_ratio, y1_ratio) in row_specs.items():
        y0 = max(0, int(height * y0_ratio))
        y1 = min(height, int(height * y1_ratio))
        rois[key] = (x, y0, min(w, width - x), max(12, y1 - y0))
    return rois


def preprocess_loot_strip(bgr_strip: np.ndarray) -> np.ndarray:
    """Isolate white Clash of Clans HUD digits bordered by dark outlines and return black-on-white image."""
    upscaled = cv2.resize(
        bgr_strip,
        None,
        fx=3.0,
        fy=3.0,
        interpolation=cv2.INTER_CUBIC,
    )
    hsv = cv2.cvtColor(upscaled, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2]
    h_up, _ = val.shape[:2]

    white_mask = ((sat <= 75) & (val >= 190)).astype(np.uint8) * 255
    dark_pixels = (val <= 115).astype(np.uint8)

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(white_mask, connectivity=8)
    kept_glyphs = np.zeros_like(white_mask)
    ring_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))

    for idx in range(1, num_labels):
        x, y, w, h, area = stats[idx]
        if area < 25 or h < int(h_up * 0.20) or h > int(h_up * 0.94):
            continue
        pad = 4
        x0, y0 = max(0, x - pad), max(0, y - pad)
        x1, y1 = min(white_mask.shape[1], x + w + pad), min(white_mask.shape[0], y + h + pad)
        comp_patch = (labels[y0:y1, x0:x1] == idx).astype(np.uint8) * 255
        dilated = cv2.dilate(comp_patch, ring_kernel, iterations=1)
        border_ring = (dilated > 0) & (comp_patch == 0)
        dark_patch = dark_pixels[y0:y1, x0:x1]
        dark_ratio = float(np.mean(dark_patch[border_ring])) if np.any(border_ring) else 0.0
        if dark_ratio >= 0.18:
            kept_glyphs[y0:y1, x0:x1] = cv2.bitwise_or(kept_glyphs[y0:y1, x0:x1], comp_patch)

    active_mask = kept_glyphs if cv2.countNonZero(kept_glyphs) >= 35 else white_mask

    # Black text (0) on white background (255) with generous quiet border
    binary_bw = cv2.bitwise_not(active_mask)
    padded = cv2.copyMakeBorder(
        binary_bw,
        16,
        16,
        18,
        18,
        cv2.BORDER_CONSTANT,
        value=255,
    )
    return padded


def _build_digit_templates() -> dict[int, list[np.ndarray]]:
    """Build normalized 28x44 binary glyph templates (white foreground on black) for digits 0-9."""
    templates: dict[int, list[np.ndarray]] = {d: [] for d in range(10)}
    font_configs = [
        (cv2.FONT_HERSHEY_DUPLEX, 1.35, 3),
        (cv2.FONT_HERSHEY_SIMPLEX, 1.40, 3),
        (cv2.FONT_HERSHEY_SIMPLEX, 1.40, 4),
        (cv2.FONT_HERSHEY_TRIPLEX, 1.35, 2),
    ]
    for digit in range(10):
        text = str(digit)
        for font_face, scale, thickness in font_configs:
            canvas = np.zeros((72, 56), dtype=np.uint8)
            (tw, th), _ = cv2.getTextSize(text, font_face, scale, thickness)
            ox = max(2, (56 - tw) // 2)
            oy = max(th + 2, (72 + th) // 2)
            cv2.putText(canvas, text, (ox, oy), font_face, scale, 255, thickness, cv2.LINE_AA)
            _, thresh = cv2.threshold(canvas, 110, 255, cv2.THRESH_BINARY)
            coords = cv2.findNonZero(thresh)
            if coords is not None:
                gx, gy, gw, gh = cv2.boundingRect(coords)
                crop = thresh[gy : gy + gh, gx : gx + gw]
                norm = cv2.resize(crop, (28, 44), interpolation=cv2.INTER_AREA)
                templates[digit].append(norm)
    return templates


_DIGIT_TEMPLATES = _build_digit_templates()


def match_digits_template(binary_bw: np.ndarray) -> int:
    """Fallback OpenCV connected-component + multi-template digit recognizer."""
    fg = cv2.bitwise_not(binary_bw)
    h_img, _ = fg.shape[:2]

    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
    boxes: list[tuple[int, int, int, int]] = []
    for label_idx in range(1, num_labels):
        x, y, w, h, area = stats[label_idx]
        if area < 35:
            continue
        if not (0.24 * h_img <= h <= 0.90 * h_img):
            continue
        aspect = w / float(max(1, h))
        if aspect < 0.14 or aspect > 1.35:
            continue
        boxes.append((int(x), int(y), int(w), int(h)))

    if not boxes:
        return 0

    boxes.sort(key=lambda b: b[0])

    # Split touching dual-digit components if width exceeds typical single digit
    refined_boxes: list[tuple[int, int, int, int]] = []
    for x, y, w, h in boxes:
        if w > h * 0.92:
            mid = w // 2
            refined_boxes.append((x, y, mid, h))
            refined_boxes.append((x + mid, y, w - mid, h))
        else:
            refined_boxes.append((x, y, w, h))

    digits: list[str] = []
    for x, y, w, h in refined_boxes:
        glyph = fg[y : y + h, x : x + w]
        # Pad very thin glyphs ('1') proportionally so resizing doesn't stretch them into '0'/'8'
        if w < h * 0.36:
            target_w = int(round(h * 0.45))
            pad_left = (target_w - w) // 2
            pad_right = target_w - w - pad_left
            glyph = cv2.copyMakeBorder(glyph, 0, 0, pad_left, pad_right, cv2.BORDER_CONSTANT, value=0)
        norm_glyph = cv2.resize(glyph, (28, 44), interpolation=cv2.INTER_AREA)

        best_digit = 0
        best_score = -1.0
        for d, tmpl_list in _DIGIT_TEMPLATES.items():
            for tmpl in tmpl_list:
                res = cv2.matchTemplate(norm_glyph, tmpl, cv2.TM_CCOEFF_NORMED)
                score = float(res[0, 0])
                if score > best_score:
                    best_score = score
                    best_digit = d
        if best_score >= 0.25:
            digits.append(str(best_digit))

    return int("".join(digits)) if digits else 0


def read_digits_from_strip(bgr_strip: np.ndarray, prefer_ocr: bool = True) -> tuple[int, str]:
    """Extract an integer loot amount from a single HUD resource strip."""
    binary_bw = preprocess_loot_strip(bgr_strip)

    has_tesseract = prefer_ocr and pytesseract is not None and shutil.which("tesseract") is not None
    if has_tesseract:
        try:
            raw = pytesseract.image_to_string(
                binary_bw,
                config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789",
            )
            cleaned = re.sub(r"\D+", "", raw or "")
            if 1 <= len(cleaned) <= 8:
                return int(cleaned), "tesseract_ocr"
        except Exception:
            pass

    return match_digits_template(binary_bw), "opencv_template"


def extract_loot_from_image(
    bgr_image: np.ndarray,
    prefer_ocr: bool = True,
) -> LootValues:
    """Read Gold, Elixir, and Dark Elixir from a Clash of Clans battle/scout screenshot."""
    if bgr_image is None or bgr_image.size == 0:
        raise ValueError("Input image is empty.")

    h, w = bgr_image.shape[:2]
    rois = compute_loot_rois(w, h)
    methods_used: set[str] = set()
    extracted: dict[str, int] = {}

    for key, (rx, ry, rw, rh) in rois.items():
        strip = bgr_image[ry : ry + rh, rx : rx + rw]
        value, method = read_digits_from_strip(strip, prefer_ocr=prefer_ocr)
        extracted[key] = value
        methods_used.add(method)

    method_summary = "+".join(sorted(methods_used)) if methods_used else "opencv_template"
    return LootValues(
        gold=extracted["gold"],
        elixir=extracted["elixir"],
        dark_elixir=extracted["dark_elixir"],
        method=method_summary,
        rois=rois,
    )


def evaluate_loot_filter(
    loot: LootValues,
    config: LootFilterConfig | None = None,
) -> LootFilterResult:
    """Check whether extracted loot satisfies the user's farming threshold policy."""
    cfg = config or LootFilterConfig()
    gold_ok = loot.gold >= cfg.min_gold
    elixir_ok = loot.elixir >= cfg.min_elixir
    dark_ok = loot.dark_elixir >= cfg.min_dark_elixir
    combined = loot.gold + loot.elixir
    min_combined = cfg.min_gold + cfg.min_elixir

    if cfg.mode == "AND":
        passed = gold_ok and elixir_ok and dark_ok
        reason = (
            "Đạt đủ cả 3 ngưỡng Gold, Elixir và Dark Elixir."
            if passed
            else "Chưa đạt đồng thời cả 3 ngưỡng (chế độ AND)."
        )
    elif cfg.mode == "COMBINED":
        passed = (combined >= min_combined) and dark_ok
        reason = (
            f"Tổng Gold + Elixir ({combined:,}) >= {min_combined:,} và đạt ngưỡng Dark Elixir."
            if passed
            else f"Tổng Gold + Elixir ({combined:,}) hoặc Dark Elixir chưa đạt mục tiêu."
        )
    else:  # "OR"
        base_or = gold_ok or elixir_ok
        passed = (base_or and dark_ok) if cfg.require_dark_in_or else base_or
        reason = (
            "Đạt ngưỡng Gold hoặc Elixir mục tiêu (chế độ OR)."
            if passed
            else "Cả Gold và Elixir đều thấp hơn ngưỡng mục tiêu."
        )

    return LootFilterResult(
        passed=passed,
        mode=cfg.mode,
        gold_ok=gold_ok,
        elixir_ok=elixir_ok,
        dark_ok=dark_ok,
        combined_gold_elixir=combined,
        reason=reason,
    )


def loot_analysis_to_dict(loot: LootValues, filter_result: LootFilterResult) -> dict[str, Any]:
    return {
        "loot": asdict(loot),
        "filter": asdict(filter_result),
    }
