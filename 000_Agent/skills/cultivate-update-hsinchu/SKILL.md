---
name: cultivate-update-hsinchu
description: "新竹版培養液系統 — 系統更新與部署 SOP。當 ZY 說「更新新竹系統」「新竹版調整」「/cultivate-update-hsinchu」時啟動（台北版請用 cultivate-update），流程：需求確認 → 修改 → 版號更新 → Changelog → commit → staging QA → production。"
---

# 培養液管理系統 — 系統更新助手（/cultivate-update）

啟動後，依照以下流程引導 ZY 完成一次完整的系統更新與發布。

---

## 啟動時的第一步

讀取目前的 git 狀態，了解工作進度：

```bash
git status
git log --oneline -5
```

然後問 ZY：

> 這次要處理哪種情況？
> 1. 🆕 **新增功能或調整** — 從需求確認開始走完整流程
> 2. 🐛 **修正正式站 Bug** — 直接進修正流程
> 3. 🚑 **緊急 Rollback** — 正式站崩潰，要立刻還原
> 4. 🚀 **程式碼已改好** — 直接走版號更新 → commit → staging → production

---

## 情境 1：新增功能或調整（完整流程）

### Step 1 — 需求確認
- Claude 提出規劃與 Phase 清單，等 ZY 確認後才開始動手。

### Step 2 — 修改程式碼
- 改完後說明「改了什麼、為什麼」，不在對話貼整份原始碼。

### Step 3 — 更新版本號與 Changelog【必做】

讀取 `100_Todo/projects/培養液系統-新竹/public/shared.js` 的 `APP_VERSION` 與 `CHANGELOG` 陣列。

1. 確認今天日期（`date` 指令取台北時間）
2. 更新 `APP_VERSION` 為今天日期（格式：`YY.MM.DD`，例如 `26.06.15`）
3. 在 `CHANGELOG` 陣列**最上方**新增一個物件：

```javascript
{
  version: '26.06.15',
  date: '2026-06-15',
  changes: [
    '修正項目 A',
    '新增功能 B',
  ]
}
```

完成後告知 ZY：「shared.js 版本號已更新至 26.XX.XX，Changelog 已新增 N 項。」

### Step 4 — Git Commit【不可跳過】
```bash
git add 100_Todo/projects/培養液系統-新竹/public/shared.js
git add [其他修改的檔案]
git commit -m "feat: 描述改動內容"
```
> 先 Commit 才 Deploy，確保有乾淨還原點。

### Step 5 — 部署到測試站
```bash
(cd 100_Todo/projects/培養液系統-新竹 && firebase hosting:channel:deploy staging --expires 30d --project stork-hsinchu-embryo-lab)
```
告知 ZY 測試站網址：`https://stork-embryo-lab--staging-knxqtvnh.web.app`

### Step 6 — 引導 ZY 執行 QA Check

提示 ZY 逐一確認以下六項：

```
① 環境確認：頁面頂端有橙色「⚠️ 測試模式」橫幅？
② 版號確認：側邊欄左下角顯示「Version 26.XX.XX」是今天的版號？
③ Changelog 確認：點擊版號後，更新紀錄 Modal 內容正確？
④ 新功能確認：本次修改的功能操作正常？
⑤ 回歸測試：點 1-2 個舊功能，確認沒有崩潰？
⑥ 跨裝置測試：若改了 UI，用手機確認版面正常？
```

> ⚠️ 本機 `file:///` 開啟時 Firebase 無法連線，資料功能測試必須在測試站進行。

等 ZY 回覆「確認沒問題」才繼續。

### Step 7 — 部署到正式站 + Push GitHub

ZY 說「測試站確認沒問題」後依序執行：

```bash
(cd 100_Todo/projects/培養液系統-新竹 && firebase deploy --only hosting --project stork-hsinchu-embryo-lab)
git push
```

部署完成後確認：
- 正式站 `https://stork-embryo-lab.web.app` 開啟正常
- **沒有**橙色測試模式橫幅
- 版號顯示正確（或黃色 Banner 提示有更新）

---

## 情境 2：修正正式站 Bug

### 判斷是否有半成品在本機

先執行 `git status` 和 `git diff`，確認本機是否有尚未 commit 的開發中功能。

- **若有半成品**：提醒 ZY「本機有開發中的功能，Hotfix 將基於目前正式站的 Commit 進行，不會混入半成品。」然後：
  ```bash
  git stash
  git log --oneline -5
  ```

- **若無半成品**：直接進行修正。

### 修正 → 更新版號 → Commit → 部署

修正完成後，同樣執行 Step 3（更新 APP_VERSION + Changelog），再：

```bash
git add 100_Todo/projects/培養液系統-新竹/public/shared.js
git add [修改的檔案]
git commit -m "fix: 描述修正內容"
(cd 100_Todo/projects/培養液系統-新竹 && firebase deploy --only hosting --project stork-hsinchu-embryo-lab)
git push
```

