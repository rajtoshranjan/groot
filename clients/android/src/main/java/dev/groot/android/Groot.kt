// Groot itself, inside this app: the same service as on the user's other devices, and the
// same `groot` commands the Mac's app runs. This is the only code that calls into it
// (src/main/python/groot_android.py).
package dev.groot.android

import android.content.pm.PackageManager
import android.os.SystemClock
import android.system.Os
import android.util.Log
import com.chaquo.python.PyException
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.io.IOException
import java.time.ZoneId
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject

/** What went wrong, as a sentence: it stands alone or after one. The name of a file stays as it is. */
fun asSentence(said: String): String =
    if (said.substringBefore(' ').all(Char::isLetter)) said.replaceFirstChar(Char::uppercase) else said

object Groot {
    /** What a command printed, or in `error` what it said went wrong. */
    class Output(val text: String?, val error: String = "") {
        val ok get() = text != null
        val orEmpty get() = text.orEmpty()
    }

    private lateinit var app: GrootApp
    private var bridge: PyObject? = null
    private val loading = Mutex()
    // Commands go on when nobody waits for them any more, as a process would.
    private val calls = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    fun prepare(context: GrootApp) {
        app = context
    }

    /** Starts the service unless it runs, and again when the phone's time zone has changed.
     * The first start takes a few seconds. */
    suspend fun start(): Output = call("start", ZoneId.systemDefault().id)

    /** Starts it again, to use settings and sign-ins that changed. */
    suspend fun restart(): Output = call("restart")

    /** Runs `groot <arguments>`. Anything sensitive goes in `input`, its stdin. */
    suspend fun run(vararg arguments: String, input: String? = null): Output =
        call("run", asked(arguments), if (input == null) "" else input + "\n")

    /** Ends a sign-in that still waits for the browser. */
    suspend fun callOff(vararg arguments: String): Output = call("call_off", asked(arguments))

    /** Sends a question and returns the whole result once it is answered. */
    suspend fun ask(event: JSONObject): Output = call("ask", event.toString())

    /** The next answer to something that went on in the background, waiting a while for
     * it. Empty when there was none. */
    suspend fun finished(after: String?): Output = call("finished", after)

    /** The board, or with `after` once it has changed. Empty when it hasn't. */
    suspend fun board(after: String?): Output = call("board", after)

    private fun asked(arguments: Array<out String>) = JSONArray(arguments.toList()).toString()

    private suspend fun call(name: String, vararg given: String?): Output = calls.async {
        try {
            val module = loading.withLock {
                bridge ?: load().also { module ->
                    bridge = module
                    // A background alarm or a command can arrive before the activity.
                    // Settings must remain available even if startup fails.
                    try {
                        module.callAttr("start", ZoneId.systemDefault().id)
                        if (name == "start") return@async Output("")
                    } catch (problem: PyException) {
                        if (name != "run") throw problem
                    }
                }
            }
            Output(module.callAttr(name, *given)?.toString().orEmpty())
        } catch (problem: IOException) {
            Output(null, "Could not prepare the app files. Check the available storage and try again.")
        } catch (problem: PyException) {
            Output(null, asSentence(problem.message.orEmpty().removePrefix("GrootError: ").ifEmpty { "it failed" }))
        }
    }.await()

    private fun load(): PyObject {
        val began = SystemClock.elapsedRealtime()
        val home = File(app.filesDir, "groot")
        val config = File(home, "config")
        val installed = app.packageManager.getPackageInfo(app.packageName, PackageManager.PackageInfoFlags.of(0))
        installConfig(config, installed.lastUpdateTime.toString()) { copy("config", config) }
        // Read as Groot's own code is loaded, so they come before Python.
        Os.setenv("GROOT_ROOT", home.path, true)
        Os.setenv("GROOT_DATA_DIR", home.path, true)
        Os.setenv("GROOT_CAN_BE_MASTER", "false", true)
        Os.setenv("GROOT_TAKES_WORK", "false", true)
        if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        val python = SystemClock.elapsedRealtime()
        val module = Python.getInstance().getModule("groot_android")
        // The database is the only saved copy. Leave live data and edits to the running service.
        val saved = try {
            module.callAttr("preview", ZoneId.systemDefault().id)?.toString()
        } catch (_: PyException) {
            // Old schema or broken settings. Normal startup can migrate or offer a repair.
            null
        }
        val cards = saved?.let { Output(it).read { text -> JSONObject(text).objects("cards").map(::BoardCard) } }
        if (cards != null) app.scope.launch { app.board.preview(cards) }
        Log.i("Groot", "Runtime ${python - began} ms, preview ${SystemClock.elapsedRealtime() - python} ms")
        return module
    }

    private fun copy(asset: String, target: File) {
        val inside = app.assets.list(asset).orEmpty()
        if (inside.isEmpty()) app.assets.open(asset).use { from -> target.outputStream().use(from::copyTo) }
        else {
            target.mkdirs()
            for (name in inside) copy("$asset/$name", File(target, name))
        }
    }
}

/** The version code is shared by debug builds. Android changes the install time on every update. */
internal fun installConfig(directory: File, version: String, copy: () -> Unit) {
    val marker = File(directory, ".installed")
    if (marker.isFile && marker.readText() == version && File(directory, "servers.toml").isFile) return
    copy()
    marker.writeText(version)
}

// What the commands print, read. A field that isn't there is empty, never an error.

fun JSONObject.text(name: String): String = if (isNull(name)) "" else optString(name)

fun JSONObject.textOrNull(name: String): String? = if (isNull(name)) null else optString(name)

fun JSONObject.objects(name: String): List<JSONObject> = optJSONArray(name)?.objects().orEmpty()

fun JSONObject.texts(name: String): List<String> = optJSONArray(name)?.texts().orEmpty()

fun JSONArray.objects(): List<JSONObject> = (0 until length()).mapNotNull(::optJSONObject)

fun JSONArray.texts(): List<String> = (0 until length()).map { if (isNull(it)) "" else optString(it) }

/** Reads what a command printed; null when it failed or isn't what it should be. */
fun <T> Groot.Output.read(how: (String) -> T): T? = text?.let { runCatching { how(it) }.getOrNull() }
