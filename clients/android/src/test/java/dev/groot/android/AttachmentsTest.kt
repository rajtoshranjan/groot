package dev.groot.android

import java.io.ByteArrayInputStream
import java.io.File
import java.io.IOException
import java.io.InputStream
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class AttachmentsTest {
    @get:Rule
    val folder = TemporaryFolder()

    private fun copied(name: String, text: String = "hello") =
        AttachmentFiles.write(folder.root, name, isPicture = false) { it.writeText(text) }

    /** Adds them and waits until each is there or refused. */
    private fun added(vararg copies: () -> Attachment): Attachments = runBlocking {
        Attachments(this) { error("nothing is chosen here") }.also { attachments ->
            attachments.take(copies.toList())
            while (attachments.coming > 0) delay(5)
        }
    }

    @Test
    fun `what another app calls a file is only a name here`() {
        // Act
        val names = listOf("notes.md", "../../device-key", "/etc/hosts", "..", "", null).map(::fileName)

        // Assert
        assertEquals(listOf("notes.md", "device-key", "hosts", "file", "file", "file"), names)
    }

    @Test
    fun `a very long name keeps its end, which says what it is`() {
        // Act
        val name = fileName("é".repeat(300) + ".pdf")

        // Assert
        assertTrue(name.endsWith(".pdf"))
        assertTrue(name.toByteArray().size <= 255)
    }

    @Test
    fun `a picture is sent as what it then is`() {
        // Act
        val names = listOf("IMG_0042.HEIC", "a.b.png", "scan", ".png").map(AttachmentFiles::pictureName)

        // Assert
        assertEquals(listOf("IMG_0042.jpg", "a.b.jpg", "scan.jpg", "Picture.jpg"), names)
    }

    @Test
    fun `a large picture is made smaller and a small one isn't made larger`() {
        // Act
        val sizes = listOf(3136 to 1568, 20 to 10, 100_000 to 10).map { (width, height) -> AttachmentFiles.smaller(width, height) }

        // Assert
        assertEquals(listOf(1568 to 784, 20 to 10, 1568 to 1), sizes)
    }

    @Test
    fun `an empty file and one that never ends are refused`() {
        // Arrange
        val endless = object : InputStream() {
            override fun read() = 1
            override fun read(into: ByteArray, from: Int, most: Int) = most
        }

        // Act
        val refused = listOf(ByteArrayInputStream(ByteArray(0)), endless).map { source ->
            assertThrows(AttachmentProblem::class.java) { AttachmentFiles.fill(folder.newFile(), source, "film.mov") }.words
        }

        // Assert
        assertEquals(listOf("“film.mov” is empty.", "“film.mov” is too large: 20 MB at most."), refused)
    }

    @Test
    fun `two files of one name go side by side, and nothing is left of them`() {
        // Arrange
        val (one, other) = copied("notes.md", "one") to copied("notes.md", "other")

        // Act
        val read = listOf(one, other).map { it.file.readText() }
        AttachmentFiles.discard(listOf(one, other))

        // Assert
        assertEquals(listOf("one", "other"), read)
        assertFalse(one.file.parentFile!!.exists() || other.file.parentFile!!.exists())
    }

    @Test
    fun `a copy that breaks off leaves nothing`() {
        // Act
        assertThrows(IOException::class.java) {
            AttachmentFiles.write(folder.root, "notes.md", isPicture = false) { throw IOException("gone") }
        }

        // Assert
        assertEquals(emptyList<File>(), folder.root.walk().filter { it.isFile }.toList())
    }

    @Test
    fun `what an ended app left behind goes, and what is being asked stays`() {
        // Arrange
        val left = File(folder.newFolder("earlier", "one"), "secret.txt").apply { writeText("x") }
        val now = copied("notes.md")

        // Act
        AttachmentFiles.sweep(folder.root)

        // Assert
        assertFalse(left.exists())
        assertTrue(now.file.exists())
    }

    @Test
    fun `only as many go as the service takes, and the user is told once`() {
        // Act
        val attachments = added(*Array(7) { number -> { copied("$number.txt") } })

        // Assert
        assertEquals(5, attachments.files.size)
        assertEquals("At most 5 files go with one question.", attachments.problem)
        assertFalse(attachments.hasRoom)
    }

    @Test
    fun `one that can't be read says so and holds up no other`() {
        // Act
        val attachments = added({ throw AttachmentProblem("“a” is empty.") }, { copied("b.txt") }, { throw IOException() })

        // Assert
        assertEquals(listOf("b.txt"), attachments.files.map { it.name })
        assertEquals(setOf("“a” is empty.", "That file couldn't be read."), attachments.problem.lines().toSet())
    }

    @Test
    fun `a question takes its files with it, and gets them back`() {
        // Arrange
        val attachments = added({ copied("b.txt") })

        // Act
        val handed = attachments.hand()
        val isEmptyMeanwhile = attachments.isEmpty
        attachments.giveBack(handed)

        // Assert
        assertTrue(isEmptyMeanwhile)
        assertEquals(listOf("b.txt"), attachments.files.map { it.name })
    }

    @Test
    fun `files without a word are shown by their names`() {
        // Act
        val named = Attachments.named("", listOf(copied("a.pdf"), copied("b.jpg")))

        // Assert
        assertEquals("a.pdf, b.jpg", named)
    }
}