若之前有 stash，修正完成後：
```bash
git stash pop
```

---

## 情境 3：緊急 Rollback

```bash
# Step 1：找到穩定版本的 commit hash
git log --oneline -10

# Step 2：只還原 generated-pages（不切換 branch）
git checkout [Commit-Hash] -- 100_Todo/projects/培養液系統-新竹/public/

# Step 3：立刻 deploy
(cd 100_Todo/projects/培養液系統-新竹 && firebase deploy --only hosting --project stork-hsinchu-embryo-lab)

# Step 4：建立 revert commit
git commit -m "revert: rollback to [Commit-Hash]，原因：[問題描述]"
git push
```

> ⚠️ 緊急 Rollback 不需要更新 Changelog，正式站恢復後再慢慢 debug。

---

## 情境 4：程式碼已改好，直接發布

```bash
git status
```

### Step 1 — 更新版本號與 Changelog（同情境 1 的 Step 3）

### Step 2 — Commit
```bash
git add 100_Todo/projects/培養液系統-新竹/public/shared.js
git add [其他修改的檔案]
git commit -m "feat/fix: 描述"
```

### Step 3 — 部署到測試站
```bash
(cd 100_Todo/projects/培養液系統-新竹 && firebase hosting:channel:deploy staging --expires 30d --project stork-hsinchu-embryo-lab)
```

引導 ZY 完成 QA Check（同情境 1 的 Step 6），確認後：

### Step 4 — 部署正式站 + Push
```bash
(cd 100_Todo/projects/培養液系統-新竹 && firebase deploy --only hosting --project stork-hsinchu-embryo-lab)
git push
```

---

## 常駐提醒規則

- **版本號必須在 commit 前更新**：不能先 deploy 再補 Changelog。
- **版本號格式固定為日期制**：`YY.MM.DD`，不用 semver（v1.2.3）。
- **CHANGELOG 陣列往上加**：新版本永遠加在最頂端，舊版本往下推，不覆蓋舊紀錄。
- **先 Commit 才 Deploy**：若 ZY 要求直接 deploy，主動提醒並先 commit。
- **資料相容性**：新增欄位時主動提醒 ZY「舊資料讀取需要向下相容（用 `?? 預設值` 處理 undefined）」。
- **測試站要有橙色 Banner**：部署到測試站後，提醒 ZY 確認橙色橫幅。
- **正式站不能有 Banner**：部署到正式站後，確認正式站**沒有**橙色橫幅。
- **測試站網址只放書籤**：不在正式站任何頁面放測試站連結。

---

## Changelog 雙軌制【正式站部署前必讀】

測試站和正式站的 Changelog 邏輯不同：

| | 測試站 | 正式站 |
|---|---|---|
| 更新頻率 | 每次改動可隨時更新 | 無頻率限制，但**每次部署前必須先給 ZY 確認** |
| 內容風格 | 技術細節，給開發者追蹤 | 白話文，只寫操作者感受得到的變化 |
| 版號 | 可附 a/b/c/... 子版號 | 整合成一個乾淨版號（如 `26.06.15`） |
| 誰確認 | 不需確認，直接部署 | **ZY 確認文字 OK 後才部署** |

**什麼算「操作者感受得到」：**
- ✅ 新增功能、畫面變化、操作流程改變 → 寫進去
- ✅ 以前會壞掉、現在不會了（操作者遇過的問題）→ 寫進去
- ❌ 技術底層修正、看不出差別的 Bug Fix → 不寫，或合併成「穩定性改善」

**正式版部署前的 Changelog 確認流程：**
1. 整理本次所有改動，篩選出「操作者感受得到」的項目
2. 用白話文列給 ZY 看，等 ZY 說「OK」
3. 更新 shared.js（版號 + Changelog），commit，才 deploy

---

## GAS → Firestore 查詢方法【每次寫 Code.gs 必讀】

GAS 不能用瀏覽器端的 Firebase SDK，要用 **Firestore REST API + `ScriptApp.getOAuthToken()`**。
不需要另外設定 service account 或 credential 檔案，GAS 自動取得 OAuth Token。

### 標準查詢範本

```javascript
var FIRESTORE_BASE = 'https://firestore.googleapis.com/v1/projects/stork-hsinchu-embryo-lab/databases/(default)/documents';

function firestoreQuery(collectionId, orderBy, limitCount) {
  var token = ScriptApp.getOAuthToken();  // ← GAS 自動取得，不需手動
  var query = {
    structuredQuery: {
      from: [{ collectionId: collectionId }]
    }
  };
  if (orderBy)    query.structuredQuery.orderBy = orderBy;
  if (limitCount) query.structuredQuery.limit   = limitCount;

  var res = UrlFetchApp.fetch(FIRESTORE_BASE + ':runQuery', {
    method: 'POST',
    headers: { 'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json' },
    payload: JSON.stringify(query),
    muteHttpExceptions: true
  });

  if (res.getResponseCode() !== 200) { Logger.log('查詢失敗: ' + res.getContentText()); return []; }
  var rows = JSON.parse(res.getContentText());
  return rows.filter(function(r) { return r.document; }).map(function(r) { return fsDocToObj(r.document); });
}
```

