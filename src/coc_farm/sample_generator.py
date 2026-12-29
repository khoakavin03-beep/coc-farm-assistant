"""Synthetic Clash of Clans scout screenshot generator for deterministic CI tests and Web Dashboard demos."""

from __future__ import annotations

from pathlib import Path
import cv2
import numpy as np

from coc_farm.loot_ocr import compute_loot_rois


def _draw_outlined_hud_number(
    img: np.ndarray,
    roi: tuple[int, int, int, int],
    value: int,
) -> None:
    rx, ry, rw, rh = roi
    text = str(value)
    font = cv2.FONT_HERSHEY_DUPLEX
    scale = max(0.65, min(1.05, rh / 34.0))
    (_, th), _ = cv2.getTextSize(text, font, scale, 2)
    tx = rx + 6
    ty = ry + (rh + th) // 2
    # Black outline + crisp white glyph interior (matches Clash of Clans HUD style)
    cv2.putText(img, text, (tx, ty), font, scale, (18, 18, 18), 5, cv2.LINE_AA)
    cv2.putText(img, text, (tx, ty), font, scale, (248, 248, 248), 2, cv2.LINE_AA)


def create_synthetic_base_image(
    gold: int = 925_400,
    elixir: int = 884_200,
    dark_elixir: int = 8_650,
    dead_base: bool = True,
    width: int = 1280,
    height: int = 720,
) -> np.ndarray:
    """Create a realistic 1280x720 synthetic village scout image with HUD loot & outer collectors."""
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    # Lush village grass background (BGR)
    canvas[:, :] = (56, 132, 74)

    # Isometric village base earth diamond
    cx, cy = int(width * 0.50), int(height * 0.445)
    rx, ry = int(width * 0.42), int(height * 0.35)
    diamond = np.array([[cx, cy - ry], [cx + rx, cy], [cx, cy + ry], [cx - rx, cy]], dtype=np.int32)
    cv2.fillConvexPoly(canvas, diamond, (68, 146, 88))

    # Inner wall square / core buildings
    core_rx, core_ry = int(width * 0.14), int(height * 0.12)
    core_poly = np.array(
        [[cx, cy - core_ry], [cx + core_rx, cy], [cx, cy + core_ry], [cx - core_rx, cy]],
        dtype=np.int32,
    )
    cv2.fillConvexPoly(canvas, core_poly, (92, 112, 122))
    cv2.polylines(canvas, [core_poly], True, (130, 140, 145), 4)

    # Town Hall center block
    cv2.rectangle(canvas, (cx - 32, cy - 28), (cx + 32, cy + 28), (165, 110, 62), -1)
    cv2.rectangle(canvas, (cx - 32, cy - 28), (cx + 32, cy + 28), (45, 52, 58), 2)

    # Outer ring collector positions around the isometric perimeter
    elixir_positions = [
        (int(width * 0.27), int(height * 0.33)),
        (int(width * 0.34), int(height * 0.24)),
        (int(width * 0.66), int(height * 0.25)),
        (int(width * 0.73), int(height * 0.35)),
        (int(width * 0.29), int(height * 0.58)),
        (int(width * 0.71), int(height * 0.57)),
    ]
    gold_positions = [
        (int(width * 0.24), int(height * 0.45)),
        (int(width * 0.42), int(height * 0.19)),
        (int(width * 0.58), int(height * 0.19)),
        (int(width * 0.76), int(height * 0.46)),
        (int(width * 0.40), int(height * 0.69)),
        (int(width * 0.60), int(height * 0.69)),
    ]

    for px, py in elixir_positions:
        # Collector wooden base pad
        cv2.rectangle(canvas, (px - 22, py - 22), (px + 22, py + 22), (55, 78, 96), -1)
        if dead_base:
            # Saturated bright magenta/rose Elixir vat (HSV H~160, S>170, V>200)
            cv2.circle(canvas, (px, py), 15, (175, 45, 235), -1)
            cv2.circle(canvas, (px - 3, py - 3), 5, (205, 95, 248), -1)
        else:
            # Empty translucent bluish-gray glass cylinder
            cv2.circle(canvas, (px, py), 14, (138, 145, 135), -1)
        cv2.circle(canvas, (px, py), 16, (40, 48, 55), 2)

    for px, py in gold_positions:
        # Dark wooden mine structure + ore cart frame
        cv2.rectangle(canvas, (px - 24, py - 20), (px + 24, py + 20), (42, 56, 72), -1)
        cv2.rectangle(canvas, (px - 18, py - 15), (px + 18, py + 15), (32, 40, 48), 2)
        if dead_base:
            # Overflowing bright golden ore mound inside dark ore cart (HSV H~22, S>190, V>220)
            cv2.ellipse(canvas, (px, py), (14, 11), 0, 0, 360, (20, 195, 248), -1)
        else:
            # Empty dark ore cart interior
            cv2.rectangle(canvas, (px - 10, py - 8), (px + 10, py + 8), (48, 54, 58), -1)

    # Top-left HUD backdrop & resource icons
    cv2.rectangle(canvas, (18, 42), (int(width * 0.235), int(height * 0.25)), (34, 44, 40), -1)
    rois = compute_loot_rois(width, height)

    icon_colors = {
        "gold": (25, 198, 248),
        "elixir": (175, 48, 235),
        "dark_elixir": (55, 48, 58),
    }
    values = {"gold": gold, "elixir": elixir, "dark_elixir": dark_elixir}
    for key, roi in rois.items():
        rx, ry, _, rh = roi
        ic_y = ry + rh // 2
        ic_x = max(28, rx - 18)
        cv2.circle(canvas, (ic_x, ic_y), 11, icon_colors[key], -1)
        cv2.circle(canvas, (ic_x, ic_y), 11, (22, 22, 22), 2)
        _draw_outlined_hud_number(canvas, roi, values[key])

    # Bottom troop deployment HUD bar
    cv2.rectangle(canvas, (0, int(height * 0.82)), (width, height), (36, 40, 46), -1)
    return canvas


def generate_demo_sample_files(output_dir: Path) -> dict[str, Path]:
    """Generate sample Dead Base and Active Base PNG images plus their annotated counterparts."""
    output_dir.mkdir(parents=True, exist_ok=True)
    dead_img = create_synthetic_base_image(
        gold=945_800,
        elixir=912_500,
        dark_elixir=8_900,
        dead_base=True,
    )
    active_img = create_synthetic_base_image(
        gold=245_100,
        elixir=198_400,
        dark_elixir=1_850,
        dead_base=False,
    )
    dead_path = output_dir / "sample_dead_base.png"
    active_path = output_dir / "sample_active_base.png"
    cv2.imwrite(str(dead_path), dead_img)
    cv2.imwrite(str(active_path), active_img)
    return {
        "dead_base": dead_path,
        "active_base": active_path,
    }
