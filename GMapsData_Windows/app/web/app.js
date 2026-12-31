let latestRows = [];
let lastLogLen = -1;
let lastFileRefresh = 0;

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

async function api(path, body) {
  const opts =
    body !== undefined
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : { method: 'GET' };
  const res = await fetch(path, opts);
  return res.json();
}

function switchView(viewName) {
  document.querySelectorAll('.view').forEach((el) => el.classList.remove('active'));
  const target = document.getElementById('view-' + viewName);
  if (target) target.classList.add('active');

  document.querySelectorAll('.nav-link[data-view]').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.view === viewName);
  });

  if (viewName === 'files') loadFiles();
  if (viewName === 'results') renderResultsTable();
}

function switchSubtab(name) {
  document.querySelectorAll('.tab-btn[data-subtab]').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.subtab === name);
  });
  ['status', 'latest', 'live-log'].forEach((id) => {
    const el = document.getElementById('subtab-' + id);
    if (el) el.style.display = id === name ? 'block' : 'none';
  });
}

function setCity(name) {
  document.getElementById('city').value = name;
  syncCityLabels();
}

function syncCityLabels() {
  const city = (document.getElementById('city').value || '').trim() || 'Kota';
  document.getElementById('radiusLabel').textContent = `Radius Luar ${city} (km)`;
  document.getElementById('multiAreaLabel').textContent = `Mode Multiarea (pindai beberapa titik di ${city})`;
  document.querySelectorAll('.pill-btn').forEach((btn) => {
    if (btn.getAttribute('onclick')?.startsWith('setCity(')) {
      btn.classList.toggle('selected', btn.textContent.trim().toLowerCase() === city.toLowerCase());
    }
  });
}

function addPreset(word) {
  const el = document.getElementById('keywords');
  const items = el.value.split(',').map((s) => s.trim()).filter(Boolean);
  if (!items.some((i) => i.toLowerCase() === word.toLowerCase())) {
    items.push(word);
    el.value = items.join(', ');
  }
  el.focus();
}

async function loadCities() {
  try {
    const res = await api('/api/cities');
    const dl = document.getElementById('cityList');
    dl.innerHTML = '';
    for (const item of res.cities || []) {
      const opt = document.createElement('option');
      opt.value = item.nama;
      opt.label = item.provinsi;
      dl.appendChild(opt);
    }
  } catch (e) {}
}

const SPEED_PRESETS = {
  aman: { min: 2.5, max: 4.5, hint: 'Jeda 2,5–4,5 detik (paling aman dari verifikasi Google)' },
  normal: { min: 1.5, max: 3.0, hint: 'Jeda 1,5–3,0 detik (seimbang dan stabil)' },
  cepat: { min: 0.8, max: 1.5, hint: 'Jeda 0,8–1,5 detik (lebih cepat untuk pencarian singkat)' },
};

function setSpeedPreset(name) {
  const preset = SPEED_PRESETS[name];
  if (!preset) return;
  document.getElementById('delayMin').value = String(preset.min);
  document.getElementById('delayMax').value = String(preset.max);
  document.querySelectorAll('.speed-pill').forEach((btn) => {
    btn.classList.toggle('selected', btn.dataset.speed === name);
  });
  const hint = document.getElementById('speedHint');
  if (hint) hint.textContent = preset.hint;
}

function clearSpeedPresetSelection() {
  document.querySelectorAll('.speed-pill').forEach((btn) => btn.classList.remove('selected'));
  const dMin = document.getElementById('delayMin').value || '1.5';
  const dMax = document.getElementById('delayMax').value || '3.0';
  const hint = document.getElementById('speedHint');
  if (hint) hint.textContent = `Jeda kustom ${dMin}–${dMax} detik`;
}

