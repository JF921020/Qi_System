// 設定名稱不開放修改：依「IC 型號_工作電壓V」即時同步顯示，與後端 setting_name() 規則一致。
(() => {
    function settingName(model, voltage) {
        model = model.trim();
        const text = voltage.trim();
        const value = Number(text);
        if (text === '' || !Number.isFinite(value)) return model;
        return `${model}_${Number(value.toPrecision(15))}V`;
    }

    function initialize(form) {
        const name = form.querySelector('[data-setting-name]');
        const model = form.elements.namedItem('model_number');
        const voltage = form.elements.namedItem('voltage');
        if (!name || !model || !voltage) return;
        const sync = () => { name.value = settingName(model.value, voltage.value); };
        model.addEventListener('input', sync);
        voltage.addEventListener('input', sync);
        sync();
    }

    if (typeof module !== 'undefined') module.exports = {settingName};
    if (typeof document !== 'undefined') document.querySelectorAll('form.editor').forEach(initialize);
})();
