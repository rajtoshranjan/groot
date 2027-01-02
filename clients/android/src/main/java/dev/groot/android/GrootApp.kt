// What lives as long as the app's process: one panel, one board, one conversation, however
// often the screen is made anew, and whether a question came typed, spoken or shared.
package dev.groot.android

import android.app.Activity
import android.app.Application
import android.content.Context
import android.os.Bundle
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.launch

class GrootApp : Application() {
    val scope: CoroutineScope = MainScope()
    lateinit var panel: PanelModel private set
    lateinit var board: BoardModel private set
    lateinit var settings: SettingsModel private set

    /** Whether Groot is on the screen. */
    var isVisible by mutableStateOf(false)
        private set
    /** Whether Groot has started, which takes a few seconds the first time. */
    var isAwake by mutableStateOf(false)
        private set
    /** Why Groot can't start, while it can't. */
    var trouble by mutableStateOf("")
        private set

    override fun onCreate() {
        super.onCreate()
        Choices.load(this)
        Groot.prepare(this)
        Phone.prepare(this)
        Awake.prepare(this)
        panel = PanelModel(this)
        board = BoardModel(this)
        settings = SettingsModel(this)
        panel.afterAnswer = {
            board.catchUp()
            scope.launch { Alarms.plan(this@GrootApp) }
        }
        registerActivityLifecycleCallbacks(Visibility())
        scope.launch { board.follow() }
        scope.launch { panel.followFinished() }
        scope.launch(Dispatchers.IO) { AttachmentFiles.sweep(AttachmentFiles.folder(this@GrootApp)) }
    }

    private var waking = false

    /** Starts Groot if it doesn't run yet, and takes up a new time zone. */
    fun wake() {
        if (waking) return
        waking = true
        // Enqueue the IO work before the activity inflates its first frame.
        scope.launch(start = CoroutineStart.UNDISPATCHED) {
            trouble = ""
            val started = try {
                Groot.start()
            } finally {
                waking = false
            }
            trouble = started.error
            if (started.ok) {
                isAwake = true
                panel.refreshWaiting()
                Alarms.plan(this@GrootApp)
            }
        }
    }

    /** Starts Groot again, to use settings and sign-ins that changed. */
    suspend fun restart() {
        trouble = Groot.restart().error
    }

    private fun show(isShown: Boolean) {
        if (isVisible == isShown) return
        isVisible = isShown
        board.appear(isShown)
        if (isShown) {
            if (Choices.staysConnected && Awake.service == null) Awake.update()
            return wake()
        }
        panel.leave()
        scope.launch { Alarms.plan(this@GrootApp) }
    }

    /** Counts screens rather than follow one: a turned phone makes a new one first. */
    private inner class Visibility : ActivityLifecycleCallbacks {
        private var shown by mutableIntStateOf(0)

        override fun onActivityPreCreated(activity: Activity, savedInstanceState: Bundle?) {
            if (!isAwake) wake()
        }
        override fun onActivityStarted(activity: Activity) = show(++shown > 0)
        override fun onActivityStopped(activity: Activity) {
            shown--
            if (!activity.isChangingConfigurations) show(shown > 0)
        }
        override fun onActivityCreated(activity: Activity, state: Bundle?) = Unit
        override fun onActivityResumed(activity: Activity) = Unit
        override fun onActivityPaused(activity: Activity) = Unit
        override fun onActivitySaveInstanceState(activity: Activity, state: Bundle) = Unit
        override fun onActivityDestroyed(activity: Activity) = Unit
    }
}

val Context.groot: GrootApp get() = applicationContext as GrootApp
