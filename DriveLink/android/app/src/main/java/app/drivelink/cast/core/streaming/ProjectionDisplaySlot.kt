package app.drivelink.cast.core.streaming

/** One display per projection token. Reconfiguration swaps surfaces, not tokens. */
internal class ProjectionDisplaySlot<D : Any, S : Any>(
    private val create: (Int, Int, Int, S) -> D,
    private val resize: (D, Int, Int, Int) -> Unit,
    private val setSurface: (D, S?) -> Unit,
    private val release: (D) -> Unit
) {
    private var display: D? = null

    fun attach(width: Int, height: Int, density: Int, surface: S) {
        val current = display
        if (current == null) {
            display = create(width, height, density, surface)
        } else {
            resize(current, width, height, density)
            setSurface(current, surface)
        }
    }

    fun detach() {
        display?.let { setSurface(it, null) }
    }

    fun release() {
        val current = display
        display = null
        if (current != null) release(current)
    }
}
