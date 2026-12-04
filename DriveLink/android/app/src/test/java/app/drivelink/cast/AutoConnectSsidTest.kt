package app.drivelink.cast

import app.drivelink.cast.core.network.AutoConnectMonitor
import org.junit.Assert.*
import org.junit.Test

/**
 * #29: SSID resolution must work across the supported SDK ranges —
 * API 26–28 (no transportInfo → WifiManager.connectionInfo only),
 * API 29–32 (transportInfo preferred, fine location at runtime),
 * API 33+ (transportInfo/NEARBY, redaction handled as "no SSID").
 * Redacted or empty values must degrade to null, never to a bogus match.
 */
class AutoConnectSsidTest {

    @Test fun quotedSsidIsUnquoted() {
        assertEquals("BYD-DiLink-ABC", AutoConnectMonitor.normalizeSsid("\"BYD-DiLink-ABC\""))
    }

    @Test fun redactedAndEmptySsidBecomeNull() {
        assertNull(AutoConnectMonitor.normalizeSsid(null))
        assertNull(AutoConnectMonitor.normalizeSsid(""))
        assertNull(AutoConnectMonitor.normalizeSsid("   "))
        assertNull(AutoConnectMonitor.normalizeSsid("\"\""))
        assertNull(AutoConnectMonitor.normalizeSsid("<unknown ssid>"))
        assertNull(AutoConnectMonitor.normalizeSsid("\"<unknown ssid>\""))
    }

    @Test fun preQUsesLegacyConnectionInfoOnly() {
        // API 26–28: transportInfo does not exist — the legacy source decides,
        // even if a transport value were somehow present.
        assertEquals(
            "BYD-Auto-1",
            AutoConnectMonitor.resolveSsid(26, transportSsid = null, legacySsid = "\"BYD-Auto-1\"")
        )
        assertEquals(
            "BYD-Link-2",
            AutoConnectMonitor.resolveSsid(28, transportSsid = "\"ignored\"", legacySsid = "\"BYD-Link-2\"")
        )
        assertNull(AutoConnectMonitor.resolveSsid(26, transportSsid = "\"BYD-DiLink-x\"", legacySsid = null))
    }

    @Test fun qAndAbovePreferTransportInfoThenFallBackToLegacy() {
        assertEquals(
            "DIRECT-BYD-3",
            AutoConnectMonitor.resolveSsid(29, transportSsid = "\"DIRECT-BYD-3\"", legacySsid = null)
        )
        // Redacted transportInfo on Q+ must fall back to connectionInfo, not fail.
        assertEquals(
            "BYD-DiLink-4",
            AutoConnectMonitor.resolveSsid(31, transportSsid = "<unknown ssid>", legacySsid = "\"BYD-DiLink-4\"")
        )
        // API 33/34 use the same resolution path under NEARBY_WIFI_DEVICES.
        assertEquals(
            "BYD-Auto-5",
            AutoConnectMonitor.resolveSsid(34, transportSsid = "\"BYD-Auto-5\"", legacySsid = null)
        )
    }

    @Test fun noSourceYieldsNullOnEverySupportedRange() {
        for (sdk in listOf(26, 28, 29, 31, 33, 34)) {
            assertNull("SDK $sdk", AutoConnectMonitor.resolveSsid(sdk, null, null))
            assertNull(
                "SDK $sdk redacted",
                AutoConnectMonitor.resolveSsid(sdk, "<unknown ssid>", "<unknown ssid>")
            )
        }
    }

    @Test fun bydPrefixMatchingIsCaseInsensitiveAndBounded() {
        assertTrue(AutoConnectMonitor.isBydSsid("BYD-DiLink-X"))
        assertTrue(AutoConnectMonitor.isBydSsid("byd-auto-x"))
        assertTrue(AutoConnectMonitor.isBydSsid("BYD-Link-9"))
        assertTrue(AutoConnectMonitor.isBydSsid("DIRECT-BYD-1"))
        assertFalse(AutoConnectMonitor.isBydSsid("HomeWiFi"))
        assertFalse(AutoConnectMonitor.isBydSsid(""))
        // A prefix must match from the start only — "My BYD-DiLink-" is not the car.
        assertFalse(AutoConnectMonitor.isBydSsid("My BYD-DiLink-1"))
    }
}
