// ─── 5. 瀏覽器端效率模型（µH、mΩ、kHz、W） ───
function calculationNumber(value, field, minimum = 0, maximum = 1000000) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value < minimum || value > maximum) {
        throw new Error(`${field} 必須是介於 ${minimum} 與 ${maximum} 的數字`);
    }
    return value;
}

function calculateEfficiency(s, kind, current, catalog) {
    const field = kind === 'rx' ? 'rxIc' : 'chargerIc';
    const selected = s[field + 'Select'];
    if (typeof selected !== 'string') throw new Error(`${field}Select 必須指定型號`);
    if (selected === 'custom') return [calculationNumber(s[field + 'Eff'], field + 'Eff', 0, 100), '自訂效率'];
    const fixed = catalog[kind + 'Fixed'];
    if (Object.hasOwn(fixed, selected)) {
        return [calculationNumber(fixed[selected], field + 'Eff', 0, 100),
            '資料庫自訂固定效率'];
    }
    const curve = Object.hasOwn(catalog[kind], selected) ? catalog[kind][selected] : null;
    if (!curve) throw new Error(`未知的 ${kind} 型號`);
    if (!['power', 'current'].includes(curve.axis)) throw new Error(`${kind} 曲線 axis 必須是 power 或 current`);
    if (!Array.isArray(curve.data) || curve.data.length < 3 || curve.data.length > 10000) {
        throw new Error(`${kind} 曲線需有 3 至 10000 個資料點`);
    }
    let previous = -1;
    for (const point of curve.data) {
        if (!Array.isArray(point) || point.length !== 2) throw new Error('曲線資料點必須為 [x, 效率]');
        const x = calculationNumber(point[0], 'curve.x');
        calculationNumber(point[1], 'curve.efficiency', 0, 100);
        if (x <= previous) throw new Error('曲線 X 值需遞增且不可重複');
        previous = x;
    }
    const powerAxis = curve.axis === 'power';
    const x = powerAxis ? s.sysPower : current;
    let tip = `依 ${x.toFixed(2)}${powerAxis ? 'W' : 'A'} 查表`;
    if (x < curve.data[0][0] || x > curve.data[curve.data.length - 1][0]) tip += '（超出取樣範圍，使用端點效率）';
    return [interpEff(curve.data, x), tip];
}

function currentLimits(s, catalog = curveCatalog) {
    let min = 0, max = Infinity;
    for (const [kind, field] of [['rx', 'rxIc'], ['charger', 'chargerIc']]) {
        const selected = s[field + 'Select'];
        if (selected === 'custom' || Object.hasOwn(catalog[kind + 'Fixed'], selected)) continue;
        const curve = Object.hasOwn(catalog[kind], selected) ? catalog[kind][selected] : null;
        if (curve?.axis !== 'current' || !curve.data?.length) continue;
        min = Math.max(min, curve.data[0][0]);
        max = Math.min(max, curve.data[curve.data.length - 1][0]);
    }
    return {min, max};
}

function currentLimitMessage({min, max}) {
    if (min > max) return '所選 IC 的電流範圍沒有交集，請更換 IC。';
    if (max === Infinity) return '所選 IC 未提供電流曲線範圍。';
    return `所選 IC 電流曲線共同範圍：${min}–${max} A（${min * 1000}–${max * 1000} mA）。`;
}

function updateCurrentLimits() {
    const limits = currentLimits(state);
    for (const [id, scale] of [['chargeCurrentA', 1], ['chargeCurrentmA', 1000]]) {
        const el = document.getElementById(id);
        if (!el) continue;
        el.min = limits.min * scale;
        el.max = Number.isFinite(limits.max) ? limits.max * scale : '';
    }
    const hint = document.getElementById('chargeCurrentLimits');
    if (hint) hint.textContent = currentLimitMessage(limits);
}

