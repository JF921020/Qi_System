// ─── 線圈模型預測：上方「線圈效率 (Coil)」 ───
// 只送出長 X外、寬 Y外、線圈厚度 coilT、感值 Ls 四個值；後端依這四個值自動挑選最接近的線圈型號，
// 其餘 22 項使用該型號的預設值。
// 系統總效率、輸入功率與損耗仍使用物理公式的線圈效率（calculate()），此處只更新顯示。
const COIL_MODEL_FIELDS = ['coilX', 'coilY', 'coilT', 'rxL'];
const COIL_MODEL_LABELS = { coilX: '長 X外', coilY: '寬 Y外', coilT: '線圈厚度 coilT', rxL: '感值 Ls' };
let coilModelTimer = null;
let coilModelSeq = 0;
let coilModelLastKey = null;

function showCoilModelResult(text, title) {
    const badge = document.getElementById('effBadgeLarge');
    if (!badge) return;
    badge.innerText = text;
    badge.title = title;
}

function requestCoilModelEfficiency(s) {
    const badge = document.getElementById('effBadgeLarge');
    const url = badge?.dataset.modelUrl;
    if (!url) return;
    const params = new URLSearchParams();
    for (const name of COIL_MODEL_FIELDS) {
        const value = Number(s[name]);
        if (!Number.isFinite(value) || value <= 0) {
            coilModelLastKey = null;
            coilModelSeq++;
            clearTimeout(coilModelTimer);
            showCoilModelResult('—', `${COIL_MODEL_LABELS[name]} 需大於 0 才能預測線圈效率`);
            return;
        }
        params.set(name, String(value));
    }
    const key = params.toString();
    if (key === coilModelLastKey) return;  // 只有電池或 IC 改變時不重新預測
    coilModelLastKey = key;
    const seq = ++coilModelSeq;
    clearTimeout(coilModelTimer);
    coilModelTimer = setTimeout(async () => {
        try {
            const response = await fetch(`${url}?${key}`, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
            const data = await response.json().catch(() => ({}));
            if (seq !== coilModelSeq) return;  // 已有較新的輸入，丟棄過期回應
            if (!response.ok || data.status !== 'success') {
                coilModelLastKey = null;
                showCoilModelResult('—', '線圈模型無法預測：' + (data.message || `HTTP ${response.status}`));
                return;
            }
            const lines = [`依輸入自動選用 ${data.coil_model} 線圈模型（模擬資料訓練，尚未以實測驗證）`,
                `物理估算 ${formatEfficiency(data.coil_physics_efficiency_pct)}%，模型修正 ${data.coil_correction_pp >= 0 ? '+' : ''}${data.coil_correction_pp.toFixed(2)} pp`];
            const ignored = data.selection?.ignored_inputs || [];
            if (ignored.length) lines.push('此型號不使用：' + ignored.map(n => COIL_MODEL_LABELS[n] || n).join('、'));
            if (data.outside_ranges.length) {
                lines.push('⚠ 超出模型規格／訓練範圍：' + data.outside_ranges.map(n => COIL_MODEL_LABELS[n] || n).join('、'));
            }
            showCoilModelResult(formatEfficiency(data.coil_predicted_efficiency_pct) + '%' + (data.outside_ranges.length ? ' ⚠' : ''), lines.join('\n'));
        } catch (error) {
            if (seq !== coilModelSeq) return;
            coilModelLastKey = null;
            showCoilModelResult('—', '線圈模型無法連線：' + error.message);
        }
    }, 250);
}
