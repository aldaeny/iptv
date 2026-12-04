package app.drivelink.cast

import app.drivelink.cast.core.streaming.ProjectionDisplaySlot
import org.junit.Assert.assertEquals
import org.junit.Test

class ProjectionDisplaySlotTest {
    @Test
    fun reconfigurationReusesDisplayAndReleasesItExactlyOnce() {
        val events = mutableListOf<String>()
        val slot = ProjectionDisplaySlot<String, String>(
            create = { w, h, d, s -> events += "create:$w:$h:$d:$s"; "display" },
            resize = { display, w, h, d -> events += "resize:$display:$w:$h:$d" },
            setSurface = { display, surface -> events += "surface:$display:$surface" },
            release = { events += "release:$it" }
        )
        slot.attach(1920, 1080, 320, "first")
        slot.detach()
        slot.attach(1280, 720, 320, "second")
        slot.release()
        slot.release()
        assertEquals(listOf(
            "create:1920:1080:320:first", "surface:display:null",
            "resize:display:1280:720:320", "surface:display:second", "release:display"
        ), events)
    }
}