async function startScrape() {
  const city = (document.getElementById('city').value || '').trim() || 'Jakarta';
  const raw = document.getElementById('keywords').value;
  const keywords = raw.split(',').map((s) => s.trim()).filter(Boolean);
  if (!keywords.length) {
    alert('Masukkan minimal satu kata kunci usaha terlebih dahulu.');
    document.getElementById('keywords').focus();
    return;
  }
  const data = await api('/api/start', {
    city,
    keywords,
    multi_area: document.getElementById('multiArea').checked,
    headless: document.getElementById('headlessMode').checked,
    radius_km: parseFloat(document.getElementById('radiusKm').value || '5'),
    max_per_area: parseInt(document.getElementById('maxPerArea').value || '60', 10),
    output_name: document.getElementById('outputName').value.trim(),
    delay_min: parseFloat(document.getElementById('delayMin').value || '1.5'),
    delay_max: parseFloat(document.getElementById('delayMax').value || '3.0'),
    only_wa: document.getElementById('filterOnlyWa').checked,
    skip_closed: document.getElementById('filterSkipClosed').checked,
    min_rating: parseFloat(document.getElementById('filterMinRating').value || '0'),
    min_reviews: parseInt(document.getElementById('filterMinReviews').value || '0', 10),
    export_format: document.getElementById('exportFormat').value || 'both',
  });
  if (!data.ok) {
    alert(data.message || 'Gagal memulai.');
  } else {
    switchSubtab('live-log');
  }
  pollStatus();
}

async function stopScrape() {
  await api('/api/stop', {});
  pollStatus();
}

async function continueCaptcha() {
  await api('/api/continue', {});
  pollStatus();
}

async function openFolder() {
  await api('/api/open-folder', {});
}

async function revealExcel(filename) {
  if (filename) {
    await api('/api/reveal-file', { filename });
  } else {
    await api('/api/reveal-excel', {});
  }
}

function downloadExcel(filename) {
  if (filename) {
    window.location.href = '/api/download?file=' + encodeURIComponent(filename);
  } else {
    window.location.href = '/api/download';
  }
}

function downloadCsv() {
  window.location.href = '/api/download?format=csv';
}

async function copyLogs() {
  const txt = document.getElementById('fullLogBox').textContent || '';
  try {
    await navigator.clipboard.writeText(txt);
  } catch (e) {}
}

async function shutdownApp() {
  if (!confirm('Matikan aplikasi ini? Jika proses pencarian sedang berjalan, aplikasi akan menghentikannya terlebih dahulu.')) return;
  try {
    await api('/api/shutdown', {});
  } catch (e) {}
  document.body.innerHTML =
    '<div style="max-width:480px;margin:120px auto;text-align:center;color:#9cabbc;font-family:sans-serif;padding:28px;background:#0a1320;border:1px solid rgba(173,190,221,0.22);">' +
    '<div style="font-family:monospace;font-size:11px;letter-spacing:.14em;color:#91a0ff;margin-bottom:8px;">APLIKASI NONAKTIF</div>' +
    '<h2 style="color:#f4f7fb;margin:0 0 8px;letter-spacing:-.03em;">Aplikasi Dimatikan</h2>' +
    '<p style="margin:0;font-size:13.5px;">Aplikasi telah berhenti dengan aman. Tab peramban ini aman untuk ditutup.</p></div>';
}

