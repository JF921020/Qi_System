// Run from project root: node apps/main/tests/js/acceptance_cases.cjs
// 自動驗收報告中屬於畫面互動、原本沒有單元測試的案例：以簡化的 DOM 載入首頁全部 JS 後操作。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const staticDir = path.join(__dirname, '../../static/main');
const curves = fs.readFileSync(path.join(__dirname, '../fixtures/curves.json'), 'utf8');

// ─── 簡化 DOM ───
const all = [];
function classList(owner) {
    const set = new Set();
    return {
        add: (...c) => c.forEach(x => set.add(x)), remove: (...c) => c.forEach(x => set.delete(x)),
        contains: c => set.has(c),
        toggle: (c, force) => { const on = force === undefined ? !set.has(c) : force; on ? set.add(c) : set.delete(c); return on; },
        _set: set,
    };
}
const canvasContext = new Proxy({}, {
    get: (target, prop) => prop === 'measureText' ? () => ({width: 0}) : (prop in target ? target[prop] : () => {}),
    set: (target, prop, value) => { target[prop] = value; return true; },
});
function makeElement(id, props = {}) {
    const el = {
        id, tagName: 'DIV', value: '', innerHTML: '', innerText: '', textContent: '', title: '', hidden: false,
        disabled: false, style: {}, dataset: {}, options: [], listeners: {}, width: 300, height: 200,
        addEventListener(event, handler) { (this.listeners[event] ||= []).push(handler); },
        dispatch(event, target = {}) { (this.listeners[event] || []).forEach(h => h({target: {value: this.value, ...target}})); },
        focus() {}, reset() {}, click() { this.clicked = true; }, remove() {}, appendChild(child) { this.options.push(child); },
        closest: () => null, querySelector: () => null, querySelectorAll: () => [], getContext: () => canvasContext,
        set length(n) { this.options.length = n; }, get length() { return this.options.length; },
        ...props,
    };
    el.classList = classList(el);
    (props.classes || []).forEach(c => el.classList.add(c));
    all.push(el);
    return el;
}
const elements = new Map();
const byId = id => {
    if (!elements.has(id)) elements.set(id, makeElement(id));
    return elements.get(id);
};
const put = (id, props) => { elements.set(id, makeElement(id, props)); return elements.get(id); };
const option = (value, dataset = {}) => ({value, dataset, innerText: value});
const readyCallbacks = [];
const csrf = makeElement('csrf', {value: 'token'});
const document = {
    getElementById: byId,
    querySelectorAll: selector => selector.startsWith('.') && !selector.includes(' ')
        ? all.filter(el => el.classList.contains(selector.slice(1))) : [],
    querySelector: selector => selector === 'input[name="csrfmiddlewaretoken"]' ? csrf
        : selector.startsWith('.') && !selector.includes(' ') ? all.find(el => el.classList.contains(selector.slice(1))) || null : null,
    createElement: tag => makeElement(null, {tagName: tag.toUpperCase()}),
    body: makeElement('body'),
    addEventListener: (event, callback) => { if (event === 'DOMContentLoaded') readyCallbacks.push(callback); },
};

// ─── 首頁資料與元素（對應 index.html 與各分頁模板） ───
const history = [
    {id: 1, model: 'ACP212', rxKey: 'custom', chKey: 'custom', rxName: 'BQ51013-5V', coilType: 'dual copper wire',
     shield: 'NCS（奈米晶）', size: '31.0×43.0mm', images: ['/history/images/11', '/history/images/12'], imageIds: [11, 12],
     files: [{id: 21, name: '規格書.pdf', url: '/history/images/21', size: 2048}], measuredBy: 'P1', measuredByName: 'alice',
     capacity: 400, voltage: 3.7, crate: 1, currentA: 0.4, powerW: 1.48},
    {id: 2, model: 'BHC2504', rxKey: 'custom', chKey: 'custom', rxName: 'MP2733-5V', coilType: 'Multi-strand Litz wire',
     shield: 'NCS（奈米晶）', size: '16.0×29.0mm', images: [], imageIds: [], files: [], measuredBy: 'P1', measuredByName: 'alice',
     capacity: 300, voltage: 3.85, crate: 1, currentA: 0.3, powerW: 1.155},
];
put('qi-curves', {textContent: curves});
put('qi-history', {textContent: JSON.stringify(history)});
put('qi-coil-presets', {textContent: JSON.stringify({ACP925: {coilR: 12.8, kVal: 0.75}})});
put('view-history', {dataset: {canManage: '1', userId: 'P1', userName: 'alice',
    apiUrl: '/history/api/records/', exportUrl: '/history/export/'}, classes: ['view-content']});
