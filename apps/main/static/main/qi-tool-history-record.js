// ─── 10. 紀錄到歷史數據（僅管理者） ───
// 左側「💾 紀錄到歷史數據」開啟視窗，以目前計算結果預先填入；儲存後直接寫入資料庫，
// 並更新「💾 歷史數據」分頁，不必另開管理頁。歷史卡片的「✎ 編輯資料／圖片」共用同一視窗。
const HIST_API_URL = HIST_VIEW?.dataset?.apiUrl || '';
let histEditingId = null;

// 表單欄位名稱 ↔ 歷史數據列（catalog.record_row）的鍵
const HIST_FIELD_KEYS = {
    model: 'model', rx_ic: 'rxKey', charger_ic: 'chKey',
    capacity_mah: 'capacity', voltage_v: 'voltage', c_rate: 'crate', charge_time: 'chargeTime',
    shield: 'shield', ls_uh: 'ls', q_value: 'q', dcr_mohm: 'dcr', coil_eff_pct: 'coilEff',
    coil_type: 'coilType', size: 'size',
};

function histInput(name) { return document.getElementById('hist_' + name); }

function setHistInput(name, value) {
    const input = histInput(name);
    if (!input) return;
    const text = value === null || value === undefined ? '' : String(value);
    // 下拉選單只接受存在的選項（例如「自訂效率」不是資料庫 IC，維持未關聯）。
    if (input.tagName === 'SELECT' && !Array.from(input.options).some(option => option.value === text)) {
        input.value = '';
        return;
    }
    input.value = text;
}

function clearHistErrors(message) {
    document.querySelectorAll('#histForm .hist-field-error').forEach(el => { el.hidden = true; el.textContent = ''; });
    document.querySelectorAll('#histForm .hist-form-field.invalid').forEach(el => el.classList.remove('invalid'));
    const box = document.getElementById('histFormMessage');
    box.hidden = !message;
    box.textContent = message || '';
}

function showHistErrors(data) {
    clearHistErrors(data.message || '儲存失敗，請稍後再試。');
    let first = null;
    Object.entries(data.errors || {}).forEach(([field, messages]) => {
        const el = document.querySelector(`#histForm [data-error-for="${field}"]`);
        if (!el) return;
        el.textContent = messages.join(' ');
        el.hidden = false;
        el.closest('.hist-form-field')?.classList.add('invalid');
        first = first || histInput(field);
    });
    first?.focus();
}

function showHistNotice(message, isError) {
    const notice = document.getElementById('histNotice');
    if (!notice) return;
    notice.textContent = message;
    notice.classList.toggle('error', Boolean(isError));
    notice.hidden = false;
}

function setHistMeasurer(name, id) {
    const el = document.getElementById('histMeasurer');
    if (!el) return;
    el.textContent = name ? `${name}${id ? '（ID：' + id + '）' : ''}` : '—（舊資料未記錄量測人員）';
}

function openHistoryModal(title, hint) {
    document.getElementById('histModalTitle').textContent = title;
    document.getElementById('histModalHint').textContent = hint;
    document.getElementById('histModal').style.display = 'flex';
}

function closeHistoryModal() {
    const modal = document.getElementById('histModal');
    if (modal) modal.style.display = 'none';
}

function resetHistoryForm() {
    document.getElementById('histForm').reset();
    clearHistErrors('');
    document.getElementById('histSaveBtn').disabled = false;
}

function openHistoryRecord() {
    if (!HIST_API_URL) return;
    triggerCalc();
    resetHistoryForm();
    histEditingId = null;
    setHistMeasurer(HIST_USER_NAME, HIST_USER_ID);
    document.getElementById('histDeleteBtn').hidden = true;
    document.getElementById('histExistingImages').hidden = true;
    const snapshot = lastHistorySnapshot;
    // 只帶入有值的項目；計算頁沒有的值（例如 C-rate 為 0）保留表單預設，交給使用者填寫。
    if (snapshot) Object.entries(snapshot).forEach(([name, value]) => {
        if (value !== null && value !== '') setHistInput(name, value);
    });
    setHistInput('rx_ic', state.rxIcSelect);
    setHistInput('charger_ic', state.chargerIcSelect);
    openHistoryModal('💾 紀錄到歷史數據', snapshot
        ? '已帶入效能計算頁目前的電池、線圈規格、線圈效率與 IC，填入機型名稱後即可儲存，其他欄位可再修改。'
        : '目前計算失敗，無法帶入數值；請先修正參數，或直接手動填寫。');
    histInput('model')?.focus();
}

