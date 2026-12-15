"use strict";

const state = {
  devices: [],
  deviceId: null,
  snapshot: null,
  timer: null,
};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  if (value === null || value === undefined) return "-";
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function showAlert(message, ok = false) {
  const box = $("alert");
  if (!message) {
    box.className = "alert hidden";
    box.textContent = "";
    return;
  }
  box.className = ok ? "alert ok" : "alert";
  box.textContent = message;
}

async function api(path, options = {}) {
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let payload = null;
  try {
    payload = await resp.json();
  } catch {
    throw new Error(`HTTP ${resp.status}：响应不是 JSON`);
  }
  if (!resp.ok || payload.ok === false) {
    const error = new Error(payload.error || `HTTP ${resp.status}`);
    error.code = payload.code;
    error.payload = payload;
    throw error;
  }
  return payload;
}

function fmtUptime(sec) {
  if (!Number.isFinite(sec)) return "-";
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return d > 0 ? `${d}天 ${h}时 ${m}分` : `${h}时 ${m}分`;
}

function signalClass(rssi) {
  if (rssi === null || rssi === undefined) return "";
  if (rssi >= -60) return "signal-good";
  if (rssi >= -75) return "signal-mid";
  return "signal-bad";
}

function kv(obj, mapping) {
  return mapping.map(([label, key, render]) => {
    const raw = key.split(".").reduce((acc, k) => (acc || {})[k], obj);
    const value = render ? render(raw, obj) : escapeHtml(raw);
    return `<div class="k"><span>${escapeHtml(label)}</span></div><div class="v">${value}</div>`;
  }).join("");
}

async function loadDevices() {
  const data = await api("/api/devices");
  state.devices = data.devices || [];
  const select = $("deviceSelect");
  select.innerHTML = state.devices.map((d) =>
    `<option value="${escapeHtml(d.id)}">${escapeHtml(d.name || d.id)}</option>`
  ).join("");
  if (!state.deviceId && state.devices[0]) state.deviceId = state.devices[0].id;
  select.value = state.deviceId;
  renderDeviceBadge();
}

function currentDevice() {
  return state.devices.find((d) => d.id === state.deviceId) || {};
}

function renderDeviceBadge() {
  const d = currentDevice();
  const badge = $("modeBadge");
  if (!d.id) {
    badge.textContent = "无设备";
    badge.className = "badge err";
    return;
  }
  if (d.last_status === "error") {
    badge.textContent = "采集失败";
    badge.className = "badge err";
  } else if (d.simulated) {
    badge.textContent = "仿真数据";
    badge.className = "badge mock";
  } else if (d.last_status === "online") {
    badge.textContent = "在线";
    badge.className = "badge ok";
  } else {
    badge.textContent = d.adapter || "未采集";
    badge.className = "badge";
  }
  $("lastTs").textContent = d.last_ts ? `上次采集 ${d.last_ts}` : "尚未采集";
}

async function loadState() {
  if (!state.deviceId) return;
  try {
    const payload = await api(`/api/state?device_id=${encodeURIComponent(state.deviceId)}`);
    state.snapshot = payload;
    showAlert("");
    renderAll();
  } catch (err) {
    state.snapshot = null;
    renderEmpty(err.message);
  }
}

function data() {
  return state.snapshot && state.snapshot.ok ? state.snapshot.data : null;
}

function renderEmpty(message) {
  $("overviewCards").innerHTML = "";
  $("deviceInfo").innerHTML = `<div class="empty">${escapeHtml(message || "暂无数据，点击“立即巡检”。")}</div>`;
  $("wanInfo").innerHTML = "";
  $("clientsBody").innerHTML = "";
  $("meshView").innerHTML = `<div class="empty">暂无拓扑数据</div>`;
  $("wifiView").innerHTML = "";
}

