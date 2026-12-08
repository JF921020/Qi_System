// Run from project root: node apps/main/tests/js/coil_model_flow.cjs
// 線圈型號選單與「系統總效率 = 線圈(模型) × Rx IC × Charger IC」（驗收 TC-02-07、TC-02-09）。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const staticDir = path.join(__dirname, '../../static/main');

const elements = new Map();
const option = (value, x, y, t, l) => ({value, dataset: {coilX: x, coilY: y, coilT: t, rxL: l}});
elements.set('coilModel', {value: 'ACP925', options: [
    option('ACP925', '41.4', '29.4', '0.6', '17.0'),
    option('ACP367', '28.2', '24.35', '', '15.5'),
]});
elements.set('effBadgeLarge', {style: {}, dataset: {modelUrl: '/prediction/api/coil-efficiency/'}});
elements.set('qi-coil-presets', {textContent: JSON.stringify({
    ACP925: {coilR: 12.8, kVal: 0.75, freq: 100, qTx: 21.35},
    ACP367: {coilR: 3.85, kVal: 0.75, ncT: 0.2, gapInput: 2, freq: 100, qTx: 21.35},
})});
elements.set('qi-curves', {textContent: '{"rx":{},"charger":{},"rxFixed":{},"chargerFixed":{}}'});
const requests = [];
let predicted = 84.6;
const ctx = vm.createContext({
    document: {
        getElementById: id => {
            if (!elements.has(id)) elements.set(id, {style: {}, classList: {contains: () => false}});
            return elements.get(id);
        },
        querySelector: () => null,
    },
    window: {},
    URLSearchParams,
    setTimeout: fn => { fn(); return 0; },
    clearTimeout: () => {},
    fetch: async url => {
        requests.push(new URL(url, 'http://test').searchParams);
        return {ok: true, status: 200, json: async () => ({
            status: 'success', coil_model: requests.at(-1).get('coil_model'), selection: {ignored_inputs: []},
            coil_predicted_efficiency_pct: predicted, coil_physics_efficiency_pct: 80, coil_correction_pp: predicted - 80,
            outside_ranges: [],
        })};
    },
});
for (const name of ['core', 'calculation', 'coil-model']) {
    vm.runInContext(fs.readFileSync(path.join(staticDir, `qi-tool-${name}.js`), 'utf8'), ctx, {filename: `qi-tool-${name}.js`});
}
ctx.drawLayoutCanvases = () => {};
ctx.renderDiagAdvice = () => {};
const flush = () => new Promise(resolve => setImmediate(resolve));

