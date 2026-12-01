package com.phoneactivity.logger

import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Process
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

object AppUsageCollector {

    @Suppress("DEPRECATION")
    fun hasUsagePermission(context: Context): Boolean {
        val appOps = context.getSystemService(Context.APP_OPS_SERVICE) as AppOpsManager
        val mode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            appOps.unsafeCheckOpNoThrow(
                AppOpsManager.OPSTR_GET_USAGE_STATS,
                Process.myUid(),
                context.packageName
            )
        } else {
            appOps.checkOpNoThrow(
                AppOpsManager.OPSTR_GET_USAGE_STATS,
                Process.myUid(),
                context.packageName
            )
        }
        return mode == AppOpsManager.MODE_ALLOWED
    }

    fun collect(context: Context, sinceMs: Long, untilMs: Long): List<AppUsagePayload> {
        if (!hasUsagePermission(context) || untilMs <= sinceMs) return emptyList()

        val usm = context.getSystemService(Context.USAGE_STATS_SERVICE) as UsageStatsManager
        val pm = context.packageManager
        val events = usm.queryEvents(sinceMs, untilMs) ?: return emptyList()

        val dateFmt = SimpleDateFormat("yyyy-MM-dd", Locale.US)
        val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)

        val activeStarts = mutableMapOf<String, Long>()
        val results = mutableListOf<AppUsagePayload>()
        val event = UsageEvents.Event()

        while (events.hasNextEvent()) {
            events.getNextEvent(event)
            val pkg = event.packageName ?: continue
            val isResume = event.eventType == UsageEvents.Event.ACTIVITY_RESUMED ||
                event.eventType == UsageEvents.Event.MOVE_TO_FOREGROUND
            val isPause = event.eventType == UsageEvents.Event.ACTIVITY_PAUSED ||
                event.eventType == UsageEvents.Event.MOVE_TO_BACKGROUND

            if (isResume) {
                activeStarts[pkg] = event.timeStamp
            } else if (isPause) {
                val startMs = activeStarts.remove(pkg) ?: continue
                val durationSec = ((event.timeStamp - startMs) / 1000L).toInt()
                if (durationSec >= 5) {
                    val label = resolveAppName(pm, pkg)
                    val startDate = Date(startMs)
                    val endDate = Date(event.timeStamp)
                    results.add(
                        AppUsagePayload(
                            date = dateFmt.format(startDate),
                            start_time = timeFmt.format(startDate),
                            end_time = timeFmt.format(endDate),
                            app_name = label,
                            package_name = pkg,
                            duration_sec = durationSec
                        )
                    )
                }
            }
        }
        return results
    }

    private fun resolveAppName(pm: PackageManager, packageName: String): String {
        return try {
            val info = pm.getApplicationInfo(packageName, 0)
            pm.getApplicationLabel(info).toString()
        } catch (_: Exception) {
            packageName
        }
    }
}