function renderOverview() {
  const d = data();
  if (!d) return renderEmpty();
  const dev = d.device || {};
  const wan = d.wan || {};
  const clients = d.clients || [];
  const mesh = d.mesh || {};
  const agents = mesh.agents || [];
  const onlineClients = clients.filter((c) => c.online !== false).length;
  const onlineAgents = agents.filter((a) => a.status === "online").length;

  const cards = [
    ["在线终端", `${onlineClients}`, `共 ${clients.length} 条记录`],
    ["Mesh 节点", `${onlineAgents + 1}`, `Controller + ${agents.length} Agent`],
    ["WAN", wan.internet === false ? "断开" : "已连接", escapeHtml(wan.ip || "-")],
    ["运行时长", fmtUptime(dev.uptime_sec), escapeHtml(dev.mesh_role || dev.mode || "-")],
  ];
  $("overviewCards").innerHTML = cards.map(([label, value, hint]) => `
    <div class="card">
      <div class="label"><span>${label}</span></div>
      <div class="value">${value}</div>
      <div class="hint"><span>${hint}</span></div>
    </div>`).join("");

  $("deviceInfo").innerHTML = kv(dev, [
    ["型号", "model"],
    ["厂商", "vendor"],
    ["硬件", "hardware"],
    ["固件", "firmware"],
    ["MAC", "mac"],
    ["工作模式", "mode"],
    ["Mesh 角色", "mesh_role"],
    ["运行时长", "uptime_sec", fmtUptime],
  ]);

  $("wanInfo").innerHTML = kv(wan, [
    ["状态", "status"],
    ["互联网", "internet", (v) => v ? "正常" : "异常"],
    ["WAN IP", "ip"],
    ["网关", "gateway"],
    ["DNS", "dns", (v) => Array.isArray(v) ? v.join(", ") : "-"],
    ["运行时长", "uptime_sec", fmtUptime],
    ["备注", "note"],
  ]);
}

function renderClients() {
  const d = data();
  const clients = d ? (d.clients || []) : [];
  $("clientsCount").textContent = `${clients.length} 台`;
  if (!clients.length) {
    $("clientsBody").innerHTML = `<tr><td colspan="7" class="empty">暂无终端数据</td></tr>`;
    return;
  }
  $("clientsBody").innerHTML = clients.map((c) => {
    const rssi = c.wired ? "有线" : (c.rssi_dbm ?? "-");
    const rate = c.wired
      ? `${c.tx_rate_mbps || "-"} Mbps`
      : `收 ${c.rx_rate_mbps ?? "-"} / 发 ${c.tx_rate_mbps ?? "-"} Mbps`;
    return `<tr>
      <td>${escapeHtml(c.name || "未命名")}</td>
      <td>${escapeHtml(c.ip)}</td>
      <td>${escapeHtml(c.mac)}</td>
      <td>${escapeHtml(c.connection || "-")}</td>
      <td class="${signalClass(c.rssi_dbm)}">${escapeHtml(rssi)}</td>
      <td>${escapeHtml(rate)}</td>
      <td><span class="status-dot"><span class="dot ${c.online === false ? "offline" : "online"}"></span>${c.online === false ? "离线" : "在线"}</span></td>
    </tr>`;
  }).join("");
}

function renderMesh() {
  const d = data();
  const mesh = d ? (d.mesh || {}) : {};
  $("meshStandard").textContent = mesh.standard || "";
  const nodes = [];
  if (mesh.controller) nodes.push({ ...mesh.controller, role: "Controller 主节点" });
  (mesh.agents || []).forEach((a) => nodes.push({ ...a, role: "Agent 从节点" }));
  if (!nodes.length) {
    $("meshView").innerHTML = `<div class="empty">暂无 Mesh 节点数据</div>`;
    return;
  }
  $("meshView").innerHTML = nodes.map((n) => `
    <div class="node-card">
      <div class="node-role"><span>${escapeHtml(n.role)}</span></div>
      <div class="node-name"><span>${escapeHtml(n.name || n.model || n.id)}</span></div>
      <div class="node-meta">
        <span>型号：${escapeHtml(n.model || "-")}</span>
        <span>IP：${escapeHtml(n.ip || "-")}</span>
        <span>状态：${escapeHtml(n.status || "-")}</span>
        <span>回传：${escapeHtml(n.backhaul || "-")}</span>
        ${n.rssi_dbm !== null && n.rssi_dbm !== undefined ? `<span class="${signalClass(n.rssi_dbm)}">回传信号：${n.rssi_dbm} dBm</span>` : ""}
        <span>下挂终端：${escapeHtml(n.clients ?? "-")}</span>
        ${n.uptime_sec ? `<span>运行：${fmtUptime(n.uptime_sec)}</span>` : ""}
      </div>
    </div>`).join("");
}

