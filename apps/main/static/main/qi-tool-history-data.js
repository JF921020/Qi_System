// ─── 9. 歷史數據：機型資料卡 ───
// 機型規格由管理者在「歷史數據管理」頁新增或匯入，存於資料庫，由模板以 json_script（#qi-history）提供。
// 線圈圖面存在資料庫，由需登入的 view 提供；未登入時 images 為空陣列，畫面改顯示「登入後檢視」。
const HIST_VIEW = document.getElementById('view-history');
const HIST_CAN_VIEW_IMAGES = HIST_VIEW?.dataset?.canViewImages === '1';
const HIST_CAN_MANAGE = HIST_VIEW?.dataset?.canManage === '1';
const COIL_LOGIN_PLACEHOLDER_SVG = 'data:image/svg+xml;utf8,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="90" height="90"><rect width="90" height="90" fill="#f1f5f9"/><text x="45" y="40" font-size="11" text-anchor="middle" fill="#94a3b8" font-family="sans-serif">登入後檢視</text><text x="45" y="56" font-size="20" text-anchor="middle" fill="#cbd5e1">🔒</text></svg>`);
const COIL_PLACEHOLDER_SVG = 'data:image/svg+xml;utf8,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="90" height="90"><rect width="90" height="90" fill="#f1f5f9"/><text x="45" y="40" font-size="11" text-anchor="middle" fill="#94a3b8" font-family="sans-serif">尚未上傳</text><text x="45" y="56" font-size="20" text-anchor="middle" fill="#cbd5e1">📷</text></svg>`);

const HISTORY_DB = JSON.parse(document.getElementById('qi-history')?.textContent || '[]');
