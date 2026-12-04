package app.drivelink.cast

import app.drivelink.cast.core.model.BydDevice
import app.drivelink.cast.core.model.TransportType
import org.junit.Assert.*
import org.junit.Test

/**
 * #30 regression: the same LAN car is announced by two discovery sources with
 * different ids (`serviceName@host` from NSD, `beacon-host` from the UDP
 * beacon) and upsert replaces one with the other. Trust must key on the
 * transport-stable trustKey so the flip can never orphan saved trust; P2P and
 * Miracast ids are already stable and must be used verbatim.
 */
class BydDeviceTrustKeyTest {

    private fun lan(id: String, host: String) = BydDevice(
        id = id,
        displayName = "BYD-Test",
        modelName = "BYD DiLink",
        diLinkVersion = "5.0",
        hostAddress = host,
        transportType = TransportType.LAN_NSD
    )

    @Test
    fun nsdAndBeaconFormsOfTheSameCarShareOneTrustKey() {
        val viaNsd = lan(id = "BYD-DiLink-1234@192.168.1.5", host = "192.168.1.5")
        val viaBeacon = lan(id = "beacon-192.168.1.5", host = "192.168.1.5")
        assertEquals(viaNsd.trustKey, viaBeacon.trustKey)
        assertEquals("192.168.1.5", viaNsd.trustKey)
    }

    @Test
    fun differentCarsOnDifferentHostsGetDifferentKeys() {
        assertNotEquals(
            lan(id = "a@10.0.0.1", host = "10.0.0.1").trustKey,
            lan(id = "b@10.0.0.2", host = "10.0.0.2").trustKey
        )
    }

    @Test
    fun lanDeviceWithoutHostFallsBackToItsId() {
        assertEquals("beacon-x", lan(id = "beacon-x", host = "").trustKey)
    }

    @Test
    fun p2pTrustKeysOnThePeerMacNotTheSharedGroupOwnerIp() {
        // Every Wi-Fi Direct peer reports the same GO address (192.168.49.1);
        // keying on it would make all direct peers share one trust entry.
        val peer = BydDevice(
            id = "aa:bb:cc:dd:ee:ff",
            displayName = "Display",
            modelName = "DiLink",
            diLinkVersion = "5.0",
            hostAddress = "192.168.49.1",
            transportType = TransportType.WIFI_DIRECT
        )
        assertEquals("aa:bb:cc:dd:ee:ff", peer.trustKey)
    }

    @Test
    fun miracastTrustKeysOnTheRouteIdentity() {
        val sink = BydDevice(
            id = "miracast-BYD Living Room",
            displayName = "BYD Living Room",
            modelName = "WFD",
            diLinkVersion = "WFD",
            hostAddress = "wfd://local",
            transportType = TransportType.MIRACAST_SINK
        )
        assertEquals("miracast-BYD Living Room", sink.trustKey)
    }
}
