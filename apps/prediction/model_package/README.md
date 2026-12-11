# QI 線圈效率模型（最終版）

八款型號（ACP925、ACP212、ACP569、ACP367、BCP008、BCP003、BHC2504、BHC2505）放在同一個資料夾。它們用同一種模型格式，由同一個 `predict.py` 預測。每次預測都附 **MAE 精度聲明**，也可以用合成資料或歷史 Excel **自動重新訓練**。

MAE 放在哪裡、怎麼算、平台怎麼取值，見 [交接說明.md](交接說明.md)。

## 安裝

```powershell
python -m pip install -r requirements.txt
```

## 預測

```powershell
python predict.py --list
python predict.py --schema --coil ACP925
python predict.py --input examples/ACP925_request.json --output result.json
```

結果中的 `accuracy.statement_zh` 是整段精度聲明，`accuracy.ai_corrected.mae_pp` 是 AI 修正值的 MAE。Python 也可以 `from predict import predict` 後呼叫 `predict(request_dict)`。

## 訓練

```powershell
# 各型號目前使用的版本與 MAE
python train.py list

# 1. 合成資料重訓：依規格產生 100 筆合成資料、留一驗證，完成後自動啟用
python train.py synthetic --coil ACP212 --accept-assumptions
python train.py synthetic --coil all --accept-assumptions

# 2. 歷史 Excel 訓練：用檔案裡的「線圈效率 (%)」當對照效率
python train.py excel --coil ACP212 --data history.xlsx --reference-source "實測"
python train.py register --folder runtime/runs/<run-id>/ACP212     # 看過 MAE 再啟用
#   或加上 --activate 直接啟用；效率欄確定是實測值時再加 --measured

# 版本管理：列出、切換（還原）
python train.py versions --coil ACP212
python train.py activate --coil ACP212 --version 489b48c28838
```

- Excel 格式見 `examples/歷史資料訓練範本.xlsx`，也可以直接用平台匯出的歷史數據 Excel。
- 兩種訓練產生的版本格式相同，都存在 `runtime/model_store/<型號>/<版本>/`，都有自己的 `metrics.json`（MAE）。
- 舊版本不會被刪除，可以隨時切回。
- 訓練紀錄（資料、逐筆留一預測、圖表）在 `runtime/runs/`，已列入 `.gitignore`。

## 測試

```powershell
python -m unittest -v tests/test_final.py
```

測試都在暫存副本上執行，不會改到這裡的模型。

## 重要限制

- 目前八款都是合成資料模型：MAE 是對「理論公式加上假設損耗」的合成參考值算的，不是對真實線圈的誤差。
- 用 Excel 訓練時，MAE 的意義取決於效率欄的來源；`--reference-source` 會寫進精度聲明。
- MAE 是模型整體的驗證成績，不是單次預測的誤差，也不是信賴區間。
