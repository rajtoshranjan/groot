// Files and pictures that go with a question, after the Mac's Attachments.swift: chosen here,
// or shared from another app. Each is copied into Groot's own folder for as long as it takes
// to ask. A picture is made as small as a model looks at, which also leaves out where and
// with what it was taken. The copies go once the question was answered.
package dev.groot.android

import android.content.ContentResolver
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorSpace
import android.graphics.ImageDecoder
import android.net.Uri
import android.provider.OpenableColumns
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.util.UUID
import kotlin.math.roundToInt
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** One of them, ready to send: a copy, alone in a folder of its own so it keeps its name. */
class Attachment(val name: String, val file: File, val isPicture: Boolean)

/** Why one can't go along, as the user reads it. */
class AttachmentProblem(val words: String) : Exception(words)

private const val UNREADABLE = "That file couldn't be read."

class Attachments(private val scope: CoroutineScope, private val copy: (Uri) -> Attachment) {
    var files by mutableStateOf(emptyList<Attachment>())
        private set
    /** Being copied: the question waits for them. */
    var coming by mutableIntStateOf(0)
        private set
    /** Why some aren't here. */
    var problem by mutableStateOf("")
        private set

    /** Whether one more fits. */
    val hasRoom get() = files.size + coming < MOST
    val isEmpty get() = files.isEmpty() && coming == 0

    fun add(sources: List<Uri>) = take(sources.map { source -> { copy(source) } })

    internal fun take(copies: List<() -> Attachment>) {
        problem = ""
        for (copy in copies) {
            if (!hasRoom) return say("At most $MOST files go with one question.")
            coming++
            scope.launch {
                val result = withContext(Dispatchers.IO) { runCatching(copy) }
                coming--
                result.onSuccess { files = files + it }
                    .onFailure { say((it as? AttachmentProblem)?.words ?: UNREADABLE) }
            }
        }
    }

    private fun say(why: String) {
        if (why !in problem) problem += (if (problem.isEmpty()) "" else "\n") + why
    }

    fun remove(file: Attachment) {
        files = files - file
        AttachmentFiles.discard(listOf(file))
    }

    /** The files for the question being asked: whoever takes them discards them. */
    fun hand(): List<Attachment> = files.also {
        files = emptyList()
        problem = ""
    }

    /** Gives them back, when the question wasn't answered. */
    fun giveBack(handed: List<Attachment>) {
        files = handed
    }

    companion object {
        /** As many as the service takes with one question, and how large one may be
         * (groot.domain.attachments). */
        const val MOST = 5
        const val LARGEST = 20_000_000

        /** The question, or what goes with it when nothing was typed. */
        fun named(question: String, files: List<Attachment>): String = question.ifEmpty { files.joinToString { it.name } }
    }
}

/** The copies on disk, which no other app can read. */
object AttachmentFiles {
    /** The longest edge of a picture a model looks at. */
    private const val LONGEST_EDGE = 1568
    private const val QUALITY = 85
    /** Apart from what an app that was ended in the middle of a question left behind. */
    private val run = UUID.randomUUID().toString()

    fun copy(context: Context, source: Uri): Attachment {
        // Only what another app hands over: a path could lead to what Groot itself keeps.
        val name = if (source.scheme == ContentResolver.SCHEME_CONTENT) runCatching { context.nameOf(source) }.getOrNull() else null
        if (name == null) throw AttachmentProblem(UNREADABLE)
        val unreadable = AttachmentProblem("“$name” couldn't be read.")
        try {
            val resolver = context.contentResolver
            val picture = if (resolver.getType(source).orEmpty().startsWith("image/")) small(resolver, source) else null
            if (picture != null) return write(folder(context), pictureName(name), isPicture = true) { file ->
                file.outputStream().use { picture.compress(Bitmap.CompressFormat.JPEG, QUALITY, it) }
            }
            return write(folder(context), name, isPicture = false) { file ->
                (resolver.openInputStream(source) ?: throw unreadable).use { fill(file, it, name) }
            }
        } catch (problem: AttachmentProblem) {
            throw problem
        } catch (_: Exception) {
            // Whatever the other app had to say about it.
            throw unreadable
        }
    }

