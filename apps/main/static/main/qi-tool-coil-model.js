// ─── 線圈模型預測：上方「線圈效率 (Coil)」 ───
// 使用者在「線圈型號」選單選擇型號（預設 ACP925），選擇後帶入該型號的長 X外、寬 Y外、線圈厚度 coilT、感值 Ls
// 名目值與預設參數（k、奈米晶厚度、DCR、圓角等，見 coil_defaults.PAGE_PRESET_FIELDS），並以該型號的模型預測；
// 模型其餘欄位由後端依型號載入預設值。
// 預測成功後，系統總效率、輸入功率與損耗改用模型預測的線圈效率重算（applyCoilEfficiency()），
// 使「總效率 = 線圈 × Rx IC × Charger IC」與畫面顯示一致。
// 輸入超出模型範圍時仍輸出預測並標 ⚠；模型無法預測時改顯示物理公式估算（標 ⚠ 並說明原因），總效率同樣用物理公式。
const COIL_MODEL_FIELDS = ['coilX', 'coilY', 'coilT', 'rxL'];
const COIL_MODEL_LABELS = { coilX: '長 X外', coilY: '寬 Y外', coilT: '線圈厚度 coilT', rxL: '感值 Ls' };
let coilModelTimer = null;
let coilModelSeq = 0;
let coilModelLastKey = null;
let coilModelPrediction = null;  // { key, pct }：最後一次成功預測的線圈效率

// 選單選項上的 data-coil-x 等屬性是該型號的名目值；空字串代表此型號不使用該欄位（如 ACP367 的厚度）。
function coilModelNominal(model) {
    const select = document.getElementById('coilModel');
    const option = select?.options ? Array.from(select.options).find(o => o.value === model) : null;
    if (!option) return null;
    const nominal = {};
    for (const name of COIL_MODEL_FIELDS) {
        const text = option.dataset[name];
        if (text !== undefined && text !== '') nominal[name] = Number(text);
    }
    return nominal;
}

// 型號的其他預設參數（k、奈米晶厚度、DCR、圓角…），由頁面上的 qi-coil-presets 提供：{型號: {state 欄位: 值}}
function coilModelPresets(model) {
    try {
        const presets = JSON.parse(document.getElementById('qi-coil-presets')?.textContent || '{}');
        return presets && typeof presets[model] === 'object' ? presets[model] : {};
    } catch { return {}; }
}

// ─── 輸入限制（比照充電電流）：四項一律以上下限限制，不設唯讀；範圍由頁面上的 qi-coil-limits 提供 ───
// {型號: {欄位: {min, max, min_inclusive, fixed, reason}}}。模型固定的欄位上下限相同；其他欄位為型號規格範圍，
// 下限另含幾何下限（模型會以尺寸不合理拒絕推算）。超出時欄位標紅框、下方顯示紅字，
// calculate() 停止計算，也不送出模型預測；不自動修正使用者輸入。
const COIL_MODEL_UNITS = { coilX: 'mm', coilY: 'mm', coilT: 'mm', rxL: 'μH' };
const COIL_LIMIT_WARNING = { coilX: 'coilSizeWarning', coilY: 'coilSizeWarning', coilT: 'coilSizeWarning', rxL: 'rxLWarning' };
const COIL_LIMIT_HINT = { coilX: 'coilSizeLimits', coilY: 'coilSizeLimits', coilT: 'coilSizeLimits', rxL: 'rxLLimits' };

function coilModelLimits(model) {
    try {
        const limits = JSON.parse(document.getElementById('qi-coil-limits')?.textContent || '{}');
        return model && limits && typeof limits[model] === 'object' ? limits[model] : {};
    } catch { return {}; }
}

function coilLimitNumber(value) {
    return Number(Number(value).toFixed(6));
}