function calculate(s, catalog = curveCatalog) {
    if (!s || typeof s !== 'object' || Array.isArray(s)) throw new Error('請提供 state 參數物件');
    for (const field of ['batCapacity', 'batVoltage', 'batMaxC', 'sysPower', 'rxL', 'rxR', 'freq', 'qTx', 'kVal']) {
        const minimum = ['batCapacity', 'batVoltage', 'rxL', 'rxR', 'freq', 'qTx'].includes(field) ? 0.000001 : 0;
        calculationNumber(s[field], field, minimum, field === 'kVal' ? 1 : 1000000);
    }
    if (!['pc_abs', 'aluminum', 'zinc'].includes(s.caseMaterial)) throw new Error('caseMaterial 不支援此材質');
    if (!['yes', 'no'].includes(s.ncWrap)) throw new Error('ncWrap 必須是 yes 或 no');
    const chargeCurrentA = s.batCapacity / 1000 * s.batMaxC;
    const [rxIcEff, rxTip] = calculateEfficiency(s, 'rx', chargeCurrentA, catalog);
    const [chargerIcEff, chargerTip] = calculateEfficiency(s, 'charger', chargeCurrentA, catalog);
    const limits = currentLimits(s, catalog);
    // Allow only floating-point roundoff at inclusive curve endpoints.
    const tolerance = Number.EPSILON * Math.max(1, chargeCurrentA, limits.min, Number.isFinite(limits.max) ? limits.max : 0) * 4;
    if (limits.min > limits.max || chargeCurrentA < limits.min - tolerance || chargeCurrentA > limits.max + tolerance) {
        throw new Error('充電電流超出允許範圍。' + currentLimitMessage(limits));
    }
    const isMetal = ['aluminum', 'zinc'].includes(s.caseMaterial);
    const rxACR = s.rxR * (isMetal ? 4.8 : s.ncWrap === 'yes' ? 1.8 : 2.22);
    const Qrx = 2 * Math.PI * s.freq * 1000 * s.rxL * 1e-6 / (rxACR * 1e-3);
    const k2QQ = s.kVal ** 2 * s.qTx * Qrx;
    const coilEff = k2QQ / (1 + Math.sqrt(1 + k2QQ)) ** 2 * 100;
    const sysEff = coilEff / 100 * rxIcEff / 100 * chargerIcEff / 100;
    const pOut = s.sysPower;
    const pInTotal = sysEff > 0 ? pOut / sysEff : (pOut === 0 ? 0 : null);
    const totalLoss = pInTotal === null ? null : pInTotal - pOut;
    const coilLoss = pInTotal !== null && rxIcEff * chargerIcEff > 0
        ? pInTotal - pOut / (rxIcEff / 100 * chargerIcEff / 100) : (pOut === 0 ? 0 : null);
    return {
        modelVersion: 'lqk-v1', chargeCurrentA, rxIcEff, chargerIcEff, rxTip, chargerTip,
        rxACR, Qrx, qVal: Number(Qrx.toFixed(2)), isMetal, coilEff, sysEffPct: sysEff * 100,
        pOut, pInTotal, totalLoss, coilLoss,
        icLoss: totalLoss !== null && coilLoss !== null ? totalLoss - coilLoss : null,
        warnings: pInTotal === null ? ['效率為零，無法達成指定輸出功率。'] : [],
    };
}

function clearCalculationResults() {
    window._advisorSnapshot = null;
    ['resTargetPower', 'resInPower', 'resTotalLoss',
     'resCoilLoss', 'resICLoss', 'hudLoss', 'hudInPower']
        .forEach(id => setText(id, '—'));
    ['qVal', 'rxACR'].forEach(id => { document.getElementById(id).value = ''; });
    ['advEffResult', 'advPwrResult', 'advSpaceResult'].forEach(id => {
        document.getElementById(id).textContent = '參數已變更，請重新反推。';
    });
    renderDiagAdvice();
}

function triggerCalc() {
    if (typeof requestCoilModelEfficiency === 'function') requestCoilModelEfficiency(state);
    clearCalculationResults();
    updateCurrentLimits();
    const input = {...state};
    try {
        const result = calculate(input);
        renderCalculation(result, input);
        document.getElementById('effUpdateStatus').textContent = '';
        document.getElementById('calcStatus').textContent = result.warnings.join(' ');
    } catch (error) {
        clearCalculationResults();
        document.getElementById('effUpdateStatus').textContent = '尚未更新，顯示上次效率';
        document.getElementById('calcStatus').textContent = '計算失敗：' + error.message;
        drawLayoutCanvases();
    }
}