    /** "IMG_0042.HEIC" is sent as "IMG_0042.jpg", which is what it then is. */
    internal fun pictureName(name: String): String = name.substringBeforeLast('.').ifEmpty { "Picture" } + ".jpg"

    /** How large a picture is sent: never larger than it is. */
    internal fun smaller(width: Int, height: Int): Pair<Int, Int> {
        val scale = minOf(1f, LONGEST_EDGE.toFloat() / maxOf(width, height))
        return maxOf(1, (width * scale).roundToInt()) to maxOf(1, (height * scale).roundToInt())
    }

    /** The first picture in it, upright, on white where it was transparent. Null for one
     * Android can't read, which goes along as the file it is. */
    private fun small(resolver: ContentResolver, source: Uri): Bitmap? {
        val found = try {
            ImageDecoder.decodeBitmap(ImageDecoder.createSource(resolver, source)) { decoder, about, _ ->
                val (width, height) = smaller(about.size.width, about.size.height)
                decoder.setTargetSize(width, height)
                decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
                decoder.setTargetColorSpace(ColorSpace.get(ColorSpace.Named.SRGB))
            }
        } catch (_: IOException) {
            return null
        }
        val page = Bitmap.createBitmap(found.width, found.height, Bitmap.Config.ARGB_8888)
        Canvas(page).apply {
            drawColor(Color.WHITE)
            drawBitmap(found, 0f, 0f, null)
        }
        return page
    }

    /** Copies all of it, unless there is nothing or too much. */
    internal fun fill(file: File, from: InputStream, name: String) {
        val some = ByteArray(1 shl 16)
        var size = 0
        file.outputStream().use { to ->
            while (true) {
                val read = from.read(some)
                if (read < 0) break
                size += read
                if (size > Attachments.LARGEST) {
                    throw AttachmentProblem("“$name” is too large: ${Attachments.LARGEST / 1_000_000} MB at most.")
                }
                to.write(some, 0, read)
            }
        }
        if (size == 0) throw AttachmentProblem("“$name” is empty.")
    }

    internal fun write(folder: File, name: String, isPicture: Boolean, fill: (File) -> Unit): Attachment {
        val own = File(folder, "$run/${UUID.randomUUID()}")
        val file = File(own, name)
        try {
            own.mkdirs()
            fill(file)
        } catch (problem: Exception) {
            own.deleteRecursively()
            throw problem
        }
        return Attachment(name, file, isPicture)
    }

    fun discard(files: List<Attachment>) {
        for (file in files) file.file.parentFile?.deleteRecursively()
    }

    fun folder(context: Context) = File(context.cacheDir, "attached")

    /** What an app that was ended in the middle of a question left behind. */
    fun sweep(folder: File) {
        for (left in folder.listFiles().orEmpty()) if (left.name != run) left.deleteRecursively()
    }
}

/** What another app calls a file it hands over. */
fun Context.nameOf(source: Uri): String = fileName(
    contentResolver.query(source, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)
        ?.use { if (it.moveToFirst()) it.getString(0) else null })

/** Only its last part is a name, and only so much of it fits a file here. */
internal fun fileName(called: String?): String =
    File(called.orEmpty()).name.takeLast(80).takeUnless { it.isBlank() || it == "." || it == ".." } ?: "file"

/** What goes along with the question, under its field. */
@Composable
fun AttachmentRow(attachments: Attachments) {
    if (attachments.isEmpty && attachments.problem.isEmpty()) return
    Column(
        Modifier.fillMaxWidth().padding(start = Metrics.gutter, end = 8.dp, bottom = 12.dp), Arrangement.spacedBy(2.dp),
    ) {
        for (file in attachments.files) Row(
            horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically,
        ) {
            Symbol(if (file.isPicture) Icons.photo else Icons.document, Palette.current.accent)
            Text(
                file.name, Modifier.weight(1f, fill = false), style = Typeface.detail, maxLines = 1,
                overflow = TextOverflow.MiddleEllipsis)
            IconButton(Icons.close, "Remove ${file.name}", size = 24.dp) { attachments.remove(file) }
        }
        if (attachments.coming > 0) Working()
        if (attachments.problem.isNotEmpty()) ProblemLine(attachments.problem, Typeface.detail)
    }
}