// 欄位允許的範圍文字，例如「40.7–42.1 mm」「固定為 0.6 mm」「≥ 40.6 mm」
function coilRangeText(name, rule) {
    const unit = ' ' + COIL_MODEL_UNITS[name];
    const hasMin = Number.isFinite(rule.min), hasMax = Number.isFinite(rule.max);
    if (rule.fixed) return `固定為 ${coilLimitNumber(rule.min)}${unit}`;
    if (hasMin && hasMax) {
        return rule.min_inclusive ? `${coilLimitNumber(rule.min)}–${coilLimitNumber(rule.max)}${unit}`
            : `> ${coilLimitNumber(rule.min)} 且 ≤ ${coilLimitNumber(rule.max)}${unit}`;
    }
    if (hasMin) return `${rule.min_inclusive ? '≥' : '>'} ${coilLimitNumber(rule.min)}${unit}`;
    return `≤ ${coilLimitNumber(rule.max)}${unit}`;
}

// 回傳 [{field, message}]：目前型號下超出上下限的欄位
function coilInputProblems(s) {
    const limits = coilModelLimits(s?.coilModel);
    const problems = [];
    for (const name of COIL_MODEL_FIELDS) {
        const rule = limits[name];
        if (!rule) continue;
        const value = Number(s[name]);
        if (!Number.isFinite(value)) continue;
        const scale = Math.max(1, Math.abs(rule.min ?? 0), Math.abs(rule.max ?? 0));
        const tolerance = 1e-9 * scale;
        let ok = true;
        if (Number.isFinite(rule.min)) ok = rule.min_inclusive ? value >= rule.min - tolerance : value > rule.min + tolerance;
        if (ok && Number.isFinite(rule.max)) ok = value <= rule.max + tolerance;
        if (ok) continue;
        const range = coilRangeText(name, rule);
        const expect = rule.fixed ? range : `需在 ${range}`;
        problems.push({field: name,
            message: `${s.coilModel} 的${COIL_MODEL_LABELS[name]}${expect}（${rule.reason}），目前為 ${coilLimitNumber(value)} ${COIL_MODEL_UNITS[name]}`});
    }
    return problems;
}

// 供 calculate() 使用：有超出上下限的欄位時回傳錯誤訊息，否則回傳空字串
function coilInputProblemMessage(s) {
    const problems = coilInputProblems(s);
    return problems.length ? '線圈參數超出型號範圍：' + problems.map(p => p.message).join('；') + '，請調整。' : '';
}

// 欄位下方的說明：此型號各欄位允許的範圍
function coilLimitHint(model, fields) {
    const limits = coilModelLimits(model);
    const parts = fields.filter(name => limits[name]).map(name => `${COIL_MODEL_LABELS[name]} ${coilRangeText(name, limits[name])}`);
    return parts.length ? `${model} 輸入範圍：${parts.join('、')}` : '';
}

// 依目前型號更新四個欄位的上下限：超出範圍的欄位標紅框並在下方顯示紅字（欄位皆可編輯）
function updateCoilLimits(s = state) {
    const limits = coilModelLimits(s?.coilModel);
    const problems = coilInputProblems(s);
    const invalid = new Set(problems.map(p => p.field));
    for (const name of COIL_MODEL_FIELDS) {
        const el = document.getElementById(name);
        if (!el) continue;
        const rule = limits[name] || {};
        el.min = Number.isFinite(rule.min) ? rule.min : 0;
        el.max = Number.isFinite(rule.max) ? rule.max : '';
        el.ariaInvalid = invalid.has(name) ? 'true' : 'false';  // CSS 以 [aria-invalid="true"] 標紅框
    }
    for (const id of new Set(Object.values(COIL_LIMIT_WARNING))) {
        const warningEl = document.getElementById(id);
        if (!warningEl) continue;
        const messages = problems.filter(p => COIL_LIMIT_WARNING[p.field] === id).map(p => `⚠ ${p.message}，請調整。`);
        warningEl.textContent = messages.join('\n');
        warningEl.hidden = !messages.length;
    }
    for (const id of new Set(Object.values(COIL_LIMIT_HINT))) {
        const hint = document.getElementById(id);
        if (!hint) continue;
        const fields = COIL_MODEL_FIELDS.filter(name => COIL_LIMIT_HINT[name] === id);
        hint.textContent = s?.coilModel ? coilLimitHint(s.coilModel, fields) : '';
    }
}

