package com.phoneactivity.logger

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.provider.Settings
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.google.android.material.textfield.TextInputEditText
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID
import java.util.concurrent.Executors

class MainActivity : AppCompatActivity() {

    private lateinit var prefs: SyncPrefs
    private val executor = Executors.newSingleThreadExecutor()

    private lateinit var editServerUrl: TextInputEditText
    private lateinit var editApiKey: TextInputEditText
    private lateinit var txtPermissions: TextView
    private lateinit var txtSyncStatus: TextView
    private lateinit var editTaskTitle: EditText
    private lateinit var tasksContainer: LinearLayout

    private val permLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        updatePermissionText()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        prefs = SyncPrefs(this)
        SyncWorker.schedule(this)

        editServerUrl = findViewById(R.id.editServerUrl)
        editApiKey = findViewById(R.id.editApiKey)
        txtPermissions = findViewById(R.id.txtPermissionsStatus)
        txtSyncStatus = findViewById(R.id.txtSyncStatus)
        editTaskTitle = findViewById(R.id.editTaskTitle)
        tasksContainer = findViewById(R.id.tasksContainer)

        editServerUrl.setText(prefs.serverUrl)
        editApiKey.setText(prefs.apiKey)
        txtSyncStatus.text = prefs.lastSyncSummary

        findViewById<Button>(R.id.btnSaveConfig).setOnClickListener { saveConfig() }
        findViewById<Button>(R.id.btnGrantUsage).setOnClickListener {
            startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS))
        }
        findViewById<Button>(R.id.btnGrantRuntime).setOnClickListener {
            permLauncher.launch(
                arrayOf(
                    Manifest.permission.READ_CALL_LOG,
                    Manifest.permission.READ_SMS,
                    Manifest.permission.READ_CONTACTS
                )
            )
        }
        findViewById<Button>(R.id.btnSyncNow).setOnClickListener { triggerManualSync() }
        findViewById<Button>(R.id.btnAddTask).setOnClickListener { addTask() }

        updatePermissionText()
        renderTasks()
    }

    override fun onResume() {
        super.onResume()
        updatePermissionText()
    }

    private fun saveConfig() {
        var rawUrl = editServerUrl.text?.toString()?.trim() ?: ""
        var rawKey = editApiKey.text?.toString()?.trim() ?: ""

        // Support pasting full pairing URL like https://xyz.trycloudflare.com/#key=abcdef
        if (rawUrl.contains("#key=")) {
            val parts = rawUrl.split("#key=", limit = 2)
            rawUrl = parts[0].trimEnd('/')
            if (rawKey.isBlank() && parts.size > 1) {
                rawKey = parts[1].trim()
                editApiKey.setText(rawKey)
            }
            editServerUrl.setText(rawUrl)
        }

        prefs.serverUrl = rawUrl
        prefs.apiKey = rawKey
        Toast.makeText(this, "Connection saved", Toast.LENGTH_SHORT).show()
    }

    private fun updatePermissionText() {
        val usageOk = AppUsageCollector.hasUsagePermission(this)
        val callsOk = ContextCompat.checkSelfPermission(this, Manifest.permission.READ_CALL_LOG) == PackageManager.PERMISSION_GRANTED
        val smsOk = ContextCompat.checkSelfPermission(this, Manifest.permission.READ_SMS) == PackageManager.PERMISSION_GRANTED
        val contactsOk = ContextCompat.checkSelfPermission(this, Manifest.permission.READ_CONTACTS) == PackageManager.PERMISSION_GRANTED

        txtPermissions.text = "Usage Access: ${if (usageOk) "OK" else "Missing"} | " +
            "Calls: ${if (callsOk) "OK" else "Missing"} | " +
            "SMS: ${if (smsOk) "OK" else "Missing"} | " +
            "Contacts: ${if (contactsOk) "OK" else "Missing"}"
    }

    private fun triggerManualSync() {
        saveConfig()
        txtSyncStatus.text = "Syncing with laptop Excel..."
        executor.execute {
            val outcome = SyncClient.syncNow(this)
            runOnUiThread {
                txtSyncStatus.text = outcome.message
                Toast.makeText(this, if (outcome.success) "Synced!" else "Queued offline", Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun addTask() {
        val title = editTaskTitle.text.toString().trim()
        if (title.isBlank()) return
        val now = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(Date())
        val tasks = prefs.getTasks()
        tasks.add(
            0,
            TaskPayload(
                client_id = UUID.randomUUID().toString(),
                title = title,
                status = "Active",
                created_at = now
            )
        )
        prefs.saveTasks(tasks)
        editTaskTitle.setText("")
        renderTasks()
    }

    private fun renderTasks() {
        tasksContainer.removeAllViews()
        val tasks = prefs.getTasks()
        val nowFmt = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US)

        for (task in tasks) {
            val cb = CheckBox(this).apply {
                text = "${task.title} [${task.status}]"
                isChecked = task.status == "Done"
                setOnCheckedChangeListener { _, isChecked ->
                    task.status = if (isChecked) "Done" else "Active"
                    task.completed_at = if (isChecked) nowFmt.format(Date()) else null
                    prefs.saveTasks(tasks)
                    text = "${task.title} [${task.status}]"
                }
            }
            tasksContainer.addView(cb)
        }
    }
}