for (const view of ['calc', 'layout', 'advisor']) put('view-' + view, {classes: ['view-content']});
byId('view-calc').classList.add('active');
for (const tab of ['calc', 'layout', 'qi2', 'history', 'advisor']) put('tab-' + tab, {classes: ['tab-btn', 'nav-item']});
byId('tab-calc').classList.add('active');
put('coilModel', {tagName: 'SELECT', value: 'ACP925',
    options: [option('ACP925', {coilX: '41.4', coilY: '29.4', coilT: '0.6', rxL: '17.0'})]});
for (const id of ['rxIcSelect', 'chargerIcSelect']) put(id, {tagName: 'SELECT', value: 'custom', options: [option('custom')]});
for (const id of ['hist_rx_ic', 'hist_charger_ic']) put(id, {tagName: 'SELECT', options: [option('')]});
for (const id of ['filterCoilType', 'filterShield', 'filterRxIc', 'filterSize']) put(id, {tagName: 'SELECT', options: [option('')]});
put('histCardView', {style: {display: 'none'}});
put('histTableView', {style: {display: 'block'}});

const fetchCalls = [];
const ctx = vm.createContext({
    document, window: {addEventListener() {}}, console, URLSearchParams, FormData: class { set(k, v) { this[k] = v; } },
    URL: {createObjectURL: () => 'blob:x', revokeObjectURL() {}}, Blob,
    sessionStorage: {getItem: () => null, setItem() {}}, setTimeout: fn => { fn(); return 0; }, clearTimeout() {},
    fetch: async (url, init) => { fetchCalls.push({url, init}); return {ok: true, headers: {get: () => 'attachment; filename="歷史數據.xlsx"'}, blob: async () => ({})}; },
    requestAnimationFrame: fn => fn(), alert() {}, confirm: () => true,
});
const modules = ['core', 'layout', 'calculation', 'coil-model', 'events', 'history-data', 'history',
    'history-record', 'advisor', 'digitizer', 'app'];
const flush = () => new Promise(resolve => setImmediate(resolve));
const run = code => vm.runInContext(code, ctx);