(async () => {
    // 預設型號 ACP925：載入時帶入名目值
    vm.runInContext('initCoilModelSelection();', ctx);
    assert.equal(vm.runInContext('state.coilModel', ctx), 'ACP925');
    assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify([state.coilX, state.coilY, state.coilT, state.rxL])', ctx)), [41.4, 29.4, 0.6, 17]);
    // 型號預設參數一併帶入，有輸入欄位的同步到畫面；型號沒有值的欄位保留原值
    assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify([state.coilR, state.kVal, state.rxR, state.ncT])', ctx)), [12.8, 0.75, 270, 0.1]);
    assert.equal(elements.get('kVal').value, 0.75);
    assert.equal(elements.get('rxR')?.value, undefined, 'DCR without a model value is left alone');

    vm.runInContext(`state.rxIcSelect = 'custom'; state.rxIcEff = 94.5;
        state.chargerIcSelect = 'custom'; state.chargerIcEff = 87.9; triggerCalc();`, ctx);
    await flush();
    assert.equal(requests.at(-1).get('coil_model'), 'ACP925');
    assert.equal(elements.get('effBadgeLarge').innerText, '84.6%');
    assert.equal(elements.get('sysBadgeLarge').innerText, (84.6 * 0.945 * 0.879).toFixed(1) + '%');
    const snap = ctx.window._advisorSnapshot;
    assert.equal(snap.coilEff, 84.6);
    assert.ok(Math.abs(snap.sysEffPct - 84.6 * 0.945 * 0.879) < 1e-9);
    assert.ok(Math.abs(snap.pInTotal - snap.pOut / (snap.sysEffPct / 100)) < 1e-9);
    assert.ok(Math.abs(snap.pInTotal - (snap.pOut + snap.coilLoss + snap.icLoss)) < 1e-9);

    // 只改 IC：不重新預測，仍用模型線圈效率
    const count = requests.length;
    vm.runInContext('state.rxIcEff = 90; triggerCalc();', ctx);
    await flush();
    assert.equal(requests.length, count);
    assert.equal(elements.get('sysBadgeLarge').innerText, (84.6 * 0.90 * 0.879).toFixed(1) + '%');

    // 換型號：帶入新名目值（ACP367 不使用厚度，保留原值）並以新型號預測
    predicted = 80.0;
    vm.runInContext("applyCoilModelSelection('ACP367'); triggerCalc();", ctx);
    await flush();
    assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify([state.coilX, state.coilY, state.coilT, state.rxL])', ctx)), [28.2, 24.35, 0.6, 15.5]);
    assert.equal(requests.at(-1).get('coil_model'), 'ACP367');
    assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify([state.coilR, state.ncT, state.ncTPreset, state.gapInput])', ctx)), [3.85, 0.2, 'custom', 2]);
    assert.equal(elements.get('ncTPreset').value, 'custom');
    assert.equal(elements.get('ncT').disabled, false);
    assert.equal(elements.get('sysBadgeLarge').innerText, (80 * 0.90 * 0.879).toFixed(1) + '%');

    // 輸入與型號固定值不符／超出範圍：仍輸出預測並標 ⚠
    const fetchOk = ctx.fetch;
    ctx.fetch = async url => {
        const response = await fetchOk(url);
        const body = await response.json();
        return {...response, json: async () => ({...body, outside_ranges: ['coilX'],
            fixed_overrides: [{field: 'coilT', input: 0.7, used: 0.6}]})};
    };
    predicted = 78.0;
    vm.runInContext('state.coilX = 60; triggerCalc();', ctx);
    await flush();
    assert.equal(elements.get('effBadgeLarge').innerText, '78.0% ⚠');
    assert.match(elements.get('effBadgeLarge').title, /超出模型規格／訓練範圍/);
    assert.match(elements.get('effBadgeLarge').title, /固定為 0\.6，以固定值預測（輸入的 0\.7 未採用）/);
    assert.equal(elements.get('sysBadgeLarge').innerText, (78 * 0.90 * 0.879).toFixed(1) + '%');

    // 模型無法預測：線圈效率顯示物理公式估算值（不留空白），總效率同樣用物理公式
    ctx.fetch = async () => ({ok: false, status: 422, json: async () => ({status: 'error', message: '線圈尺寸不合理'})});
    vm.runInContext('state.rxL = 16; triggerCalc();', ctx);
    await flush();
    const physics = vm.runInContext('calculate({...state})', ctx);
    assert.equal(elements.get('effBadgeLarge').innerText, ctx.formatEfficiency(physics.coilEff) + '% ⚠');
    assert.match(elements.get('effBadgeLarge').title, /物理公式估算.*\n原因：線圈尺寸不合理/s);
    // 總效率以畫面顯示的三個效率（小數 1 位）相乘
    const shown = value => Number(ctx.formatEfficiency(value));
    const expectedSys = shown(physics.coilEff) * shown(physics.rxIcEff) / 100 * shown(physics.chargerIcEff) / 100;
    assert.ok(Math.abs(ctx.window._advisorSnapshot.sysEffPct - expectedSys) < 1e-9);
    assert.equal(elements.get('sysBadgeLarge').innerText, ctx.formatEfficiency(expectedSys) + '%');

    // 未四捨五入的效率：總效率須等於畫面上三個效率（小數 1 位）相乘
    vm.runInContext(`state.rxIcEff = 87.44; state.chargerIcEff = 93.64; triggerCalc();`, ctx);
    await flush();
    const coilShown = Number(elements.get('effBadgeLarge').innerText.replace(/[%⚠ ]/g, ''));
    const product = coilShown * 87.4 / 100 * 93.6 / 100;
    assert.equal(elements.get('rxIcBadgeLarge').innerText, '87.4%');
    assert.equal(elements.get('chargerIcBadgeLarge').innerText, '93.6%');
    assert.equal(elements.get('sysBadgeLarge').innerText, ctx.formatEfficiency(product) + '%');

    // 計算失敗（例如電流超出 IC 範圍）時，總效率不保留上次數值
    vm.runInContext("clearCalculationResults();", ctx);
    assert.equal(elements.get('sysBadgeLarge').innerText, '—');
    console.log('PASS: coil model selection, model-based system efficiency, out-of-range output, physics fallback');
})().catch(error => { console.error(error); process.exit(1); });
