package com.phoneactivity.logger

import android.content.Context
import com.google.gson.Gson
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit

data class SyncOutcome(
    val success: Boolean,
    val message: String
)

object SyncClient {
    private val gson = Gson()
    private val jsonMedia = "application/json; charset=utf-8".toMediaType()
    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .build()

    fun syncNow(context: Context): SyncOutcome {
        val prefs = SyncPrefs(context)
        val serverUrl = prefs.serverUrl
        val apiKey = prefs.apiKey

        if (serverUrl.isBlank() || apiKey.isBlank()) {
            return SyncOutcome(false, "Configure Laptop URL & API Key first.")
        }

        val nowMs = System.currentTimeMillis()
        val usageSince = prefs.lastUsageSyncMs
        val appEvents = AppUsageCollector.collect(context, usageSince, nowMs)
        val (calls, newestCallMs) = CallSmsCollector.collectCalls(context, prefs.lastCallSyncMs)
        val (sms, newestSmsMs) = CallSmsCollector.collectSms(context, prefs.lastSmsSyncMs)
        val tasks = prefs.getTasks()

        val currentBatch = BatchSyncPayload(
            app_usage = appEvents,
            calls_sms = calls + sms,
            tasks = tasks
        )

        val pending = prefs.getPendingBatches()
        pending.add(currentBatch)

        val remaining = mutableListOf<BatchSyncPayload>()
        var anyFailed = false
        var lastErr = ""

        for (batch in pending) {
            if (anyFailed) {
                remaining.add(batch)
                continue
            }
            val result = postBatch(serverUrl, apiKey, batch)
            if (!result.first) {
                anyFailed = true
                lastErr = result.second
                remaining.add(batch)
            }
        }

        // Advance watermarks for data already captured into pending or sent
        prefs.lastUsageSyncMs = nowMs
        if (newestCallMs > prefs.lastCallSyncMs) prefs.lastCallSyncMs = newestCallMs
        if (newestSmsMs > prefs.lastSmsSyncMs) prefs.lastSmsSyncMs = newestSmsMs
        prefs.savePendingBatches(remaining)

        val stamp = SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US).format(Date())
        return if (!anyFailed) {
            val msg = "Synced at $stamp (${appEvents.size} apps, ${calls.size} calls, ${sms.size} SMS, ${tasks.size} tasks)"
            prefs.lastSyncSummary = msg
            SyncOutcome(true, msg)
        } else {
            val msg = "Queued offline (${remaining.size} pending): $lastErr"
            prefs.lastSyncSummary = msg
            SyncOutcome(false, msg)
        }
    }

    private fun postBatch(serverUrl: String, apiKey: String, batch: BatchSyncPayload): Pair<Boolean, String> {
        return try {
            val body = gson.toJson(batch).toRequestBody(jsonMedia)
            val req = Request.Builder()
                .url("$serverUrl/api/sync/batch")
                .addHeader("X-API-Key", apiKey)
                .post(body)
                .build()
            http.newCall(req).execute().use { resp ->
                if (resp.isSuccessful) {
                    true to "OK"
                } else {
                    false to "HTTP ${resp.code}"
                }
            }
        } catch (e: Exception) {
            false to (e.message ?: "Network error")
        }
    }
}
