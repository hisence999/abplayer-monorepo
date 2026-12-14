const SERVER_ORIGIN = "http://127.0.0.1:8790";

const statusBox = document.getElementById("statusBox");
const logEl = document.getElementById("log");
const syncBiliBtn = document.getElementById("syncBiliBtn");

function toNetscapeText(cookies) {
  const lines = ["# Netscape HTTP Cookie File"];
  for (const c of cookies) {
    if (!c.name || !c.value) continue;
    const domain = c.domain || "";
    const prefix = c.httpOnly ? "#HttpOnly_" : "";
    const includeSubdomains = domain.startsWith(".") ? "TRUE" : "FALSE";
    const path = c.path || "/";
    const secure = c.secure ? "TRUE" : "FALSE";
    const expiry = c.expirationDate ? Math.floor(c.expirationDate) : 0;
    lines.push(`${prefix}${domain}\t${includeSubdomains}\t${path}\t${secure}\t${expiry}\t${c.name}\t${c.value}`);
  }
  return lines.join("\n") + "\n";
}

async function getSiteCookies(domain) {
  return new Promise((resolve, reject) => {
    chrome.cookies.getAll({ domain }, (items) => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      resolve(items || []);
    });
  });
}

async function refreshServerStatus() {
  try {
    const r = await fetch(`${SERVER_ORIGIN}/api/spatial/auth/status`);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const d = await r.json();
    const b = d.bilibili || {};
    const bLine = b.logged_in
      ? `<span class="ok">● B站已登录</span> (${b.username || b.mode || "已同步"})`
      : `<span class="warn">○ B站未登录</span> (游客 WBI 模式)`;
    statusBox.innerHTML = bLine;
  } catch (err) {
    statusBox.innerHTML = `<span class="err">无法连接 ${SERVER_ORIGIN}</span><br/>请先运行 spatial-3d-server\\start-server.cmd`;
  }
}

async function syncBilibili() {
  syncBiliBtn.disabled = true;
  logEl.className = "";
  logEl.textContent = "正在读取浏览器登录态并推送至 8790...";
  try {
    const list = await getSiteCookies("bilibili.com");
    if (!list.length) {
      logEl.className = "warn";
      logEl.textContent = "浏览器中未找到 B站 Cookie，请先在当前浏览器登录 bilibili.com";
      return;
    }
    const txt = toNetscapeText(list);
    const res = await fetch(`${SERVER_ORIGIN}/api/spatial/auth/cookies`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source: "bilibili", cookies_txt: txt }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      logEl.className = "err";
      logEl.textContent = `同步失败 (${body.detail || res.status})`;
    } else {
      const info = body.bilibili || {};
      logEl.className = info.logged_in ? "ok" : "warn";
      logEl.textContent = info.logged_in
        ? `同步成功 (${info.username || list.length + " 条"})`
        : `已导入 ${list.length} 条（但未检测到有效登录态，请刷新 B站 确认已登录后重试）`;
    }
    await refreshServerStatus();
  } catch (err) {
    logEl.className = "err";
    logEl.textContent = `同步异常：${err.message}`;
  } finally {
    syncBiliBtn.disabled = false;
  }
}

syncBiliBtn.onclick = () => syncBilibili();

refreshServerStatus();
