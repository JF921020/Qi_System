// ─── 6. 事件監聽 ───
function syncChargingPower() {
    state.sysPower = Number((state.batVoltage * state.batCapacity / 1000 * state.batMaxC).toFixed(4));
    const powerInput = document.getElementById('sysPower');
    if (powerInput) powerInput.value = state.sysPower;
}

function resetCurrentForSelectedICs() {
    let limits;
    try { limits = currentLimits(state); } catch { return; }
    const {min, max} = limits;
    if (Number.isFinite(max) && min <= max && state.batCapacity > 0) {
        state.batMaxC = min * 1000 / state.batCapacity;
        syncChargingPower();
        syncUIInputs();
    }
}

// 充電電流（容量 × C-rate）超出所選 IC 曲線的共同範圍時，夾回範圍邊界並同步 C-rate、電流欄位與充電功率。
// 回傳修正後的電流 (A)；不需修正或無法修正時回傳 null。
function clampCurrentToICLimits() {
    const {min, max} = currentLimits(state);
    const current = state.batCapacity * state.batMaxC / 1000;
    if (min > max || !Number.isFinite(current) || state.batCapacity <= 0) return null;
    const limited = Math.max(min, Math.min(max, current));
    if (limited === current) return null;
    state.batMaxC = limited * 1000 / state.batCapacity;
    setValue('chargeCurrentA', limited);
    setValue('chargeCurrentmA', limited * 1000);
    setValue('batMaxC', state.batMaxC);
    syncChargingPower();
    return limited;
}

function showCurrentClampHint(limited) {
    const hint = document.getElementById('chargeCurrentLimits');
    if (hint) hint.textContent += ` 已將超限電流修正為 ${limited} A。`;
}

function rememberICSelection(id) {
    try { sessionStorage.setItem('qi-tool:' + id, state[id]); }
    catch { /* 瀏覽器停用儲存時，仍可在本頁選擇及計算。 */ }
}

