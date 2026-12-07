// 歷史數據由管理者輸入，插入 innerHTML 前一律跳脫。
function escHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}
function numOrDash(value, suffix) { return value === null || value === undefined ? '—' : `${value}${suffix || ''}`; }
function histCell(value, cls) {
    const empty = value === null || value === undefined || value === '';
    return `<td class="${cls || ''}${empty ? ' empty' : ''}">${empty ? '—' : escHtml(value)}</td>`;
}

function getCoilImgs(item) { return item?.images || []; }
function getCoilFiles(item) { return item?.files || []; }
function formatFileSize(bytes) {
    if (bytes >= 1024 * 1024) return (bytes / 1024 / 1024).toFixed(1) + ' MB';
    return Math.max(1, Math.round(bytes / 1024)) + ' KB';
}
function fileIcon(name) {
    const ext = String(name).split('.').pop().toLowerCase();
    return ext === 'pdf' ? '📕' : ext.startsWith('doc') ? '📘' : ext.startsWith('xls') ? '📗' : ext.startsWith('ppt') ? '📙' : '📄';
}
// PDF／Word 等文件不提供預覽，只提供下載（伺服器回應 Content-Disposition: attachment）。
function coilFileLinks(item) {
    const files = getCoilFiles(item);
    if (files.length === 0) return '';
    return `<div class="hcoil-files">${files.map(f => `
        <a class="hcoil-file" href="${escHtml(f.url)}" download="${escHtml(f.name)}" title="下載 ${escHtml(f.name)}">
            <span class="hcoil-file-icon" aria-hidden="true">${fileIcon(f.name)}</span>
            <span class="hcoil-file-name">${escHtml(f.name)}</span>
            <span class="hcoil-file-size">${formatFileSize(f.size)}</span>
            <span class="hcoil-file-dl">⬇ 下載</span>
        </a>`).join('')}</div>`;
}

function renderCoilGallery(item) {
    const gal = document.getElementById('hcoilGallery_' + item.id);
    if (!gal) return;
    const imgs = getCoilImgs(item);
    const files = coilFileLinks(item);
    if (imgs.length === 0) {
        gal.innerHTML = files || `<div class="hcoil-thumbwrap"><img class="hcoil-thumb" src="${COIL_PLACEHOLDER_SVG}" alt="尚未上傳"></div>`;
        return;
    }
    gal.innerHTML = imgs.map((src, i) => `
        <div class="hcoil-thumbwrap">
            <img class="hcoil-thumb" loading="lazy" src="${escHtml(src)}" onclick="openCoilLightbox(${item.id}, ${i})" alt="${escHtml(item.model)} Coil圖面 ${i + 1}">
        </div>`).join('') + files;
}

let coilLightboxState = { model: null, imgs: [], idx: 0 };

function openCoilLightbox(id, idx) {
    const item = HISTORY_DB.find(h => h.id === id);
    const imgs = getCoilImgs(item);
    if (imgs.length === 0) return;
    coilLightboxState = { model: item.model, imgs, idx: idx || 0 };
    renderLightboxImg();
    document.getElementById('coilLightboxOverlay').style.display = 'flex';
}
function renderLightboxImg() {
    const s = coilLightboxState;
    document.getElementById('coilLightboxImg').src = s.imgs[s.idx];
    document.getElementById('coilLightboxTitle').innerText = s.model + ' — Coil圖面';
    document.getElementById('coilLightboxCounter').innerText = s.imgs.length > 1 ? `${s.idx + 1} / ${s.imgs.length}` : '';
}
function navCoilLightbox(dir) {
    const s = coilLightboxState;
    if (s.imgs.length <= 1) return;
    s.idx = (s.idx + dir + s.imgs.length) % s.imgs.length;
    renderLightboxImg();
}
function closeCoilLightbox() { document.getElementById('coilLightboxOverlay').style.display = 'none'; }

function getHistRxEff(item) {
    const rxCurve = RX_EFF_CURVES[item.rxKey];
    if (rxCurve) {
        const qX = rxCurve.axis === 'power' ? item.powerW : item.currentA;
        return interpEff(rxCurve.data, qX);
    }
    return RX_EFF_FIXED[item.rxKey] ?? null;
}

function getHistChEff(item) {
    const chCurve = CHARGER_EFF_CURVES[item.chKey];
    if (chCurve) {
        const qX = chCurve.axis === 'power' ? item.powerW : item.currentA;
        return interpEff(chCurve.data, qX);
    }
    return CHARGER_EFF_FIXED[item.chKey] ?? null;
}

