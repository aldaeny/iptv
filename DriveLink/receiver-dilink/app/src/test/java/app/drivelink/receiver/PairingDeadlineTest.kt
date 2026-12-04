package app.drivelink.receiver

import app.drivelink.receiver.protocol.BydReceiverServer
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
}