// 「💾 紀錄到歷史數據」視窗以最後一次成功計算的快照預先填入電池、線圈規格與線圈效率。
var lastHistorySnapshot = null;
function rememberHistoryPrefill(result) {
    const round = (value, digits) => Number.isFinite(value) ? Number(value.toFixed(digits)) : null;
    const positive = (value, digits) => value > 0 ? round(value, digits) : null;  // 0 不是有效的電池規格，留給使用者填
    const hours = parseFloat(document.getElementById('targetChargeTimeHr')?.value);
    const snapshot = {
        capacity_mah: positive(state.batCapacity, 3), voltage_v: positive(state.batVoltage, 3), c_rate: positive(state.batMaxC, 4),
        charge_time: Number.isFinite(hours) && hours > 0 ? `${hours}hr` : '',
        coil_type: state.coilType && state.coilType !== 'custom' ? state.coilType : '',
        shield: 'NCS（奈米晶）',
        size: Number.isFinite(state.coilX) && Number.isFinite(state.coilY) ? `${state.coilX.toFixed(1)}×${state.coilY.toFixed(1)}mm` : '',
        ls_uh: round(state.rxL, 3), q_value: round(result.qVal, 2), dcr_mohm: round(state.rxR, 3),
        coil_eff_pct: round(result.coilEff, 2),
    };
    lastHistorySnapshot = snapshot;
}

function renderCalculation(result, input) {
    const {coilEff, sysEffPct, pOut, pInTotal, totalLoss, coilLoss,
        rxACR: acr} = result;
    Object.assign(state, {rxIcEff: result.rxIcEff, chargerIcEff: result.chargerIcEff,
        qVal: result.qVal, rxACR: acr});
    document.getElementById('qVal').value = result.qVal;
    rememberHistoryPrefill(result);
    document.getElementById('rxACR').value = acr.toFixed(2);
    document.getElementById('rxIcEff').value = formatEfficiency(result.rxIcEff);
    document.getElementById('chargerIcEff').value = formatEfficiency(result.chargerIcEff);
    document.getElementById('rxTip').textContent = result.rxTip;
    document.getElementById('chargerTip').textContent = result.chargerTip;
    const watts = value => value === null ? '無法計算' : value.toFixed(2) + ' W';

    const sysColor = effColor(sysEffPct, 80, 70);

    // 更新效能分頁；線圈效率固定使用橘黃色識別色，不依數值跳燈號
    // 上方「線圈效率 (Coil)」改由線圈模型預測值顯示（qi-tool-coil-model.js），此處不再寫入物理公式結果
    setText('rxIcBadgeLarge', formatEfficiency(state.rxIcEff) + '%');
    setText('chargerIcBadgeLarge', formatEfficiency(state.chargerIcEff) + '%');
    setText('sysBadgeLarge', formatEfficiency(sysEffPct) + '%');
    const sysB = document.getElementById('sysBadgeLarge');
    if (sysB) sysB.style.background = sysColor;
    // 收合狀態的橫幅摘要值同步更新
    setText('effBannerSummaryVal', formatEfficiency(sysEffPct) + '%');
    const effBannerVal = document.getElementById('effBannerSummaryVal');
    if (effBannerVal) effBannerVal.style.color = sysColor;

    setText('resTargetPower', pOut.toFixed(2) + ' W');
    setText('resInPower', watts(pInTotal));
    setText('resTotalLoss', watts(totalLoss));
    setText('resCoilLoss', watts(coilLoss));
    setText('resICLoss', watts(result.icLoss));

    // 更新空間架構分頁 HUD
    setText('hudCoilEff', formatEfficiency(coilEff) + '%');
    const hudC = document.getElementById('hudCoilEff');
    if (hudC) hudC.style.background = effColor(coilEff, 85, 75);
    setText('hudSysEff', formatEfficiency(sysEffPct) + '%');
    setText('hudLoss', watts(totalLoss));
    setText('hudInPower', watts(pInTotal));

    // 供「智慧反推建議」模組讀取的最新運算快照
    window._advisorSnapshot = pInTotal === null ? null : {
        ...input, ...result,
        totalZ: (input.enableMagnet ? (input.gapInput + input.magT + input.magCoating + input.susT + 0.3) : (input.rxCoilDist + input.coilT)) + input.ncT
    };
    const advisorTabEl = document.getElementById('tab-advisor');
    if (advisorTabEl && advisorTabEl.classList.contains('active')) {
        const activeSubTab = document.querySelector('.advisor-tabbtn.active');
        if (activeSubTab && activeSubTab.id === 'advisorBtn_diag') renderDiagAdvice();
    }

    drawLayoutCanvases();
}