function renderHistTable(list) {
    const tbody = document.getElementById('histTableBody');
    if (!tbody) return;
    const arr = list || HISTORY_DB;
    if (arr.length === 0) {
        tbody.innerHTML = `<tr><td colspan="19" class="hist-empty">${HISTORY_DB.length ? '沒有符合篩選條件的機型。' : (HIST_CAN_MANAGE ? '尚無歷史數據，計算後可按左側「💾 紀錄到歷史數據」新增。' : '歷史數據只有量測者本人可以檢視，請先登入。')}</td></tr>`;
    } else tbody.innerHTML = arr.map(item => {
        const eff = getHistRxEff(item), chEff = getHistChEff(item);
        return `
        <tr>
            <th scope="row" class="hist-model">${escHtml(item.model)}</th>
            ${histCell(item.rxName)}${histCell(item.chName)}
            ${histCell(eff === null ? null : formatEfficiency(eff), 'num hist-eff')}
            ${histCell(chEff === null ? null : formatEfficiency(chEff), 'num hist-eff')}
            ${histCell(item.capacity, 'num group-start')}${histCell(item.voltage, 'num')}${histCell(item.crate, 'num')}
            ${histCell(+item.currentA.toFixed(3), 'num')}${histCell(item.chargeTime)}
            ${histCell(item.coilType, 'group-start')}${histCell(item.shield)}${histCell(item.size)}
            ${histCell(item.ls, 'num')}${histCell(item.q, 'num')}${histCell(item.dcr, 'num')}
            ${histCell(item.coilEff == null ? null : formatEfficiency(item.coilEff), 'num hist-eff')}
            ${histCell(item.measuredByName, 'group-start')}${histCell(item.measuredBy, 'hist-measurer')}
        </tr>`;
    }).join('');
    if (!list) { const c = document.getElementById('histFilterCount'); if (c) c.innerText = ''; }
}

function populateHistFilterOptions() {
    const coilTypes = [...new Set(HISTORY_DB.map(h => h.coilType).filter(Boolean))].sort();
    const shields = [...new Set(HISTORY_DB.map(h => h.shield).filter(Boolean))].sort();
    const sizes = [...new Set(HISTORY_DB.map(h => h.size).filter(Boolean))].sort();

    // 可重複呼叫：保留「全部」與目前選擇，紀錄或刪除機型後重建選項。
    const fillSelect = (id, values) => {
        const sel = document.getElementById(id);
        if (!sel) return;
        const current = sel.value;
        sel.length = 1;
        values.forEach(v => {
            const opt = document.createElement('option');
            opt.value = v; opt.innerText = v;
            sel.appendChild(opt);
        });
        sel.value = values.includes(current) ? current : '';
    };
    fillSelect('filterCoilType', coilTypes);
    fillSelect('filterShield', shields);
    fillSelect('filterSize', sizes);
    const rxNames = [...new Set(HISTORY_DB.map(h => getRxBaseName(h.rxName)).filter(Boolean))].sort();
    fillSelect('filterRxIc', rxNames);
}

function getRxBaseName(name) {
    if (!name) return name;
    return name.split('-')[0];
}

function getHistFiltered() {
    const value = id => document.getElementById(id)?.value || '';
    const coilType = value('filterCoilType'), shield = value('filterShield');
    const rxIc = value('filterRxIc'), size = value('filterSize');
    return HISTORY_DB.filter(item => {
        if (coilType && item.coilType !== coilType) return false;
        if (shield && item.shield !== shield) return false;
        if (size && item.size !== size) return false;
        if (rxIc && getRxBaseName(item.rxName) !== rxIc) return false;
        return true;
    });
}

function applyHistFilters() {
    const filtered = getHistFiltered();

    const countEl = document.getElementById('histFilterCount');
    if (countEl) countEl.innerText = `符合條件：${filtered.length} / ${HISTORY_DB.length} 筆`;

    renderHistTable(filtered);
    if (document.getElementById('histCardView').style.display !== 'none') renderHistCards(filtered);
}

function resetHistFilters() {
    ['filterCoilType', 'filterShield', 'filterSize', 'filterRxIc'].forEach(id => { document.getElementById(id).value = ''; });
    applyHistFilters();
}

function switchHistView(mode) {
    document.getElementById('histViewTableBtn').classList.toggle('active', mode === 'table');
    document.getElementById('histViewCardBtn').classList.toggle('active', mode === 'card');
    document.getElementById('histTableView').style.display = mode === 'table' ? 'block' : 'none';
    document.getElementById('histCardView').style.display = mode === 'card' ? 'block' : 'none';
    if (mode === 'card') applyHistFilters();
}

function fieldOrDash(val, suffix) { return (val === null || val === undefined || val === '') ? '<span class="hfield-value empty">— 待補</span>' : `<span class="hfield-value">${escHtml(val)}${suffix || ''}</span>`; }