(async () => {
    // TC-01-01：首頁全部模組載入並完成初始化，不拋出錯誤
    for (const name of modules) {
        vm.runInContext(fs.readFileSync(path.join(staticDir, `qi-tool-${name}.js`), 'utf8'), ctx, {filename: `qi-tool-${name}.js`});
    }
    assert.equal(readyCallbacks.length, 2, 'digitizer 與 app 的初始化都已註冊');
    readyCallbacks.forEach(callback => callback());
    await flush();
    assert.equal(byId('calcStatus').textContent, '', 'TC-01-01 初始計算沒有錯誤訊息');
    assert.ok(ctx.window._advisorSnapshot, 'TC-01-01 初始計算完成');

    // TC-01-02：五個分頁皆可切換；相容Qi2定位沿用空間架構畫面；歷史數據／智慧反推收合參數欄
    for (const [tab, view] of [['layout', 'layout'], ['qi2', 'layout'], ['history', 'history'], ['advisor', 'advisor'], ['calc', 'calc']]) {
        run(`switchDisplayTab('${tab}')`);
        const activeTabs = all.filter(el => el.classList.contains('tab-btn') && el.classList.contains('active')).map(el => el.id);
        const activeViews = all.filter(el => el.classList.contains('view-content') && el.classList.contains('active')).map(el => el.id);
        assert.deepEqual(activeTabs, ['tab-' + tab], `TC-01-02 ${tab} 分頁按鈕為作用中`);
        assert.deepEqual(activeViews, ['view-' + view], `TC-01-02 ${tab} 顯示 view-${view}`);
    }

    // TC-02-12：按「立即計算」(triggerCalc) 完成計算且無錯誤訊息
    ctx.window._advisorSnapshot = null;
    run('triggerCalc()');
    assert.equal(byId('calcStatus').textContent, '', 'TC-02-12 沒有錯誤訊息');
    assert.ok(ctx.window._advisorSnapshot, 'TC-02-12 已產生計算結果');
    assert.match(byId('sysBadgeLarge').innerText, /^\d+\.\d%$/, 'TC-02-12 橫幅顯示系統總效率');

    // TC-02-08：修改長、寬、厚度、電感任一項會即時重算
    for (const [field, value] of [['coilX', '42.5'], ['coilY', '30.5'], ['coilT', '0.65'], ['rxL', '18.5']]) {
        ctx.window._advisorSnapshot = null;
        byId(field).value = value;
        byId(field).dispatch('input');
        assert.equal(run(`state.${field}`), Number(value), `TC-02-08 ${field} 寫入計算狀態`);
        assert.ok(ctx.window._advisorSnapshot, `TC-02-08 修改 ${field} 後重新計算`);
        assert.equal(ctx.window._advisorSnapshot[field], Number(value), `TC-02-08 計算使用新的 ${field}`);
    }
    const qBefore = ctx.window._advisorSnapshot.Qrx;
    byId('rxL').value = '20';
    byId('rxL').dispatch('input');
    assert.notEqual(ctx.window._advisorSnapshot.Qrx, qBefore, 'TC-02-08 電感改變會改變計算結果');

    // TC-02-10：IC 效率旁顯示查表依據
    run(`curveCatalog.rx.acc_curve = {axis: 'current', data: [[0.1, 80], [0.5, 90], [1, 95]]};
         state.rxIcSelect = 'acc_curve'; state.batCapacity = 400; state.batMaxC = 1; triggerCalc();`);
    assert.equal(byId('rxTip').textContent, '依 0.40A 查表', 'TC-02-10 曲線查表顯示依據');
    run(`state.rxIcSelect = 'custom'; triggerCalc();`);
    assert.equal(byId('rxTip').textContent, '自訂效率', 'TC-02-10 自訂效率顯示來源');

    // TC-04-01：表格／卡片檢視切換
    run(`switchHistView('card')`);
    assert.equal(byId('histCardView').style.display, 'block', 'TC-04-01 卡片檢視顯示');
    assert.equal(byId('histTableView').style.display, 'none', 'TC-04-01 表格檢視隱藏');
    assert.ok(byId('histViewCardBtn').classList.contains('active') && !byId('histViewTableBtn').classList.contains('active'));
    assert.match(byId('histCardView').innerHTML, /ACP212/, 'TC-04-01 卡片列出機型');
    run(`switchHistView('table')`);
    assert.equal(byId('histTableView').style.display, 'block', 'TC-04-01 切回表格檢視');
    assert.equal(byId('histCardView').style.display, 'none');

    // TC-04-02：篩選選項、依條件篩選、清除篩選
    run('populateHistFilterOptions()');
    const values = id => byId(id).options.map(o => o.value);
    assert.deepEqual(values('filterCoilType'), ['', 'Multi-strand Litz wire', 'dual copper wire'], 'TC-04-02 「全部」加上各線圈 TYPE');
    assert.deepEqual(values('filterRxIc'), ['', 'BQ51013', 'MP2733'], 'TC-04-02 Rx IC 依型號（去掉電壓）');
    assert.deepEqual(values('filterShield'), ['', 'NCS（奈米晶）']);
    assert.equal(byId('filterSize').options.length, 3);
    byId('filterCoilType').value = 'dual copper wire';
    run('applyHistFilters()');
    assert.equal(byId('histFilterCount').innerText, '符合條件：1 / 2 筆', 'TC-04-02 顯示符合筆數');
    assert.match(byId('histTableBody').innerHTML, /ACP212/);
    assert.doesNotMatch(byId('histTableBody').innerHTML, /BHC2504/, 'TC-04-02 篩掉不符合的機型');
    byId('filterRxIc').value = 'MP2733';
    run('applyHistFilters()');
    assert.equal(byId('histFilterCount').innerText, '符合條件：0 / 2 筆');
    assert.match(byId('histTableBody').innerHTML, /沒有符合篩選條件的機型/);
    run('resetHistFilters()');
    assert.equal(byId('filterCoilType').value, '');
    assert.equal(byId('filterRxIc').value, '');
    assert.equal(byId('histFilterCount').innerText, '符合條件：2 / 2 筆', 'TC-04-02 清除篩選還原全部');

    // TC-04-03：表格列依分組欄位輸出（機型、IC、電池／充電、線圈、量測人員）
    const firstRow = byId('histTableBody').innerHTML.split('</tr>')[0];
    assert.match(firstRow, /ACP212/);
    assert.match(firstRow, /alice/, 'TC-04-03 量測人員名稱');
    assert.match(firstRow, /P1/, 'TC-04-03 量測人員 ID');

    // TC-04-04：匯出 Excel 會下載檔案並顯示匯出筆數；沒有資料時顯示訊息
    fetchCalls.length = 0;
    await run('exportHistory()');
    assert.equal(fetchCalls.length, 1);
    assert.equal(fetchCalls[0].url, '/history/export/');
    assert.equal(JSON.parse(fetchCalls[0].init.body.rows).length, 2);
    assert.equal(byId('histNotice').textContent, '已匯出 2 筆機型。', 'TC-04-04 顯示匯出筆數');
    assert.equal(byId('histNotice').hidden, false);
    byId('filterRxIc').value = 'none';
    await run('exportHistory()');
    assert.equal(fetchCalls.length, 1, 'TC-04-04 沒有資料時不送出');
    assert.equal(byId('histNotice').textContent, '沒有符合篩選條件的機型可匯出。', 'TC-04-04 無資料訊息');
    byId('filterRxIc').value = '';

    // TC-04-11：「紀錄到歷史數據」以目前計算預填電池、線圈與 IC，量測人員為目前登入者
    run(`state.batCapacity = 450; state.batVoltage = 3.85; state.batMaxC = 1; state.rxL = 17;`);
    run('openHistoryRecord()');
    assert.equal(byId('histModal').style.display, 'flex', 'TC-04-11 開啟紀錄視窗');
    assert.equal(byId('hist_capacity_mah').value, '450');
    assert.equal(byId('hist_voltage_v').value, '3.85');
    assert.equal(byId('hist_c_rate').value, '1');
    assert.equal(byId('hist_ls_uh').value, '17');
    assert.match(byId('hist_coil_eff_pct').value, /^\d+(\.\d+)?$/, 'TC-04-11 預填線圈效率');
    assert.equal(byId('hist_size').value, '42.5×30.5mm', 'TC-04-11 預填線圈尺寸');
    assert.equal(byId('hist_rx_ic').value, '', 'TC-04-11 自訂效率時 IC 為未關聯');
    assert.equal(byId('histMeasurer').textContent, 'alice（ID：P1）', 'TC-04-11 量測人員為目前登入者');

    // TC-04-15：卡片檢視可放大線圈圖片並切換；文件只提供下載
    run('openCoilLightbox(1, 0)');
    assert.equal(byId('coilLightboxOverlay').style.display, 'flex', 'TC-04-15 開啟放大檢視');
    assert.equal(byId('coilLightboxImg').src, '/history/images/11');
    assert.equal(byId('coilLightboxCounter').innerText, '1 / 2');
    run('navCoilLightbox(1)');
    assert.equal(byId('coilLightboxImg').src, '/history/images/12', 'TC-04-15 切換下一張');
    run('closeCoilLightbox()');
    assert.equal(byId('coilLightboxOverlay').style.display, 'none');
    run('openCoilLightbox(2, 0)');
    assert.equal(byId('coilLightboxOverlay').style.display, 'none', 'TC-04-15 沒有圖片時不開啟');
    const links = run('coilFileLinks(HISTORY_DB[0])');
    assert.match(links, /download="規格書\.pdf"/, 'TC-04-15 文件以下載連結提供');
    assert.match(links, /href="\/history\/images\/21"/);

    console.log('PASS: acceptance cases TC-01-01, 01-02, 02-08, 02-10, 02-12, 04-01～04-04, 04-11, 04-15');
})().catch(error => { console.error(error); process.exit(1); });
