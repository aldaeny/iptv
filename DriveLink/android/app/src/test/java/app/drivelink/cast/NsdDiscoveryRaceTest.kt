package app.drivelink.cast

import androidx.test.core.app.ApplicationProvider
import app.drivelink.cast.core.model.BydDevice
import app.drivelink.cast.core.model.TransportType
import app.drivelink.cast.core.network.NsdDiscoveryManager
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import kotlin.concurrent.thread

/**
 * #46/#50 regression: NSD callbacks, the beacon coroutine and the pruner all
 * performed unsynchronized read-modify-write on the same device list, so
 * concurrent updates could silently drop devices (and with them the auto-connect
 * trust candidate). All writers now share one lock; this test hammers upsert
 * from several threads and asserts no update is ever lost, plus the by-host
 * replace semantics that keep one row per car across the id flip.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class NsdDiscoveryRaceTest {

    private fun device(id: String, host: String, name: String = "BYD") = BydDevice(
        id = id,
        displayName = name,
        modelName = "BYD DiLink",
        diLinkVersion = "5.0",
        hostAddress = host,
        transportType = TransportType.LAN_NSD
    )

    @Test
    fun upsertReplacesByHostSoTheIdFlipNeverDuplicatesACar() {
        val manager = NsdDiscoveryManager(ApplicationProvider.getApplicationContext())
        manager.upsertDevice(device(id = "BYD-1@192.168.1.5", host = "192.168.1.5", name = "BYD-1"))
        manager.upsertDevice(device(id = "beacon-192.168.1.5", host = "192.168.1.5", name = "BYD DiLink"))

        assertEquals(1, manager.services.value.size)
        assertEquals("beacon-192.168.1.5", manager.services.value.single().id)
    }

    @Test
    fun concurrentUpsertsNeverLoseDevices() {
        val manager = NsdDiscoveryManager(ApplicationProvider.getApplicationContext())
        val threadsPerHost = 4
        val upsertsPerThread = 300

        val workers = (0 until threadsPerHost).map { t ->
            thread {
                repeat(upsertsPerThread) { i ->
                    // All 1200 hosts are distinct: 10.<t>.<i/256>.<i%256>.
                    val host = "10.$t.${(i / 256) % 256}.${i % 256}"
                    manager.upsertDevice(device(id = "dev-$t-$i", host = host))
                }
            }
        }
        workers.forEach { it.join() }

        assertEquals(
            "lost updates mean the RMW race is back",
            threadsPerHost * upsertsPerThread,
            manager.services.value.size
        )
    }

    @Test
    fun distinctHostsCoexistWhileSameHostFlipsToTheNewAnnouncement() {
        val manager = NsdDiscoveryManager(ApplicationProvider.getApplicationContext())
        manager.upsertDevice(device(id = "a@10.0.0.1", host = "10.0.0.1", name = "NSD-Name"))
        manager.upsertDevice(device(id = "b@10.0.0.2", host = "10.0.0.2", name = "NSD-Name"))
        // Same host announced again under a different name (the NSD<->beacon
        // flip): the row must be replaced, not duplicated or skipped.
        manager.upsertDevice(device(id = "beacon-10.0.0.1", host = "10.0.0.1", name = "Beacon-Name"))
        assertEquals(2, manager.services.value.size)
        assertTrue(manager.services.value.any { it.id == "beacon-10.0.0.1" })
        assertFalse(manager.services.value.any { it.id == "a@10.0.0.1" })
    }
}