/* ---------- SVG Area Chart (Obsidian palette: #8490ff line + #d8ff43 active marker) ---------- */
function renderAreaChart(series, currentArea) {
  const svg = document.getElementById('areaChartSvg');
  const W = 800;
  const H = 220;
  const padL = 44;
  const padR = 22;
  const padT = 22;
  const padB = 36;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const hasData = Array.isArray(series) && series.length > 0;
  const points = hasData
    ? series.map((d, i) => ({
        label: (d.label || `Area ${i + 1}`).replace(/^(Pusat|Sekitar)\s+/i, '').slice(0, 14),
        val: Number(d.total || 0),
        added: Number(d.added || 0),
      }))
    : [
        { label: 'Area 1', val: 0, added: 0 },
        { label: 'Area 2', val: 0, added: 0 },
        { label: 'Area 3', val: 0, added: 0 },
        { label: 'Area 4', val: 0, added: 0 },
        { label: 'Area 5', val: 0, added: 0 },
      ];

  const maxVal = Math.max(10, ...points.map((p) => p.val));
  const niceMax = Math.ceil(maxVal / 10) * 10;

  const coords = points.map((p, idx) => {
    const x = points.length === 1 ? padL + plotW / 2 : padL + (idx / (points.length - 1)) * plotW;
    const y = padT + plotH - (p.val / niceMax) * plotH;
    return { ...p, x, y };
  });

  const linePath = coords.map((c, i) => `${i === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(' ');
  const areaPath =
    coords.length > 1
      ? `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(padT + plotH).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(padT + plotH).toFixed(1)} Z`
      : '';

  const gridLines = [0, 0.25, 0.5, 0.75, 1]
    .map((ratio) => {
      const y = padT + plotH - ratio * plotH;
      const tick = Math.round(ratio * niceMax);
      return `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="rgba(173,190,221,0.12)" stroke-width="1" />
        <text x="${padL - 9}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="#78889c" font-family="monospace" font-size="11">${tick}</text>
      `;
    })
    .join('');

  const activeIdx = coords.length - 1;
  const activePt = coords[activeIdx];

  const xLabels = coords
    .map((c, idx) => {
      const showEvery = coords.length > 7 ? 2 : 1;
      if (idx !== activeIdx && idx % showEvery !== 0) return '';
      if (idx === activeIdx && hasData) {
        const pillW = Math.max(64, c.label.length * 6.8 + 18);
        const pillX = Math.min(Math.max(c.x - pillW / 2, padL), W - padR - pillW);
        return `
          <rect x="${pillX.toFixed(1)}" y="${H - 26}" width="${pillW.toFixed(1)}" height="20" rx="2" fill="#d8ff43" />
          <text x="${(pillX + pillW / 2).toFixed(1)}" y="${H - 12.5}" text-anchor="middle" fill="#07111d" font-family="monospace" font-size="10.5" font-weight="700">${escapeHtml(c.label)}</text>
        `;
      }
      return `<text x="${c.x.toFixed(1)}" y="${H - 12}" text-anchor="middle" fill="#78889c" font-family="monospace" font-size="10.5">${escapeHtml(c.label)}</text>`;
    })
    .join('');

  const highlightOverlay = hasData
    ? `
      <line x1="${activePt.x.toFixed(1)}" y1="${padT}" x2="${activePt.x.toFixed(1)}" y2="${padT + plotH}" stroke="rgba(216,255,67,0.45)" stroke-width="1" stroke-dasharray="3 3" />
      <circle cx="${activePt.x.toFixed(1)}" cy="${activePt.y.toFixed(1)}" r="4.8" fill="#d8ff43" stroke="#050a11" stroke-width="2" />
      <g transform="translate(${Math.min(Math.max(activePt.x - 140, padL + 8), W - 190).toFixed(1)}, ${Math.max(activePt.y - 46, padT + 4).toFixed(1)})">
        <rect x="0" y="0" width="172" height="40" rx="0" fill="#0a1320" stroke="rgba(216,255,67,0.48)" stroke-width="1" />
        <text x="10" y="15" fill="#91a0ff" font-family="monospace" font-size="10">${escapeHtml(activePt.label.toUpperCase())}</text>
        <circle cx="13" cy="28" r="3" fill="#d8ff43" />
        <text x="22" y="31" fill="#f4f7fb" font-family="monospace" font-size="11" font-weight="700">TOTAL ${activePt.val} (+${activePt.added})</text>
      </g>
    `
    : `<text x="${W / 2}" y="${padT + plotH / 2}" text-anchor="middle" fill="#627285" font-family="monospace" font-size="11.5">MENUNGGU DATA // MULAI SCRAPING UNTUK MELIHAT GRAFIK</text>`;

  svg.innerHTML = `
    <defs>
      <linearGradient id="areaGlow" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#8490ff" stop-opacity="0.28" />
        <stop offset="100%" stop-color="#5668ff" stop-opacity="0.0" />
      </linearGradient>
    </defs>
    ${gridLines}
    ${areaPath ? `<path d="${areaPath}" fill="url(#areaGlow)" />` : ''}
    ${hasData ? `<path d="${linePath}" fill="none" stroke="#8490ff" stroke-width="2" stroke-linejoin="round" />` : ''}
    ${highlightOverlay}
    ${xLabels}
  `;

  if (currentArea) {
    document.getElementById('chartActiveArea').textContent = currentArea.toUpperCase();
  }
}