function renderWifi() {
  const d = data();
  const radios = d ? (d.wifi || []) : [];
  if (!radios.length) {
    $("wifiView").innerHTML = `<div class="empty">暂无 Wi-Fi 数据</div>`;
    return;
  }
  $("wifiView").innerHTML = radios.map((w) => `
    <div class="node-card">
      <div class="node-role"><span>${escapeHtml(w.band)}</span></div>
      <div class="node-name"><span>${escapeHtml(w.ssid)}</span></div>
      <div class="node-meta">
        <span>状态：${w.enabled ? "开启" : "关闭"}</span>
        <span>信道：${escapeHtml(w.channel)} / ${escapeHtml(w.width)}</span>
        <span>加密：${escapeHtml(w.security)}</span>
        <span>终端：${escapeHtml(w.clients ?? "-")}</span>
      </div>
    </div>`).join("");
}

async function loadEvents() {
  const payload = await api("/api/events?limit=100");
  const events = payload.events || [];
  if (!events.length) {
    $("eventsList").innerHTML = `<div class="empty">暂无事件。首次采集只建立基线，不刷上下线事件。</div>`;
    return;
  }
  $("eventsList").innerHTML = events.map((e) => `
    <div class="event">
      <span class="time">${escapeHtml(e.ts)}</span>
      <span class="level ${escapeHtml(e.level || "info")}">${escapeHtml(e.type || "")}</span>
      <span>${escapeHtml(e.message || "")}</span>
    </div>`).join("");
}

async function loadAudit() {
  const payload = await api("/api/audit?limit=100");
  const rows = payload.audit || [];
  if (!rows.length) {
    $("auditBody").innerHTML = `<tr><td colspan="4" class="empty">暂无写操作记录</td></tr>`;
    return;
  }
  $("auditBody").innerHTML = rows.map((r) => `
    <tr>
      <td>${escapeHtml(r.ts)}</td>
      <td>${escapeHtml(r.action)}</td>
      <td class="${r.status === "success" ? "signal-good" : "signal-bad"}">${escapeHtml(r.status)}</td>
      <td>${escapeHtml(r.error || JSON.stringify(r.params || {}))}</td>
    </tr>`).join("");
}

async function loadBackups() {
  const payload = await api("/api/backups");
  const items = payload.backups || [];
  if (!items.length) {
    $("backupList").innerHTML = `<div class="empty">暂无备份</div>`;
    return;
  }
  $("backupList").innerHTML = items.map((b) => `
    <div class="file-item">
      <span>${escapeHtml(b.name)}</span>
      <span class="muted">${(b.size / 1024).toFixed(1)} KB · ${escapeHtml(b.modified)}</span>
    </div>`).join("");
}

function renderAll() {
  renderDeviceBadge();
  renderOverview();
  renderClients();
  renderMesh();
  renderWifi();
}

async function pollNow() {
  const btn = $("pollBtn");
  btn.disabled = true;
  btn.textContent = "巡检中...";
  try {
    await api("/api/poll", {
      method: "POST",
      body: JSON.stringify({ device_id: state.deviceId }),
    });
    await loadState();
    await loadDevices();
    showAlert("巡检完成", true);
  } catch (err) {
    showAlert(`巡检失败：${err.message}`);
    await loadState();
    await loadDevices();
  } finally {
    btn.disabled = false;
    btn.textContent = "立即巡检";
  }
}

async function runAction(action, params = {}, confirmRequired = false) {
  if (confirmRequired && !window.confirm(`确认执行 ${action}？该操作会写入路由器配置。`)) return;
  try {
    const payload = await api("/api/actions", {
      method: "POST",
      body: JSON.stringify({ device_id: state.deviceId, action, params, confirm: true }),
    });
    showAlert(`${action} 已执行：${JSON.stringify(payload.result || {})}`, true);
    await Promise.all([loadAudit(), loadBackups(), loadState()]);
  } catch (err) {
    showAlert(`${action} 失败：${err.message}`);
    await loadAudit();
  }
}

async function probeDevice() {
  $("probeResult").textContent = "探测中...";
  try {
    const payload = await api(`/api/devices/${encodeURIComponent(state.deviceId)}/probe`, { method: "POST" });
    $("probeResult").textContent = JSON.stringify(payload.probe, null, 2);
  } catch (err) {
    $("probeResult").textContent = `探测失败：${err.message}`;
  }
}

