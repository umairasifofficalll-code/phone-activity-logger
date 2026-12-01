(() => {
  const STORAGE_KEY = "pal_api_key";
  const OFFLINE_QUEUE_KEY = "pal_offline_queue";

  let apiKey = localStorage.getItem(STORAGE_KEY) || "";
  let taskFilter = "all";
  let callFilter = "all";

  const $ = (id) => document.getElementById(id);

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(window._palToastTimer);
    window._palToastTimer = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  function extractKeyFromHash() {
    if (window.location.hash && window.location.hash.includes("key=")) {
      const params = new URLSearchParams(window.location.hash.slice(1));
      const key = params.get("key");
      if (key) {
        apiKey = key.trim();
        localStorage.setItem(STORAGE_KEY, apiKey);
        history.replaceState(null, "", window.location.pathname + window.location.search);
        showToast("Phone paired with laptop server!");
      }
    }
  }

  function isLocalhost() {
    return ["127.0.0.1", "localhost", "::1"].includes(window.location.hostname);
  }

  function getQueue() {
    try {
      return JSON.parse(localStorage.getItem(OFFLINE_QUEUE_KEY) || "[]");
    } catch {
      return [];
    }
  }

  function setQueue(items) {
    localStorage.setItem(OFFLINE_QUEUE_KEY, JSON.stringify(items));
    renderQueueBadge();
  }

  function enqueueOffline(kind, payload) {
    const q = getQueue();
    q.push({ kind, payload, queued_at: new Date().toISOString() });
    setQueue(q);
    showToast("Laptop unreachable — saved to offline queue.");
  }

  function renderQueueBadge() {
    const q = getQueue();
    const btn = $("offlineQueueBtn");
    $("offlineCount").textContent = String(q.length);
    if (q.length > 0) {
      btn.classList.remove("hidden");
    } else {
      btn.classList.add("hidden");
    }
  }

  async function apiFetch(path, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (apiKey) headers["X-API-Key"] = apiKey;
    if (options.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const resp = await fetch(path, Object.assign({}, options, { headers }));
    if (resp.status === 401) {
      $("authCard").classList.remove("hidden");
      setConnectionBadge("Key Required", "badge-warn");
      throw new Error("Unauthorized");
    }
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    return resp.json();
  }

  function setConnectionBadge(text, cls) {
    const el = $("connectionBadge");
    el.textContent = text;
    el.className = `badge ${cls}`;
  }

  async function loadPairingInfoIfLocal() {
    if (!isLocalhost()) return;
    try {
      const resp = await fetch("/api/pairing-info");
      if (!resp.ok) return;
      const info = await resp.json();
      if (!apiKey && info.api_key) {
        apiKey = info.api_key;
        localStorage.setItem(STORAGE_KEY, apiKey);
      }
      $("pairingCard").classList.remove("hidden");
      $("pairingUrlField").value = info.pairing_url || "";
      $("pairingKeyField").value = info.api_key || "";
      $("excelPathText").textContent = info.excel_path || "";
      $("pairingQrImg").src = info.qr_data_uri || "";

      const tBadge = $("tunnelBadge");
      if (info.public_url) {
        tBadge.textContent = "Remote Tunnel Active";
        tBadge.className = "badge badge-ok";
      } else {
        tBadge.textContent = "Same Wi-Fi / LAN";
        tBadge.className = "badge badge-neutral";
      }
    } catch {
      // Ignore if not available
    }
  }

  async function flushOfflineQueue() {
    const q = getQueue();
    if (!q.length || !apiKey) return;

    const batch = {
      source: "pwa-offline-flush",
      device: navigator.userAgent.includes("Android") ? "Android-Web" : "Web-Client",
      app_usage: [],
      calls_sms: [],
      tasks: [],
    };
    for (const item of q) {
      if (item.kind === "app") batch.app_usage.push(item.payload);
      if (item.kind === "call_sms") batch.calls_sms.push(item.payload);
      if (item.kind === "task") batch.tasks.push(item.payload);
    }

    try {
      await apiFetch("/api/sync/batch", {
        method: "POST",
        body: JSON.stringify(batch),
      });
      setQueue([]);
      showToast("Offline queue synced to Excel!");
      await refreshAll();
    } catch {
      showToast("Still offline — queue kept safely.");
    }
  }

  async function refreshAll() {
    if (!apiKey) {
      $("authCard").classList.remove("hidden");
      setConnectionBadge("Key Required", "badge-warn");
      return;
    }

    try {
      const [stats, tasksData, appsData, callsData] = await Promise.all([
        apiFetch("/api/stats"),
        apiFetch(`/api/tasks${taskFilter !== "all" ? `?status=${encodeURIComponent(taskFilter)}` : ""}`),
        apiFetch("/api/app-usage?limit=200"),
        apiFetch(`/api/calls-sms?limit=200${callFilter !== "all" ? `&record_type=${encodeURIComponent(callFilter)}` : ""}`),
      ]);

      $("authCard").classList.add("hidden");
      if (stats.mode === "cloudflare") {
        setConnectionBadge("Connected (24/7 Cloud)", "badge-ok");
        $("rebuildExcelBtn")?.classList.add("hidden");
      } else {
        setConnectionBadge("Connected", "badge-ok");
      }

      if (stats.excel_locked) {
        $("excelLockBanner").classList.remove("hidden");
      } else {
        $("excelLockBanner").classList.add("hidden");
      }

      $("kpiAppSessions").textContent = stats.app_sessions;
      $("kpiScreenTime").textContent = stats.screen_time_min;
      $("kpiActiveTasks").textContent = stats.active_tasks;
      $("kpiDoneTasks").textContent = stats.done_tasks;
      $("kpiRate").textContent = stats.completion_rate_pct;
      $("kpiTotalCalls").textContent = stats.total_calls;
      $("kpiCallMins").textContent = stats.call_duration_min;
      $("kpiTotalSms").textContent = stats.total_sms;

      renderSyncTable(stats.recent_syncs || []);
      renderTasks(tasksData.items || []);
      renderApps(appsData.items || []);
      renderCalls(callsData.items || []);
    } catch (err) {
      if (err.message !== "Unauthorized") {
        setConnectionBadge("Laptop Offline", "badge-err");
      }
    }
  }

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderSyncTable(rows) {
    const tbody = $("recentSyncBody");
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="muted center">No sync events yet.</td></tr>';
      return;
    }
    tbody.innerHTML = rows
      .map(
        (r) => `
      <tr>
        <td>${esc(r.synced_at)}</td>
        <td>${esc(r.source)}</td>
        <td>${esc(r.records_added)}</td>
        <td>${esc(r.records_skipped)}</td>
        <td>${esc(r.client_ip || "local")}</td>
      </tr>`
      )
      .join("");
  }

  function renderTasks(items) {
    const list = $("tasksList");
    if (!items.length) {
      list.innerHTML = '<p class="muted center">No tasks logged yet.</p>';
      return;
    }
    list.innerHTML = items
      .map((t) => {
        const isDone = t.status === "Done";
        return `
        <div class="task-item ${isDone ? "done" : ""}">
          <div class="task-main">
            <input class="task-toggle" type="checkbox" data-task-id="${t.id}" ${isDone ? "checked" : ""} />
            <div>
              <div class="task-title">${esc(t.title)}</div>
              <div class="task-meta">
                <span class="badge ${isDone ? "badge-ok" : "badge-warn"}">${esc(t.status)}</span>
                • ${esc(t.category)} • ${esc(t.priority)}
                ${t.completed_at ? `• Done: ${esc(t.completed_at)}` : `• Added: ${esc(t.created_at)}`}
                ${t.notes ? `• ${esc(t.notes)}` : ""}
              </div>
            </div>
          </div>
          <div class="task-actions">
            <button class="btn btn-danger" data-delete-task="${t.id}" type="button">Delete</button>
          </div>
        </div>`;
      })
      .join("");
  }

  function renderApps(items) {
    const tbody = $("appsTableBody");
    if (!items.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="muted center">No app sessions logged yet.</td></tr>';
      return;
    }
    tbody.innerHTML = items
      .map(
        (r) => `
      <tr>
        <td>${esc(r.date)}</td>
        <td>${esc(r.start_time)}</td>
        <td>${esc(r.end_time)}</td>
        <td><strong>${esc(r.app_name)}</strong></td>
        <td>${(Number(r.duration_sec || 0) / 60).toFixed(1)} min</td>
        <td>${esc(r.category)}</td>
        <td>${esc(r.device)}</td>
      </tr>`
      )
      .join("");
  }

  function renderCalls(items) {
    const tbody = $("callsTableBody");
    if (!items.length) {
      tbody.innerHTML = '<tr><td colspan="8" class="muted center">No calls or SMS logged yet.</td></tr>';
      return;
    }
    tbody.innerHTML = items
      .map(
        (r) => `
      <tr>
        <td>${esc(r.date)}</td>
        <td>${esc(r.time)}</td>
        <td>${esc(r.record_type.toUpperCase())}</td>
        <td><span class="badge ${r.direction === "missed" ? "badge-err" : "badge-neutral"}">${esc(r.direction)}</span></td>
        <td>${esc(r.contact_name || "Unknown")}</td>
        <td>${esc(r.contact_number)}</td>
        <td>${esc(r.duration_sec)}s</td>
        <td>${esc(r.summary)}</td>
      </tr>`
      )
      .join("");
  }

  function nowParts() {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const date = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    const time = `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
    return { date, time };
  }

  function setupListeners() {
    // Tabs
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        $(`tab-${btn.dataset.tab}`).classList.add("active");
      });
    });

    // Copy buttons
    document.querySelectorAll("[data-copy]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const input = $(btn.dataset.copy);
        if (!input) return;
        try {
          await navigator.clipboard.writeText(input.value);
          showToast("Copied to clipboard!");
        } catch {
          input.select();
          document.execCommand("copy");
          showToast("Copied!");
        }
      });
    });

    // Auth form
    $("authForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      apiKey = $("apiKeyInput").value.trim();
      localStorage.setItem(STORAGE_KEY, apiKey);
      await refreshAll();
    });

    // Download & Rebuild Excel
    $("downloadExcelBtn").addEventListener("click", () => {
      if (!apiKey) return showToast("Enter API key first");
      window.location.href = `/api/export/excel?api_key=${encodeURIComponent(apiKey)}`;
    });

    $("rebuildExcelBtn").addEventListener("click", async () => {
      try {
        const res = await apiFetch("/api/excel/rebuild", { method: "POST" });
        showToast(res.excel_locked ? "Saved to fallback _latest.xlsx (close Excel first)" : "Excel rebuilt!");
        await refreshAll();
      } catch {
        showToast("Failed to rebuild Excel");
      }
    });

    $("refreshBtn").addEventListener("click", refreshAll);
    $("offlineQueueBtn").addEventListener("click", flushOfflineQueue);

    // Task filters
    document.querySelectorAll("[data-task-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-task-filter]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        taskFilter = btn.dataset.taskFilter;
        refreshAll();
      });
    });

    // Call filters
    document.querySelectorAll("[data-call-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-call-filter]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        callFilter = btn.dataset.callFilter;
        refreshAll();
      });
    });

    // Add task
    $("taskForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        client_id: (crypto.randomUUID ? crypto.randomUUID() : String(Date.now())),
        title: $("taskTitle").value.trim(),
        category: $("taskCategory").value.trim() || "General",
        priority: $("taskPriority").value,
        status: $("taskStatus").value,
        notes: $("taskNotes").value.trim(),
      };
      if (!payload.title) return;
      try {
        await apiFetch("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
        $("taskForm").reset();
        $("taskCategory").value = "General";
        showToast("Task saved to Excel!");
        await refreshAll();
      } catch {
        enqueueOffline("task", payload);
        $("taskForm").reset();
      }
    });

    // Toggle & delete task
    $("tasksList").addEventListener("change", async (e) => {
      if (e.target.classList.contains("task-toggle")) {
        const id = e.target.dataset.taskId;
        const status = e.target.checked ? "Done" : "Active";
        try {
          await apiFetch(`/api/tasks/${id}`, {
            method: "PATCH",
            body: JSON.stringify({ status }),
          });
          showToast(`Marked ${status}!`);
          await refreshAll();
        } catch {
          showToast("Could not update task");
        }
      }
    });

    $("tasksList").addEventListener("click", async (e) => {
      const id = e.target.dataset.deleteTask;
      if (!id) return;
      try {
        await apiFetch(`/api/tasks/${id}`, { method: "DELETE" });
        showToast("Task deleted");
        await refreshAll();
      } catch {
        showToast("Could not delete task");
      }
    });

    // Log App Usage
    $("appForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const { date, time } = nowParts();
      const mins = parseInt($("appDurationMin").value, 10) || 1;
      const payload = {
        date,
        start_time: time,
        end_time: time,
        app_name: $("appName").value.trim(),
        package_name: $("appPackage").value.trim() || "manual.entry",
        duration_sec: mins * 60,
        category: $("appCategory").value.trim() || "General",
        device: navigator.userAgent.includes("Android") ? "Android-Web" : "Laptop-Web",
      };
      try {
        await apiFetch("/api/app-usage", { method: "POST", body: JSON.stringify(payload) });
        $("appForm").reset();
        $("appPackage").value = "manual.entry";
        $("appCategory").value = "General";
        showToast("App usage logged to Excel!");
        await refreshAll();
      } catch {
        enqueueOffline("app", payload);
        $("appForm").reset();
      }
    });

    // Log Call / SMS
    $("callForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const { date, time } = nowParts();
      const payload = {
        date,
        time,
        timestamp: `${date} ${time}`,
        record_type: $("callType").value,
        direction: $("callDirection").value,
        contact_name: $("callContact").value.trim(),
        contact_number: $("callNumber").value.trim(),
        duration_sec: parseInt($("callDuration").value, 10) || 0,
        summary: $("callSummary").value.trim(),
        device: navigator.userAgent.includes("Android") ? "Android-Web" : "Laptop-Web",
      };
      try {
        await apiFetch("/api/calls-sms", { method: "POST", body: JSON.stringify(payload) });
        $("callForm").reset();
        $("callDuration").value = "0";
        showToast("Call/SMS logged to Excel!");
        await refreshAll();
      } catch {
        enqueueOffline("call_sms", payload);
        $("callForm").reset();
      }
    });
  }

  async function init() {
    extractKeyFromHash();
    setupListeners();
    renderQueueBadge();
    await loadPairingInfoIfLocal();
    await refreshAll();
    if (getQueue().length > 0 && apiKey) {
      await flushOfflineQueue();
    }
    window.addEventListener("online", flushOfflineQueue);
  }

  init();
})();
