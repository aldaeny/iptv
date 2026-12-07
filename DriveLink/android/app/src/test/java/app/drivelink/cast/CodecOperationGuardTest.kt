package app.drivelink.cast

import app.drivelink.cast.core.streaming.CodecOperationGuard
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

class CodecOperationGuardTest {
    @Test
    fun stopWaitsForInFlightCodecCallAndRejectsLaterCalls() {
        val guard = CodecOperationGuard()
        val entered = CountDownLatch(1)
        val finish = CountDownLatch(1)
        val stopped = CountDownLatch(1)
        var releaseCount = 0
        val worker = thread {
            guard.withCodec {
                entered.countDown()
                check(finish.await(5, TimeUnit.SECONDS))
            }
        }
        assertTrue(entered.await(5, TimeUnit.SECONDS))
        val stopper = thread {
            guard.close { releaseCount++ }
            stopped.countDown()
        }
        assertFalse(stopped.await(100, TimeUnit.MILLISECONDS))
        finish.countDown()
        worker.join(5000)
        stopper.join(5000)
        assertFalse(worker.isAlive)
        assertFalse(stopper.isAlive)
        assertEquals(1, releaseCount)
        assertNull(guard.withCodec { error("codec accessed after stop") })
        guard.close { releaseCount++ }
        assertEquals(1, releaseCount)
    }

    @Test
    fun newGenerationDoesNotReactivateOldGuard() {
        val old = CodecOperationGuard()
        old.close { }
        val next = CodecOperationGuard()
        assertNull(old.withCodec { 1 })
        assertEquals(2, next.withCodec { 2 })
    }
}
