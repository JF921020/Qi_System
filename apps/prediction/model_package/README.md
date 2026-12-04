# 八款模型整合包

支援ACP925、ACP212、ACP569、ACP367、BCP008、BCP003、BHC2504、BHC2505，依請求中的coil_model選擇對應模型。

模型已訓練完成，使用Python3.12。請保留本資料夾內的runtime、模型檔、JSON設定與範例，整套複製到需要呼叫模型的電腦或伺服器。

## 安裝與呼叫

```powershell
python -m pip install -r requirements.txt
python predict.py --list
python predict.py --schema --coil ACP925
python predict.py --input examples/ACP925_request.json --output result.json
```

在Python中也能使用 `from predict import predict`，再以 `predict(request_dict)` 呼叫。輸入與整合包採用相同JSON格式，必要欄位依型號schema標示。

每個請求需提供request_id、coil_model及inputs，可選擇model_id鎖定版本。未知型號、錯誤版本、缺少必要值或模型檔損壞會回傳明確錯誤。完整結果可查看status、model_status、model_id、coil_physics_efficiency_pct、coil_correction_pp和coil_predicted_efficiency_pct。

## 數值與假設

此模型以100筆合成資料建立。範例也是已儲存的模擬資料，來源標示保留在model_info.json及assumptions.json。各款權重、特徵順序、profile和前處理分別保存。效率結果是線圈模擬估算，實測效率校正仍待量測資料。

超出已收錄的規格或訓練範圍時仍可推算，差異會記錄在回傳內容。ACP925的獨立尺寸差異也會顯示提示。固定情境、資料缺漏及物理不合理條件仍會檢查。

## 平台對接

平台可直接import本腳本或以命令列傳入JSON檔案，需自行接上平台現有的型號及欄位資料。這份包包含模型推論功能，網頁介面與網站部署另由平台維護者整合。