// 套用型號：記錄選擇，帶入四項名目值與該型號的預設參數；型號沒有值的欄位保留原值。
function applyCoilModelSelection(model) {
    const nominal = coilModelNominal(model);
    if (!nominal) return false;
    const presets = coilModelPresets(model);
    state.coilModel = model;
    Object.assign(state, nominal);
    for (const [name, value] of Object.entries(presets)) {
        if (typeof value === 'number' && Number.isFinite(value)) state[name] = value;
    }
    // 有輸入欄位的參數同步到畫面（四項與 ncT 由 syncUIInputs() 同步）
    if ('kVal' in presets) setValue('kVal', state.kVal);
    if ('rxR' in presets) setValue('rxR', state.rxR);
    if ('ncT' in presets) {
        state.ncTPreset = 'custom';
        setValue('ncTPreset', 'custom');
        const ncTEl = document.getElementById('ncT');
        if (ncTEl) { ncTEl.disabled = false; ncTEl.style.background = '#fff'; }
    }
    return true;
}

// 頁面載入時：以選單實際選到的型號（預設 ACP925）帶入四項名目值；選單不存在時不使用模型預測。
function initCoilModelSelection() {
    const select = document.getElementById('coilModel');
    if (!select || !applyCoilModelSelection(select.value)) state.coilModel = '';
}

function coilModelKey(s) {
    if (typeof s.coilModel !== 'string' || !s.coilModel) return null;
    const params = new URLSearchParams({ coil_model: s.coilModel });
    for (const name of COIL_MODEL_FIELDS) {
        const value = Number(s[name]);
        if (!Number.isFinite(value) || value <= 0) return null;
        params.set(name, String(value));
    }
    return params.toString();
}

// 目前輸入對應的模型預測線圈效率(%)；尚未預測、預測失敗或輸入已變更時回傳 null
function currentCoilModelEfficiency(s) {
    const key = coilModelKey(s);
    return key !== null && coilModelPrediction?.key === key ? coilModelPrediction.pct : null;
}

// 預測回來後，以模型線圈效率重算並更新總效率等結果（只在輸入仍相同時）
function applyCoilModelToLastCalculation() {
    if (typeof lastCalculation === 'undefined' || !lastCalculation) return;
    const pct = currentCoilModelEfficiency(lastCalculation.input);
    const {result, input} = lastCalculation;
    renderCalculation(pct === null ? result : applyCoilEfficiency(result, pct, 'model'), input);
}

// 模型無法預測時，線圈效率改顯示物理公式估算值（與系統總效率使用的值一致），不留空白。
function showCoilPhysicsFallback(reason) {
    const physics = typeof lastCalculation !== 'undefined' && lastCalculation ? lastCalculation.result.coilEff : null;
    if (!Number.isFinite(physics)) {
        showCoilModelResult('—', reason);
        return;
    }
    showCoilModelResult(formatEfficiency(physics) + '% ⚠', `線圈模型無法預測，顯示物理公式估算值\n原因：${reason}`);
}

// 線圈效率下方顯示模型腳本輸出的 MAE（accuracy.ai_corrected.mae_pp）；正值綠、負值紅。
// 傳入 null 時隱藏（模型未預測、退回物理公式，或該型號沒有 MAE 時不顯示）。
function showCoilMae(mae) {
    const note = document.getElementById('coilMaeNote');
    if (!note) return;
    const value = Number(mae);
    const valid = mae !== null && mae !== undefined && Number.isFinite(value);
    note.className = 'eff-mae' + (valid && value > 0 ? ' positive' : valid && value < 0 ? ' negative' : '');
    note.textContent = valid ? `MAE ${value.toFixed(3)} pp` : '';
    note.hidden = !valid;
}

function showCoilModelResult(text, title) {
    showCoilMae(null);
    const badge = document.getElementById('effBadgeLarge');
    if (!badge) return;
    badge.innerText = text;
    badge.title = title;
}

