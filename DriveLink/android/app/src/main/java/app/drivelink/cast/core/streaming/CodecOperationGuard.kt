package app.drivelink.cast.core.streaming

/** Serializes codec calls with stop/release for one encoder generation. */
internal class CodecOperationGuard {
    private val lock = Any()
    private var active = true

    fun <T> withCodec(operation: () -> T): T? = synchronized(lock) {
        if (!active) null else operation()
    }

    fun close(release: () -> Unit) = synchronized(lock) {
        if (active) {
            active = false
            release()
        }
    }
}
