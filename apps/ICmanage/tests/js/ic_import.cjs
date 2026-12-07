const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function element(tag = 'div') {
    return {tagName: tag, value: '', name: '', listeners: {}, options: [], children: [], dataset: {}, attributes: {},
        classList: {set: new Set(), toggle(name, on) { if (on) this.set.add(name); else this.set.delete(name); }},
        addEventListener(name, callback) { this.listeners[name] = callback; },
        replaceChildren(...options) { this.options = options; this.children = []; this.value = ''; },
        appendChild(child) { this.children.push(child); return child; },
        setAttribute(name, value) { this.attributes[name] = value; },
        querySelectorAll() {
            const found = [];
            const walk = node => { for (const child of node.children || []) {
                if (child.tagName === 'input' && child.dataset.key) found.push(child);
                walk(child);
            } };
            walk(this);
            return found;
        },
        add(option) { this.options.push(option); }};
}

(async () => {
    const file = element();
    file.files = [];
    const worksheet = element(), status = element(), field = element(), submit = element();
    const form = element();
    form.action = 'https://example.test/proxy/8000/ics/rx/import/';
    form.elements = {file, worksheet, csrfmiddlewaretoken: {value: 'csrf-test'}};
    form.querySelector = () => submit;
    const back = element(), section = element(), model = element('input'), detected = element(),
        rows = element('tbody'), summary = element();
    const elements = {'ic-import-form': form, 'import-status': status, 'worksheet-field': field,
        'import-back': back, 'import-confirm': section, 'confirm-model': model, 'confirm-detected': detected,
        'confirm-rows': rows, 'confirm-summary': summary};
    const pending = [];
    const sent = [];
    const timers = [];
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../../static/ICmanage/ic-import.js'), 'utf8'), {
        document: {getElementById: id => elements[id], createElement: tag => element(tag)},
        Option: function (text, value) { this.text = text; this.value = value; },
        FormData: class {
            constructor() { this.entries = new Map([['confirm_model', 'stale']]); }
            append(key, value) { this.entries.set(key, value); }
            delete(key) { this.entries.delete(key); }
        },
        setTimeout: callback => { timers.push(callback); return timers.length; },
        clearTimeout: () => {},
        fetch: (url, options) => {
            assert.equal(url, form.action);
            assert.equal(options.method, 'POST');
            sent.push(options.body.entries);
            return new Promise(resolve => pending.push(resolve));
        },
    });
    async function choose(name) {
        file.files = [{name}];
        return file.listeners.change();
    }
    const response = (body, ok = true) => ({ok,
        headers: {get: () => 'application/json'}, json: async () => body});

    await choose('Rx_TEST.csv');
    assert.equal(field.hidden, true);
    assert.equal(submit.disabled, false);
    assert.equal(pending.length, 0);
    const loading = choose('book.XLSX');
    assert.equal(field.hidden, false);
    assert.equal(submit.disabled, true);
    let prevented = false;
    form.listeners.submit({preventDefault: () => { prevented = true; }});
    assert.equal(prevented, true);
    pending.shift()(response({worksheets: ['摘要', '<Rx_TEST>']}));
    await loading;
    assert.equal(worksheet.options[2].text, '<Rx_TEST>');
    assert.equal(worksheet.required, true);
    assert.equal(submit.disabled, true);
    worksheet.value = '<Rx_TEST>';
    worksheet.listeners.change();
    assert.equal(submit.disabled, false);

    const stale = choose('old.xlsx');
    await choose('new.csv');
    pending.shift()(response({worksheets: ['Old']}));
    await stale;
    assert.equal(field.hidden, true);
    assert.equal(worksheet.disabled, true);
    assert.equal(worksheet.options.length, 1);
    assert.equal(submit.disabled, false);

    const failure = choose('bad.xlsx');
    pending.shift()(response({error: '檔案損壞'}, false));
    await failure;
    assert.equal(status.textContent, '檔案損壞');
    assert.equal(submit.disabled, true);
    await choose('retry.csv');
    assert.equal(submit.disabled, false);

    // Second confirmation: the first submit only previews, names are fixed before saving.
    let event = {prevented: false, preventDefault() { this.prevented = true; }};
    form.listeners.submit(event);
    assert.equal(event.prevented, true);
    assert.equal(sent.at(-1).get('action'), 'preview');
    assert.equal(sent.at(-1).has('confirm_model'), false);
    const preview = {model_number: 'MP2733', detected_model_number: 'MP2733', model_key: 'confirm_model',
        axis: 'ma', axis_label: '充電電流 (mA)', voltage_source: 'VBAT', skipped: 0, skipped_voltages: [],
        settings: [
            {voltage: 3.8, key: 'confirm_name:3.8', name: 'MP2733_3.8V', default_name: 'MP2733_3.8V',
             count: 3, x_min: 100, x_max: 1000, eta_min: 80, eta_max: 90, rejected: false},
            {voltage: 4.2, key: 'confirm_name:4.2', name: 'MP2733_4.2V', default_name: 'MP2733_4.2V',
             count: 3, x_min: 100, x_max: 1000, eta_min: 80, eta_max: 90, rejected: true},
        ]};
    pending.shift()(response(preview));
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(section.hidden, false);
    assert.equal(submit.textContent, '確認匯入並儲存');
    assert.equal(submit.disabled, false);
    assert.equal(model.value, 'MP2733');
    assert.equal(model.name, 'confirm_model');
    assert.equal(rows.querySelectorAll().length, 0, 'setting names are display-only, not editable');

    // Changing the model re-checks duplicates; names follow the new model.
    model.value = 'MP2733B';
    model.listeners.input();
    assert.equal(submit.disabled, true);
    timers.shift()();
    assert.equal(sent.at(-1).get('action'), 'preview');
    assert.equal(sent.at(-1).has('confirm_model'), true);
    pending.shift()(response({...preview, model_number: 'MP2733B', settings: preview.settings.map(row => ({
        ...row, name: row.name.replace('MP2733', 'MP2733B'), default_name: row.default_name.replace('MP2733', 'MP2733B'),
        rejected: false}))}));
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(rows.querySelectorAll().length, 0);
    assert.equal(model.value, 'MP2733B');

    event = {prevented: false, preventDefault() { this.prevented = true; }};
    form.listeners.submit(event);
    assert.equal(event.prevented, false, 'confirmed preview submits natively');

    // Going back or changing inputs discards the preview.
    back.listeners.click();
    assert.equal(section.hidden, true);
    assert.equal(model.name, '');
    assert.equal(submit.textContent, '下一步：確認名稱');
    console.log('Import file selection checks passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