/* ---------- SVG Bar Chart (Sharp architectural bars in #d8ff43 & #8490ff) ---------- */
function renderBarChart(breakdown) {
  const svg = document.getElementById('barChartSvg');
  const W = 420;
  const H = 220;
  const padB = 34;
  const padT = 18;
  const plotH = H - padT - padB;

  const items = Array.isArray(breakdown) && breakdown.length ? breakdown.slice(0, 8) : [];
  if (!items.length) {
    const placeholders = [45, 72, 54, 88, 60, 76, 48, 68];
    const barW = 14;
    const gap = (W - 24) / placeholders.length;
    svg.innerHTML =
      placeholders
        .map((pct, i) => {
          const bh = (pct / 100) * plotH * 0.48;
          const x = 16 + i * gap;
          return `
            <rect x="${x.toFixed(1)}" y="${(padT + plotH - bh).toFixed(1)}" width="${barW}" height="${bh.toFixed(1)}" fill="rgba(145,160,255,0.16)" />
            <rect x="${(x + barW + 4).toFixed(1)}" y="${(padT + plotH - bh * 0.6).toFixed(1)}" width="${barW}" height="${(bh * 0.6).toFixed(1)}" fill="rgba(216,255,67,0.1)" />
          `;
        })
        .join('') +
      `<text x="${W / 2}" y="${H - 10}" text-anchor="middle" fill="#627285" font-family="monospace" font-size="10.5">DISTRIBUSI KECAMATAN MUNCUL SAAT DATA MASUK</text>`;
    return;
  }

  const maxC = Math.max(1, ...items.map((d) => d.count));
  const slot = (W - 20) / items.length;
  const barW = Math.min(28, Math.max(14, slot * 0.54));

  svg.innerHTML = items
    .map((d, i) => {
      const ratio = d.count / maxC;
      const bh = Math.max(8, ratio * plotH);
      const x = 10 + i * slot + (slot - barW) / 2;
      const y = padT + plotH - bh;
      const fill = i < 2 ? '#d8ff43' : i < 5 ? '#8490ff' : '#26364d';
      const shortName = d.name.length > 9 ? d.name.slice(0, 8) + '…' : d.name;
      return `
        <g>
          <title>${escapeHtml(d.name)}: ${d.count} usaha</title>
          <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" fill="${fill}" />
          <text x="${(x + barW / 2).toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle" fill="#f4f7fb" font-family="monospace" font-size="10">${d.count}</text>
          <text x="${(x + barW / 2).toFixed(1)}" y="${H - 12}" text-anchor="middle" fill="#78889c" font-family="monospace" font-size="10">${escapeHtml(shortName)}</text>
        </g>
      `;
    })
    .join('');
}

function formatRatingCell(r) {
  const hasRating = typeof r.rating === 'number' && !Number.isNaN(r.rating);
  const hasReviews = typeof r.jumlah_ulasan === 'number' && !Number.isNaN(r.jumlah_ulasan);
  if (!hasRating && !hasReviews) return '<span class="cell-muted">—</span>';
  const rTxt = hasRating ? `★ ${r.rating.toFixed(1).replace('.', ',')}` : '—';
  const revTxt = hasReviews ? ` <span class="cell-muted">(${r.jumlah_ulasan.toLocaleString('id-ID')})</span>` : '';
  return `<span class="rating-pill">${rTxt}${revTxt}</span>`;
}

