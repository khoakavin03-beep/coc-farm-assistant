/**
 * Main Dashboard Controller:
 * - Tab switching
 * - Screenshot upload, drag-drop, clipboard paste, and sample testing
 * - Live threshold evaluation
 * - Official Clash of Clans API synced JSON rendering & interactive TH Schedule Calculator
 */
(function () {
  'use strict';

  const TH_DEFAULTS = {
    9: 500000,
    10: 600000,
    11: 700000,
    12: 750000,
    13: 850000,
    14: 900000,
    15: 980000,
    16: 1050000,
    17: 1150000,
  };

  const state = {
    sourceCanvas: null,
    deadResult: { fullElixir: 0, fullGold: 0, totalOuter: 0, deadScore: 0, detections: [] },
    rois: null,
  };

  function fmt(num) {
    return Number(num || 0).toLocaleString('vi-VN');
  }

  function initTabs() {
    const buttons = document.querySelectorAll('.tab-btn');
    const panels = document.querySelectorAll('.tab-panel');
    buttons.forEach((btn) => {
      btn.addEventListener('click', () => {
        const target = btn.getAttribute('data-tab');
        buttons.forEach((b) => b.classList.toggle('is-active', b === btn));
        panels.forEach((p) => p.classList.toggle('is-active', p.id === target));
      });
    });
  }

  function evaluateCurrentState() {
    const gold = Number(document.getElementById('detected-gold-input').value || 0);
    const elixir = Number(document.getElementById('detected-elixir-input').value || 0);
    const dark = Number(document.getElementById('detected-dark-input').value || 0);

    const minGold = Number(document.getElementById('filter-min-gold').value || 0);
    const minElixir = Number(document.getElementById('filter-min-elixir').value || 0);
    const minDark = Number(document.getElementById('filter-min-dark').value || 0);
    const minCollectors = Number(document.getElementById('filter-min-collectors').value || 4);
    const mode = document.getElementById('filter-logic-mode').value;

    const goldOk = gold >= minGold;
    const elixirOk = elixir >= minElixir;
    const darkOk = dark >= minDark;

    let lootPassed = false;
    if (mode === 'AND') {
      lootPassed = goldOk && elixirOk && darkOk;
    } else if (mode === 'COMBINED') {
      lootPassed = (gold + elixir >= minGold + minElixir) && darkOk;
    } else {
      lootPassed = goldOk || elixirOk;
    }

    const d = state.deadResult;
    const isDeadBase = d.totalOuter >= minCollectors && d.deadScore >= 55;

    document.getElementById('dead-score-readout').textContent = `${d.deadScore} / 100`;
    document.getElementById('full-elixir-count').textContent = `${d.fullElixir} mỏ`;
    document.getElementById('full-gold-count').textContent = `${d.fullGold} mỏ`;

    const banner = document.getElementById('verdict-banner');
    const codeEl = document.getElementById('verdict-code');
    const titleEl = document.getElementById('verdict-title');
    const detailEl = document.getElementById('verdict-detail');

    banner.classList.remove('is-attack-dead', 'is-attack-active', 'is-skip');

    if (lootPassed && isDeadBase) {
      banner.classList.add('is-attack-dead');
      codeEl.textContent = 'KHUYẾN NGHỊ: ATTACK_DEAD_BASE';
      titleEl.textContent = 'TẤN CÔNG NGAY — DEAD BASE MỎ ĐẦY';
      detailEl.textContent = `Phát hiện ${d.fullElixir} mỏ Elixir đầy + ${d.fullGold} mỏ Gold đầy ở vòng ngoài. Chỉ cần thả Sneaky Goblins / Barch vét vòng ngoài để tối ưu quân.`;
    } else if (lootPassed && !isDeadBase) {
      banner.classList.add('is-attack-active');
      codeEl.textContent = 'KHUYẾN NGHỊ: ATTACK_ACTIVE_HIGH_LOOT';
      titleEl.textContent = 'CÂN NHẮC ĐÁNH — LOOT NẰM TRONG KHO CHÍNH';
      detailEl.textContent = `Đạt ngưỡng tài nguyên (${fmt(gold)} G / ${fmt(elixir)} E) nhưng chỉ thấy ${d.totalOuter} mỏ đầy bên ngoài. Cần Jump Spell / Wall Breaker đục vào kho trung tâm.`;
    } else {
      banner.classList.add('is-skip');
      codeEl.textContent = 'KHUYẾN NGHỊ: SKIP_LOW_LOOT';
      titleEl.textContent = 'BỎ QUA (BẤM NEXT) — CHƯA ĐẠT NGƯỠNG LOOT';
      detailEl.textContent = `Tài nguyên đọc được (${fmt(gold)} Gold | ${fmt(elixir)} Elixir | ${fmt(dark)} DE) thấp hơn bộ lọc mục tiêu (${mode}).`;
    }
  }

  function processSourceCanvas(srcCanvas) {
    state.sourceCanvas = srcCanvas;
    const rois = window.CoCVisionClient.computeLootRois(srcCanvas.width, srcCanvas.height);
    state.rois = rois;

    const goldVal = window.CoCVisionClient.readHudLootStrip(
      srcCanvas,
      rois.gold,
      document.getElementById('ocr-strip-gold')
    );
    const elixirVal = window.CoCVisionClient.readHudLootStrip(
      srcCanvas,
      rois.elixir,
      document.getElementById('ocr-strip-elixir')
    );
    const darkVal = window.CoCVisionClient.readHudLootStrip(
      srcCanvas,
      rois.dark,
      document.getElementById('ocr-strip-dark')
    );

    document.getElementById('detected-gold-input').value = goldVal;
    document.getElementById('detected-elixir-input').value = elixirVal;
    document.getElementById('detected-dark-input').value = darkVal;

    state.deadResult = window.CoCVisionClient.detectDeadBaseCollectors(srcCanvas);
    window.CoCVisionClient.renderOverlay(
      document.getElementById('analysis-canvas'),
      srcCanvas,
      rois,
      state.deadResult
    );

    evaluateCurrentState();
  }

  function loadImageElementToCanvas(img) {
    const c = document.createElement('canvas');
    c.width = img.naturalWidth || img.width;
    c.height = img.naturalHeight || img.height;
    const ctx = c.getContext('2d');
    ctx.drawImage(img, 0, 0);
    processSourceCanvas(c);
  }

  function loadSampleImage(url, fallbackIsDead) {
    const img = new Image();
    img.onload = () => loadImageElementToCanvas(img);
    img.onerror = () => {
      const synth = window.CoCVisionClient.createSyntheticSampleCanvas(fallbackIsDead);
      processSourceCanvas(synth);
    };
    img.src = url;
  }

  function handleUploadedFile(file) {
    if (!file || !file.type.startsWith('image/')) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      const img = new Image();
      img.onload = () => loadImageElementToCanvas(img);
      img.src = ev.target.result;
    };
    reader.readAsDataURL(file);
  }

  function initVisionEvents() {
    document.getElementById('load-dead-sample-btn').addEventListener('click', () => {
      loadSampleImage('data/samples/sample_dead_base.png', true);
    });
    document.getElementById('load-active-sample-btn').addEventListener('click', () => {
      loadSampleImage('data/samples/sample_active_base.png', false);
    });

    const fileInput = document.getElementById('screenshot-file-input');
    fileInput.addEventListener('change', (e) => {
      if (e.target.files && e.target.files[0]) {
        handleUploadedFile(e.target.files[0]);
      }
    });

    const dropzone = document.getElementById('screenshot-dropzone');
    dropzone.addEventListener('dragover', (e) => {
      e.preventDefault();
      dropzone.classList.add('is-dragover');
    });
    dropzone.addEventListener('dragleave', () => {
      dropzone.classList.remove('is-dragover');
    });
    dropzone.addEventListener('drop', (e) => {
      e.preventDefault();
      dropzone.classList.remove('is-dragover');
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        handleUploadedFile(e.dataTransfer.files[0]);
      }
    });

    window.addEventListener('paste', (e) => {
      const items = (e.clipboardData && e.clipboardData.items) || [];
      for (let i = 0; i < items.length; i++) {
        if (items[i].type.indexOf('image') !== -1) {
          handleUploadedFile(items[i].getAsFile());
          break;
        }
      }
    });

    const liveInputs = [
      'detected-gold-input',
      'detected-elixir-input',
      'detected-dark-input',
      'filter-min-gold',
      'filter-min-elixir',
      'filter-min-dark',
      'filter-min-collectors',
      'filter-logic-mode',
    ];
    liveInputs.forEach((id) => {
      const el = document.getElementById(id);
      el.addEventListener('input', evaluateCurrentState);
      el.addEventListener('change', evaluateCurrentState);
    });

    // Initial load: Dead Base sample
    loadSampleImage('data/samples/sample_dead_base.png', true);
  }

  function updateScheduleCalculator() {
    const avgLoot = Math.max(50000, Number(document.getElementById('calc-avg-loot').value || 850000));
    const targetGold = Number(document.getElementById('calc-target-gold').value || 0);
    const targetElixir = Number(document.getElementById('calc-target-elixir').value || 0);
    const targetDark = Number(document.getElementById('calc-target-dark').value || 0);

    const avgDark = Math.max(1500, Math.round(avgLoot * 0.0095));
    const raidsGold = Math.ceil(targetGold / avgLoot);
    const raidsElixir = Math.ceil(targetElixir / avgLoot);
    const raidsDark = Math.ceil(targetDark / avgDark);

    const totalRaids = Math.max(raidsGold, raidsElixir, raidsDark);
    const sessions = Math.ceil(totalRaids / 4);
    const boostedHours = (totalRaids / 12).toFixed(1);

    document.getElementById('plan-raids-total').textContent = `${fmt(totalRaids)} trận`;
    document.getElementById('plan-sessions-count').textContent = `${fmt(sessions)} ca (4 trận/ca)`;
    document.getElementById('plan-boosted-hours').textContent = `~${boostedHours} giờ`;
  }

  function renderVelocityChart(history) {
    const canvas = document.getElementById('velocity-chart');
    if (!canvas || !history || history.length === 0) return;
    const ctx = canvas.getContext('2d');
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const baseGold = history[0].goldGrab || 0;
    const baseElixir = history[0].elixirEscapade || 0;
    const points = history.map((item) => ({
      label: new Date(item.timestamp).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' }),
      goldDelta: Math.max(0, (item.goldGrab || 0) - baseGold),
      elixirDelta: Math.max(0, (item.elixirEscapade || 0) - baseElixir),
    }));

    const maxVal = Math.max(
      1000000,
      ...points.map((p) => Math.max(p.goldDelta, p.elixirDelta))
    );

    const padL = 56;
    const padR = 20;
    const padT = 18;
    const padB = 28;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;

    ctx.strokeStyle = 'rgba(255, 255, 255, 0.07)';
    ctx.lineWidth = 1;
    ctx.font = '500 11px "JetBrains Mono", monospace';
    ctx.fillStyle = '#8b96a2';

    for (let i = 0; i <= 3; i++) {
      const y = padT + (plotH * i) / 3;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(w - padR, y);
      ctx.stroke();
      const valM = (((3 - i) / 3) * maxVal / 1e6).toFixed(1) + 'M';
      ctx.fillText(valM, 6, y + 4);
    }

    function drawSeries(key, color) {
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      points.forEach((pt, idx) => {
        const x = padL + (points.length === 1 ? plotW / 2 : (plotW * idx) / (points.length - 1));
        const y = padT + plotH - (pt[key] / maxVal) * plotH;
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();

      points.forEach((pt, idx) => {
        const x = padL + (points.length === 1 ? plotW / 2 : (plotW * idx) / (points.length - 1));
        const y = padT + plotH - (pt[key] / maxVal) * plotH;
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(x, y, 4, 0, Math.PI * 2);
        ctx.fill();
        if (key === 'goldDelta') {
          ctx.fillStyle = '#8b96a2';
          ctx.fillText(pt.label, x - 16, h - 8);
        }
      });
    }

    drawSeries('goldDelta', '#ecae32');
    drawSeries('elixirDelta', '#df486e');
  }

  function applyApiData(latestPayload, historyList) {
    const player = latestPayload.player;
    const analytics = latestPayload.analytics;
    const zone = analytics.recommendedZone;

    const isDemo = player.sourceMode !== 'live';
    const dot = document.getElementById('api-sync-dot');
    dot.classList.toggle('is-demo', isDemo);
    document.getElementById('api-sync-text').textContent = isDemo
      ? `Chế độ Mẫu (${player.tag}) • Thêm COC_PLAYER_TAG để đồng bộ Live`
      : `Live Sync: ${player.name} (${player.tag})`;

    document.getElementById('player-name-kpi').textContent = `${player.name}`;
    document.getElementById('player-sub-kpi').textContent = `TH${player.townHallLevel} • ${player.clanName} • ${player.tag}`;

    document.getElementById('gold-velocity-kpi').textContent = `${fmt(analytics.velocityPerHour.gold)} / giờ`;
    document.getElementById('gold-grab-total').textContent = `Gold Grab: ${fmt(player.goldGrab)}`;

    document.getElementById('elixir-velocity-kpi').textContent = `${fmt(analytics.velocityPerHour.elixir)} / giờ`;
    document.getElementById('elixir-escapade-total').textContent = `Elixir Escapade: ${fmt(player.elixirEscapade)}`;

    document.getElementById('dark-velocity-kpi').textContent = `${fmt(analytics.velocityPerHour.darkElixir)} / giờ`;
    document.getElementById('heroic-heist-total').textContent = `Heroic Heist: ${fmt(player.heroicHeist)}`;

    document.getElementById('current-trophies-cell').textContent = `${fmt(player.trophies)} (${player.leagueName})`;
    document.getElementById('recommended-zone-cell').textContent = `${fmt(zone.min_trophies)} – ${fmt(zone.max_trophies)} cúp`;
    document.getElementById('recommended-league-cell').textContent = zone.league_label;
    document.getElementById('recommended-army-cell').textContent = zone.recommended_army;
    document.getElementById('trophy-advice-box').textContent = analytics.trophyAdvice;

    const heroesText = (player.heroes || [])
      .map((h) => `${h.name} Lv.${h.level}/${h.maxLevel}`)
      .join(' • ');
    document.getElementById('hero-levels-cell').textContent = heroesText || 'Chưa có dữ liệu Hero';

    const thSelect = document.getElementById('calc-th-select');
    if (TH_DEFAULTS[player.townHallLevel]) {
      thSelect.value = String(player.townHallLevel);
      document.getElementById('calc-avg-loot').value = zone.avg_dead_base_gold;
    }
    updateScheduleCalculator();
    renderVelocityChart(historyList);
  }

  async function loadSyncedData() {
    try {
      const [latestResp, histResp] = await Promise.all([
        fetch('data/latest_player.json', { cache: 'no-store' }),
        fetch('data/farming_history.json', { cache: 'no-store' }),
      ]);
      if (!latestResp.ok) throw new Error('No latest_player.json');
      const latest = await latestResp.json();
      const history = histResp.ok ? await histResp.json() : [latest.player];
      applyApiData(latest, history);
    } catch (_err) {
      // Fallback inline snapshot when opened directly via file://
      const fallbackLatest = {
        player: {
          sourceMode: 'demo',
          tag: '#DEMO88VN',
          name: 'Chief Khoa (Demo)',
          townHallLevel: 14,
          trophies: 3120,
          leagueName: 'Master League I',
          clanName: 'VN DeadBase Hunters',
          goldGrab: 1845620000,
          elixirEscapade: 1792410000,
          heroicHeist: 14820500,
          heroes: [
            { name: 'Barbarian King', level: 78, maxLevel: 80 },
            { name: 'Archer Queen', level: 80, maxLevel: 80 },
            { name: 'Grand Warden', level: 55, maxLevel: 55 },
            { name: 'Royal Champion', level: 28, maxLevel: 30 },
          ],
          timestamp: new Date().toISOString(),
        },
        analytics: {
          trophyAdvice: 'Đang nằm đúng vùng Dead Base vàng cho TH14 (Master II – Champion II: 2750–3450 cúp).',
          velocityPerHour: { gold: 355556, elixir: 338889, darkElixir: 3000 },
          recommendedZone: {
            min_trophies: 2750,
            max_trophies: 3450,
            league_label: 'Master II – Champion II',
            recommended_army: 'Sneaky Goblins + Super Wall Breakers',
            avg_dead_base_gold: 900000,
          },
        },
      };
      applyApiData(fallbackLatest, [
        { timestamp: new Date(Date.now() - 12 * 3600e3).toISOString(), goldGrab: 1841520000, elixirEscapade: 1788560000 },
        { timestamp: new Date(Date.now() - 6 * 3600e3).toISOString(), goldGrab: 1843670000, elixirEscapade: 1790590000 },
        fallbackLatest.player,
      ]);
    }
  }

  function initCalculatorEvents() {
    const thSelect = document.getElementById('calc-th-select');
    thSelect.addEventListener('change', () => {
      const th = Number(thSelect.value);
      if (TH_DEFAULTS[th]) {
        document.getElementById('calc-avg-loot').value = TH_DEFAULTS[th];
      }
      updateScheduleCalculator();
    });
    ['calc-avg-loot', 'calc-target-gold', 'calc-target-elixir', 'calc-target-dark'].forEach((id) => {
      document.getElementById(id).addEventListener('input', updateScheduleCalculator);
    });
    updateScheduleCalculator();
  }

  document.addEventListener('DOMContentLoaded', () => {
    initTabs();
    initVisionEvents();
    initCalculatorEvents();
    loadSyncedData();
  });
})();