function renderHistExistingImages(item) {
    const wrap = document.getElementById('histExistingImages');
    const list = document.getElementById('histExistingImageList');
    const ids = item.imageIds || [];
    const files = item.files || [];
    wrap.hidden = ids.length === 0 && files.length === 0;
    list.innerHTML = ids.map((id, i) => `
        <figure>
            <img src="${escHtml(item.images[i])}" alt="${escHtml(item.model)} 線圈圖片 ${i + 1}" loading="lazy">
            <button type="button" class="dig-btn danger-btn" onclick="deleteHistoryImage(${id})">刪除</button>
        </figure>`).join('') + files.map(f => `
        <figure class="hist-existing-file">
            <a href="${escHtml(f.url)}" download="${escHtml(f.name)}" title="下載 ${escHtml(f.name)}">
                <span class="hcoil-file-icon" aria-hidden="true">${fileIcon(f.name)}</span>
                <span class="hcoil-file-name">${escHtml(f.name)}</span>
                <span class="hcoil-file-size">${formatFileSize(f.size)}</span>
            </a>
            <button type="button" class="dig-btn danger-btn" onclick="deleteHistoryImage(${f.id}, true)">刪除</button>
        </figure>`).join('');
}

function openHistoryEdit(id) {
    const item = HISTORY_DB.find(h => h.id === id);
    if (!item || !HIST_API_URL || !canEditHistory(item)) return;
    resetHistoryForm();
    histEditingId = id;
    setHistMeasurer(item.measuredByName, item.measuredBy);
    Object.entries(HIST_FIELD_KEYS).forEach(([name, key]) => setHistInput(name, item[key]));
    document.getElementById('histDeleteBtn').hidden = false;
    renderHistExistingImages(item);
    openHistoryModal(`✎ 編輯 ${item.model}`, '修改後按「儲存」立即更新資料庫；新選的圖片／文件會加在既有檔案之後。');
}

function histCsrfToken() {
    return document.querySelector('input[name="csrfmiddlewaretoken"]')?.value || '';
}

async function postHistory(url, body) {
    const form = body || new FormData();
    form.set('csrfmiddlewaretoken', histCsrfToken());
    const response = await fetch(url, { method: 'POST', body: form, credentials: 'same-origin',
        headers: { 'X-CSRFToken': histCsrfToken(), 'Accept': 'application/json' } });
    let data = {};
    try { data = await response.json(); }
    catch { data = { message: `伺服器回應異常（HTTP ${response.status}），未確認是否已儲存，請重新整理頁面確認。` }; }
    return { ok: response.ok, data };
}

function upsertHistoryRow(row) {
    const index = HISTORY_DB.findIndex(h => h.id === row.id);
    if (index >= 0) HISTORY_DB[index] = row; else HISTORY_DB.push(row);
    HISTORY_DB.sort((a, b) => a.model.localeCompare(b.model));
    refreshHistoryView();
}

function refreshHistoryView() {
    populateHistFilterOptions();
    applyHistFilters();  // 依目前篩選重繪表格；卡片檢視開啟時一併重繪
}

async function submitHistoryRecord(event) {
    event.preventDefault();
    const saveBtn = document.getElementById('histSaveBtn');
    saveBtn.disabled = true;
    clearHistErrors('');
    const url = histEditingId ? `${HIST_API_URL}${histEditingId}/` : HIST_API_URL;
    try {
        const { ok, data } = await postHistory(url, new FormData(document.getElementById('histForm')));
        if (!ok) { showHistErrors(data); return; }
        upsertHistoryRow(data.record);
        closeHistoryModal();
        switchDisplayTab('history');
        const images = data.added_images ? `，新增 ${data.added_images} 個圖片／文件` : '';
        showHistNotice(`${data.created ? '已紀錄' : '已更新'} ${data.record.model}${images}。`);
    } catch (error) {
        showHistErrors({ message: '無法連線到伺服器，未儲存：' + error.message });
    } finally {
        saveBtn.disabled = false;
    }
}

async function deleteHistoryRecord() {
    const item = HISTORY_DB.find(h => h.id === histEditingId);
    if (!item || !window.confirm(`確定刪除「${item.model}」及其線圈圖片與文件？此動作無法復原。`)) return;
    const { ok, data } = await postHistory(`${HIST_API_URL}${item.id}/delete/`);
    if (!ok) { showHistErrors(data); return; }
    HISTORY_DB.splice(HISTORY_DB.findIndex(h => h.id === item.id), 1);
    refreshHistoryView();
    closeHistoryModal();
    showHistNotice(`已刪除 ${item.model} 及其線圈圖片與文件。`);
}

async function deleteHistoryImage(imageId, isFile) {
    if (!histEditingId || !window.confirm(isFile ? '確定刪除這份文件？' : '確定刪除這張線圈圖片？')) return;
    const { ok, data } = await postHistory(`${HIST_API_URL}${histEditingId}/images/${imageId}/delete/`);
    if (!ok) { showHistErrors(data); return; }
    upsertHistoryRow(data.record);
    renderHistExistingImages(data.record);
}
