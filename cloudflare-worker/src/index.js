/**
 * Phone Activity Logger — 24/7 Cloudflare Worker + D1 Backend
 * Records Android App Usage, Active/Done Tasks, and Calls/SMS even when laptop is off.
 */

import { ASSETS_MAP } from "./assets_bundle.js";

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, X-API-Key",
};

function jsonResponse(data, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...CORS_HEADERS,
      ...extraHeaders,
    },
  });
}

function nowIso() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return (
    `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ` +
    `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`
  );
}

async function computeEventHash(...parts) {
  const normalized = parts
    .map((p) => (p ? String(p).trim().toLowerCase() : ""))
    .join("|");
  const bytes = new TextEncoder().encode(normalized);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function checkAuth(request, env, url) {
  const expected = env.API_KEY;
  if (!expected) return false;
  const headerKey = request.headers.get("X-API-Key");
  const queryKey = url.searchParams.get("api_key");
  const provided = headerKey || queryKey || "";
  return provided === expected;
}

function getClientIp(request) {
  return (
    request.headers.get("CF-Connecting-IP") ||
    request.headers.get("X-Forwarded-For") ||
    "cloud"
  );
}

async function insertAppUsage(db, items, defaultDevice = "Android") {
  let added = 0;
  let skipped = 0;
  const now = nowIso();

  for (const item of items) {
    const device = item.device || defaultDevice;
    const durationSec = Math.max(0, Number(item.duration_sec || 0) | 0);
    const ehash = await computeEventHash(
      "app",
      item.date,
      item.start_time,
      item.end_time || "",
      item.package_name || "unknown",
      item.app_name,
      durationSec,
      device
    );
    const res = await db
      .prepare(
        `INSERT OR IGNORE INTO app_usage
         (event_hash, date, start_time, end_time, app_name, package_name, duration_sec, category, device, synced_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
      )
      .bind(
        ehash,
        String(item.date || ""),
        String(item.start_time || ""),
        String(item.end_time || ""),
        String(item.app_name || "Unknown App"),
        String(item.package_name || "unknown"),
        durationSec,
        String(item.category || "General"),
        device,
        now
      )
      .run();

    if ((res?.meta?.changes || 0) > 0) {
      added += 1;
    } else {
      skipped += 1;
    }
  }
  return { added, skipped };
}

async function insertCallsSms(db, items, defaultDevice = "Android") {
  let added = 0;
  let skipped = 0;
  const now = nowIso();

  for (const item of items) {
    const device = item.device || defaultDevice;
    const date = String(item.date || "");
    const time = String(item.time || "");
    const ts = String(item.timestamp || `${date} ${time}`.trim());
    const recordType = item.record_type === "sms" ? "sms" : "call";
    const direction = String(item.direction || "unknown");
    const durationSec = Math.max(0, Number(item.duration_sec || 0) | 0);
    const ehash = await computeEventHash(
      recordType,
      date,
      time,
      ts,
      direction,
      item.contact_number || "",
      durationSec,
      item.summary || "",
      device
    );

    const res = await db
      .prepare(
        `INSERT OR IGNORE INTO calls_sms
         (event_hash, date, time, timestamp, record_type, direction, contact_name, contact_number, duration_sec, summary, device, synced_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
      )
      .bind(
        ehash,
        date,
        time,
        ts,
        recordType,
        direction,
        String(item.contact_name || ""),
        String(item.contact_number || ""),
        durationSec,
        String(item.summary || ""),
        device,
        now
      )
      .run();

    if ((res?.meta?.changes || 0) > 0) {
      added += 1;
    } else {
      skipped += 1;
    }
  }
  return { added, skipped };
}

async function upsertTasks(db, items) {
  let added = 0;
  let updated = 0;
  const results = [];
  const now = nowIso();

  for (const item of items) {
    const clientId = item.client_id || crypto.randomUUID();
    const status = item.status === "Done" ? "Done" : "Active";
    const createdAt = item.created_at || now;
    const completedAt =
      status === "Done" ? item.completed_at || now : null;
    const title = String(item.title || "").trim();
    if (!title) continue;

    const existing = await db
      .prepare("SELECT * FROM tasks WHERE client_id = ?")
      .bind(clientId)
      .first();

    if (existing) {
      await db
        .prepare(
          `UPDATE tasks
           SET title = ?, category = ?, priority = ?, status = ?, completed_at = ?, notes = ?, updated_at = ?
           WHERE client_id = ?`
        )
        .bind(
          title,
          String(item.category || "General"),
          String(item.priority || "Medium"),
          status,
          completedAt,
          String(item.notes || ""),
          now,
          clientId
        )
        .run();
      updated += 1;
      const row = await db
        .prepare("SELECT * FROM tasks WHERE client_id = ?")
        .bind(clientId)
        .first();
      if (row) results.push(row);
    } else {
      const res = await db
        .prepare(
          `INSERT INTO tasks
           (client_id, title, category, priority, status, created_at, completed_at, notes, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`
        )
        .bind(
          clientId,
          title,
          String(item.category || "General"),
          String(item.priority || "Medium"),
          status,
          createdAt,
          completedAt,
          String(item.notes || ""),
          now
        )
        .run();
      added += 1;
      const lastId = res?.meta?.last_row_id;
      const row = lastId
        ? await db.prepare("SELECT * FROM tasks WHERE id = ?").bind(lastId).first()
        : await db.prepare("SELECT * FROM tasks WHERE client_id = ?").bind(clientId).first();
      if (row) results.push(row);
    }
  }
  return { added, updated, results };
}

async function logSync(db, source, added, skipped, clientIp = "") {
  await db
    .prepare(
      `INSERT INTO sync_log (synced_at, source, records_added, records_skipped, client_ip)
       VALUES (?, ?, ?, ?, ?)`
    )
    .bind(nowIso(), source, added, skipped, clientIp)
    .run();
}

async function getStats(db) {
  const appRow =
    (await db
      .prepare(
        "SELECT COUNT(*) AS cnt, COALESCE(SUM(duration_sec), 0) AS total_sec FROM app_usage"
      )
      .first()) || {};
  const callsRow =
    (await db
      .prepare(
        `SELECT
           COUNT(*) AS total_calls,
           SUM(CASE WHEN direction = 'incoming' THEN 1 ELSE 0 END) AS incoming_calls,
           SUM(CASE WHEN direction = 'outgoing' THEN 1 ELSE 0 END) AS outgoing_calls,
           SUM(CASE WHEN direction = 'missed' THEN 1 ELSE 0 END) AS missed_calls,
           COALESCE(SUM(duration_sec), 0) AS call_sec
         FROM calls_sms WHERE record_type = 'call'`
      )
      .first()) || {};
  const smsRow =
    (await db
      .prepare(
        "SELECT COUNT(*) AS total_sms FROM calls_sms WHERE record_type = 'sms'"
      )
      .first()) || {};
  const tasksRow =
    (await db
      .prepare(
        `SELECT
           COUNT(*) AS total_tasks,
           SUM(CASE WHEN status = 'Active' THEN 1 ELSE 0 END) AS active_tasks,
           SUM(CASE WHEN status = 'Done' THEN 1 ELSE 0 END) AS done_tasks
         FROM tasks`
      )
      .first()) || {};
  const syncRes = await db
    .prepare("SELECT * FROM sync_log ORDER BY id DESC LIMIT 10")
    .all();

  const totalTasks = Number(tasksRow.total_tasks || 0);
  const doneTasks = Number(tasksRow.done_tasks || 0);
  const completionRate =
    totalTasks > 0 ? Math.round((doneTasks / totalTasks) * 1000) / 10 : 0.0;

  return {
    mode: "cloudflare",
    app_sessions: Number(appRow.cnt || 0),
    screen_time_min: Math.round((Number(appRow.total_sec || 0) / 60) * 100) / 100,
    total_calls: Number(callsRow.total_calls || 0),
    incoming_calls: Number(callsRow.incoming_calls || 0),
    outgoing_calls: Number(callsRow.outgoing_calls || 0),
    missed_calls: Number(callsRow.missed_calls || 0),
    call_duration_min: Math.round((Number(callsRow.call_sec || 0) / 60) * 100) / 100,
    total_sms: Number(smsRow.total_sms || 0),
    total_tasks: totalTasks,
    active_tasks: Number(tasksRow.active_tasks || 0),
    done_tasks: doneTasks,
    completion_rate_pct: completionRate,
    excel_locked: false,
    recent_syncs: syncRes?.results || [],
  };
}

function xmlEsc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function buildWorksheetXml(name, headers, rows) {
  const headerCells = headers
    .map((h) => `<Cell ss:StyleID="hdr"><Data ss:Type="String">${xmlEsc(h)}</Data></Cell>`)
    .join("");
  const dataRows = rows
    .map((row) => {
      const cells = row
        .map((v) => {
          const isNum = typeof v === "number" && Number.isFinite(v);
          const type = isNum ? "Number" : "String";
          return `<Cell><Data ss:Type="${type}">${xmlEsc(v)}</Data></Cell>`;
        })
        .join("");
      return `<Row>${cells}</Row>`;
    })
    .join("\n");

  return `<Worksheet ss:Name="${xmlEsc(name)}">
  <Table>
    <Row>${headerCells}</Row>
    ${dataRows}
  </Table>
</Worksheet>`;
}

function buildSpreadsheetMl(stats, appUsage, tasks, callsSms) {
  const summaryRows = [
    ["App Usage", "Total App Sessions", stats.app_sessions],
    ["App Usage", "Total Screen Time (Minutes)", stats.screen_time_min],
    ["Tasks", "Total Tasks", stats.total_tasks],
    ["Tasks", "Active Tasks", stats.active_tasks],
    ["Tasks", "Done Tasks", stats.done_tasks],
    ["Tasks", "Completion Rate (%)", stats.completion_rate_pct],
    ["Calls & SMS", "Total Calls", stats.total_calls],
    ["Calls & SMS", "Call Duration (Minutes)", stats.call_duration_min],
    ["Calls & SMS", "Total SMS", stats.total_sms],
  ];

  const appRows = appUsage.map((r) => [
    r.date,
    r.start_time,
    r.end_time,
    r.app_name,
    r.package_name,
    Math.round(((Number(r.duration_sec || 0) / 60) + Number.EPSILON) * 100) / 100,
    r.category,
    r.device,
    r.synced_at,
  ]);

  const taskRows = tasks.map((r) => [
    r.id,
    r.title,
    r.category,
    r.priority,
    r.status,
    r.created_at,
    r.completed_at || "",
    r.notes,
  ]);

  const callRows = callsSms.map((r) => [
    r.date,
    r.time,
    r.record_type,
    r.direction,
    r.contact_name,
    r.contact_number,
    Number(r.duration_sec || 0),
    r.summary,
    r.device,
    r.synced_at,
  ]);

  return `<?xml version="1.0" encoding="UTF-8"?>
<?mso-application progid="Excel.Sheet"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
          xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
  <Styles>
    <Style ss:ID="hdr">
      <Font ss:Bold="1" ss:Color="#FFFFFF"/>
      <Interior ss:Color="#1E293B" ss:Pattern="Solid"/>
    </Style>
  </Styles>
  ${buildWorksheetXml("Summary", ["Category", "Metric", "Value"], summaryRows)}
  ${buildWorksheetXml("App_Usage", ["Date", "Start Time", "End Time", "App Name", "Package Name", "Duration (min)", "Category", "Device", "Synced At"], appRows)}
  ${buildWorksheetXml("Tasks_Done", ["ID", "Task Title", "Category", "Priority", "Status", "Created At", "Completed At", "Notes"], taskRows)}
  ${buildWorksheetXml("Calls_SMS", ["Date", "Time", "Type", "Direction", "Contact Name", "Phone Number", "Duration (sec)", "Summary", "Device", "Synced At"], callRows)}
</Workbook>`;
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    const url = new URL(request.url);
    const path = url.pathname;

    // Public health check
    if (path === "/api/health" && request.method === "GET") {
      return jsonResponse({ status: "ok", mode: "cloudflare-d1", version: "1.0.0" });
    }

    // Serve static assets for non-API routes
    if (!path.startsWith("/api/")) {
      if (env.ASSETS) {
        return env.ASSETS.fetch(request);
      }
      const assetKey = path === "/" ? "/index.html" : path;
      const bundled = ASSETS_MAP[assetKey];
      if (bundled) {
        return new Response(bundled.body, {
          status: 200,
          headers: { "Content-Type": bundled.contentType },
        });
      }
      return new Response("Not Found", { status: 404 });
    }

    // Enforce API key on all other /api/* endpoints
    if (!checkAuth(request, env, url)) {
      return jsonResponse({ detail: "Invalid or missing API key" }, 401);
    }

    const db = env.DB;
    const clientIp = getClientIp(request);

    try {
      if (path === "/api/stats" && request.method === "GET") {
        return jsonResponse(await getStats(db));
      }

      if (path === "/api/sync/batch" && request.method === "POST") {
        const payload = await request.json();
        const defaultDevice = payload.device || "Android";
        const appRes = await insertAppUsage(db, payload.app_usage || [], defaultDevice);
        const callRes = await insertCallsSms(db, payload.calls_sms || [], defaultDevice);
        const taskRes = await upsertTasks(db, payload.tasks || []);

        const added = appRes.added + callRes.added + taskRes.added + taskRes.updated;
        const skipped = appRes.skipped + callRes.skipped;
        await logSync(db, payload.source || "android-client", added, skipped, clientIp);

        return jsonResponse({
          added,
          skipped,
          excel_updated: false,
          excel_locked: false,
          excel_path: "Cloudflare D1 (syncs to Laptop Excel automatically)",
          details: {
            app_added: appRes.added,
            app_skipped: appRes.skipped,
            calls_sms_added: callRes.added,
            calls_sms_skipped: callRes.skipped,
            tasks_added: taskRes.added,
            tasks_updated: taskRes.updated,
          },
        });
      }

      if (path === "/api/app-usage" && request.method === "GET") {
        const date = url.searchParams.get("date");
        const limit = Math.min(Number(url.searchParams.get("limit") || 500), 5000);
        const res = date
          ? await db
              .prepare("SELECT * FROM app_usage WHERE date = ? ORDER BY date DESC, start_time DESC, id DESC LIMIT ?")
              .bind(date, limit)
              .all()
          : await db
              .prepare("SELECT * FROM app_usage ORDER BY date DESC, start_time DESC, id DESC LIMIT ?")
              .bind(limit)
              .all();
        return jsonResponse({ items: res?.results || [] });
      }

      if (path === "/api/app-usage" && request.method === "POST") {
        const item = await request.json();
        const { added, skipped } = await insertAppUsage(db, [item], item.device || "Android");
        await logSync(db, "manual-app", added, skipped, clientIp);
        return jsonResponse({
          added,
          skipped,
          excel_updated: false,
          excel_locked: false,
          excel_path: "Cloudflare D1",
        });
      }

      if (path === "/api/calls-sms" && request.method === "GET") {
        const recordType = url.searchParams.get("record_type");
        const date = url.searchParams.get("date");
        const limit = Math.min(Number(url.searchParams.get("limit") || 500), 5000);
        const clauses = [];
        const binds = [];
        if (recordType) {
          clauses.push("record_type = ?");
          binds.push(recordType);
        }
        if (date) {
          clauses.push("date = ?");
          binds.push(date);
        }
        const whereSql = clauses.length ? `WHERE ${clauses.join(" AND ")}` : "";
        binds.push(limit);
        const res = await db
          .prepare(`SELECT * FROM calls_sms ${whereSql} ORDER BY date DESC, time DESC, id DESC LIMIT ?`)
          .bind(...binds)
          .all();
        return jsonResponse({ items: res?.results || [] });
      }

      if (path === "/api/calls-sms" && request.method === "POST") {
        const item = await request.json();
        const { added, skipped } = await insertCallsSms(db, [item], item.device || "Android");
        await logSync(db, "manual-call-sms", added, skipped, clientIp);
        return jsonResponse({
          added,
          skipped,
          excel_updated: false,
          excel_locked: false,
          excel_path: "Cloudflare D1",
        });
      }

      if (path === "/api/tasks" && request.method === "GET") {
        const statusFilter = url.searchParams.get("status");
        const limit = Math.min(Number(url.searchParams.get("limit") || 500), 5000);
        const res = statusFilter
          ? await db
              .prepare(
                "SELECT * FROM tasks WHERE status = ? ORDER BY CASE status WHEN 'Active' THEN 0 ELSE 1 END, id DESC LIMIT ?"
              )
              .bind(statusFilter, limit)
              .all()
          : await db
              .prepare(
                "SELECT * FROM tasks ORDER BY CASE status WHEN 'Active' THEN 0 ELSE 1 END, id DESC LIMIT ?"
              )
              .bind(limit)
              .all();
        return jsonResponse({ items: res?.results || [] });
      }

      if (path === "/api/tasks" && request.method === "POST") {
        const item = await request.json();
        const { added, updated, results } = await upsertTasks(db, [item]);
        await logSync(db, "task-create", added + updated, 0, clientIp);
        return jsonResponse({
          item: results[0] || null,
          excel_locked: false,
          excel_path: "Cloudflare D1",
        });
      }

      const taskMatch = path.match(/^\/api\/tasks\/(\d+)$/);
      if (taskMatch && request.method === "PATCH") {
        const taskId = Number(taskMatch[1]);
        const existing = await db.prepare("SELECT * FROM tasks WHERE id = ?").bind(taskId).first();
        if (!existing) return jsonResponse({ detail: "Task not found" }, 404);

        const patch = await request.json();
        const now = nowIso();
        const title = patch.title !== undefined ? patch.title : existing.title;
        const category = patch.category !== undefined ? patch.category : existing.category;
        const priority = patch.priority !== undefined ? patch.priority : existing.priority;
        const status = patch.status !== undefined ? patch.status : existing.status;
        const notes = patch.notes !== undefined ? patch.notes : existing.notes;
        let completedAt = existing.completed_at;
        if (patch.status === "Done" && !completedAt) completedAt = now;
        else if (patch.status === "Active") completedAt = null;

        await db
          .prepare(
            `UPDATE tasks
             SET title = ?, category = ?, priority = ?, status = ?, completed_at = ?, notes = ?, updated_at = ?
             WHERE id = ?`
          )
          .bind(title, category, priority, status, completedAt, notes, now, taskId)
          .run();

        const updatedRow = await db.prepare("SELECT * FROM tasks WHERE id = ?").bind(taskId).first();
        await logSync(db, "task-update", 1, 0, clientIp);
        return jsonResponse({ item: updatedRow, excel_locked: false, excel_path: "Cloudflare D1" });
      }

      if (taskMatch && request.method === "DELETE") {
        const taskId = Number(taskMatch[1]);
        const res = await db.prepare("DELETE FROM tasks WHERE id = ?").bind(taskId).run();
        if ((res?.meta?.changes || 0) === 0) {
          return jsonResponse({ detail: "Task not found" }, 404);
        }
        await logSync(db, "task-delete", 0, 0, clientIp);
        return jsonResponse({ deleted: true, excel_locked: false, excel_path: "Cloudflare D1" });
      }

      if (path === "/api/webhooks/macrodroid" && (request.method === "POST" || request.method === "GET")) {
        const data = Object.fromEntries(url.searchParams.entries());
        if (request.method === "POST") {
          try {
            const body = await request.json();
            if (body && typeof body === "object") {
              for (const [k, v] of Object.entries(body)) {
                if (v !== null && v !== undefined) data[k] = v;
              }
            }
          } catch {
            // ignore non-JSON body
          }
        }
        delete data.api_key;

        const now = nowIso();
        let [dateStr, timeStr] = now.split(" ");
        if (data.timestamp && String(data.timestamp).includes(" ")) {
          const parts = String(data.timestamp).split(" ", 2);
          dateStr = parts[0];
          timeStr = parts[1];
        }

        const eventType = data.event_type || "app";
        const device = data.device || "Android";
        let added = 0;
        let skipped = 0;

        if (eventType === "app") {
          const r = await insertAppUsage(
            db,
            [
              {
                date: dateStr,
                start_time: timeStr,
                end_time: timeStr,
                app_name: data.app_name || data.title || "Unknown App",
                package_name: data.package_name || "macrodroid",
                duration_sec: Number(data.duration_sec || 0),
                category: data.category || "General",
                device,
              },
            ],
            device
          );
          added = r.added;
          skipped = r.skipped;
        } else if (eventType === "call" || eventType === "sms") {
          const r = await insertCallsSms(
            db,
            [
              {
                date: dateStr,
                time: timeStr,
                timestamp: data.timestamp || `${dateStr} ${timeStr}`,
                record_type: eventType,
                direction: data.direction || "unknown",
                contact_name: data.contact_name || "",
                contact_number: data.contact_number || "",
                duration_sec: Number(data.duration_sec || 0),
                summary: data.summary || data.title || "",
                device,
              },
            ],
            device
          );
          added = r.added;
          skipped = r.skipped;
        } else if (eventType === "task") {
          const r = await upsertTasks(db, [
            {
              title: data.title || data.summary || "Phone Task",
              category: data.category || "General",
              priority: data.priority || "Medium",
              status: data.status || "Done",
              notes: data.notes || "",
            },
          ]);
          added = r.added + r.updated;
        }

        await logSync(db, "macrodroid", added, skipped, clientIp);
        return jsonResponse({
          added,
          skipped,
          excel_updated: false,
          excel_locked: false,
          excel_path: "Cloudflare D1",
        });
      }

      if (path === "/api/export/snapshot" && request.method === "GET") {
        const [apps, calls, tasks] = await Promise.all([
          db.prepare("SELECT * FROM app_usage ORDER BY id ASC LIMIT 50000").all(),
          db.prepare("SELECT * FROM calls_sms ORDER BY id ASC LIMIT 50000").all(),
          db.prepare("SELECT * FROM tasks ORDER BY id ASC LIMIT 50000").all(),
        ]);
        return jsonResponse({
          exported_at: nowIso(),
          app_usage: apps?.results || [],
          calls_sms: calls?.results || [],
          tasks: tasks?.results || [],
        });
      }

      if (path === "/api/export/excel" && request.method === "GET") {
        const [stats, apps, tasks, calls] = await Promise.all([
          getStats(db),
          db.prepare("SELECT * FROM app_usage ORDER BY date DESC, start_time DESC, id DESC LIMIT 50000").all(),
          db.prepare("SELECT * FROM tasks ORDER BY CASE status WHEN 'Active' THEN 0 ELSE 1 END, id DESC LIMIT 50000").all(),
          db.prepare("SELECT * FROM calls_sms ORDER BY date DESC, time DESC, id DESC LIMIT 50000").all(),
        ]);
        const xml = buildSpreadsheetMl(
          stats,
          apps?.results || [],
          tasks?.results || [],
          calls?.results || []
        );
        return new Response(xml, {
          status: 200,
          headers: {
            "Content-Type": "application/vnd.ms-excel; charset=utf-8",
            "Content-Disposition": 'attachment; filename="Phone_Activity_Log_Cloud.xls"',
            ...CORS_HEADERS,
          },
        });
      }

      return jsonResponse({ detail: "Not found" }, 404);
    } catch (err) {
      return jsonResponse({ detail: err?.message || "Internal error" }, 500);
    }
  },
};
