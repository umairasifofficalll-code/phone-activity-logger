package com.phoneactivity.logger

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.CallLog
import android.provider.ContactsContract
import android.provider.Telephony
import androidx.core.content.ContextCompat
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

object CallSmsCollector {

    fun collectCalls(context: Context, sinceMs: Long): Pair<List<CallSmsPayload>, Long> {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CALL_LOG) != PackageManager.PERMISSION_GRANTED) {
            return emptyList<CallSmsPayload>() to sinceMs
        }

        val dateFmt = SimpleDateFormat("yyyy-MM-dd", Locale.US)
        val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)
        val tsFmt = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US)
        val items = mutableListOf<CallSmsPayload>()
        var newestMs = sinceMs

        val projection = arrayOf(
            CallLog.Calls.NUMBER,
            CallLog.Calls.CACHED_NAME,
            CallLog.Calls.TYPE,
            CallLog.Calls.DATE,
            CallLog.Calls.DURATION
        )

        context.contentResolver.query(
            CallLog.Calls.CONTENT_URI,
            projection,
            "${CallLog.Calls.DATE} > ?",
            arrayOf(sinceMs.toString()),
            "${CallLog.Calls.DATE} ASC"
        )?.use { cursor ->
            val idxNum = cursor.getColumnIndexOrThrow(CallLog.Calls.NUMBER)
            val idxName = cursor.getColumnIndexOrThrow(CallLog.Calls.CACHED_NAME)
            val idxType = cursor.getColumnIndexOrThrow(CallLog.Calls.TYPE)
            val idxDate = cursor.getColumnIndexOrThrow(CallLog.Calls.DATE)
            val idxDur = cursor.getColumnIndexOrThrow(CallLog.Calls.DURATION)

            while (cursor.moveToNext()) {
                val number = cursor.getString(idxNum) ?: ""
                val cachedName = cursor.getString(idxName) ?: ""
                val type = cursor.getInt(idxType)
                val tsMs = cursor.getLong(idxDate)
                val dur = cursor.getInt(idxDur)
                if (tsMs > newestMs) newestMs = tsMs

                val direction = when (type) {
                    CallLog.Calls.INCOMING_TYPE -> "incoming"
                    CallLog.Calls.OUTGOING_TYPE -> "outgoing"
                    CallLog.Calls.MISSED_TYPE -> "missed"
                    CallLog.Calls.REJECTED_TYPE -> "rejected"
                    else -> "unknown"
                }

                val name = cachedName.ifBlank { lookupContactName(context, number) }
                val dt = Date(tsMs)
                items.add(
                    CallSmsPayload(
                        date = dateFmt.format(dt),
                        time = timeFmt.format(dt),
                        timestamp = tsFmt.format(dt),
                        record_type = "call",
                        direction = direction,
                        contact_name = name,
                        contact_number = number,
                        duration_sec = dur,
                        summary = "${direction.replaceFirstChar { it.uppercase() }} call (${dur}s)"
                    )
                )
            }
        }
        return items to newestMs
    }

    fun collectSms(context: Context, sinceMs: Long): Pair<List<CallSmsPayload>, Long> {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.READ_SMS) != PackageManager.PERMISSION_GRANTED) {
            return emptyList<CallSmsPayload>() to sinceMs
        }

        val dateFmt = SimpleDateFormat("yyyy-MM-dd", Locale.US)
        val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)
        val tsFmt = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US)
        val items = mutableListOf<CallSmsPayload>()
        var newestMs = sinceMs

        val projection = arrayOf(
            Telephony.Sms.ADDRESS,
            Telephony.Sms.BODY,
            Telephony.Sms.TYPE,
            Telephony.Sms.DATE
        )

        context.contentResolver.query(
            Telephony.Sms.CONTENT_URI,
            projection,
            "${Telephony.Sms.DATE} > ?",
            arrayOf(sinceMs.toString()),
            "${Telephony.Sms.DATE} ASC"
        )?.use { cursor ->
            val idxAddr = cursor.getColumnIndexOrThrow(Telephony.Sms.ADDRESS)
            val idxBody = cursor.getColumnIndexOrThrow(Telephony.Sms.BODY)
            val idxType = cursor.getColumnIndexOrThrow(Telephony.Sms.TYPE)
            val idxDate = cursor.getColumnIndexOrThrow(Telephony.Sms.DATE)

            while (cursor.moveToNext()) {
                val number = cursor.getString(idxAddr) ?: ""
                val body = cursor.getString(idxBody) ?: ""
                val type = cursor.getInt(idxType)
                val tsMs = cursor.getLong(idxDate)
                if (tsMs > newestMs) newestMs = tsMs

                val direction = when (type) {
                    Telephony.Sms.MESSAGE_TYPE_INBOX -> "incoming"
                    Telephony.Sms.MESSAGE_TYPE_SENT -> "outgoing"
                    else -> "unknown"
                }

                val name = lookupContactName(context, number)
                val dt = Date(tsMs)
                val preview = if (body.length > 80) body.take(77) + "..." else body
                items.add(
                    CallSmsPayload(
                        date = dateFmt.format(dt),
                        time = timeFmt.format(dt),
                        timestamp = tsFmt.format(dt),
                        record_type = "sms",
                        direction = direction,
                        contact_name = name,
                        contact_number = number,
                        duration_sec = 0,
                        summary = preview
                    )
                )
            }
        }
        return items to newestMs
    }

    private fun lookupContactName(context: Context, phoneNumber: String): String {
        if (phoneNumber.isBlank()) return ""
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CONTACTS) != PackageManager.PERMISSION_GRANTED) {
            return ""
        }
        return try {
            val uri = Uri.withAppendedPath(
                ContactsContract.PhoneLookup.CONTENT_FILTER_URI,
                Uri.encode(phoneNumber)
            )
            context.contentResolver.query(
                uri,
                arrayOf(ContactsContract.PhoneLookup.DISPLAY_NAME),
                null,
                null,
                null
            )?.use { c ->
                if (c.moveToFirst()) c.getString(0) ?: "" else ""
            } ?: ""
        } catch (_: Exception) {
            ""
        }
    }
}