function renderLatestPreview(rows) {
  const wrap = document.getElementById('latestPreviewWrap');
  if (!rows.length) {
    wrap.innerHTML = '<div class="empty-state">BELUM ADA DATA TERKUMPUL PADA SESI INI</div>';
    return;
  }
  const recent = rows.slice(-6).reverse();
  wrap.innerHTML =
    '<div class="table-wrap"><table><thead><tr><th>Nama Usaha</th><th>Rating</th><th>Kecamatan / Kelurahan</th><th>Kontak &amp; Web</th></tr></thead><tbody>' +
    recent
      .map((r) => {
        const wil = [r.kecamatan, r.kelurahan].filter(Boolean).join(' · ') || '—';
        const wa = r.link_whatsapp
          ? `<a class="tag-link wa" href="${escapeHtml(r.link_whatsapp)}" target="_blank" rel="noopener">WA ↗</a>`
          : '';
        const web = r.website
          ? `<a class="tag-link web" href="${escapeHtml(r.website)}" target="_blank" rel="noopener">Web ↗</a>`
          : '';
        const links = [wa, web].filter(Boolean).join(' ') || '<span class="cell-muted">—</span>';
        return `<tr>
          <td><strong>${escapeHtml(r.nama_usaha)}</strong>${r.kategori_gmaps ? `<div class="cell-muted">${escapeHtml(r.kategori_gmaps)}</div>` : ''}</td>
          <td>${formatRatingCell(r)}</td>
          <td class="cell-muted">${escapeHtml(wil)}</td>
          <td>${links}</td>
        </tr>`;
      })
      .join('') +
    '</tbody></table></div>';
}

function renderResultsTable() {
  const container = document.getElementById('resultsTableContainer');
  const q = (document.getElementById('tableSearch').value || '').trim().toLowerCase();
  const onlyWa = document.getElementById('onlyWaFilter').checked;

  const filtered = latestRows.filter((r) => {
    if (onlyWa && !r.link_whatsapp) return false;
    if (!q) return true;
    const hay = `${r.nama_usaha} ${r.kategori_gmaps || ''} ${r.alamat} ${r.kecamatan} ${r.kelurahan} ${r.nomor_telepon} ${r.website || ''}`.toLowerCase();
    return hay.includes(q);
  });

  if (!filtered.length) {
    container.innerHTML = '<div class="empty-state">BELUM ADA DATA YANG COCOK // MULAI PENCARIAN DARI DASBOR</div>';
    return;
  }

  container.innerHTML =
    '<div class="table-wrap"><table><thead><tr><th>Nama Usaha</th><th>Rating</th><th>Kecamatan</th><th>Kelurahan</th><th>Telepon</th><th>Tautan</th></tr></thead><tbody>' +
    filtered
      .slice()
      .reverse()
      .map((r) => {
        const waBtn = r.link_whatsapp
          ? `<a class="tag-link wa" href="${escapeHtml(r.link_whatsapp)}" target="_blank" rel="noopener">WA ↗</a>`
          : '';
        const webBtn = r.website
          ? `<a class="tag-link web" href="${escapeHtml(r.website)}" target="_blank" rel="noopener">Web ↗</a>`
          : '';
        const mapsBtn = r.link_gmaps
          ? `<a class="tag-link maps" href="${escapeHtml(r.link_gmaps)}" target="_blank" rel="noopener">Peta ↗</a>`
          : '';
        const actionLinks = [waBtn, webBtn, mapsBtn].filter(Boolean).join(' ') || '<span class="cell-muted">—</span>';
        const subInfo = [r.kategori_gmaps, r.alamat].filter(Boolean).join(' · ');
        return `<tr>
          <td><strong>${escapeHtml(r.nama_usaha)}</strong><div class="cell-muted">${escapeHtml(subInfo)}</div></td>
          <td>${formatRatingCell(r)}</td>
          <td>${escapeHtml(r.kecamatan || '—')}</td>
          <td>${escapeHtml(r.kelurahan || '—')}</td>
          <td style="font-family:var(--font-mono);font-size:12px;">${escapeHtml(r.nomor_telepon || '—')}</td>
          <td><div class="btn-group">${actionLinks}</div></td>
        </tr>`;
      })
      .join('') +
    '</tbody></table></div>';
}

