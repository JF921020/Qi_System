(() => {
    const form = document.getElementById('ic-import-form');
    const fileInput = form.elements.file;
    const worksheet = form.elements.worksheet;
    const worksheetField = document.getElementById('worksheet-field');
    const status = document.getElementById('import-status');
    const submit = form.querySelector('button[type="submit"]');
    const back = document.getElementById('import-back');
    const confirmSection = document.getElementById('import-confirm');
    const confirmModel = document.getElementById('confirm-model');
    const confirmDetected = document.getElementById('confirm-detected');
    const confirmRows = document.getElementById('confirm-rows');
    const confirmSummary = document.getElementById('confirm-summary');
    const NEXT_LABEL = '下一步：確認名稱';
    const SAVE_LABEL = '確認匯入並儲存';
    const AXIS_UNITS = {ma: 'mA', current: 'A', power: 'W'};
    let requestVersion = 0;
    let previewVersion = 0;
    let preview = null;
    let modelTimer = null;

    const format = value => String(+Number(value).toPrecision(6));

    function resetPreview() {
        previewVersion++;
        clearTimeout(modelTimer);
        preview = null;
        if (confirmSection) confirmSection.hidden = true;
        if (confirmRows) confirmRows.replaceChildren();
        if (confirmModel) { confirmModel.name = ''; confirmModel.value = ''; }
        if (back) back.hidden = true;
        submit.textContent = NEXT_LABEL;
    }

    function inputsReady() {
        const file = fileInput.files[0];
        if (!file) return true;
        return !/\.xlsx$/i.test(file.name) || !!worksheet.value;
    }

    function setStatus(text, isError = false) {
        status.textContent = text;
        status.classList?.toggle('error', isError && !!text);
    }

    async function updateFile() {
        const version = ++requestVersion;
        resetPreview();
        const file = fileInput.files[0];
        const isExcel = !!file && /\.xlsx$/i.test(file.name);
        worksheetField.hidden = !isExcel;
        worksheet.required = isExcel;
        worksheet.disabled = true;
        worksheet.replaceChildren(new Option('請選擇要匯入的工作表', ''));
        setStatus('');
        submit.disabled = isExcel;
        if (!isExcel) return;
        setStatus('正在讀取工作表…');
        const data = new FormData();
        data.append('file', file);
        data.append('action', 'worksheets');
        data.append('csrfmiddlewaretoken', form.elements.csrfmiddlewaretoken.value);
        try {
            const response = await fetch(form.action, {method: 'POST', body: data});
            if (!response.headers.get('content-type')?.includes('application/json')) {
                throw new Error('無法讀取工作表，請確認登入狀態後重新選擇檔案。');
            }
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            if (!result.worksheets.length) throw new Error('檔案內沒有可匯入的工作表。');
            if (version !== requestVersion) return;
            for (const name of result.worksheets) worksheet.add(new Option(name, name));
            worksheet.disabled = false;
            setStatus('請選擇要匯入的工作表。');
        } catch (error) {
            if (version === requestVersion) setStatus(error.message || '讀取失敗，請重新選擇檔案。', true);
        }
    }

    function cell(text) {
        const td = document.createElement('td');
        td.textContent = text;
        return td;
    }

    function render(result, keepModel) {
        preview = result;
        confirmRows.replaceChildren();
        const unit = AXIS_UNITS[result.axis] || '';
        let accepted = 0;
        for (const row of result.settings) {
            const tr = document.createElement('tr');
            tr.appendChild(cell(`${format(row.voltage)}V`));
            const nameCell = document.createElement('td');
            if (row.rejected) {
                tr.className = 'rejected';
                nameCell.textContent = `${row.name}（此型號／電壓已存在，不會匯入）`;
            } else {
                accepted++;
                // 設定名稱固定為「型號_電壓」，僅顯示、不可修改。
                nameCell.textContent = row.name;
            }
            tr.appendChild(nameCell);
            tr.appendChild(cell(String(row.count)));
            tr.appendChild(cell(`${format(row.x_min)}–${format(row.x_max)} ${unit}`));
            tr.appendChild(cell(`${format(row.eta_min)}–${format(row.eta_max)}%`));
            confirmRows.appendChild(tr);
        }
        if (!keepModel) confirmModel.value = result.model_number;
        confirmModel.name = result.model_key;
        confirmDetected.textContent = `依檔名／工作表判讀的型號：${result.detected_model_number}；查表軸向：${result.axis_label}；電壓來源：${result.voltage_source}`;
        const rejected = result.settings.length - accepted;
        const parts = [`將新增 ${accepted} 筆設定`];
        if (rejected) parts.push(`${rejected} 筆電壓已存在，不會匯入`);
        if (result.skipped) parts.push(`略過 ${result.skipped} 筆空白效率`);
        if (result.skipped_voltages?.length) parts.push(`效率全空白未建立：${result.skipped_voltages.map(v => `${format(v)}V`).join('、')}`);
        confirmSummary.textContent = parts.join('；') + '。';
        confirmSection.hidden = false;
        back.hidden = false;
        submit.textContent = SAVE_LABEL;
        submit.disabled = !accepted;
        setStatus(accepted ? `請確認型號與設定名稱後按「${SAVE_LABEL}」。` : '沒有可新增的設定：所有電壓皆已存在，拒絕匯入。', !accepted);
    }

    async function requestPreview(keepModel) {
        const version = ++previewVersion;
        const data = new FormData(form);
        if (!keepModel) data.delete('confirm_model');
        data.append('action', 'preview');
        submit.disabled = true;
        setStatus(keepModel ? '正在重新檢查型號…' : '正在檢查匯入資料…');
        try {
            const response = await fetch(form.action, {method: 'POST', body: data});
            if (!response.headers.get('content-type')?.includes('application/json')) {
                throw new Error('無法檢查匯入資料，請確認登入狀態後重試。');
            }
            const result = await response.json();
            if (version !== previewVersion) return;
            if (!response.ok) throw new Error((result.errors || []).join('\n'));
            render(result, keepModel);
        } catch (error) {
            if (version !== previewVersion) return;
            setStatus(error.message || '檢查失敗，請重新選擇檔案。', true);
            submit.disabled = keepModel ? true : !inputsReady();
        }
    }

    function namesValid() {
        if (!confirmModel.value.trim()) return 'IC 型號不可空白。';
        return '';
    }

    function changed() {
        resetPreview();
        setStatus('');
        submit.disabled = !inputsReady();
    }

    fileInput.addEventListener('change', updateFile);
    worksheet.addEventListener('change', changed);
    for (const name of ['voltage', 'source']) form.elements[name]?.addEventListener('input', changed);
    confirmModel?.addEventListener('input', () => {
        clearTimeout(modelTimer);
        submit.disabled = true;
        if (!confirmModel.value.trim()) {
            setStatus('IC 型號不可空白。', true);
            return;
        }
        modelTimer = setTimeout(() => requestPreview(true), 400);
    });
    back?.addEventListener('click', () => {
        changed();
        fileInput.focus?.();
    });
    form.addEventListener('submit', event => {
        if (submit.disabled) {
            event.preventDefault();
            return;
        }
        if (!preview) {
            event.preventDefault();
            requestPreview(false);
            return;
        }
        const problem = namesValid();
        if (problem) {
            event.preventDefault();
            setStatus(problem, true);
        }
    });
    updateFile();
})();
