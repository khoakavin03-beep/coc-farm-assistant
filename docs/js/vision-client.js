/**
 * Client-side Computer Vision Engine for Clash of Clans screenshots:
 * 1. Isometric Outer-Ring HSV Collector Fullness Segmentation (Full Elixir Collectors & Full Gold Mines)
 * 2. HUD Dark-Outlined Digit Isolation + Connected-Component Multi-Template Digit Matcher (0-9)
 * 3. Instant Loot Threshold Evaluator & Annotated Canvas Overlay
 */
(function (global) {
  'use strict';

  function rgbToOpenCvHsv(r, g, b) {
    const rn = r / 255;
    const gn = g / 255;
    const bn = b / 255;
    const max = Math.max(rn, gn, bn);
    const min = Math.min(rn, gn, bn);
    const delta = max - min;

    let h = 0;
    if (delta > 0) {
      if (max === rn) {
        h = 60 * (((gn - bn) / delta) % 6);
      } else if (max === gn) {
        h = 60 * ((bn - rn) / delta + 2);
      } else {
        h = 60 * ((rn - gn) / delta + 4);
      }
    }
    if (h < 0) h += 360;

    // Match OpenCV convention: H in [0..179], S in [0..255], V in [0..255]
    const hCv = Math.round(h / 2);
    const sCv = max === 0 ? 0 : Math.round((delta / max) * 255);
    const vCv = Math.round(max * 255);
    return [hCv, sCv, vCv];
  }

  function computeLootRois(width, height) {
    const expected169 = height * (16 / 9);
    const notchInset = width > expected169 * 1.04 ? Math.max(0, Math.floor((width - expected169) * 0.35)) : 0;
    const effW = Math.min(width - notchInset, Math.floor(height * 1.85));
    const x = notchInset + Math.floor(effW * 0.048);
    const w = Math.max(40, Math.min(width - x, Math.floor(effW * 0.175)));

    const specs = {
      gold: [0.073, 0.127],
      elixir: [0.129, 0.183],
      dark: [0.185, 0.240],
    };
    const out = {};
    Object.keys(specs).forEach((key) => {
      const y0 = Math.floor(height * specs[key][0]);
      const y1 = Math.floor(height * specs[key][1]);
      out[key] = { x, y: y0, w, h: Math.max(12, y1 - y0) };
    });
    return out;
  }

  // Build normalized 24x38 glyph bitmaps (0..9) across bold sans/mono fonts for fast cross-correlation
  function buildDigitTemplates() {
    const templates = {};
    const fonts = [
      '700 36px "JetBrains Mono", monospace',
      '700 36px Arial, sans-serif',
      '600 36px Verdana, sans-serif',
      '700 36px "Trebuchet MS", sans-serif',
    ];
    const c = document.createElement('canvas');
    c.width = 48;
    c.height = 56;
    const ctx = c.getContext('2d', { willReadFrequently: true });

    const normCanvas = document.createElement('canvas');
    normCanvas.width = 24;
    normCanvas.height = 38;
    const normCtx = normCanvas.getContext('2d', { willReadFrequently: true });

    for (let d = 0; d <= 9; d++) {
      templates[d] = [];
      for (const font of fonts) {
        ctx.fillStyle = '#000';
        ctx.fillRect(0, 0, 48, 56);
        ctx.fillStyle = '#fff';
        ctx.font = font;
        ctx.textBaseline = 'middle';
        ctx.textAlign = 'center';
        ctx.fillText(String(d), 24, 29);

        const img = ctx.getImageData(0, 0, 48, 56).data;
        let minX = 48, minY = 56, maxX = 0, maxY = 0;
        for (let y = 0; y < 56; y++) {
          for (let x = 0; x < 48; x++) {
            if (img[(y * 48 + x) * 4] > 110) {
              if (x < minX) minX = x;
              if (x > maxX) maxX = x;
              if (y < minY) minY = y;
              if (y > maxY) maxY = y;
            }
          }
        }
        if (maxX >= minX && maxY >= minY) {
          let bw = maxX - minX + 1;
          const bh = maxY - minY + 1;
          let sx = minX;
          if (bw < bh * 0.36) {
            const targetW = Math.round(bh * 0.46);
            sx = Math.max(0, minX - Math.floor((targetW - bw) / 2));
            bw = Math.min(48 - sx, targetW);
          }
          normCtx.fillStyle = '#000';
          normCtx.fillRect(0, 0, 24, 38);
          normCtx.drawImage(c, sx, minY, bw, bh, 0, 0, 24, 38);
          const nd = normCtx.getImageData(0, 0, 24, 38).data;
          const vec = new Float32Array(24 * 38);
          let sum = 0;
          for (let i = 0; i < 24 * 38; i++) {
            const v = nd[i * 4] > 110 ? 1 : 0;
            vec[i] = v;
            sum += v;
          }
          const mean = sum / vec.length;
          let norm = 0;
          for (let i = 0; i < vec.length; i++) {
            vec[i] -= mean;
            norm += vec[i] * vec[i];
          }
          templates[d].push({ vec, denom: Math.sqrt(norm) || 1 });
        }
      }
    }
    return templates;
  }

  let DIGIT_TEMPLATES = null;

  function extractConnectedComponents(mask, w, h) {
    const labels = new Int32Array(w * h);
    const comps = [];
    let currentLabel = 0;
    const queue = new Int32Array(w * h);

    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const idx = y * w + x;
        if (!mask[idx] || labels[idx] !== 0) continue;
        currentLabel++;
        let head = 0;
        let tail = 0;
        queue[tail++] = idx;
        labels[idx] = currentLabel;

        let minX = x, maxX = x, minY = y, maxY = y, area = 0;
        const pixels = [];

        while (head < tail) {
          const cur = queue[head++];
          const cy = Math.floor(cur / w);
          const cx = cur - cy * w;
          area++;
          pixels.push(cur);
          if (cx < minX) minX = cx;
          if (cx > maxX) maxX = cx;
          if (cy < minY) minY = cy;
          if (cy > maxY) maxY = cy;

          for (let dy = -1; dy <= 1; dy++) {
            const ny = cy + dy;
            if (ny < 0 || ny >= h) continue;
            for (let dx = -1; dx <= 1; dx++) {
              const nx = cx + dx;
              if (nx < 0 || nx >= w) continue;
              const nIdx = ny * w + nx;
              if (mask[nIdx] && labels[nIdx] === 0) {
                labels[nIdx] = currentLabel;
                queue[tail++] = nIdx;
              }
            }
          }
        }
        comps.push({
          label: currentLabel,
          x: minX,
          y: minY,
          w: maxX - minX + 1,
          h: maxY - minY + 1,
          area,
          pixels,
        });
      }
    }
    return comps;
  }

  function readHudLootStrip(sourceCanvas, roi, previewCanvas) {
    if (!DIGIT_TEMPLATES) {
      DIGIT_TEMPLATES = buildDigitTemplates();
    }
    const scale = 2;
    const sw = roi.w * scale;
    const sh = roi.h * scale;

    const off = document.createElement('canvas');
    off.width = sw;
    off.height = sh;
    const ctx = off.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(sourceCanvas, roi.x, roi.y, roi.w, roi.h, 0, 0, sw, sh);

    const rgba = ctx.getImageData(0, 0, sw, sh).data;
    const whiteMask = new Uint8Array(sw * sh);
    const darkMask = new Uint8Array(sw * sh);

    for (let i = 0; i < sw * sh; i++) {
      const r = rgba[i * 4];
      const g = rgba[i * 4 + 1];
      const b = rgba[i * 4 + 2];
      const [, s, v] = rgbToOpenCvHsv(r, g, b);
      if (s <= 78 && v >= 188) whiteMask[i] = 1;
      if (v <= 118) darkMask[i] = 1;
    }

    const rawComps = extractConnectedComponents(whiteMask, sw, sh);
    const cleanMask = new Uint8Array(sw * sh);
    const glyphBoxes = [];

    for (const comp of rawComps) {
      if (comp.area < 14 || comp.h < sh * 0.22 || comp.h > sh * 0.94) continue;
      // Verify dark outline adjacency around glyph boundary
      let borderCount = 0;
      let darkBorder = 0;
      for (const pIdx of comp.pixels) {
        const py = Math.floor(pIdx / sw);
        const px = pIdx - py * sw;
        for (let dy = -2; dy <= 2; dy++) {
          const ny = py + dy;
          if (ny < 0 || ny >= sh) continue;
          for (let dx = -2; dx <= 2; dx++) {
            const nx = px + dx;
            if (nx < 0 || nx >= sw) continue;
            const nIdx = ny * sw + nx;
            if (!whiteMask[nIdx]) {
              borderCount++;
              if (darkMask[nIdx]) darkBorder++;
            }
          }
        }
      }
      const darkRatio = borderCount > 0 ? darkBorder / borderCount : 0;
      if (darkRatio >= 0.16) {
        for (const pIdx of comp.pixels) cleanMask[pIdx] = 1;
        if (comp.w > comp.h * 0.95) {
          const half = Math.floor(comp.w / 2);
          glyphBoxes.push({ x: comp.x, y: comp.y, w: half, h: comp.h });
          glyphBoxes.push({ x: comp.x + half, y: comp.y, w: comp.w - half, h: comp.h });
        } else if (comp.w / comp.h >= 0.14) {
          glyphBoxes.push({ x: comp.x, y: comp.y, w: comp.w, h: comp.h });
        }
      }
    }

    // Render crisp black-on-white binary strip onto preview canvas
    const binCanvas = document.createElement('canvas');
    binCanvas.width = sw;
    binCanvas.height = sh;
    const binCtx = binCanvas.getContext('2d', { willReadFrequently: true });
    const binImg = binCtx.createImageData(sw, sh);
    for (let i = 0; i < sw * sh; i++) {
      const val = cleanMask[i] ? 0 : 255;
      binImg.data[i * 4] = val;
      binImg.data[i * 4 + 1] = val;
      binImg.data[i * 4 + 2] = val;
      binImg.data[i * 4 + 3] = 255;
    }
    binCtx.putImageData(binImg, 0, 0);

    if (previewCanvas) {
      const pCtx = previewCanvas.getContext('2d');
      pCtx.fillStyle = '#fff';
      pCtx.fillRect(0, 0, previewCanvas.width, previewCanvas.height);
      pCtx.drawImage(binCanvas, 0, 0, previewCanvas.width, previewCanvas.height);
    }

    glyphBoxes.sort((a, b) => a.x - b.x);
    const normCanvas = document.createElement('canvas');
    normCanvas.width = 24;
    normCanvas.height = 38;
    const normCtx = normCanvas.getContext('2d', { willReadFrequently: true });

    // Create white-on-black foreground canvas for template correlation
    const fgCanvas = document.createElement('canvas');
    fgCanvas.width = sw;
    fgCanvas.height = sh;
    const fgCtx = fgCanvas.getContext('2d');
    const fgImg = fgCtx.createImageData(sw, sh);
    for (let i = 0; i < sw * sh; i++) {
      const val = cleanMask[i] ? 255 : 0;
      fgImg.data[i * 4] = val;
      fgImg.data[i * 4 + 1] = val;
      fgImg.data[i * 4 + 2] = val;
      fgImg.data[i * 4 + 3] = 255;
    }
    fgCtx.putImageData(fgImg, 0, 0);

    let digits = '';
    for (const box of glyphBoxes) {
      normCtx.fillStyle = '#000';
      normCtx.fillRect(0, 0, 24, 38);
      if (box.w < box.h * 0.36) {
        const targetW = Math.round(box.h * 0.45);
        const destW = Math.round((box.w / targetW) * 24);
        const destX = Math.floor((24 - destW) / 2);
        normCtx.drawImage(fgCanvas, box.x, box.y, box.w, box.h, destX, 0, Math.max(4, destW), 38);
      } else {
        normCtx.drawImage(fgCanvas, box.x, box.y, box.w, box.h, 0, 0, 24, 38);
      }
      const gd = normCtx.getImageData(0, 0, 24, 38).data;
      const gVec = new Float32Array(24 * 38);
      let sum = 0;
      for (let i = 0; i < 24 * 38; i++) {
        const v = gd[i * 4] > 110 ? 1 : 0;
        gVec[i] = v;
        sum += v;
      }
      const mean = sum / gVec.length;
      let gNorm = 0;
      for (let i = 0; i < gVec.length; i++) {
        gVec[i] -= mean;
        gNorm += gVec[i] * gVec[i];
      }
      const gDenom = Math.sqrt(gNorm) || 1;

      let bestDigit = 0;
      let bestScore = -1;
      for (let d = 0; d <= 9; d++) {
        for (const tmpl of DIGIT_TEMPLATES[d]) {
          let dot = 0;
          for (let i = 0; i < gVec.length; i++) {
            dot += gVec[i] * tmpl.vec[i];
          }
          const corr = dot / (gDenom * tmpl.denom);
          if (corr > bestScore) {
            bestScore = corr;
            bestDigit = d;
          }
        }
      }
      if (bestScore >= 0.22) {
        digits += String(bestDigit);
      }
    }

    return digits ? parseInt(digits, 10) : 0;
  }

  function detectDeadBaseCollectors(sourceCanvas) {
    const origW = sourceCanvas.width;
    const origH = sourceCanvas.height;

    // Downsample to ~640px width for sub-15ms HSV segmentation in browser
    const procW = Math.min(640, origW);
    const scale = procW / origW;
    const procH = Math.round(origH * scale);

    const off = document.createElement('canvas');
    off.width = procW;
    off.height = procH;
    const ctx = off.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(sourceCanvas, 0, 0, procW, procH);

    const rgba = ctx.getImageData(0, 0, procW, procH).data;
    const elixirMask = new Uint8Array(procW * procH);
    const goldMask = new Uint8Array(procW * procH);
    const valGrid = new Uint8Array(procW * procH);

    const cx = procW * 0.50;
    const cy = procH * 0.445;

    for (let y = 0; y < procH; y++) {
      for (let x = 0; x < procW; x++) {
        const idx = y * procW + x;
        const r = rgba[idx * 4];
        const g = rgba[idx * 4 + 1];
        const b = rgba[idx * 4 + 2];
        const [h, s, v] = rgbToOpenCvHsv(r, g, b);
        valGrid[idx] = v;

        // Exclude HUD areas
        if (x < procW * 0.255 && y < procH * 0.255) continue;
        if (x > procW * 0.76 && y < procH * 0.19) continue;
        if (y > procH * 0.805) continue;
        if (x > procW * 0.775 && y > procH * 0.675) continue;
        if (x < procW * 0.175 && y > procH * 0.695) continue;

        const dIso = Math.abs(x - cx) / (procW * 0.45) + Math.abs(y - cy) / (procH * 0.39);
        if (dIso < 0.40 || dIso > 1.14) continue;

        if (h >= 140 && h <= 177 && s >= 115 && v >= 135) {
          elixirMask[idx] = 1;
        } else if (h >= 15 && h <= 31 && s >= 145 && v >= 170) {
          goldMask[idx] = 1;
        }
      }
    }

    const minArea = Math.max(10, procW * procH * 0.00011);
    const maxArea = procW * procH * 0.0048;
    const invScale = 1 / scale;
    const detections = [];

    const elixirComps = extractConnectedComponents(elixirMask, procW, procH);
    for (const c of elixirComps) {
      if (c.area < minArea || c.area > maxArea) continue;
      const aspect = c.w / Math.max(1, c.h);
      if (aspect < 0.38 || aspect > 2.35) continue;
      detections.push({
        kind: 'full_elixir_collector',
        x: Math.round(c.x * invScale),
        y: Math.round(c.y * invScale),
        w: Math.round(c.w * invScale),
        h: Math.round(c.h * invScale),
      });
    }

    const goldComps = extractConnectedComponents(goldMask, procW, procH);
    for (const c of goldComps) {
      if (c.area < minArea || c.area > maxArea) continue;
      const aspect = c.w / Math.max(1, c.h);
      if (aspect < 0.38 || aspect > 2.35) continue;

      // Verify dark wooden cart contrast around golden ore pile
      const pad = Math.max(2, Math.round(Math.min(c.w, c.h) * 0.35));
      const x0 = Math.max(0, c.x - pad);
      const y0 = Math.max(0, c.y - pad);
      const x1 = Math.min(procW - 1, c.x + c.w + pad);
      const y1 = Math.min(procH - 1, c.y + c.h + pad);
      let darkCount = 0;
      let totalCount = 0;
      for (let ny = y0; ny <= y1; ny++) {
        for (let nx = x0; nx <= x1; nx++) {
          totalCount++;
          if (valGrid[ny * procW + nx] < 105) darkCount++;
        }
      }
      if (totalCount > 0 && darkCount / totalCount >= 0.10) {
        detections.push({
          kind: 'full_gold_mine',
          x: Math.round(c.x * invScale),
          y: Math.round(c.y * invScale),
          w: Math.round(c.w * invScale),
          h: Math.round(c.h * invScale),
        });
      }
    }

    const fullElixir = detections.filter((d) => d.kind === 'full_elixir_collector').length;
    const fullGold = detections.filter((d) => d.kind === 'full_gold_mine').length;
    const totalOuter = fullElixir + fullGold;
    const rawScore = fullElixir * 12.5 + fullGold * 11.5 + (totalOuter >= 4 ? 12 : 0);
    const deadScore = Math.min(100, Math.round(rawScore * 10) / 10);

    return {
      fullElixir,
      fullGold,
      totalOuter,
      deadScore,
      detections,
    };
  }

  function renderOverlay(targetCanvas, sourceImageCanvas, rois, deadResult) {
    targetCanvas.width = sourceImageCanvas.width;
    targetCanvas.height = sourceImageCanvas.height;
    const ctx = targetCanvas.getContext('2d');
    ctx.drawImage(sourceImageCanvas, 0, 0);

    const w = targetCanvas.width;
    const h = targetCanvas.height;
    const cx = w * 0.50;
    const cy = h * 0.445;
    const rx = w * 0.45 * 1.04;
    const ry = h * 0.39 * 1.04;

    // Subtle outer isometric diamond ring guide
    ctx.save();
    ctx.strokeStyle = 'rgba(220, 235, 225, 0.35)';
    ctx.setLineDash([6, 6]);
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(cx, cy - ry);
    ctx.lineTo(cx + rx, cy);
    ctx.lineTo(cx, cy + ry);
    ctx.lineTo(cx - rx, cy);
    ctx.closePath();
    ctx.stroke();
    ctx.restore();

    // Draw HUD Loot ROI boxes
    const roiColors = {
      gold: '#ecae32',
      elixir: '#df486e',
      dark: '#c88856',
    };
    Object.keys(rois).forEach((key) => {
      const r = rois[key];
      ctx.strokeStyle = roiColors[key];
      ctx.lineWidth = 2;
      ctx.strokeRect(r.x, r.y, r.w, r.h);
    });

    // Draw detected full outer-ring collectors
    ctx.font = '600 13px "JetBrains Mono", monospace';
    for (const det of deadResult.detections) {
      const isElixir = det.kind === 'full_elixir_collector';
      const color = isElixir ? '#df486e' : '#ecae32';
      const label = isElixir ? 'Elixir Đầy' : 'Gold Đầy';
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.5;
      ctx.strokeRect(det.x - 3, det.y - 3, det.w + 6, det.h + 6);

      const tw = ctx.measureText(label).width + 10;
      const ly = Math.max(18, det.y - 6);
      ctx.fillStyle = 'rgba(18, 22, 26, 0.84)';
      ctx.fillRect(det.x - 3, ly - 14, tw, 17);
      ctx.fillStyle = color;
      ctx.fillText(label, det.x + 2, ly - 2);
    }
  }

  function createSyntheticSampleCanvas(isDeadBase) {
    const w = 1280;
    const h = 720;
    const c = document.createElement('canvas');
    c.width = w;
    c.height = h;
    const ctx = c.getContext('2d');

    ctx.fillStyle = '#4a8438';
    ctx.fillRect(0, 0, w, h);

    const cx = w * 0.50;
    const cy = h * 0.445;
    const rx = w * 0.42;
    const ry = h * 0.35;

    ctx.fillStyle = '#589244';
    ctx.beginPath();
    ctx.moveTo(cx, cy - ry);
    ctx.lineTo(cx + rx, cy);
    ctx.lineTo(cx, cy + ry);
    ctx.lineTo(cx - rx, cy);
    ctx.closePath();
    ctx.fill();

    // Inner core
    ctx.fillStyle = '#78705e';
    ctx.beginPath();
    ctx.moveTo(cx, cy - h * 0.12);
    ctx.lineTo(cx + w * 0.14, cy);
    ctx.lineTo(cx, cy + h * 0.12);
    ctx.lineTo(cx - w * 0.14, cy);
    ctx.closePath();
    ctx.fill();

    ctx.fillStyle = '#3e6ea5';
    ctx.fillRect(cx - 32, cy - 28, 64, 56);

    const elixirSpots = [
      [0.27, 0.33], [0.34, 0.24], [0.66, 0.25],
      [0.73, 0.35], [0.29, 0.58], [0.71, 0.57],
    ];
    const goldSpots = [
      [0.24, 0.45], [0.42, 0.19], [0.58, 0.19],
      [0.76, 0.46], [0.40, 0.69], [0.60, 0.69],
    ];

    for (const [nx, ny] of elixirSpots) {
      const px = Math.round(w * nx);
      const py = Math.round(h * ny);
      ctx.fillStyle = '#604e37';
      ctx.fillRect(px - 22, py - 22, 44, 44);
      ctx.beginPath();
      ctx.arc(px, py, 15, 0, Math.PI * 2);
      ctx.fillStyle = isDeadBase ? '#eb2daf' : '#87918a';
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = '#2d332f';
      ctx.stroke();
    }

    for (const [nx, ny] of goldSpots) {
      const px = Math.round(w * nx);
      const py = Math.round(h * ny);
      ctx.fillStyle = '#47382a';
      ctx.fillRect(px - 24, py - 20, 48, 40);
      if (isDeadBase) {
        ctx.beginPath();
        ctx.ellipse(px, py, 14, 11, 0, 0, Math.PI * 2);
        ctx.fillStyle = '#f8c314';
        ctx.fill();
      } else {
        ctx.fillStyle = '#38342f';
        ctx.fillRect(px - 10, py - 8, 20, 16);
      }
    }

    // Top-left HUD
    ctx.fillStyle = 'rgba(28, 34, 30, 0.88)';
    ctx.fillRect(18, 42, Math.round(w * 0.235), Math.round(h * 0.21));
    const rois = computeLootRois(w, h);
    const vals = isDeadBase
      ? { gold: 945800, elixir: 912500, dark: 8900 }
      : { gold: 245100, elixir: 198400, dark: 1850 };
    const iconCols = { gold: '#f8c619', elixir: '#eb30af', dark: '#3a3236' };

    ctx.font = '700 26px "JetBrains Mono", monospace';
    ctx.textBaseline = 'middle';
    Object.keys(rois).forEach((k) => {
      const r = rois[k];
      ctx.beginPath();
      ctx.arc(Math.max(28, r.x - 18), r.y + r.h / 2, 11, 0, Math.PI * 2);
      ctx.fillStyle = iconCols[k];
      ctx.fill();

      const text = String(vals[k]);
      ctx.lineWidth = 5;
      ctx.strokeStyle = '#121212';
      ctx.strokeText(text, r.x + 6, r.y + r.h / 2 + 1);
      ctx.fillStyle = '#f8f8f8';
      ctx.fillText(text, r.x + 6, r.y + r.h / 2 + 1);
    });

    ctx.fillStyle = '#292d33';
    ctx.fillRect(0, Math.round(h * 0.82), w, Math.round(h * 0.18));
    return c;
  }

  global.CoCVisionClient = {
    computeLootRois,
    readHudLootStrip,
    detectDeadBaseCollectors,
    renderOverlay,
    createSyntheticSampleCanvas,
  };
})(window);