async function loadFiles() {
  try {
    const res = await api('/api/files');
    const files = res.files || [];
    document.getElementById('navFileCount').textContent = String(files.length);

    const container = document.getElementById('filesTableContainer');
    if (!files.length) {
      container.innerHTML = '<div class="empty-state">BELUM ADA BERKAS EXCEL ATAU CSV TERSIMPAN</div>';
      return;
    }

    container.innerHTML =
      '<div class="table-wrap"><table><thead><tr><th>Nama Berkas</th><th>Ukuran</th><th>Waktu Dibuat</th><th>Aksi</th></tr></thead><tbody>' +
      files
        .map((f) => {
          const ext = (f.ext || (f.name.toLowerCase().endsWith('.csv') ? 'csv' : 'xlsx')).toLowerCase();
          const badge = `<span class="ext-badge ${ext === 'csv' ? 'csv' : ''}">${ext === 'csv' ? 'CSV' : 'EXCEL'}</span>`;
          return `<tr>
            <td style="font-family:var(--font-mono);font-size:12.5px;">${badge}<strong>${escapeHtml(f.name)}</strong></td>
            <td class="cell-muted">${escapeHtml(f.size_label)}</td>
            <td class="cell-muted">${escapeHtml(f.modified)}</td>
            <td>
              <div class="btn-group">
                <button class="btn btn-acid btn-sm" onclick="downloadExcel('${escapeHtml(f.name)}')">Unduh ↗</button>
                <button class="btn btn-outline btn-sm" onclick="revealExcel('${escapeHtml(f.name)}')">Buka Lokasi</button>
              </div>
            </td>
          </tr>`;
        })
        .join('') +
      '</tbody></table></div>';
  } catch (e) {}
}

