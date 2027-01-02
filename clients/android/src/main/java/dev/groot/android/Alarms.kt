// Reminders and to-dos while the app is asleep. Android wakes it with one alarm, for the next
// that is due; Groot itself then delivers what is due (`groot reminders ring`), as on every device. The
// alarm knows a time and nothing else: what a reminder says stays with Groot.
package dev.groot.android

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.content.ContextCompat
import androidx.core.content.edit
import java.time.OffsetDateTime

object Alarms {
    private const val NEXT = "next"
    /** When one that is due already is looked at again: another device may be telling it. */
    private const val AGAIN = 5 * 60_000L

    /** Sets the alarm for the next reminder or to-do there is now. */
    suspend fun plan(context: Context) {
        val next = Groot.run("reminders", "next")
        if (!next.ok) return
        val at = next.orEmpty.trim()
        set(context, if (at.isEmpty()) null else OffsetDateTime.parse(at).toInstant().toEpochMilli())
    }

    /** Delivers what is due, then waits for the next. */
    suspend fun ring(context: Context) = Awake.during {
        if (!Groot.run("reminders", "ring").ok) Notices.reminderDue()
        plan(context)
    }

    private fun set(context: Context, at: Long?) {
        kept(context).edit { if (at == null) remove(NEXT) else putLong(NEXT, at) }
        val manager = context.getSystemService(AlarmManager::class.java)
        val alarm = PendingIntent.getBroadcast(
            context, 0, Intent(context, AlarmReceiver::class.java), PendingIntent.FLAG_IMMUTABLE)
        if (at == null) return manager.cancel(alarm)
        val soonest = System.currentTimeMillis() + AGAIN
        val time = if (at < System.currentTimeMillis()) soonest else at
        if (manager.canScheduleExactAlarms()) manager.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, time, alarm)
        else manager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, time, alarm)
    }

    /** Android forgets alarms when the phone restarts, and when the app is updated. */
    fun setAgain(context: Context) = set(context, kept(context).getLong(NEXT, 0).takeIf { it > 0 })

    private fun kept(context: Context) = context.getSharedPreferences("alarms", Context.MODE_PRIVATE)
}

class AlarmReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) = try {
        ContextCompat.startForegroundService(
            context, Intent(context, GrootService::class.java).setAction(GrootService.RING))
    } catch (_: IllegalStateException) {
        // Without an exact alarm the app may not be let up from sleep.
        Notices.reminderDue()
    }
}

/** After a restart of the phone, or an update. */
class RestartReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action !in setOf(Intent.ACTION_BOOT_COMPLETED, Intent.ACTION_MY_PACKAGE_REPLACED)) return
        Alarms.setAgain(context)
        Awake.update()
    }
}