function renderHistCards(list) {
    const box = document.getElementById('histCardView');
    const arr = list || HISTORY_DB;
    box.innerHTML = arr.map(item => {
        const rxCurve = RX_EFF_CURVES[item.rxKey];
        const chCurve = CHARGER_EFF_CURVES[item.chKey];

        let rxEffVal = '—', rxEffNote = item.rxKey ? '設定不存在或已刪除' : '未關聯 IC 設定', rxEffColor = '#b45309';
        if (rxCurve) {
            const qX = rxCurve.axis === 'power' ? item.powerW : item.currentA;
            rxEffVal = formatEfficiency(interpEff(rxCurve.data, qX)) + ' %';
            rxEffNote = `依資料庫曲線查表 (${rxCurve.axis === 'power' ? qX.toFixed(2) + 'W' : qX.toFixed(2) + 'A'})`;
            rxEffColor = '#15803d';
        } else if (RX_EFF_FIXED[item.rxKey] !== undefined) {
            rxEffVal = formatEfficiency(RX_EFF_FIXED[item.rxKey]) + ' %';
            rxEffNote = '資料庫自訂固定效率';
        }

        let chEffVal = '—', chEffNote = item.chKey ? '設定不存在或已刪除' : '未關聯 IC 設定', chEffColor = '#b45309';
        if (chCurve) {
            const qX = chCurve.axis === 'power' ? item.powerW : item.currentA;
            chEffVal = formatEfficiency(interpEff(chCurve.data, qX)) + ' %';
            chEffNote = `依資料庫曲線查表 (${qX.toFixed(2)}${chCurve.axis === 'power' ? 'W' : 'A'})`;
            chEffColor = '#15803d';
        } else if (CHARGER_EFF_FIXED[item.chKey] !== undefined) {
            chEffVal = formatEfficiency(CHARGER_EFF_FIXED[item.chKey]) + ' %';
            chEffNote = '資料庫自訂固定效率';
        }

        return `
        <div class="hcard">
            <div class="hcard-header">
                <div class="hcard-header-title">${escHtml(item.model)}</div>
            </div>
            <div class="hcard-quad">
                <div class="hquad hquad-1">
                    <div class="hquad-title">⚡ 電氣參數</div>
                    <div class="hfield"><div class="hfield-label">Rx IC 型號</div>${fieldOrDash(item.rxName)}</div>
                    <div class="hfield"><div class="hfield-label">Charger IC 型號</div>${fieldOrDash(item.chName)}</div>
                    <div class="hfield"><div class="hfield-label">電池</div><div class="hfield-value">${item.capacity}mAh / ${item.voltage}V / ${item.crate}C</div></div>
                </div>
                <div class="hquad hquad-2">
                    <div class="hquad-title">🎯 RX IC 效率查表</div>
                    <div class="hfield"><div class="hfield-label">IC 型號</div>${fieldOrDash(item.rxName)}</div>
                    <div class="hcurve-box"><div class="hcv-label">查表依據</div><div class="hcv-val">${rxCurve && rxCurve.axis === 'current' ? item.currentA.toFixed(2) + ' A' : item.powerW.toFixed(2) + ' W'}</div></div>
                    <div class="hcurve-box" style="margin-top:6px;"><div class="hcv-label">${rxEffNote}</div><div class="hcv-val" style="color:${rxEffColor};">${rxEffVal}</div></div>
                </div>
                <div class="hquad hquad-3">
                    <div class="hquad-title">⚡ CHARGER IC 效率查表</div>
                    <div class="hfield"><div class="hfield-label">IC 型號</div>${fieldOrDash(item.chName)}</div>
                    <div class="hcurve-box"><div class="hcv-label">查表依據</div><div class="hcv-val">${chCurve?.axis === 'power' ? item.powerW.toFixed(2) + ' W' : item.currentA.toFixed(2) + ' A'}</div></div>
                    <div class="hcurve-box" style="margin-top:6px;"><div class="hcv-label">${chEffNote}</div><div class="hcv-val" style="color:${chEffColor};">${chEffVal}</div></div>
                </div>
                <div class="hquad hquad-4">
                    <div class="hquad-title">🧲COIL 規格</div>
                    <div class="hfield"><div class="hfield-label">隔磁片材質</div>${fieldOrDash(item.shield)}</div>
                    <div class="hfield"><div class="hfield-label">感值 Ls (μH)</div>${fieldOrDash(item.ls)}</div>
                    <div class="hfield"><div class="hfield-label">Q 值 / DCR (mΩ)</div><div class="hfield-value">${item.q ?? '—'} / ${item.dcr ?? '—'}</div></div>
                    <div class="hfield"><div class="hfield-label">線圈效率 (%)</div>${fieldOrDash(item.coilEff == null ? null : formatEfficiency(item.coilEff))}</div>
                    <div class="hfield"><div class="hfield-label">Type（繞線類型）</div>${fieldOrDash(item.coilType)}</div>
                    <div class="hfield"><div class="hfield-label">尺寸 (mm)</div>${fieldOrDash(item.size)}</div>
                </div>
            </div>

            <div class="hcoil-imgrow">
                <div style="width:100%;">
                    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                        <div class="hfield-label">📷 Coil圖面／文件（點縮圖可放大並左右切換；文件僅供下載）${item.imageCount ? `<span class="hist-data-tag confirmed">${item.imageCount} 張</span>` : ''}${getCoilFiles(item).length ? `<span class="hist-data-tag confirmed">${getCoilFiles(item).length} 份文件</span>` : ''}</div>
                        ${canEditHistory(item) ? `<button type="button" class="hist-view-btn" onclick="openHistoryEdit(${item.id})">✎ 編輯資料／圖片</button>` : ''}
                    </div>
                    <div id="hcoilGallery_${item.id}" class="hcoil-gallery"></div>
                </div>
            </div>
            <div class="hsummary-bar">
                <div class="hsummary-item"><div class="hs-label">充電時數要求</div><div class="hs-val">${escHtml(item.chargeTime || '—')}</div></div>
                <div class="hsummary-item"><div class="hs-label">線圈效率</div><div class="hs-val">${item.coilEff == null ? '—' : formatEfficiency(item.coilEff) + '%'}</div></div>
                <div class="hsummary-item"><div class="hs-label">Rx IC效率</div><div class="hs-val" style="color:${rxEffColor === '#15803d' ? '#4ade80' : '#fbbf24'};">${rxEffVal}</div></div>
                <div class="hsummary-item"><div class="hs-label">Charger IC效率</div><div class="hs-val" style="color:${chEffColor === '#15803d' ? '#4ade80' : '#fbbf24'};">${chEffVal}</div></div>
                <div class="hsummary-item"><div class="hs-label">量測人員</div><div class="hs-val">${escHtml(item.measuredByName || '—')}</div></div>
                <div class="hsummary-item"><div class="hs-label">量測人員 ID</div><div class="hs-val hs-measurer-id">${escHtml(item.measuredBy || '—')}</div></div>
            </div>
        </div>`;
    }).join('');

    if (arr.length === 0) box.innerHTML = `<p style="color:#64748b; text-align:center;">${HISTORY_DB.length ? '沒有符合篩選條件的機型。' : (HIST_CAN_MANAGE ? '尚無歷史數據。' : '歷史數據只有量測者本人可以檢視，請先登入。')}</p>`;
    // 卡片HTML注入DOM後，逐一機型填入Coil圖庫縮圖
    arr.forEach(renderCoilGallery);
}


