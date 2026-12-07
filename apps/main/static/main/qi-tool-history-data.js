// ─── 9. 歷史數據：機型資料卡 ───
// 機型規格由管理者在「歷史數據管理」頁新增或匯入，存於資料庫，由模板以 json_script（#qi-history）提供。
// 歷史數據（含線圈圖面）只提供給量測者本人；伺服器只會送出目前登入者自己的紀錄。
const HIST_VIEW = document.getElementById('view-history');
const HIST_CAN_MANAGE = HIST_VIEW?.dataset?.canManage === '1';
const HIST_USER_ID = HIST_VIEW?.dataset?.userId || '';
const HIST_USER_NAME = HIST_VIEW?.dataset?.userName || '';
// 只有新增該筆數據的量測人員可編輯；沒有量測人員的舊資料仍開放給管理者（伺服器端同樣檢查）。
function canEditHistory(item) {
    return HIST_CAN_MANAGE && (!item.measuredBy || item.measuredBy === HIST_USER_ID);
}
const COIL_PLACEHOLDER_SVG = 'data:image/svg+xml;utf8,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="90" height="90"><rect width="90" height="90" fill="#f1f5f9"/><text x="45" y="40" font-size="11" text-anchor="middle" fill="#94a3b8" font-family="sans-serif">尚未上傳</text><text x="45" y="56" font-size="20" text-anchor="middle" fill="#cbd5e1">📷</text></svg>`);

const HISTORY_DB = JSON.parse(document.getElementById('qi-history')?.textContent || '[]');