async function connectDevice() {
  $("probeResult").textContent = "尝试登录...";
  try {
    const payload = await api(`/api/devices/${encodeURIComponent(state.deviceId)}/connect`, { method: "POST" });
    $("probeResult").textContent = JSON.stringify(payload.result || { ok: true }, null, 2);
  } catch (err) {
    $("probeResult").textContent = `登录未完成（${err.code || "error"}）：${err.message}`;
  }
}

function fillCredentialForm() {
  const userInput = $("credUser");
  if (!userInput) return;
  const d = currentDevice();
  const passInput = $("credPass");
  const hint = $("credHint");
  const envName = $("credEnvName");
  const modeBadge = $("credModeBadge");
  const realBtn = $("modeRealBtn");
  const mockBtn = $("modeMockBtn");

  userInput.value = d.username || "admin";
  if (passInput) passInput.value = "";
  if (envName) envName.textContent = d.password_env || "RM_PASSWORD_*";

  const isMock = d.auth_supported === false || d.demo_mode === true;
  if (modeBadge) {
    modeBadge.textContent = isMock ? "演示数据" : "真实设备";
    modeBadge.className = isMock ? "badge mock" : "badge ok";
  }
  if (realBtn) realBtn.classList.toggle("hidden", !isMock);
  if (mockBtn) mockBtn.classList.toggle("hidden", isMock);

  if (!d.id) {
    hint.textContent = "尚未配置设备。";
    return;
  }
  if (isMock) {
    hint.textContent = "当前显示的是内置演示数据，不是真实路由器。填写并保存账号密码后会自动切换到真实采集；也可点上方“切换到真实设备”。";
    return;
  }
  const hints = {
    ui: "密码已保存在本应用数据目录。密码框留空再保存表示不修改。",
    env: `当前由环境变量 ${d.password_env} 提供；在本页保存后将以界面保存值为准。`,
    config: "当前密码来自 config.json 明文配置，建议改用本页保存或环境变量。",
    none: "尚未配置密码，请输入路由器管理账号与密码后保存。",
  };
  hint.textContent = hints[d.password_source] || hints.none;
}

