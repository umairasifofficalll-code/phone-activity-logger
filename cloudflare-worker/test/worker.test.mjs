import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import worker from "../src/index.js";

function createD1Shim() {
  const sqlite = new DatabaseSync(":memory:");
  const migrationPath = path.resolve("cloudflare-worker/migrations/0001_init.sql");
  const sql = fs.readFileSync(migrationPath, "utf8");
  sqlite.exec(sql);

  return {
    prepare(query) {
      const stmt = sqlite.prepare(query);
      let bound = [];
      return {
        bind(...args) {
          bound = args;
          return this;
        },
        async all() {
          return { results: stmt.all(...bound) };
        },
        async first() {
          return stmt.get(...bound) ?? null;
        },
        async run() {
          const info = stmt.run(...bound);
          return {
            meta: {
              changes: Number(info.changes ?? 0),
              last_row_id: Number(info.lastInsertRowid ?? 0),
            },
          };
        },
      };
    },
  };
}

function makeEnv(apiKey = "test-secret-key") {
  return {
    API_KEY: apiKey,
    DB: createD1Shim(),
    ASSETS: {
      async fetch(req) {
        return new Response(`asset:${new URL(req.url).pathname}`, { status: 200 });
      },
    },
  };
}

test("Cloudflare Worker full API parity and D1 deduplication", async () => {
  const env = makeEnv();
  const base = "https://phone-activity-logger.example.workers.dev";

  // 1. Public health check
  const health = await worker.fetch(new Request(`${base}/api/health`), env);
  assert.equal(health.status, 200);
  const hJson = await health.json();
  assert.equal(hJson.status, "ok");
  assert.equal(hJson.mode, "cloudflare-d1");

  // 2. Auth enforcement (401 vs 200 header & query)
  const unauth = await worker.fetch(new Request(`${base}/api/stats`), env);
  assert.equal(unauth.status, 401);

  const authHdr = await worker.fetch(
    new Request(`${base}/api/stats`, { headers: { "X-API-Key": "test-secret-key" } }),
    env
  );
  assert.equal(authHdr.status, 200);

  const authQuery = await worker.fetch(
    new Request(`${base}/api/stats?api_key=test-secret-key`),
    env
  );
  assert.equal(authQuery.status, 200);

  // 3. Batch sync + deduplication
  const batchPayload = {
    source: "android-24x7",
    device: "Pixel 8",
    app_usage: [
      {
        date: "2026-12-01",
        start_time: "09:00:00",
        end_time: "09:10:00",
        app_name: "WhatsApp",
        package_name: "com.whatsapp",
        duration_sec: 600,
        category: "Social",
      },
    ],
    calls_sms: [
      {
        date: "2026-12-01",
        time: "10:00:00",
        record_type: "call",
        direction: "incoming",
        contact_name: "Ali",
        contact_number: "+923001112233",
        duration_sec: 90,
        summary: "Quick sync",
      },
      {
        date: "2026-12-01",
        time: "10:05:00",
        record_type: "sms",
        direction: "outgoing",
        contact_name: "Sara",
        contact_number: "+923004445566",
        duration_sec: 0,
        summary: "On my way",
      },
    ],
    tasks: [
      {
        client_id: "cloud-task-1",
        title: "Prepare invoice",
        category: "Work",
        priority: "High",
        status: "Active",
      },
    ],
  };

  const sync1 = await worker.fetch(
    new Request(`${base}/api/sync/batch`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": "test-secret-key" },
      body: JSON.stringify(batchPayload),
    }),
    env
  );
  assert.equal(sync1.status, 200);
  const s1 = await sync1.json();
  assert.equal(s1.added, 4);
  assert.equal(s1.skipped, 0);

  // Re-submit identical batch -> app & calls_sms deduplicated
  const sync2 = await worker.fetch(
    new Request(`${base}/api/sync/batch`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": "test-secret-key" },
      body: JSON.stringify(batchPayload),
    }),
    env
  );
  assert.equal(sync2.status, 200);
  const s2 = await sync2.json();
  assert.equal(s2.details.app_added, 0);
  assert.equal(s2.details.app_skipped, 1);
  assert.equal(s2.details.calls_sms_added, 0);
  assert.equal(s2.details.calls_sms_skipped, 2);

  // 4. Tasks CRUD lifecycle
  const createTask = await worker.fetch(
    new Request(`${base}/api/tasks`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": "test-secret-key" },
      body: JSON.stringify({ title: "Cloud checklist item", status: "Active" }),
    }),
    env
  );
  assert.equal(createTask.status, 200);
  const created = (await createTask.json()).item;
  assert.equal(created.status, "Active");
  assert.equal(created.completed_at, null);

  const patchTask = await worker.fetch(
    new Request(`${base}/api/tasks/${created.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", "X-API-Key": "test-secret-key" },
      body: JSON.stringify({ status: "Done" }),
    }),
    env
  );
  assert.equal(patchTask.status, 200);
  const patched = (await patchTask.json()).item;
  assert.equal(patched.status, "Done");
  assert.ok(patched.completed_at);

  const listTasks = await worker.fetch(
    new Request(`${base}/api/tasks?status=Done`, { headers: { "X-API-Key": "test-secret-key" } }),
    env
  );
  assert.equal((await listTasks.json()).items.length, 1);

  const delTask = await worker.fetch(
    new Request(`${base}/api/tasks/${created.id}`, {
      method: "DELETE",
      headers: { "X-API-Key": "test-secret-key" },
    }),
    env
  );
  assert.equal(delTask.status, 200);
  assert.equal((await delTask.json()).deleted, true);

  // 5. MacroDroid webhooks (POST + GET)
  const mdPost = await worker.fetch(
    new Request(`${base}/api/webhooks/macrodroid`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": "test-secret-key" },
      body: JSON.stringify({ event_type: "app", app_name: "YouTube", duration_sec: 120 }),
    }),
    env
  );
  assert.equal(mdPost.status, 200);
  assert.equal((await mdPost.json()).added, 1);

  const mdGet = await worker.fetch(
    new Request(`${base}/api/webhooks/macrodroid?api_key=test-secret-key&event_type=task&title=Via+Get&status=Done`),
    env
  );
  assert.equal(mdGet.status, 200);
  assert.equal((await mdGet.json()).added, 1);

  // 6. Export snapshot
  const snapResp = await worker.fetch(
    new Request(`${base}/api/export/snapshot`, { headers: { "X-API-Key": "test-secret-key" } }),
    env
  );
  assert.equal(snapResp.status, 200);
  const snap = await snapResp.json();
  assert.equal(snap.app_usage.length, 2);
  assert.equal(snap.calls_sms.length, 2);
  assert.equal(snap.tasks.length, 2);

  // 7. Edge Excel XML export
  const xlsResp = await worker.fetch(
    new Request(`${base}/api/export/excel?api_key=test-secret-key`),
    env
  );
  assert.equal(xlsResp.status, 200);
  assert.ok(xlsResp.headers.get("Content-Type").includes("application/vnd.ms-excel"));
  const xml = await xlsResp.text();
  assert.ok(xml.includes('<Worksheet ss:Name="Summary">'));
  assert.ok(xml.includes('<Worksheet ss:Name="App_Usage">'));
  assert.ok(xml.includes('<Worksheet ss:Name="Tasks_Done">'));
  assert.ok(xml.includes('<Worksheet ss:Name="Calls_SMS">'));

  // 8. Bundled PWA fallback when env.ASSETS is omitted
  const noAssetsEnv = { API_KEY: "test-secret-key", DB: env.DB };
  const htmlResp = await worker.fetch(new Request(`${base}/`), noAssetsEnv);
  assert.equal(htmlResp.status, 200);
  assert.ok(htmlResp.headers.get("Content-Type").includes("text/html"));
  const jsResp = await worker.fetch(new Request(`${base}/static/app.js`), noAssetsEnv);
  assert.equal(jsResp.status, 200);
  assert.ok(jsResp.headers.get("Content-Type").includes("application/javascript"));
});