function initEventListeners() {
    ['rxIc', 'chargerIc'].forEach(field => {
        const id = field + 'Select';
        const select = document.getElementById(id);
        try {
            const saved = sessionStorage.getItem('qi-tool:' + id);
            if (Array.from(select.options).some(option => option.value === saved)) select.value = saved;
        } catch { /* 儲存不可用時沿用頁面預設選項。 */ }
        state[id] = select.value;
        rememberICSelection(id);
        document.getElementById(field + 'Eff').disabled = state[field + 'Select'] !== 'custom';
    });
    resetCurrentForSelectedICs();
    const numInputs = ['batCapacity', 'batVoltage', 'batMaxC', 'sysPower', 'coilX', 'coilY', 'coilT', 'ncT', 'rxL', 'rxR', 'kVal', 'rxCoilDist', 'magCount', 'magW', 'magT', 'chargeCurrentmA', 'chargeCurrentA', 'targetChargeTimeHr', 'rxIcEff', 'chargerIcEff'];
    numInputs.forEach(id => {
        const el = document.getElementById(id);
        if(el) el.addEventListener('input', e => {
            const val = parseFloat(e.target.value) || 0;
            
            if (id === 'chargeCurrentmA' || id === 'chargeCurrentA') {
                const curmA = id === 'chargeCurrentA' ? val * 1000 : val;
                setValue(id === 'chargeCurrentA' ? 'chargeCurrentmA' : 'chargeCurrentA', id === 'chargeCurrentA' ? curmA : val / 1000);
                if (state.batCapacity > 0) {
                    state.batMaxC = curmA / state.batCapacity;
                    setValue('batMaxC', state.batMaxC);
                }
            } else if (id === 'batMaxC' || id === 'batCapacity') {
                state[id] = val;
                const curmA = state.batCapacity * state.batMaxC;
                setValue('chargeCurrentmA', curmA);
                setValue('chargeCurrentA', curmA / 1000);
                if (id === 'batCapacity') setValue('batEnergyWh', ((state.batVoltage * val) / 1000).toFixed(3) + ' Wh');
            } else if (id === 'batVoltage') {
                state.batVoltage = val;
                setValue('batEnergyWh', ((val * state.batCapacity) / 1000).toFixed(3) + ' Wh');
            } else if (id === 'sysPower') {
                state.sysPower = Number(val.toFixed(4));
            } else {
                state[id] = val;
            }
            if (['chargeCurrentA', 'chargeCurrentmA', 'batVoltage', 'batCapacity', 'batMaxC'].includes(id)) {
                syncChargingPower();
            }
            triggerCalc();
        });
    });

    document.getElementById('sysPower').addEventListener('change', e => {
        e.target.value = state.sysPower;
    });

    // Commit on change so intermediate typing (e.g. "0." before "0.5") remains possible.
    ['chargeCurrentA', 'chargeCurrentmA', 'batCapacity', 'batMaxC'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('change', () => {
            const limited = clampCurrentToICLimits();
            if (limited === null) return;
            triggerCalc();
            showCurrentClampHint(limited);
        });
    });

    const NC_LAYER_THICKNESS = { '1L': 0.05, '2L': 0.08, '3L': 0.10, '5L': 0.15 };
    const selects = ['batScenarioSelect', 'caseMaterial', 'rxIcSelect', 'chargerIcSelect', 'ncWrap', 'ncTPreset', 'magCoating', 'magGrade', 'susT', 'coilType'];
    selects.forEach(id => {
        const el = document.getElementById(id);
        if(el) el.addEventListener('change', e => {
            state[id] = ['magCoating', 'magGrade', 'susT'].includes(id) ? Number(e.target.value) : e.target.value;
            if (id === 'rxIcSelect' || id === 'chargerIcSelect') {
                rememberICSelection(id);
                document.getElementById(id.replace('Select', 'Eff')).disabled = e.target.value !== 'custom';
                resetCurrentForSelectedICs();
            }
            if(id === 'caseMaterial' && e.target.value === 'aluminum') {
                state.ncWrap = 'yes';
                const wrapEl = document.getElementById('ncWrap');
                if(wrapEl) wrapEl.value = 'yes';
            }
            if(id === 'ncTPreset') {
                const ncTEl = document.getElementById('ncT');
                if(e.target.value === 'custom') {
                    if(ncTEl) { ncTEl.disabled = false; ncTEl.style.background = '#fff'; }
                } else {
                    state.ncT = NC_LAYER_THICKNESS[e.target.value];
                    if(ncTEl) { ncTEl.value = state.ncT; ncTEl.disabled = true; ncTEl.style.background = '#f1f5f9'; }
                }
            }
            if(id === 'batScenarioSelect') {
                const v = e.target.value;
                if(v === 'ultraslim') { state.batCapacity = 250; state.batVoltage = 3.70; state.batMaxC = 0.5; state.sysPower = 1.5; }
                else if(v === 'flagship') { state.batCapacity = 510; state.batVoltage = 3.85; state.batMaxC = 2.0; state.sysPower = 3.9; }
                else if(v === 'standard') { state.batCapacity = 400; state.batVoltage = 3.70; state.batMaxC = 1.0; state.sysPower = 2.5; }
                else if(v === 'smartbox') { state.batCapacity = 750; state.batVoltage = 3.85; state.batMaxC = 1.5; state.sysPower = 5.0; }
                syncUIInputs();
                // 公版電流超出所選 IC 允許範圍時，自動夾回範圍內（同手動輸入電流的規則）
                const limited = clampCurrentToICLimits();
                triggerCalc();
                if (limited !== null) showCurrentClampHint(limited);
                return;
            }
            triggerCalc();
        });
    });

    const a1Slider = document.getElementById('a1_slider');
    if(a1Slider) a1Slider.addEventListener('input', e => {
        state.a1 = parseFloat(e.target.value) || 0;
        const vEl = document.getElementById('v_a1');
        if(vEl) vEl.innerText = state.a1;
        triggerCalc();
    });

    // 點「系統總效率」開啟智慧反推「目前診斷」的功能暫時隱藏；恢復時重新加回 sysBadgeLarge 的 click 監聽
    // （e.stopPropagation(); switchDisplayTab('advisor'); switchAdvisorTab('diag');）並還原 index.html 的 eff-box-clickable 與 title。

    const coilLightboxOverlay = document.getElementById('coilLightboxOverlay');
    if(coilLightboxOverlay) coilLightboxOverlay.addEventListener('click', e => {
        if(e.target === coilLightboxOverlay) closeCoilLightbox();
    });

    window.addEventListener('resize', () => {
        resizeCanvases();
        drawLayoutCanvases();
    });
}

