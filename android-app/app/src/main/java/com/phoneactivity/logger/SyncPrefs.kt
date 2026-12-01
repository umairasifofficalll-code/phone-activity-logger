package com.phoneactivity.logger

import android.content.Context
import android.os.Build
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken

data class AppUsagePayload(
    val date: String,
    val start_time: String,
    val end_time: String,
    val app_name: String,
    val package_name: String,
    val duration_sec: Int,
    val category: String = "Android App",
    val device: String = Build.MODEL ?: "Android"
)

data class CallSmsPayload(
    val date: String,
    val time: String,
    val timestamp: String,
    val record_type: String,
    val direction: String,
    val contact_name: String,
    val contact_number: String,
    val duration_sec: Int,
    val summary: String,
    val device: String = Build.MODEL ?: "Android"
)

data class TaskPayload(
    val client_id: String,
    val title: String,
    val category: String = "Phone",
    val priority: String = "Medium",
    var status: String = "Active",
    val created_at: String,
    var completed_at: String? = null,
    val notes: String = ""
)

data class BatchSyncPayload(
    val source: String = "android-app",
    val device: String = Build.MODEL ?: "Android",
    val app_usage: List<AppUsagePayload>,
    val calls_sms: List<CallSmsPayload>,
    val tasks: List<TaskPayload>
)

class SyncPrefs(context: Context) {
    private val prefs = context.getSharedPreferences("pal_prefs", Context.MODE_PRIVATE)
    private val gson = Gson()

    var serverUrl: String
        get() = prefs.getString("server_url", "") ?: ""
        set(value) = prefs.edit().putString("server_url", value.trim().trimEnd('/')).apply()

    var apiKey: String
        get() = prefs.getString("api_key", "") ?: ""
        set(value) = prefs.edit().putString("api_key", value.trim()).apply()

    var lastUsageSyncMs: Long
        get() = prefs.getLong("last_usage_sync_ms", System.currentTimeMillis() - 24L * 3600L * 1000L)
        set(value) = prefs.edit().putLong("last_usage_sync_ms", value).apply()

    var lastCallSyncMs: Long
        get() = prefs.getLong("last_call_sync_ms", System.currentTimeMillis() - 7L * 24L * 3600L * 1000L)
        set(value) = prefs.edit().putLong("last_call_sync_ms", value).apply()

    var lastSmsSyncMs: Long
        get() = prefs.getLong("last_sms_sync_ms", System.currentTimeMillis() - 7L * 24L * 3600L * 1000L)
        set(value) = prefs.edit().putLong("last_sms_sync_ms", value).apply()

    var lastSyncSummary: String
        get() = prefs.getString("last_sync_summary", "Not synced yet") ?: "Not synced yet"
        set(value) = prefs.edit().putString("last_sync_summary", value).apply()

    fun getTasks(): MutableList<TaskPayload> {
        val raw = prefs.getString("local_tasks", "[]") ?: "[]"
        val type = object : TypeToken<MutableList<TaskPayload>>() {}.type
        return gson.fromJson(raw, type) ?: mutableListOf()
    }

    fun saveTasks(tasks: List<TaskPayload>) {
        prefs.edit().putString("local_tasks", gson.toJson(tasks)).apply()
    }

    fun getPendingBatches(): MutableList<BatchSyncPayload> {
        val raw = prefs.getString("pending_batches", "[]") ?: "[]"
        val type = object : TypeToken<MutableList<BatchSyncPayload>>() {}.type
        return gson.fromJson(raw, type) ?: mutableListOf()
    }

    fun savePendingBatches(batches: List<BatchSyncPayload>) {
        prefs.edit().putString("pending_batches", gson.toJson(batches)).apply()
    }

    fun enqueueBatch(batch: BatchSyncPayload) {
        val current = getPendingBatches()
        current.add(batch)
        savePendingBatches(current)
    }
}
