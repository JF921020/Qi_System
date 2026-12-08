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
    // 輸入限制（比照充電電流）：四項一律以上下限限制、不設唯讀；超出時紅字、紅框、停止計算且不送出預測
    elements.set('qi-coil-limits', {textContent: JSON.stringify({
        ACP925: {coilX: {min: 40.7, max: 42.1, min_inclusive: true, fixed: false, reason: '型號規格範圍'},
                 coilY: {min: 28.7, max: 30.1, min_inclusive: true, fixed: false, reason: '型號規格範圍'},
                 coilT: {min: 0.6, max: 0.6, min_inclusive: true, fixed: true, reason: '模型固定值'},
                 rxL: {min: 15.3, max: 18.7, min_inclusive: true, fixed: false, reason: '型號規格範圍'}},
        ACP367: {coilX: {min: 27.7, max: 28.7, min_inclusive: true, fixed: false, reason: '型號規格範圍'},
                 coilY: {min: 24.35, max: 24.35, min_inclusive: true, fixed: true, reason: '模型固定值'}},
    })});
    ctx.fetch = fetchOk;
    predicted = 84.6;
    vm.runInContext("applyCoilModelSelection('ACP925'); state.rxL = 17; triggerCalc();", ctx);
    await flush();
    assert.equal(elements.get('coilT').readOnly, undefined, 'no field is read-only');
    assert.equal(elements.get('coilX').min, 40.7);
    assert.equal(elements.get('coilX').max, 42.1);
    assert.match(elements.get('coilSizeLimits').textContent, /長 X外 40\.7–42\.1 mm.*線圈厚度 coilT 固定為 0\.6 mm/);
    assert.match(elements.get('rxLLimits').textContent, /感值 Ls 15\.3–18\.7 μH/);
    assert.equal(elements.get('coilSizeWarning').hidden, true);
    assert.equal(elements.get('effBadgeLarge').innerText, '84.6%');

    const before = requests.length;
    for (const [code, field, warning, pattern] of [
        ['state.coilX = 28', 'coilX', 'coilSizeWarning', /ACP925 的長 X外需在 40\.7–42\.1 mm（型號規格範圍），目前為 28 mm/],
        ['state.coilX = 50', 'coilX', 'coilSizeWarning', /長 X外需在 40\.7–42\.1 mm.*目前為 50 mm/],
        ['state.coilT = 0.8', 'coilT', 'coilSizeWarning', /線圈厚度 coilT固定為 0\.6 mm（模型固定值），目前為 0\.8 mm/],
        ['state.rxL = 20', 'rxL', 'rxLWarning', /感值 Ls需在 15\.3–18\.7 μH.*目前為 20 μH/],
    ]) {
        vm.runInContext(`state.coilX = 41.4; state.coilY = 29.4; state.coilT = 0.6; state.rxL = 17; ${code}; triggerCalc();`, ctx);
        await flush();
        assert.equal(requests.length, before, `no prediction request: ${code}`);
        assert.equal(elements.get(field).ariaInvalid, 'true', code);
        assert.equal(elements.get(warning).hidden, false, code);
        assert.match(elements.get(warning).textContent, pattern);
        assert.match(elements.get('calcStatus').textContent, /^計算失敗：線圈參數超出型號範圍/);
        assert.equal(elements.get('effBadgeLarge').innerText, '—');
        assert.equal(elements.get('sysBadgeLarge').innerText, '—');
    }

    // 剛好在邊界（含）可計算；改回範圍內恢復預測
    vm.runInContext('state.coilX = 42.1; state.coilY = 28.7; state.coilT = 0.6; state.rxL = 18.7; triggerCalc();', ctx);
    await flush();
    assert.equal(requests.length, before + 1);
    for (const id of ['coilSizeWarning', 'rxLWarning']) assert.equal(elements.get(id).hidden, true);
    assert.equal(elements.get('effBadgeLarge').innerText, '84.6%');

    // 換型號：範圍跟著改；固定值的欄位同樣以上下限檢查
    vm.runInContext("applyCoilModelSelection('ACP367'); state.coilY = 25; triggerCalc();", ctx);
    await flush();
    assert.match(elements.get('coilSizeWarning').textContent, /ACP367 的寬 Y外固定為 24\.35 mm/);
    assert.equal(elements.get('coilY').ariaInvalid, 'true');
    assert.equal(elements.get('coilX').ariaInvalid, 'false');
    console.log('PASS: coil model selection, model-based system efficiency, out-of-range output, physics fallback, input limits');
})().catch(error => { console.error(error); process.exit(1); });