async function pollStatus() {
  try {
    const s = await api('/api/status');

    const pill = document.getElementById('statusPill');
    const statusText = document.getElementById('statusText');
    const labels = {
      idle: 'SIAP',
      setup: 'MENYIAPKAN...',
      running: 'BERJALAN',
      stopping: 'MENYIMPAN...',
      done: 'SELESAI',
      error: 'GAGAL',
    };
    statusText.textContent = labels[s.status] || s.status;
    pill.className =
      'status-pill ' +
      (s.status === 'running' || s.status === 'stopping' || s.status === 'setup'
        ? 'running'
        : s.status === 'done'
        ? 'done'
        : s.status === 'error'
        ? 'error'
        : '');

    const active = s.status === 'running' || s.status === 'stopping' || s.status === 'setup';
    document.getElementById('startBtn').disabled = active;
    document.getElementById('stopBtn').disabled = s.status !== 'running';
    document.getElementById('captchaBanner').classList.toggle('show', Boolean(s.waiting_verification));

    const resBanner = document.getElementById('resultBanner');
    const topDl = document.getElementById('topDownloadBtn');
    const topDlCsv = document.getElementById('topDownloadCsvBtn');
    const bannerExcelBtn = document.getElementById('bannerExcelBtn');
    const bannerCsvBtn = document.getElementById('bannerCsvBtn');

    if (s.excel_exists || s.csv_exists) {
      const names = [];
      if (s.excel_exists && s.last_excel_name) names.push(s.last_excel_name);
      if (s.csv_exists && s.last_csv_name) names.push(s.last_csv_name);
      document.getElementById('excelName').textContent = names.join('  ·  ');
      resBanner.classList.add('show');
      topDl.style.display = s.excel_exists ? 'inline-flex' : 'none';
      topDlCsv.style.display = s.csv_exists ? 'inline-flex' : 'none';
      if (bannerExcelBtn) bannerExcelBtn.style.display = s.excel_exists ? 'inline-flex' : 'none';
      if (bannerCsvBtn) bannerCsvBtn.style.display = s.csv_exists ? 'inline-flex' : 'none';
    } else if (active) {
      resBanner.classList.remove('show');
      topDl.style.display = 'none';
      topDlCsv.style.display = 'none';
    }

    const live = s.live || {};
    const total = Number(live.included_count || 0);
    const excluded = Number(live.excluded_count || 0);
    const waCount = Number(live.whatsapp_count || 0);
    const phoneCount = Number(live.phone_count || 0);
    const kecCount = Number(live.kecamatan_count || 0);
    const kelCount = Number(live.kelurahan_count || 0);
    const waPct = total > 0 ? Math.round((waCount / total) * 100) : 0;

    document.getElementById('kpiTotal').textContent = String(total);
    document.getElementById('kpiPhoneCount').textContent = `+${phoneCount}`;
    document.getElementById('kpiTotalBadge').textContent = `${(live.area_series || []).length} AREA`;

    document.getElementById('kpiWaRate').textContent = `${waPct}%`;
    document.getElementById('kpiWaCount').textContent = `+${waCount}`;
    document.getElementById('kpiWaBadge').textContent = `${waCount} WA`;

    document.getElementById('kpiKecCount').textContent = `${kecCount} kec.`;
    document.getElementById('kpiKelCount').textContent = `+${kelCount}`;
    document.getElementById('kpiCityBadge').textContent = (live.city || 'ID').toUpperCase();

    document.getElementById('chartBigTotal').textContent = `${total} usaha`;
    document.getElementById('statIncluded').textContent = String(total);
    document.getElementById('statWa').textContent = String(waCount);
    document.getElementById('statPhone').textContent = String(phoneCount);
    document.getElementById('statExcluded').textContent = String(excluded);
    document.getElementById('navResultCount').textContent = String(total);

    const identifiedTotal = (live.kecamatan_breakdown || [])
      .filter((x) => x.name !== 'Lainnya')
      .reduce((acc, x) => acc + x.count, 0);
    const kecRate = total > 0 ? Math.round((identifiedTotal / total) * 100) : 0;
    document.getElementById('barHeadlineRate').textContent = `${kecRate}%`;
    document.getElementById('barHeadlineSub').textContent = `${kecCount} kec.`;

    renderAreaChart(live.area_series || [], live.current_area || (s.status === 'done' ? 'SELESAI' : ''));
    renderBarChart(live.kecamatan_breakdown || []);

    if (Array.isArray(live.rows)) {
      latestRows = live.rows;
      renderLatestPreview(latestRows);
      if (document.getElementById('view-results').classList.contains('active')) {
        renderResultsTable();
      }
    }

    if (s.logs && s.logs.length !== lastLogLen) {
      const txt = s.logs.length ? s.logs.join('\n') : 'Siap. Pilih kota dan kata kunci, lalu klik "Mulai Pencarian ↗".';
      const compact = document.getElementById('compactLogBox');
      const full = document.getElementById('fullLogBox');
      compact.textContent = txt;
      compact.scrollTop = compact.scrollHeight;
      full.textContent = txt;
      full.scrollTop = full.scrollHeight;
      lastLogLen = s.logs.length;
    }

    if (Date.now() - lastFileRefresh > 6000 || s.status === 'done') {
      lastFileRefresh = Date.now();
      loadFiles();
    }
  } catch (e) {}
}

loadCities();
syncCityLabels();
renderAreaChart([], '');
renderBarChart([]);
loadFiles();
pollStatus();
setInterval(pollStatus, 1300);
