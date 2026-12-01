# Phone Activity Logger (Android -> Windows Excel)

Record your Android phone's **App Usage & Screen Time**, **Active / Done Tasks Checklist**, and **Phone Calls & SMS Activity** automatically into a formatted Excel workbook (`data/Phone_Activity_Log.xlsx`) on your Windows laptop — even when your phone and laptop are on **different networks** (mobile data 4G/5G vs. home/office Wi-Fi).

---

## What Gets Saved to Excel

Every sync updates **`data/Phone_Activity_Log.xlsx`** with 4 formatted sheets:

1. **`Summary`** — Formula-driven totals (total app sessions, screen time minutes/hours, active vs. done tasks, completion %, incoming/outgoing/missed calls, talk time, and SMS count).
2. **`App_Usage`** — Date, Start Time, End Time, App Name, Package Name, Duration (min), Category, Device, Synced At.
3. **`Tasks_Done`** — ID, Task Title, Category, Priority, Status (`Active` / `Done`), Created At, Completed At, Notes.
4. **`Calls_SMS`** — Date, Time, Type (`call` / `sms`), Direction (`incoming` / `outgoing` / `missed`), Contact Name, Phone Number, Duration (sec), Summary / Preview, Device, Synced At.

> **Safe while Excel is open:** If you have `Phone_Activity_Log.xlsx` open in Microsoft Excel when your phone syncs, your data is still saved in SQLite (`data/activity.db`) and written to `data/Phone_Activity_Log_latest.xlsx`. Close Excel and click **Rebuild** (or sync again) to update the main workbook.

---

## 1. Choose How to Run (24/7 Cloud vs. Laptop-Only)

### Option A: 24/7 Always-On Cloud (Records Even When Laptop Is OFF — Recommended)
Your phone sends data 24/7 to a free **Cloudflare Workers + D1** edge backend (`cloudflare-worker/`), and your Windows laptop automatically pulls all new records into `data/Phone_Activity_Log.xlsx` whenever it turns on:
1. Double-click **`scripts\deploy_cloudflare.bat`** — signs into Cloudflare, creates the free D1 database, applies migrations, uploads your API key, and prints your permanent 24/7 URL (`https://phone-activity-logger.<subdomain>.workers.dev/#key=<API_KEY>`).
2. Double-click **`scripts\install_startup_sync.bat`** — installs a silent Windows Startup background sync (`PhoneActivityCloudSync.vbs`) so `data/Phone_Activity_Log.xlsx` updates automatically every 60 seconds whenever your laptop is powered on (use `scripts\uninstall_startup_sync.bat` to remove it anytime, or `scripts\sync_cloud_to_excel.bat` to run it manually).
3. Point your Android phone (PWA, Android APK, or MacroDroid) to your `workers.dev` URL!

### Option B: Direct to Laptop Across Different Networks (Cloudflare Tunnel)
Double-click **`scripts\start_remote_access.bat`**.
- If `cloudflared` isn't installed yet, it prompts to run:
  ```powershell
  winget install Cloudflare.cloudflared
  ```
- It starts the FastAPI backend on port `8765`, opens a secure HTTPS Cloudflare Tunnel (`https://...trycloudflare.com`), updates the server's pairing QR code, and opens `http://127.0.0.1:8765` on your laptop.

### Option C: Permanent Private URL via Tailscale (Optional)
If you prefer a permanent private URL that never changes across restarts:
1. Install **Tailscale** on both your Windows laptop and your Android phone (sign in with the same account).
2. Run **`scripts\start_laptop_server.bat`**.
3. Set `PUBLIC_TUNNEL_URL=http://<your-laptop-tailscale-ip>:8765` or open the laptop's Tailscale IP directly on your phone.

### Option D: Same Wi-Fi Only
Double-click **`scripts\start_laptop_server.bat`** and scan the QR code from `http://127.0.0.1:8765`.

---

## 2. Connect Your Android Phone (3 Ways)

### Way 1: Instant Phone Web App / PWA (Zero Install)
1. Open the laptop dashboard at `http://127.0.0.1:8765`.
2. Scan the **Phone Pairing QR Code** with your Android camera.
3. Your phone opens the mobile dashboard and saves the API key automatically.
4. Tap Chrome's menu → **Add to Home screen** to use it like an app, add/mark **Active & Done Tasks**, and log entries even offline (queued until laptop is reachable).

### Way 2: Native Android Companion App (Automatic Background Sync)
The full Kotlin Android Studio project is inside `android-app/`.
- **Build without Android Studio (Cloud APK via GitHub Actions):**
  1. Push this project to a GitHub repository.
  2. Go to **Actions → Build Android Companion APK → Run workflow**.
  3. Download the generated `PhoneActivityLogger-debug-apk` artifact and install `app-debug.apk` on your Android phone.
- **Or open `android-app/` directly in Android Studio** and click **Run**.
- Inside the app:
  1. Paste the **Pairing URL** shown on your laptop dashboard (it auto-splits the URL and API key).
  2. Grant **Usage Access**, **Calls**, **SMS**, and **Contacts** permissions.
  3. Tap **Sync All Phone Activity to Excel Now** (and it will also auto-sync every 15 minutes in the background).

### Way 3: 5-Minute Automation via MacroDroid (No APK Build Needed)
Install **MacroDroid** from Google Play and add an **HTTP Request** action:
- **URL:** `<YOUR_TUNNEL_URL>/api/webhooks/macrodroid?api_key=<YOUR_API_KEY>`
- **Method:** `POST` (`application/json`)
- **Example JSON bodies:**
  - App closed: `{"event_type": "app", "app_name": "{app_name}", "duration_sec": 120}`
  - Call ended / missed: `{"event_type": "call", "direction": "incoming", "contact_name": "{call_name}", "contact_number": "{call_number}", "duration_sec": 45}`
  - SMS received: `{"event_type": "sms", "direction": "incoming", "contact_name": "{sms_name}", "contact_number": "{sms_number}", "summary": "{sms_message}"}`
  - Task done: `{"event_type": "task", "title": "Completed task", "status": "Done"}`

---

## 3. Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
