package app.drivelink.receiver

import app.drivelink.receiver.protocol.BydReceiverServer
import app.drivelink.receiver.protocol.ReceiverState
import kotlinx.coroutines.flow.MutableStateFlow
import java.net.Socket
import org.junit.Assert.*
import org.junit.Test

/**
 * #44 / Task B: the 60s pairing approval window must close independently of
 * which opcode arrives — the decision itself is pure and locked here, while
 * verify_phase1_invariants locks its placement at the top of the frame loop
 * (previously it ran only inside the HEARTBEAT_PING branch, so a client
 * trickling any other opcode held the pairing slot forever).
 */
class PairingDeadlineTest {

    private val windowNs = BydReceiverServer.PAIRING_CONFIRM_TIMEOUT_NS

    @Test
    fun activeSessionNeverExpires() {
        val start = 1_000_000_000L
        assertFalse(
            BydReceiverServer.pairingDeadlineElapsed(
                sessionActive = true, pendingSinceNs = start, nowNs = start + windowNs + 1
            )
        )
    }

    @Test
    fun noPendingPromptNeverExpires() {
        assertFalse(
            BydReceiverServer.pairingDeadlineElapsed(
                sessionActive = false, pendingSinceNs = 0L, nowNs = System.nanoTime()
            )
        )
    }

    @Test
    fun deadlineStaysOpenExactlyAtTheWindowBoundary() {
        val start = 1_000_000_000L
        assertFalse(
            "the window is exclusive: exactly 60s is still open",
            BydReceiverServer.pairingDeadlineElapsed(
                sessionActive = false, pendingSinceNs = start, nowNs = start + windowNs
            )
        )
    }

    @Test
    fun deadlineClosesAfterTheWindowRegardlessOfOpcodeArrival() {
        val start = 1_000_000_000L
        assertTrue(
            BydReceiverServer.pairingDeadlineElapsed(
                sessionActive = false, pendingSinceNs = start, nowNs = start + windowNs + 1
            )
        )
    }

    @Test
    fun backwardsClockSkewNeverExpiresEarly() {
        val start = 1_000_000_000L
        assertFalse(
            BydReceiverServer.pairingDeadlineElapsed(
                sessionActive = false, pendingSinceNs = start, nowNs = start - 1
            )
        )
    }

    @Suppress("UNCHECKED_CAST")
    private fun setPending(server: BydReceiverServer, since: Long, approved: Boolean = false): Socket {
        val state = server.javaClass.getDeclaredField("_state").apply { isAccessible = true }
            .get(server) as MutableStateFlow<ReceiverState>
        state.value = ReceiverState.PairingVerification("phone", "123456", "AABB", approved = approved)
        server.javaClass.getDeclaredField("pendingSinceNs").apply { isAccessible = true }.setLong(server, since)
        val socket = Socket()
        server.javaClass.getDeclaredField("activeClientSocket").apply { isAccessible = true }.set(server, socket)
        return socket
    }

    @Test
    fun expiredUiApprovalRejectsAndClosesThePendingSocket() {
        val server = BydReceiverServer()
        val socket = setPending(server, System.nanoTime() - windowNs - 1_000_000_000L)
        assertFalse(server.approvePendingSession(alwaysTrust = true))
        assertTrue(socket.isClosed)
        assertEquals(ReceiverState.WaitingForPhone, server.state.value)
        assertFalse("expired prompt cannot be approved on a second tap", server.approvePendingSession())
    }

    @Test
    fun alreadyAutoApprovedButExpiredPendingRequestIsAlsoRejected() {
        val server = BydReceiverServer()
        val socket = setPending(server, System.nanoTime() - windowNs - 1_000_000_000L, approved = true)
        assertFalse(server.approvePendingSession())
        assertTrue(socket.isClosed)
    }

    @Test
    fun validUiApprovalWorksBeforeTheDeadline() {
        val server = BydReceiverServer()
        val socket = setPending(server, System.nanoTime())
        try {
            assertTrue(server.approvePendingSession())
            assertTrue((server.state.value as ReceiverState.PairingVerification).approved)
            assertFalse(socket.isClosed)
        } finally {
            socket.close()
        }
    }
}