// ─── 匯出 Excel ───
// 匯出目前篩選結果（依畫面順序）。Rx / Charger IC 效率由前端依曲線查表，與畫面顯示相同；其餘數值由伺服器自資料庫讀取。
function histExportFilename(response) {
    const header = response.headers.get('Content-Disposition') || '';
    const encoded = header.match(/filename\*=utf-8''([^;]+)/i);
    if (encoded) { try { return decodeURIComponent(encoded[1]); } catch (e) { /* 使用預設檔名 */ } }
    const plain = header.match(/filename="?([^";]+)"?/i);
    return plain ? plain[1] : '歷史數據.xlsx';
}

async function exportHistory() {
    const url = HIST_VIEW?.dataset?.exportUrl;
    const list = getHistFiltered();
    if (!url) return;
    if (list.length === 0) { showHistNotice(HISTORY_DB.length ? '沒有符合篩選條件的機型可匯出。' : '尚無歷史數據可匯出。', true); return; }
    const rows = list.map(item => {
        const rxEff = getHistRxEff(item), chEff = getHistChEff(item);
        return { id: item.id, rxEff: Number.isFinite(rxEff) ? rxEff : null, chEff: Number.isFinite(chEff) ? chEff : null };
    });
    const btn = document.getElementById('histExportBtn');
    if (btn) { btn.disabled = true; btn.innerText = '⏳ 匯出中…'; }
    try {
        const body = new FormData();
        body.set('rows', JSON.stringify(rows));
        body.set('csrfmiddlewaretoken', histCsrfToken());
        const response = await fetch(url, { method: 'POST', body, credentials: 'same-origin', headers: { 'X-CSRFToken': histCsrfToken() } });
        if (!response.ok) {
            const text = response.headers.get('Content-Type')?.startsWith('text/plain') ? await response.text() : '';
            throw new Error(text || `伺服器回應 ${response.status}`);
        }
        const blob = await response.blob();
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = histExportFilename(response);
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        showHistNotice(`已匯出 ${rows.length} 筆機型。`);
    } catch (error) {
        showHistNotice('匯出失敗：' + error.message, true);
    } finally {
        if (btn) { btn.disabled = false; btn.innerText = '⬇ 匯出 Excel'; }
    }
}
