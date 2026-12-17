// firebase-service.js  v2 — Phase 9a 雙軌服務
//
// ⚠️  已知限制（Phase 9a 接受，Phase 9b 解決）：
//   1. 斷線時資料存 localStorage，連線恢復後「不會」自動補推回 Firestore。
//      → Phase 9b 改用 enableIndexedDbPersistence，讓 Firebase 引擎處理離線同步。
//   2. 快照類資料（gupan/beipan/pandian）以日期為 Document ID，同日多人修改
//      會發生 Last-Write-Wins 靜默覆蓋。
//      → Phase 9b 引入 Firestore Transaction 解決。
//   3. Security Rules 目前全開，上線前必須收緊（App Check 或 Auth）。

import { initializeApp } from "https://www.gstatic.com/firebasejs/10.12.2/firebase-app.js";
import {
  getFirestore, collection, doc,
  setDoc, getDoc, getDocs, updateDoc, deleteDoc,
  query, orderBy, limit, where,
  serverTimestamp, Timestamp, arrayUnion, onSnapshot, runTransaction
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-firestore.js";
import {
  getAuth, signInAnonymously, signOut, onAuthStateChanged,
  GoogleAuthProvider, signInWithPopup
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";

// ─── Firebase Config（從 Console 複製貼上）─────────────────────
// 步驟：https://console.firebase.google.com → 專案設定 → Your apps → Web App → firebaseConfig
const FIREBASE_CONFIG = {
  apiKey: "AIzaSyDqhnJpTErVldpQcZRD_TrmxHHkHrLAeDo",
  authDomain: "stork-hsinchu-embryo-lab.firebaseapp.com",
  projectId: "stork-hsinchu-embryo-lab",
  storageBucket: "stork-hsinchu-embryo-lab.firebasestorage.app",
  messagingSenderId: "265300422945",
  appId: "1:265300422945:web:f25147b3f7b788c9420e60"
};

// ─── 環境偵測：正式站 vs 測試站 ────────────────────────────────
// __demo_mode__ localStorage flag 可在正式站強制切換至 test_ collection（供 Demo 展示用）
const _hostIsProd = location.hostname === 'stork-embryo-lab.web.app'
                 || location.hostname === 'stork-embryo-lab.firebaseapp.com';
const IS_PROD = _hostIsProd && localStorage.getItem('__demo_mode__') !== '1';
const DB_PREFIX = IS_PROD ? '' : 'test_';
const COLLECTIONS = {
  changelog:       DB_PREFIX + 'kucun_changelog',
  jinhuo:          DB_PREFIX + 'jinhuo_records',
  orders:          DB_PREFIX + 'orders',
  pandian:         DB_PREFIX + 'pandian_snapshots',
  beipan:          DB_PREFIX + 'beipan_snapshots',
  gupan_snapshots: DB_PREFIX + 'gupan_snapshots',
  gupan_drafts:    DB_PREFIX + 'gupan_drafts',
  beipan_lock:     DB_PREFIX + 'beipan_lock',
  beipan_drafts:   DB_PREFIX + 'beipan_drafts',
  staff_config:    DB_PREFIX + 'staff_config',
  products_config: DB_PREFIX + 'products_config',
  pandian_groups:  DB_PREFIX + 'pandian_groups',
  dish_config:     DB_PREFIX + 'dish_config',
  reagent_formula_config: DB_PREFIX + 'reagent_formula_config',
  bulk_formula_config: DB_PREFIX + 'bulk_formula_config',
  global_settings: DB_PREFIX + 'global_settings',
  vendors_config: DB_PREFIX + 'vendors_config',
  // admins 不分正式/測試站，帳號權限與環境無關
  admins:          'admins',
};
window._isTestEnv = !IS_PROD;

// ─── 初始化 ────────────────────────────────────────────────────
let _db = null;
let _fsReady = false;
let _authApp = null;

export async function initFirebaseApp() {
  try {
    const app = initializeApp(FIREBASE_CONFIG);
    _db = getFirestore(app);
    _authApp = app;
    const auth = getAuth(app);
    await signInAnonymously(auth);  // 確保 auth token 就位後才開放 Firestore 讀寫
    _fsReady = true;
    console.log("[Firebase] Firestore + 匿名登入 成功");
  } catch (err) {
    _fsReady = false;
    console.warn("[Firebase] 初始化失敗，降級至 localStorage", err);
  }
}

export function isFirestoreAvailable() {
  return _fsReady && _db !== null;
}

// ─── 雙軌寫入核心 ──────────────────────────────────────────────
// ⚠️ 斷線時 Firestore 失敗，localStorage 有資料但不自動補推
async function dualWrite(localKey, localData, firestoreFn) {
  try {
    const raw = localStorage.getItem(localKey);
    const existing = JSON.parse(raw || "[]");
    if (Array.isArray(existing)) {
      const idx = existing.findIndex(x => x.id === localData.id);
      if (idx >= 0) existing[idx] = localData;
      else existing.push(localData);
      localStorage.setItem(localKey, JSON.stringify(existing));
    } else {
      localStorage.setItem(localKey, JSON.stringify(localData));
    }
  } catch (e) {
    console.warn("[dualWrite] localStorage 寫入失敗", e);
  }

  if (isFirestoreAvailable()) {
    try {
      await firestoreFn(_db);
    } catch (e) {
      console.warn("[dualWrite] Firestore 寫入失敗，⚠️ 資料僅存 localStorage，不會自動補推", e);
    }
  }
}

// ─── 通用讀取：優先 Firestore，降級 localStorage ───────────────
async function fsGetOrFallback(localKey, firestoreFn, fallbackDefault = []) {
  if (isFirestoreAvailable()) {
    try {
      const result = await firestoreFn(_db);
      // Firestore 讀取成功後同步回 localStorage，確保快取不陳舊
      try { localStorage.setItem(localKey, JSON.stringify(result)); } catch(e) {}
      return result;
    } catch (e) {
      console.warn("[fsGetOrFallback] Firestore 讀取失敗，使用 localStorage", e);
    }
  }
  return JSON.parse(localStorage.getItem(localKey) || JSON.stringify(fallbackDefault));
}

// ─── 工具：安全寫入 createdAt（只在第一次建立時設定）──────────
async function buildPayloadWithTimestamps(db, collectionName, docId, data) {
  const ref = doc(db, collectionName, docId);
  const snap = await getDoc(ref);
  const payload = { ...data, updatedAt: serverTimestamp() };
  if (!snap.exists()) payload.createdAt = serverTimestamp();
  return { ref, payload };
}

// ─── orders ───────────────────────────────────────────────────
export async function saveOrder(orderObj) {
  await dualWrite("order-history", orderObj, async (db) => {
    const { ref, payload } = await buildPayloadWithTimestamps(db, COLLECTIONS.orders, orderObj.id, orderObj);
    await setDoc(ref, payload, { merge: true });
  });
}

export async function getOrders() {
  return fsGetOrFallback("order-history", async (db) => {
    const snap = await getDocs(query(collection(db, COLLECTIONS.orders), orderBy("date", "desc")));
    return snap.docs.map(d => d.data());
  });
}

export async function updateOrderStatus(orderId, status) {
  try {
    if (isFirestoreAvailable()) {
      await updateDoc(doc(_db, COLLECTIONS.orders, orderId), { status, updatedAt: serverTimestamp() });
    }
    const orders = JSON.parse(localStorage.getItem("order-history") || "[]");
    const idx = orders.findIndex(o => o.id === orderId);
    if (idx >= 0) { orders[idx].status = status; localStorage.setItem("order-history", JSON.stringify(orders)); }
  } catch (e) { console.warn("[updateOrderStatus]", e); }
}

// ─── jinhuo_records ───────────────────────────────────────────
export async function saveJinhuoRecord(recordObj) {
  await dualWrite("jinhuo-records", recordObj, async (db) => {
    const { ref, payload } = await buildPayloadWithTimestamps(db, COLLECTIONS.jinhuo, recordObj.id, recordObj);
    await setDoc(ref, payload, { merge: true });
  });
}

export async function getJinhuoRecords() {
  return fsGetOrFallback("jinhuo-records", async (db) => {
    const snap = await getDocs(query(collection(db, COLLECTIONS.jinhuo), orderBy("receivedAt", "desc")));
    return snap.docs.map(d => d.data());
  });
}

// logObj 為必填：{ productId, productName, lotNumber, qty, unit, vendor }
// 強綁定設計：作廢 + 稽核日誌封裝在同一個函數，UI 層不需另外呼叫 appendKucunLog
export async function voidJinhuoRecord(recordId, voidedBy, voidReason, logObj) {
  const historyEntry = {
    changedAt: new Date().toISOString(),
    changedBy: voidedBy,
    changes: [{ field: "status", from: "正常", to: "作廢" }],
    reason: voidReason
  };
  try {
    if (isFirestoreAvailable()) {
      await updateDoc(doc(_db, COLLECTIONS.jinhuo, recordId), {
        isVoided: true, voidedBy, voidReason,
        updatedAt: serverTimestamp(),
        history: arrayUnion(historyEntry)
      });
    }
    const records = JSON.parse(localStorage.getItem("jinhuo-records") || "[]");
    const idx = records.findIndex(r => r.id === recordId);
    if (idx >= 0) {
      Object.assign(records[idx], { isVoided: true, voidedBy, voidReason });
      records[idx].history = [...(records[idx].history || []), historyEntry];
      localStorage.setItem("jinhuo-records", JSON.stringify(records));
    }
  } catch (e) { console.warn("[voidJinhuoRecord]", e); }

  await appendKucunLog({
    id: `${Date.now()}-void`,
    ts: new Date().toISOString(),
    source: "void",
    action: "void",
    ...logObj,
    note: `作廢進貨紀錄 ${recordId}：${voidReason}`
  });
}

// ─── kucun_changelog（append-only，稽核軌跡，不能修改）─────────
export async function appendKucunLog(logObj) {
  try {
    const existing = JSON.parse(localStorage.getItem("kucun-changelog") || "[]");
    existing.push(logObj);
    localStorage.setItem("kucun-changelog", JSON.stringify(existing));
  } catch (e) { console.warn("[appendKucunLog] localStorage 失敗", e); }

  if (isFirestoreAvailable()) {
    try {
      const ref = doc(_db, COLLECTIONS.changelog, logObj.id);
      await setDoc(ref, {
        ...logObj,
        ts: Timestamp.fromDate(new Date(logObj.ts)),
        tsRaw: logObj.ts
      });
    } catch (e) { console.warn("[appendKucunLog] Firestore 失敗", e); }
  }
}

export async function deleteKucunLogEntries(ids = []) {
  if (!ids.length) return;
  // localStorage 同步刪除
  try {
    const existing = JSON.parse(localStorage.getItem("kucun-changelog") || "[]");
    const filtered = existing.filter(e => !ids.includes(e.id));
    localStorage.setItem("kucun-changelog", JSON.stringify(filtered));
  } catch (e) { console.warn("[deleteKucunLogEntries] localStorage 失敗", e); }
  // Firestore 刪除
  if (isFirestoreAvailable()) {
    await Promise.all(ids.map(id => deleteDoc(doc(_db, COLLECTIONS.changelog, id)).catch(e => console.warn("[deleteKucunLogEntries] 刪除失敗", id, e))));
  }
}

export async function getKucunChangelog(productId = null, limitCount = 200) {
  return fsGetOrFallback("kucun-changelog", async (db) => {
    let q = query(collection(db, COLLECTIONS.changelog), orderBy("ts", "desc"), limit(limitCount));
    if (productId) q = query(collection(db, COLLECTIONS.changelog),
      where("productId", "==", productId), orderBy("ts", "desc"), limit(limitCount));
    const snap = await getDocs(q);
    return snap.docs.map(d => {
      const data = d.data();
      // ts 存成 Firestore Timestamp，讀回時轉成 ISO string
      if (data.ts && typeof data.ts !== 'string') {
        data.ts = data.tsRaw || data.ts.toDate().toISOString();
      }
      return data;
    });
  });
}

export async function getKucunChangelogByRange(fromIso, toIso) {
  try {
    const db = _db || (isFirestoreAvailable() ? _db : null);
    if (!db) return JSON.parse(localStorage.getItem('kucun-changelog') || '[]');
    const q = query(
      collection(db, COLLECTIONS.changelog),
      where('ts', '>=', Timestamp.fromDate(new Date(fromIso))),
      where('ts', '<=', Timestamp.fromDate(new Date(toIso))),
      orderBy('ts', 'desc')
    );
    const snap = await getDocs(q);
    return snap.docs.map(d => {
      const data = d.data();
      if (data.ts && typeof data.ts !== 'string') {
        data.ts = data.tsRaw || data.ts.toDate().toISOString();
      }
      return data;
    });
  } catch(e) {
    console.warn('[getKucunChangelogByRange]', e);
    return [];
  }
}

export async function getManualKucunLogsAfter(afterIso) {
  if (!afterIso) return [];
  try {
    const db = _db || (isFirestoreAvailable() ? _db : null);
    if (!db) return [];
    const q = query(collection(db, COLLECTIONS.changelog), where('source', '==', 'manual'));
    const snap = await getDocs(q);
    return snap.docs
      .map(d => d.data())
      .filter(e => {
        const logTime = e.tsRaw ||
                        (typeof e.ts === 'string' ? e.ts : e.ts?.toDate?.().toISOString()) ||
                        '';
        return (
          logTime > afterIso &&
          ['use', 'discard', 'adjust', 'lend', 'return'].includes(e.action) &&
          e.productId && e.lotNumber
        );
      });
  } catch (e) {
    console.warn('[getManualKucunLogsAfter]', e);
    return [];
  }
}

// ─── pandian_snapshots ────────────────────────────────────────
export async function savePandianSnapshot(snapshotObj) {
  const docId = snapshotObj.date.replace(/\//g, "-");
  await dualWrite("pandian-history", { ...snapshotObj, _docId: docId }, async (db) => {
    const { ref, payload } = await buildPayloadWithTimestamps(db, COLLECTIONS.pandian, docId, snapshotObj);
    await setDoc(ref, payload, { merge: true });
  });
  localStorage.setItem("pandian-result", JSON.stringify(snapshotObj));
}

export async function getLatestPandian() {
  if (isFirestoreAvailable()) {
    try {
      const snap = await getDocs(query(collection(_db, COLLECTIONS.pandian), orderBy("date", "desc"), limit(1)));
      if (!snap.empty) return snap.docs[0].data();
    } catch (e) { console.warn("[getLatestPandian]", e); }
  }
  return JSON.parse(localStorage.getItem("pandian-result") || "null");
}

export async function getPandianHistory() {
  return fsGetOrFallback("pandian-history", async (db) => {
    const snap = await getDocs(query(collection(db, COLLECTIONS.pandian), orderBy("date", "desc")));
    return snap.docs.map(d => d.data());
  });
}

// ─── beipan_snapshots ─────────────────────────────────────────
export async function saveBeipanSnapshot(snapshotObj) {
  const docId = snapshotObj.date.replace(/\//g, "-");
  // 備盤快照直接寫物件（不經 dualWrite，避免被包成陣列）
  try { localStorage.setItem("beipan-result", JSON.stringify(snapshotObj)); } catch(e) {}
  if (isFirestoreAvailable()) {
    try {
      const { ref, payload } = await buildPayloadWithTimestamps(_db, COLLECTIONS.beipan, docId, snapshotObj);
      await setDoc(ref, payload, { merge: true });
    } catch(e) {
      console.warn("[saveBeipanSnapshot] Firestore 寫入失敗，資料已存 localStorage", e);
    }
  }
}

export async function getLatestBeipan() {
  if (isFirestoreAvailable()) {
    const _td = new Date();
    const todayStr = `${_td.getFullYear()}-${String(_td.getMonth()+1).padStart(2,'0')}-${String(_td.getDate()).padStart(2,'0')}`;
    // 重試機制：冷啟動時 auth token 非同步傳遞給 Firestore，第一筆查詢可能失敗
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const snap = await getDocs(query(
          collection(_db, COLLECTIONS.beipan),
          where("date", "<=", todayStr),
          orderBy("date", "desc"),
          limit(5)
        ));
        if (!snap.empty) {
          const docs = snap.docs.map(d => d.data());
          // 防呆：跳過 batches 空陣列/異常的快照，改用最近一筆「有效」快照當基準
          // 避免單一次寫入異常（例如頁面沒讀到資料就送出）讓整批批號狀態被打回未開封
          const valid = docs.find(d => Array.isArray(d.batches) && d.batches.length > 0);
          const data = valid || docs[0];
          if (!valid) console.warn("[getLatestBeipan] 近 5 筆快照都沒有有效 batches，fallback 用最新一筆（可能是空的）：", data?.date);
          // Firebase 讀取成功時修復 localStorage，確保格式始終正確
          try { localStorage.setItem("beipan-result", JSON.stringify(data)); } catch(e) {}
          return data;
        }
        break; // 查詢成功但無結果，不重試
      } catch (e) {
        if (attempt === 0) {
          await new Promise(r => setTimeout(r, 700)); // 等待 Firestore 暖身後重試
        } else {
          console.warn("[getLatestBeipan]", e);
        }
      }
    }
  }
  const stored = JSON.parse(localStorage.getItem("beipan-result") || "null");
  if (Array.isArray(stored)) {
    return stored.sort((a, b) => (b.date || '').localeCompare(a.date || ''))[0] || null;
  }
  return stored;
}

export async function getBeipanHistory(limitCount = 5) {
  return fsGetOrFallback("beipan-result", async (db) => {
    const snap = await getDocs(query(
      collection(db, COLLECTIONS.beipan), orderBy("date", "desc"), limit(limitCount)
    ));
    return snap.docs.map(d => d.data());
  }, []);
}

// ─── gupan_snapshots ──────────────────────────────────────────
export async function saveGupanSnapshot(snapshotObj) {
  const docId = snapshotObj.date.replace(/\//g, "-");
  await dualWrite("gupan-confirmed", snapshotObj, async (db) => {
    const { ref, payload } = await buildPayloadWithTimestamps(db, COLLECTIONS.gupan_snapshots, docId, snapshotObj);
    await setDoc(ref, payload, { merge: true });
  });
}

export async function getLatestGupan() {
  if (isFirestoreAvailable()) {
    try {
      const snap = await getDocs(query(collection(_db, COLLECTIONS.gupan_snapshots), orderBy("date", "desc"), limit(1)));
      if (!snap.empty) return snap.docs[0].data();
    } catch (e) { console.warn("[getLatestGupan]", e); }
  }
  return JSON.parse(localStorage.getItem("gupan-confirmed") || "null");
}

export async function getGupanHistory(limitCount = 30) {
  return fsGetOrFallback("gupan-confirmed", async (db) => {
    const snap = await getDocs(query(collection(db, COLLECTIONS.gupan_snapshots), orderBy("date", "desc"), limit(limitCount)));
    return snap.docs.map(d => d.data());
  }, []);
}

// ─── gupan_drafts（跨裝置草稿同步）───────────────────────────
export async function saveGupanDraft(dateStr, payload) {
  try {
    localStorage.setItem("gupan-draft", JSON.stringify(payload));
  } catch(e) {}
  if (isFirestoreAvailable()) {
    // 不 catch：讓 Firestore 錯誤傳回給呼叫方，才能顯示正確的 UI 反饋
    await setDoc(doc(_db, COLLECTIONS.gupan_drafts, dateStr), {
      ...payload,
      savedAt: new Date().toISOString(),
    });
  }
}

export async function getGupanDraft(dateStr) {
  if (isFirestoreAvailable()) {
    try {
      const snap = await getDoc(doc(_db, COLLECTIONS.gupan_drafts, dateStr));
      if (snap.exists()) return snap.data();
    } catch(e) { console.warn("[getGupanDraft] Firestore 失敗", e); }
  }
  const local = JSON.parse(localStorage.getItem("gupan-draft") || "null");
  if (local?.date === dateStr) return local;
  return null;
}

export function subscribeGupanDraft(dateStr, callback) {
  if (!isFirestoreAvailable()) return null;
  return onSnapshot(
    doc(_db, COLLECTIONS.gupan_drafts, dateStr),
    (snap) => callback(snap.exists() ? snap.data() : null),
    (err) => console.warn("[subscribeGupanDraft] 訂閱失敗", err)
  );
}

// ── 備盤編輯互斥鎖 ────────────────────────────────────────────
// beipan_lock/{dateStr} = { date, lockedBy, lockedAt }
// acquireBeipanLock: 搶佔鎖定；若已被他人鎖定且未逾期則返回失敗
// force=true 時直接覆蓋（強制接手）
export async function acquireBeipanLock(dateStr, staffName, force = false) {
  if (!isFirestoreAvailable()) return { success: true }; // 離線時放行
  const lockRef = doc(_db, COLLECTIONS.beipan_lock, dateStr);
  const snap = await getDoc(lockRef);
  if (snap.exists() && !force) {
    const data = snap.data();
    const lockedAt = data.lockedAt?.toMillis?.() ?? 0;
    const ageMin = (Date.now() - lockedAt) / 60000;
    if (data.lockedBy !== staffName && ageMin < 20) {
      return { success: false, lockedBy: data.lockedBy, lockedAt, minutesAgo: Math.floor(ageMin) };
    }
  }
  await setDoc(lockRef, { date: dateStr, lockedBy: staffName, lockedAt: serverTimestamp() });
  return { success: true };
}

// 更新心跳（每 5 分鐘呼叫一次，讓鎖定不逾時）
export async function heartbeatBeipanLock(dateStr, staffName) {
  if (!isFirestoreAvailable()) return;
  const lockRef = doc(_db, COLLECTIONS.beipan_lock, dateStr);
  const snap = await getDoc(lockRef);
  if (snap.exists() && snap.data().lockedBy === staffName) {
    await updateDoc(lockRef, { lockedAt: serverTimestamp() });
  }
}

// 釋放鎖定（關閉頁面或送出完成時呼叫）
export async function releaseBeipanLock(dateStr, staffName) {
  if (!isFirestoreAvailable()) return;
  const lockRef = doc(_db, COLLECTIONS.beipan_lock, dateStr);
  const snap = await getDoc(lockRef);
  if (snap.exists() && snap.data().lockedBy === staffName) {
    await deleteDoc(lockRef);
  }
}

// 訂閱鎖定狀態變化（即時回呼）
export function subscribeBeipanLock(dateStr, callback) {
  if (!isFirestoreAvailable()) return null;
  return onSnapshot(
    doc(_db, COLLECTIONS.beipan_lock, dateStr),
    (snap) => callback(snap.exists() ? snap.data() : null),
    (err) => console.warn("[subscribeBeipanLock] 訂閱失敗", err)
  );
}

// ─── beipan_drafts（跨裝置草稿同步）───────────────────────────
// 比照 gupan_drafts 的做法：localStorage 立即寫一份，同時寫 Firestore；
// 讀取優先讀 Firestore，讀不到才退回 localStorage。刻意不做即時訂閱——
// 備盤本來就靠 beipan_lock 擋成一次只有一人能編輯，不是多人同時共編，
// 不需要處理即時合併衝突的複雜度。
// opts（選填，備盤頁自動存檔會帶）：
//   owner        目前持有編輯鎖的人；鎖已被別人接手時拒絕寫入（error.code = 'lock-lost'）
//   baseSavedAt  這個畫面載入／上次成功存檔時的雲端草稿 savedAt；雲端已有更新版本時拒絕覆蓋（error.code = 'draft-conflict'）
// 兩項檢查都在同一個 Firestore Transaction 裡，舊畫面（沒重新整理的頁面）也一樣擋得住。
// 不帶 opts 時維持原本的直接覆蓋（例如送出後清空草稿）。
// 回傳這次寫入的 savedAt，呼叫方存起來當下一次的 baseSavedAt。
export async function saveBeipanDraft(dateStr, payload, opts = {}) {
  try {
    localStorage.setItem("beipan-draft-" + dateStr, JSON.stringify(payload));
  } catch(e) {}
  const savedAt = new Date().toISOString();
  if (isFirestoreAvailable()) {
    const draftRef = doc(_db, COLLECTIONS.beipan_drafts, dateStr);
    // 不 catch：讓 Firestore 錯誤傳回給呼叫方，才能顯示正確的 UI 反饋
    if (opts.owner !== undefined || opts.baseSavedAt !== undefined) {
      const lockRef = doc(_db, COLLECTIONS.beipan_lock, dateStr);
      await runTransaction(_db, async (tx) => {
        const [draftSnap, lockSnap] = await Promise.all([tx.get(draftRef), tx.get(lockRef)]);
        if (opts.owner && lockSnap.exists() && lockSnap.data().lockedBy !== opts.owner) {
          const err = new Error('編輯權已被 ' + lockSnap.data().lockedBy + ' 接手');
          err.code = 'lock-lost'; err.lockedBy = lockSnap.data().lockedBy;
          throw err;
        }
        const cloudSavedAt = draftSnap.exists() ? (draftSnap.data().savedAt || '') : '';
        if (opts.baseSavedAt !== undefined && cloudSavedAt > (opts.baseSavedAt || '')) {
          const err = new Error('雲端草稿已有更新版本');
          err.code = 'draft-conflict';
          throw err;
        }
        tx.set(draftRef, { ...payload, savedAt });
      });
    } else {
      await setDoc(draftRef, { ...payload, savedAt });
    }
  }
  return savedAt;
}

export async function getBeipanDraft(dateStr) {
  if (isFirestoreAvailable()) {
    try {
      const snap = await getDoc(doc(_db, COLLECTIONS.beipan_drafts, dateStr));
      if (snap.exists()) return snap.data();
    } catch(e) { console.warn("[getBeipanDraft] Firestore 失敗", e); }
  }
  const local = JSON.parse(localStorage.getItem("beipan-draft-" + dateStr) || "null");
  return local;
}

// ═══════════════════════════════════════════════════════════════
// 後台設定（Phase 1）：管理員登入 + 人員／品項／盤點群組 CRUD
// 沒有 Cloud Functions 可設定 custom claims，改用 admins/{uid} 文件是否存在
// 來判斷管理員身份，Firestore Security Rules 需比照這個邏輯收緊寫入權限。
// ═══════════════════════════════════════════════════════════════

export async function adminSignIn() {
  if (!_authApp) throw new Error("Firebase 尚未初始化");
  const provider = new GoogleAuthProvider();
  const cred = await signInWithPopup(getAuth(_authApp), provider);
  return cred.user;
}

export async function adminSignOut() {
  if (!_authApp) return;
  await signOut(getAuth(_authApp));
}

// callback({ uid, email, isAdmin }) — 未登入時傳 null
export function watchAdminAuth(callback) {
  if (!_authApp) return () => {};
  return onAuthStateChanged(getAuth(_authApp), async (user) => {
    if (!user || user.isAnonymous) { callback(null); return; }
    let isAdmin = false;
    try {
      const snap = await getDoc(doc(_db, COLLECTIONS.admins, user.uid));
      isAdmin = snap.exists();
    } catch (e) { console.warn("[watchAdminAuth] admins 清單讀取失敗", e); }
    callback({ uid: user.uid, email: user.email, isAdmin });
  });
}

// ── staff_config ──
export async function getStaffConfig() {
  const snap = await getDocs(query(collection(_db, COLLECTIONS.staff_config), orderBy("sortOrder", "asc")));
  return snap.docs.map(d => d.data());
}

export async function upsertStaffMember(staffObj) {
  await setDoc(doc(_db, COLLECTIONS.staff_config, staffObj.id), {
    ...staffObj, updatedAt: serverTimestamp(),
  }, { merge: true });
}

export async function deleteStaffMember(id) {
  await deleteDoc(doc(_db, COLLECTIONS.staff_config, id));
}

// ── products_config ──
export async function getProductsConfig() {
  const snap = await getDocs(collection(_db, COLLECTIONS.products_config));
  return snap.docs.map(d => d.data());
}

export async function upsertProduct(productObj) {
  await setDoc(doc(_db, COLLECTIONS.products_config, productObj.id), {
    ...productObj, updatedAt: serverTimestamp(),
  }, { merge: true });
}

export async function deleteProduct(id) {
  await deleteDoc(doc(_db, COLLECTIONS.products_config, id));
}

// ── pandian_groups（盤點群組設定）──
export async function getPandianGroups() {
  const snap = await getDocs(query(collection(_db, COLLECTIONS.pandian_groups), orderBy("sortOrder", "asc")));
  return snap.docs.map(d => d.data());
}

export async function upsertPandianGroup(groupObj) {
  await setDoc(doc(_db, COLLECTIONS.pandian_groups, groupObj.id), {
    ...groupObj, updatedAt: serverTimestamp(),
  }, { merge: true });
}

export async function deletePandianGroup(id) {
  await deleteDoc(doc(_db, COLLECTIONS.pandian_groups, id));
}

// ── dish_config（盤子清單，估盤/備盤共用；讀取失敗或空集合由呼叫端 fallback 至程式內建預設）──
export async function getDishConfig() {
  const snap = await getDocs(query(collection(_db, COLLECTIONS.dish_config), orderBy("sortOrder", "asc")));
  return snap.docs.map(d => d.data());
}

export async function upsertDish(dishObj) {
  await setDoc(doc(_db, COLLECTIONS.dish_config, dishObj.id), {
    ...dishObj, updatedAt: serverTimestamp(),
  }, { merge: true });
}

export async function deleteDish(id) {
  await deleteDoc(doc(_db, COLLECTIONS.dish_config, id));
}

// ── reagent_formula_config（備盤「盤數→mL」消耗公式，文件 id = 試劑代號如 givf/h5gt/gxtl/glue）──
export async function getReagentFormulaConfig() {
  const snap = await getDocs(collection(_db, COLLECTIONS.reagent_formula_config));
  return snap.docs.map(d => d.data());
}

export async function upsertReagentFormula(formulaObj) {
  await setDoc(doc(_db, COLLECTIONS.reagent_formula_config, formulaObj.id), {
    ...formulaObj, updatedAt: serverTimestamp(),
  }, { merge: true });
}

// ── bulk_formula_config（Oil／HEPES 分裝公式係數，文件 id = 'oil' / 'hepes'）──
export async function getBulkFormulaConfig() {
  const snap = await getDocs(collection(_db, COLLECTIONS.bulk_formula_config));
  return snap.docs.map(d => d.data());
}

export async function upsertBulkFormula(formulaObj) {
  await setDoc(doc(_db, COLLECTIONS.bulk_formula_config, formulaObj.id), {
    ...formulaObj, updatedAt: serverTimestamp(),
  }, { merge: true });
}

// ── global_settings（效期與庫存警示門檻，單一文件 id='default'）──
export async function getGlobalSettings() {
  const snap = await getDoc(doc(_db, COLLECTIONS.global_settings, 'default'));
  return snap.exists() ? snap.data() : null;
}

export async function upsertGlobalSettings(settingsObj) {
  await setDoc(doc(_db, COLLECTIONS.global_settings, 'default'), {
    ...settingsObj, updatedAt: serverTimestamp(),
  }, { merge: true });
}

// ── 廠商訂貨時程表（global_settings 內的 vendor_schedule 文件；沒存過回傳 null，前端用內建預設）──
export async function getVendorSchedule() {
  const snap = await getDoc(doc(_db, COLLECTIONS.global_settings, 'vendor_schedule'));
  return snap.exists() ? snap.data() : null;
}

export async function upsertVendorSchedule(scheduleObj) {
  // 整份覆蓋（不 merge），刪掉某一梯才會真的消失
  await setDoc(doc(_db, COLLECTIONS.global_settings, 'vendor_schedule'), {
    ...scheduleObj, updatedAt: serverTimestamp(),
  });
}

// ── vendors_config（廠商聯絡主檔，文件 id = 廠商名稱）──
export async function getVendorsConfig() {
  const snap = await getDocs(query(collection(_db, COLLECTIONS.vendors_config), orderBy("id", "asc")));
  return snap.docs.map(d => d.data());
}

export async function upsertVendor(vendorObj) {
  await setDoc(doc(_db, COLLECTIONS.vendors_config, vendorObj.id), {
    ...vendorObj, updatedAt: serverTimestamp(),
  }, { merge: true });
}

export async function deleteVendor(id) {
  await deleteDoc(doc(_db, COLLECTIONS.vendors_config, id));
}