function requestCoilModelEfficiency(s) {
    const badge = document.getElementById('effBadgeLarge');
    const url = badge?.dataset.modelUrl;
    if (!url) return;
    for (const name of COIL_MODEL_FIELDS) {
        const value = Number(s[name]);
        if (!Number.isFinite(value) || value <= 0) {
            coilModelLastKey = null;
            coilModelPrediction = null;
            coilModelSeq++;
            clearTimeout(coilModelTimer);
            showCoilModelResult('—', `${COIL_MODEL_LABELS[name]} 需大於 0 才能預測線圈效率`);
            return;
        }
    }
    const key = coilModelKey(s);
    if (key === null) {
        coilModelLastKey = null;
        coilModelPrediction = null;
        coilModelSeq++;
        clearTimeout(coilModelTimer);
        showCoilModelResult('—', '請先選擇線圈型號');
        return;
    }
    const problem = coilInputProblemMessage(s);
    if (problem) {
        // 超出型號範圍：不送出請求（calculate() 同樣停止計算）
        coilModelLastKey = null;
        coilModelPrediction = null;
        coilModelSeq++;
        clearTimeout(coilModelTimer);
        showCoilModelResult('—', problem);
        return;
    }
    if (key === coilModelLastKey) return;  // 只有電池或 IC 改變時不重新預測
    coilModelLastKey = key;
    coilModelPrediction = null;
    const seq = ++coilModelSeq;
    showCoilModelResult('…', '線圈模型預測中');
    clearTimeout(coilModelTimer);
    coilModelTimer = setTimeout(async () => {
        try {
            const response = await fetch(`${url}?${key}`, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
            const data = await response.json().catch(() => ({}));
            if (seq !== coilModelSeq) return;  // 已有較新的輸入，丟棄過期回應
            if (!response.ok || data.status !== 'success') {
                coilModelLastKey = null;
                applyCoilModelToLastCalculation();  // 退回物理公式
                showCoilPhysicsFallback(data.message || `HTTP ${response.status}`);
                return;
            }
            const lines = [`使用 ${data.coil_model} 線圈模型（模擬資料訓練，尚未以實測驗證）`,
                `物理估算 ${formatEfficiency(data.coil_physics_efficiency_pct)}%，模型修正 ${data.coil_correction_pp >= 0 ? '+' : ''}${data.coil_correction_pp.toFixed(2)} pp`];
            const ignored = data.selection?.ignored_inputs || [];
            if (ignored.length) lines.push('此型號不使用：' + ignored.map(n => COIL_MODEL_LABELS[n] || n).join('、'));
            const outside = data.outside_ranges || [];
            const overrides = data.fixed_overrides || [];
            if (outside.length) {
                lines.push('⚠ 超出模型規格／訓練範圍（預測僅供參考）：' + outside.map(n => COIL_MODEL_LABELS[n] || n).join('、'));
            }
            for (const o of overrides) {
                lines.push(`⚠ ${data.coil_model} 的${COIL_MODEL_LABELS[o.field] || o.field}固定為 ${o.used}，以固定值預測（輸入的 ${o.input} 未採用）`);
            }
            const pct = Number(data.coil_predicted_efficiency_pct);
            coilModelPrediction = Number.isFinite(pct) ? { key, pct } : null;
            applyCoilModelToLastCalculation();
            if (!coilModelPrediction) {
                showCoilPhysicsFallback('模型未回傳有效的預測值');
                return;
            }
            showCoilModelResult(formatEfficiency(pct) + '%' + (outside.length || overrides.length ? ' ⚠' : ''), lines.join('\n'));
            showCoilMae(data.accuracy?.ai_corrected?.mae_pp ?? null);
        } catch (error) {
            if (seq !== coilModelSeq) return;
            coilModelLastKey = null;
            applyCoilModelToLastCalculation();  // 退回物理公式
            showCoilPhysicsFallback('線圈模型無法連線：' + error.message);
        }
    }, 250);
}