async function switchAdapter(kind) {
  const d = currentDevice();
  const result = $("credResult");
  if (!d.id) return;
  const btn = kind === "mock" ? $("modeMockBtn") : $("modeRealBtn");
  if (btn) btn.disabled = true;
  result.textContent = kind === "mock" ? "正在切换到演示模式..." : "正在切换到真实适配器...";
  try {
    await api(`/api/devices/${encodeURIComponent(d.id)}/adapter`, {
      method: "POST",
      body: JSON.stringify({ adapter: kind }),
    });
    await loadDevices();
    fillCredentialForm();

    if (kind === "mock") {
      result.textContent = "已切换到演示数据模式。";
      await pollNow();
      return;
    }

    if (currentDevice().has_password) {
      result.textContent = "已切换到真实适配器，正在登录...";
      try {
        await api(`/api/devices/${encodeURIComponent(d.id)}/connect`, { method: "POST" });
        await pollNow();
        result.textContent = "登录成功，首次采集已完成。";
      } catch (err) {
        result.textContent = `已切换到真实模式，但登录失败（${err.code || "error"}）：${err.message}`;
      }
    } else {
      result.textContent = "已切换到真实适配器，请输入路由器账号密码并保存。";
      const pass = $("credPass");
      if (pass) pass.focus();
    }
  } catch (err) {
    result.textContent = `切换失败：${err.message}`;
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function submitCredentials({ test }) {
  const d = currentDevice();
  const result = $("credResult");
  if (!d.id) {
    result.textContent = "没有可用设备。";
    return;
  }
  const username = $("credUser").value.trim();
  const password = $("credPass").value;

  if (test && !password && !d.has_password) {
    result.textContent = "请先输入管理密码。";
    $("credPass").focus();
    return;
  }

  const body = { username };
  if (password) body.password = password;

  const buttons = [$("credConnectBtn"), $("credSaveBtn")];
  buttons.forEach((b) => { if (b) b.disabled = true; });
  result.textContent = "正在保存...";
  try {
    const saved = await api(`/api/devices/${encodeURIComponent(d.id)}/credentials`, {
      method: "POST",
      body: JSON.stringify(body),
    });
    await loadDevices();
    fillCredentialForm();

    if (!test) {
      result.textContent = saved && saved.adapter_switched
        ? "账号已保存，并已自动切换到真实采集模式；点“保存并测试连接”立即登录。"
        : "账号配置已保存。";
      showAlert("账号配置已保存", true);
      return;
    }

    result.textContent = saved && saved.adapter_switched
      ? "已切换到真实适配器，正在登录路由器..."
      : "已保存，正在登录路由器...";
    try {
      await api(`/api/devices/${encodeURIComponent(d.id)}/connect`, { method: "POST" });
      result.textContent = "登录成功，正在采集状态...";
      await pollNow();
      result.textContent = "登录成功，首次采集已完成。";
    } catch (err) {
      result.textContent = `账号已保存，但登录失败（${err.code || "error"}）：${err.message}`;
    }
  } catch (err) {
    result.textContent = `保存失败：${err.message}`;
  } finally {
    buttons.forEach((b) => { if (b) b.disabled = false; });
  }
}

async function clearCredentials() {
  const d = currentDevice();
  const result = $("credResult");
  if (!d.id) return;
  if (!window.confirm("清除本页保存的路由器密码？清除后将回退到环境变量或配置文件。")) return;
  try {
    await api(`/api/devices/${encodeURIComponent(d.id)}/credentials`, {
      method: "POST",
      body: JSON.stringify({ clear: true }),
    });
    await loadDevices();
    fillCredentialForm();
    result.textContent = "已清除界面保存的密码。";
  } catch (err) {
    result.textContent = `清除失败：${err.message}`;
  }
}

function currentTheme() {
  return document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
}

function updateThemeButton() {
  const btn = $("themeBtn");
  if (!btn) return;
  const label = currentTheme() === "light" ? "切换到深色模式" : "切换到浅色模式";
  btn.title = label;
  btn.setAttribute("aria-label", label);
}

function toggleTheme() {
  const next = currentTheme() === "light" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", next);
  try {
    localStorage.setItem("rm-theme", next);
  } catch {
    // 隐私模式等场景下忽略持久化失败，本次会话仍生效。
  }
  updateThemeButton();
}

function switchTab(tab) {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.dataset.view === tab));
  if (tab === "events") loadEvents().catch((e) => showAlert(e.message));
  if (tab === "system") {
    fillCredentialForm();
    loadAudit().catch((e) => showAlert(e.message));
    loadBackups().catch((e) => showAlert(e.message));
  }
}

function startAutoRefresh() {
  clearInterval(state.timer);
  state.timer = setInterval(() => {
    if (document.visibilityState === "visible") loadState().catch(() => {});
  }, 30000);
}

document.addEventListener("DOMContentLoaded", async () => {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  $("deviceSelect").addEventListener("change", async (e) => {
    state.deviceId = e.target.value;
    await loadState();
    await loadDevices();
    fillCredentialForm();
  });
  $("themeBtn").addEventListener("click", toggleTheme);
  updateThemeButton();
  $("pollBtn").addEventListener("click", pollNow);
  $("refreshEvents").addEventListener("click", () => loadEvents().catch((e) => showAlert(e.message)));
  $("refreshAudit").addEventListener("click", () => loadAudit().catch((e) => showAlert(e.message)));
  $("backupBtn").addEventListener("click", () => runAction("backup"));
  $("rebootBtn").addEventListener("click", () => runAction("reboot", {}, true));
  $("probeBtn").addEventListener("click", probeDevice);
  $("connectBtn").addEventListener("click", connectDevice);
  $("credForm").addEventListener("submit", (e) => {
    e.preventDefault();
    submitCredentials({ test: true });
  });
  $("credSaveBtn").addEventListener("click", () => submitCredentials({ test: false }));
  $("credClearBtn").addEventListener("click", clearCredentials);
  $("modeRealBtn").addEventListener("click", () => switchAdapter("tplink_dynaform"));
  $("modeMockBtn").addEventListener("click", () => switchAdapter("mock"));
  $("wifiForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const form = new FormData(e.target);
    const params = Object.fromEntries(form.entries());
    if (!params.ssid && !params.channel) {
      showAlert("请至少填写新 SSID 或信道");
      return;
    }
    runAction("set_wifi", params, true);
  });

  try {
    await loadDevices();
    await loadState();
    fillCredentialForm();
  } catch (err) {
    showAlert(`初始化失败：${err.message}`);
  }
  startAutoRefresh();
});
