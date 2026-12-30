/**
 * Multi-Account Dashboard Controller:
 * - Multi-account switcher bar, comparison table, and browser quick-pinning + GitHub live multi-account sync
 * - Tab switching
 * - Screenshot upload, drag-drop, clipboard paste, and sample testing
 * - Live threshold evaluation & Town Hall schedule calculator
 */
(function () {
  'use strict';

  const LOCAL_PINNED_KEY = 'coc_farm_pinned_accounts_v1';

  const ZONES_BY_TH = {
    2: { min_trophies: 0, max_trophies: 250, league_label: 'Unranked – Bronze III', recommended_army: 'Barbarians', avg_dead_base_gold: 15000 },
    3: { min_trophies: 100, max_trophies: 400, league_label: 'Bronze III – Bronze I', recommended_army: 'Barbarians + Archers', avg_dead_base_gold: 45000 },
    4: { min_trophies: 250, max_trophies: 600, league_label: 'Bronze II – Silver III', recommended_army: 'Barch + Giants', avg_dead_base_gold: 90000 },
    5: { min_trophies: 450, max_trophies: 850, league_label: 'Bronze I – Silver II', recommended_army: 'Barch + Wall Breakers', avg_dead_base_gold: 150000 },
    6: { min_trophies: 700, max_trophies: 1150, league_label: 'Silver III – Silver I', recommended_army: 'Barch + Giants + Healers', avg_dead_base_gold: 220000 },
    7: { min_trophies: 1100, max_trophies: 1450, league_label: 'Silver II – Gold III', recommended_army: 'Barch (Barbarians + Archers)', avg_dead_base_gold: 300000 },
    8: { min_trophies: 1350, max_trophies: 1750, league_label: 'Gold III – Gold I', recommended_army: 'Barch + Wall Breakers', avg_dead_base_gold: 400000 },
    9: { min_trophies: 1650, max_trophies: 2150, league_label: 'Gold II – Crystal III', recommended_army: 'Baby Dragons / Goblin Knife', avg_dead_base_gold: 500000 },
    10: { min_trophies: 1900, max_trophies: 2450, league_label: 'Crystal III – Crystal I', recommended_army: 'Mass Baby Dragons', avg_dead_base_gold: 600000 },
    11: { min_trophies: 2000, max_trophies: 2700, league_label: 'Crystal III – Master III', recommended_army: 'Sneaky Goblins + Jump/Haste', avg_dead_base_gold: 700000 },
    12: { min_trophies: 2200, max_trophies: 2900, league_label: 'Crystal II – Master II', recommended_army: 'Sneaky Goblins + Super Wall Breakers', avg_dead_base_gold: 750000 },
    13: { min_trophies: 2550, max_trophies: 3200, league_label: 'Crystal I – Champion III', recommended_army: 'Sneaky Goblins + Jump + Haste', avg_dead_base_gold: 850000 },
    14: { min_trophies: 2750, max_trophies: 3450, league_label: 'Master II – Champion II', recommended_army: 'Sneaky Goblins + Super Wall Breakers', avg_dead_base_gold: 900000 },
    15: { min_trophies: 3000, max_trophies: 3850, league_label: 'Master I – Champion I', recommended_army: 'Sneaky Goblins + Eternal Tome', avg_dead_base_gold: 980000 },
    16: { min_trophies: 3200, max_trophies: 4300, league_label: 'Champion III – Titan III', recommended_army: 'Sneaky Goblins + Root/Haste', avg_dead_base_gold: 1050000 },
    17: { min_trophies: 3400, max_trophies: 4700, league_label: 'Champion II – Titan II', recommended_army: 'Sneaky Goblins + Hero Equipment', avg_dead_base_gold: 1150000 },
  };

  const state = {
    sourceCanvas: null,
    deadResult: { fullElixir: 0, fullGold: 0, totalOuter: 0, deadScore: 0, detections: [] },
    rois: null,
    accounts: [],
    selectedTag: null,
  };

  function fmt(num) {
    return Number(num || 0).toLocaleString('vi-VN');
  }

  function normalizeTag(raw) {
    const clean = String(raw || '').trim().toUpperCase().replace(/[^A-Z0-9]/g, '');
    return clean ? '#' + clean : '';
  }

  function buildLocalAccountEntry(tag, name, th, trophies) {
    const clampedTh = Math.max(2, Math.min(17, Number(th) || 12));
    const zone = ZONES_BY_TH[clampedTh];
    const tr = Math.max(0, Number(trophies) || 0);
    let trophyStatus = 'OPTIMAL';
    let trophyAdvice = `Đang nằm đúng vùng Dead Base vàng cho TH${clampedTh} (${zone.league_label}: ${zone.min_trophies}–${zone.max_trophies} cúp).`;
    if (tr < zone.min_trophies) {
      trophyStatus = 'TOO_LOW';
      trophyAdvice = `Cúp hiện tại (${tr}) thấp hơn vùng Dead Base tối ưu cho TH${clampedTh} (${zone.min_trophies}–${zone.max_trophies}). Nên đẩy thêm +${zone.min_trophies - tr} cúp.`;
    } else if (tr > zone.max_trophies) {
      trophyStatus = 'TOO_HIGH';
      trophyAdvice = `Cúp hiện tại (${tr}) cao hơn vùng Dead Base tối ưu cho TH${clampedTh} (${zone.min_trophies}–${zone.max_trophies}). Nên hạ bớt -${tr - zone.max_trophies} cúp.`;
    }
    const nowIso = new Date().toISOString();
    const player = {
      timestamp: nowIso,
      sourceMode: 'pinned',
      tag,
      name: name || `Làng ${tag}`,
      townHallLevel: clampedTh,
      trophies: tr,
      leagueName: zone.league_label,
      clanName: 'Ghim trên Web',
      goldGrab: 0,
      elixirEscapade: 0,
      heroicHeist: 0,
      heroes: [],
    };
    return {
      tag,
      fileKey: null,
      isLocalPinned: true,
      player,
      analytics: {
        trophyStatus,
        trophyAdvice,
        velocityPerHour: { gold: 0, elixir: 0, darkElixir: 0 },
        recommendedZone: zone,
      },
      history: [player],
    };
  }

  function loadPinnedAccounts() {
    try {
      const raw = localStorage.getItem(LOCAL_PINNED_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch (_e) {
      return [];
    }
  }

  function savePinnedAccounts(list) {
    try {
      localStorage.setItem(LOCAL_PINNED_KEY, JSON.stringify(list));
    } catch (_e) {
      // ignore storage quota errors
    }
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

  function statusBadgeLabel(status) {
    if (status === 'OPTIMAL') return 'Chuẩn vùng Dead Base';
    if (status === 'TOO_LOW') return 'Cúp thấp (Cần đẩy cúp)';
    return 'Cúp cao (Cần hạ cúp)';
  }

  function renderMultiAccountUI() {
    const chipContainer = document.getElementById('account-chip-list');
    const tbody = document.getElementById('multi-acc-tbody');
    chipContainer.innerHTML = '';
    tbody.innerHTML = '';

    state.accounts.forEach((acc) => {
      const isSelected = acc.tag === state.selectedTag;
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'acc-chip' + (isSelected ? ' is-selected' : '');
      chip.innerHTML = `<span>${acc.player.name}</span><span class="acc-chip-meta">TH${acc.player.townHallLevel} • ${acc.tag}</span>`;
      chip.addEventListener('click', () => selectAccount(acc.tag));

      if (acc.isLocalPinned) {
        const delSpan = document.createElement('span');
        delSpan.className = 'acc-chip-remove';
        delSpan.title = 'Xóa acc ghim này';
        delSpan.textContent = '×';
        delSpan.addEventListener('click', (ev) => {
          ev.stopPropagation();
          removePinnedAccount(acc.tag);
        });
        chip.appendChild(delSpan);
      }
      chipContainer.appendChild(chip);

      const tr = document.createElement('tr');
      tr.className = 'clickable-row' + (isSelected ? ' is-selected-row' : '');
      tr.addEventListener('click', () => selectAccount(acc.tag));

      const st = acc.analytics.trophyStatus;
      const stColor = st === 'OPTIMAL' ? 'var(--emerald-accent)' : 'var(--gold-accent)';
      const srcLabel = acc.player.sourceMode === 'live'
        ? 'Live API'
        : acc.isLocalPinned
        ? 'Ghim Web'
        : 'Mẫu';

      tr.innerHTML = `
        <td><strong>${acc.player.name}</strong> <span class="mono" style="color: var(--text-secondary); font-size: 0.8rem;">${acc.tag}</span></td>
        <td class="mono">TH${acc.player.townHallLevel}</td>
        <td class="mono">${fmt(acc.player.trophies)}</td>
        <td style="color: ${stColor}; font-weight: 600;">${statusBadgeLabel(st)}</td>
        <td class="mono">${fmt(acc.analytics.velocityPerHour.gold)}/h</td>
        <td class="mono">${fmt(acc.analytics.velocityPerHour.elixir)}/h</td>
        <td class="mono" style="font-size: 0.78rem;">${srcLabel}</td>
      `;
      tbody.appendChild(tr);
    });

    const liveCount = state.accounts.filter((a) => a.player.sourceMode === 'live').length;
    const dot = document.getElementById('api-sync-dot');
    dot.classList.toggle('is-demo', liveCount === 0);
    document.getElementById('api-sync-text').textContent = liveCount > 0
      ? `Đang quản lý ${state.accounts.length} Acc (${liveCount} Live Sync từ Supercell)`
      : `Đang quản lý ${state.accounts.length} Acc`;
  }

  async function selectAccount(tag) {
    const found = state.accounts.find((a) => a.tag === tag) || state.accounts[0];
    if (!found) return;
    state.selectedTag = found.tag;
    renderMultiAccountUI();

    let history = found.history || [found.player];
    if (found.fileKey && !found.historyLoaded) {
      try {
        const resp = await fetch(`data/accounts/${found.fileKey}.json`, { cache: 'no-store' });
        if (resp.ok) {
          const detail = await resp.json();
          if (Array.isArray(detail.history) && detail.history.length > 0) {
            found.history = detail.history;
            found.historyLoaded = true;
            history = detail.history;
          }
        }
      } catch (_e) {
        // use summary snapshot
      }
    }

    applySelectedAccountToDetail(found, history);
  }

  function removePinnedAccount(tag) {
    const pinned = loadPinnedAccounts().filter((p) => p.tag !== tag);
    savePinnedAccounts(pinned);
    state.accounts = state.accounts.filter((a) => !(a.isLocalPinned && a.tag === tag));
    if (state.selectedTag === tag && state.accounts.length > 0) {
      selectAccount(state.accounts[0].tag);
    } else {
      renderMultiAccountUI();
    }
  }

  function initMultiAccDrawerEvents() {
    const drawer = document.getElementById('add-acc-drawer');
    document.getElementById('toggle-add-acc-btn').addEventListener('click', () => {
      drawer.classList.toggle('is-hidden');
    });
    document.getElementById('close-add-acc-btn').addEventListener('click', () => {
      drawer.classList.add('is-hidden');
    });

    document.getElementById('save-quick-acc-btn').addEventListener('click', () => {
      const tag = normalizeTag(document.getElementById('quick-acc-tag').value);
      if (!tag || tag.length < 4) {
        document.getElementById('quick-acc-tag').focus();
        return;
      }
      const name = document.getElementById('quick-acc-name').value.trim() || `Acc ${tag}`;
      const th = Number(document.getElementById('quick-acc-th').value || 12);
      const trophies = Number(document.getElementById('quick-acc-trophies').value || 0);

      const entry = buildLocalAccountEntry(tag, name, th, trophies);
      const pinned = loadPinnedAccounts().filter((p) => p.tag !== tag);
      pinned.push({ tag, name, th, trophies });
      savePinnedAccounts(pinned);

      const existingIdx = state.accounts.findIndex((a) => a.tag === tag);
      if (existingIdx >= 0) {
        if (state.accounts[existingIdx].isLocalPinned) {
          state.accounts[existingIdx] = entry;
        }
      } else {
        state.accounts.push(entry);
      }

      document.getElementById('quick-acc-tag').value = '';
      document.getElementById('quick-acc-name').value = '';
      drawer.classList.add('is-hidden');
      selectAccount(tag);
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

    [
      'detected-gold-input',
      'detected-elixir-input',
      'detected-dark-input',
      'filter-min-gold',
      'filter-min-elixir',
      'filter-min-dark',
      'filter-min-collectors',
      'filter-logic-mode',
    ].forEach((id) => {
      const el = document.getElementById(id);
      el.addEventListener('input', evaluateCurrentState);
      el.addEventListener('change', evaluateCurrentState);
    });

    loadSampleImage('data/samples/sample_dead_base.png', true);
  }

  function updateScheduleCalculator() {
    const avgLoot = Math.max(10000, Number(document.getElementById('calc-avg-loot').value || 850000));
    const targetGold = Number(document.getElementById('calc-target-gold').value || 0);
    const targetElixir = Number(document.getElementById('calc-target-elixir').value || 0);
    const targetDark = Number(document.getElementById('calc-target-dark').value || 0);

    const avgDark = Math.max(500, Math.round(avgLoot * 0.0095));
    const raidsGold = Math.ceil(targetGold / avgLoot);
    const raidsElixir = Math.ceil(targetElixir / avgLoot);
    const raidsDark = targetDark > 0 ? Math.ceil(targetDark / avgDark) : 0;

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

    const maxVal = Math.max(100000, ...points.map((p) => Math.max(p.goldDelta, p.elixirDelta)));
    const padL = 56, padR = 20, padT = 18, padB = 28;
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
      const scaled = (((3 - i) / 3) * maxVal);
      const label = scaled >= 1e6 ? (scaled / 1e6).toFixed(1) + 'M' : Math.round(scaled / 1e3) + 'K';
      ctx.fillText(label, 6, y + 4);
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

  function applySelectedAccountToDetail(accEntry, historyList) {
    const player = accEntry.player;
    const analytics = accEntry.analytics;
    const zone = analytics.recommendedZone;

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
    document.getElementById('hero-levels-cell').textContent = heroesText || 'Chưa mở khóa Hero ở cấp Town Hall này';

    const thSelect = document.getElementById('calc-th-select');
    if (ZONES_BY_TH[player.townHallLevel]) {
      thSelect.value = String(player.townHallLevel);
      document.getElementById('calc-avg-loot').value = zone.avg_dead_base_gold;
      if (player.townHallLevel <= 6) {
        document.getElementById('calc-target-gold').value = player.townHallLevel * 150000;
        document.getElementById('calc-target-elixir').value = player.townHallLevel * 150000;
        document.getElementById('calc-target-dark').value = 0;
      }
    }
    updateScheduleCalculator();
    renderVelocityChart(historyList);
  }

  async function loadAllAccounts() {
    const accounts = [];
    try {
      const idxResp = await fetch('data/accounts_index.json', { cache: 'no-store' });
      if (idxResp.ok) {
        const idxData = await idxResp.json();
        (idxData.accounts || []).forEach((item) => {
          accounts.push({
            tag: item.tag,
            fileKey: item.fileKey,
            isLocalPinned: false,
            player: item.player,
            analytics: item.analytics,
            history: [item.player],
          });
        });
      }
    } catch (_e) {
      // fallback to latest_player.json
    }

    if (accounts.length === 0) {
      try {
        const latestResp = await fetch('data/latest_player.json', { cache: 'no-store' });
        if (latestResp.ok) {
          const latest = await latestResp.json();
          accounts.push({
            tag: latest.player.tag,
            fileKey: null,
            isLocalPinned: false,
            player: latest.player,
            analytics: latest.analytics,
            history: [latest.player],
          });
        }
      } catch (_e) {
        accounts.push(buildLocalAccountEntry('#GUULR822P', 'PHA', 2, 0));
      }
    }

    // Merge user-pinned browser accounts that aren't already synced from API
    const syncedTags = new Set(accounts.map((a) => a.tag));
    loadPinnedAccounts().forEach((p) => {
      if (!syncedTags.has(p.tag)) {
        accounts.push(buildLocalAccountEntry(p.tag, p.name, p.th, p.trophies));
      }
    });

    state.accounts = accounts;
    if (accounts.length > 0) {
      await selectAccount(accounts[0].tag);
    }
  }

  function initCalculatorEvents() {
    const thSelect = document.getElementById('calc-th-select');
    thSelect.addEventListener('change', () => {
      const th = Number(thSelect.value);
      if (ZONES_BY_TH[th]) {
        document.getElementById('calc-avg-loot').value = ZONES_BY_TH[th].avg_dead_base_gold;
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
    initMultiAccDrawerEvents();
    initVisionEvents();
    initCalculatorEvents();
    loadAllAccounts();
  });
})();