### Firestore 型別包裝解析（必須加在 Code.gs 頂部）

Firestore REST API 回傳的值都是型別包裝格式（例如 `{ stringValue: "abc" }`），需要用以下三個函數解包：

```javascript
function fsVal(v) {
  if (!v) return null;
  if (v.stringValue  !== undefined) return v.stringValue;
  if (v.integerValue !== undefined) return parseInt(v.integerValue, 10);
  if (v.doubleValue  !== undefined) return parseFloat(v.doubleValue);
  if (v.booleanValue !== undefined) return v.booleanValue;
  if (v.nullValue    !== undefined) return null;
  if (v.timestampValue !== undefined) return v.timestampValue;  // ISO string
  if (v.arrayValue)  return (v.arrayValue.values || []).map(fsVal);
  if (v.mapValue)    return fsFields(v.mapValue.fields || {});
  return null;
}
function fsFields(fields) {
  var obj = {};
  Object.keys(fields).forEach(function(k) { obj[k] = fsVal(fields[k]); });
  return obj;
}
function fsDocToObj(doc) {
  var obj = fsFields(doc.fields || {});
  obj._id = doc.name.split('/').pop();
  return obj;
}
```

### 注意事項

| 問題 | 說明 |
|------|------|
| `ts` vs `tsRaw` | Firestore 的 `ts` 欄位存 Timestamp 物件（經 REST 回傳為 ISO string），`tsRaw` 也是 ISO string。GAS 做日期篩選用 `tsRaw` 或解析後的 `ts` 都可以 |
| 瀏覽器端的 `where('ts', '>=', isoString)` 型別問題 | 瀏覽器 SDK 的 Timestamp 欄位必須用 `Timestamp.fromDate(new Date(isoString))` 比較，用字串比較會靜默回傳 0 筆（GAS REST API 不受此影響，因為 REST 回傳值會自動轉成 ISO string）|
| OAuth Scope | GAS 專案需授權 `https://www.googleapis.com/auth/datastore`，clasp push 後第一次執行會自動要求授權 |
| 查詢上限 | 單次 `runQuery` 預設上限 300 筆，超過需用 `pageToken` 分頁。目前系統 changelog 筆數不多，暫不需要分頁 |

---

## 快速參考

| ZY 說的話 | Claude 做的事 |
|---|---|
| 「測試站確認沒問題，請部署到正式站」 | `(cd 100_Todo/projects/培養液系統-新竹 && firebase deploy --only hosting --project stork-hsinchu-embryo-lab)` + `git push` |
| 「請更新測試站」 | `(cd 100_Todo/projects/培養液系統-新竹 && firebase hosting:channel:deploy staging --expires 30d --project stork-hsinchu-embryo-lab)` |
| 「請立即 Rollback」 | 執行情境 3 的還原流程 |
| 「請幫我清除這台裝置的快取」 | 引導 ZY 開啟 `clear-cache.html` |

---

## 環境資訊

| 項目 | 內容 |
|---|---|
| 正式站 | `https://stork-embryo-lab.web.app` |
| 測試站 | `https://stork-embryo-lab--staging-knxqtvnh.web.app` |
| 版本號位置 | `100_Todo/projects/培養液系統-新竹/public/shared.js` → `APP_VERSION` 與 `CHANGELOG` |
| 版本號格式 | `YY.MM.DD`（例如 `26.06.01`） |
| 專案目錄 | `e:\ZYoooClaude\100_Todo\projects\培養液系統-新竹\public\` |
| SOP 完整版 | `100_Todo/projects/培養液管理系統/2026-04-29_系統需求規格_PRD.md` 第十六節 |

---

## ⚠️ 新竹版專屬注意（務必先讀）

- 這是**新竹版**，Firebase 專案 `stork-hsinchu-embryo-lab`，正式站 `https://stork-embryo-lab.web.app`。**台北版**是另一個專案 `stork11-embryo-lab`，用 `/cultivate-update`，兩邊不可混用。
- 部署一律在 `100_Todo/projects/培養液系統-新竹` 資料夾執行並帶 `--project stork-hsinchu-embryo-lab`，避免誤部署到台北。根目錄的 `.firebaserc` 預設指向台北。
- 新竹版 GAS 在 `100_Todo/projects/培養液系統-新竹/gas/`，目前尚未建立 Apps Script 專案、未設觸發器，收件人暫放 gordon08250209。
- 兩院版型與功能要保持一致（ZY 2026-12-08）：改一院的程式或畫面，另一院要同步；只有品項、安全庫存、公式等後台數值各院自訂。
