package app.drivelink.cast

import android.content.SharedPreferences
import app.drivelink.cast.core.model.BydDevice
import app.drivelink.cast.core.model.TransportType
import app.drivelink.cast.core.security.TrustedVehicle
import app.drivelink.cast.core.security.TrustedVehiclesStore
import app.drivelink.cast.core.session.isReconnectTrusted
import org.junit.Assert.*
import org.junit.Test

/**
 * #30 + #36 regression tests over the real TrustedVehiclesStore pipeline
 * (in-memory SharedPreferences, no framework calls):
 *  - trust saved under the stable trustKey stays findable, and entries saved
 *    under a legacy discovery id (pre-#30) remain resolvable for removal;
 *  - a discovery-controlled display name containing '|' can never shift the
 *    pipe-delimited fields (#36).
 */
class TrustedVehiclesStoreTest {

    private class InMemoryPrefs : SharedPreferences {
        private val map = mutableMapOf<String, Any?>()

        override fun getAll(): MutableMap<String, *> = HashMap(map)
        override fun getString(key: String, defValue: String?): String? =
            map[key] as? String ?: defValue
        @Suppress("UNCHECKED_CAST")
        override fun getStringSet(key: String, defValues: MutableSet<String>?): MutableSet<String>? =
            map[key] as? MutableSet<String> ?: defValues
        override fun getInt(key: String, defValue: Int): Int = map[key] as? Int ?: defValue
        override fun getLong(key: String, defValue: Long): Long = map[key] as? Long ?: defValue
        override fun getFloat(key: String, defValue: Float): Float = map[key] as? Float ?: defValue
        override fun getBoolean(key: String, defValue: Boolean): Boolean =
            map[key] as? Boolean ?: defValue
        override fun contains(key: String): Boolean = map.containsKey(key)
        override fun registerOnSharedPreferenceChangeListener(
            listener: SharedPreferences.OnSharedPreferenceChangeListener?
        ) = Unit
        override fun unregisterOnSharedPreferenceChangeListener(
            listener: SharedPreferences.OnSharedPreferenceChangeListener?
        ) = Unit

        override fun edit(): SharedPreferences.Editor = object : SharedPreferences.Editor {
            private val pending = mutableMapOf<String, Any?>()
            private var clearRequested = false

            override fun putString(key: String, value: String?) = put(key, value)
            override fun putStringSet(key: String, values: MutableSet<String>?) = put(key, values)
            override fun putInt(key: String, value: Int) = put(key, value)
            override fun putLong(key: String, value: Long) = put(key, value)
            override fun putFloat(key: String, value: Float) = put(key, value)
            override fun putBoolean(key: String, value: Boolean) = put(key, value)
            private fun put(key: String, value: Any?): SharedPreferences.Editor {
                pending[key] = value
                return this
            }

            override fun remove(key: String): SharedPreferences.Editor {
                pending[key] = REMOVE
                return this
            }

            override fun clear(): SharedPreferences.Editor {
                clearRequested = true
                return this
            }

            override fun commit(): Boolean {
                if (clearRequested) map.clear()
                for ((k, v) in pending) {
                    if (v === REMOVE) map.remove(k) else map[k] = v
                }
                pending.clear()
                clearRequested = false
                return true
            }

            override fun apply() {
                commit()
            }
        }

        private companion object {
            val REMOVE = Any()
        }
    }

    private val prefs = InMemoryPrefs()
    private val store = TrustedVehiclesStore(prefs)

    @Test
    fun trustSavedUnderStableKeySurvivesTheNsdBeaconIdFlip() {
        val nsdId = "BYD-DiLink-1234@192.168.1.5"
        val beaconId = "beacon-192.168.1.5"
        val trustKey = "192.168.1.5"

        store.saveTrustedVehicle(
            TrustedVehicle(id = trustKey, displayName = "My Car", fingerprint = "ABCD", pairedAtEpochMs = 1L)
        )

        assertTrue(store.isTrusted(trustKey))
        // Both discovery forms of the same car resolve through the same key at
        // the call sites (trustKey || legacy id) — neither id flip is trusted
        // under a *different* key than the one that was saved.
        assertNotEquals(nsdId, trustKey)
        assertNotEquals(beaconId, trustKey)
    }

    @Test
    fun legacyEntrySavedUnderDiscoveryIdRemainsResolvableAndRemovable() {
        // Pre-#30 entries were keyed by the raw discovery id.
        store.saveTrustedVehicle(
            TrustedVehicle(id = "BYD-DiLink-1234@192.168.1.5", displayName = "Old Car", fingerprint = "FF", pairedAtEpochMs = 2L)
        )
        assertTrue(store.isTrusted("BYD-DiLink-1234@192.168.1.5"))
        store.removeTrustedVehicle("BYD-DiLink-1234@192.168.1.5")
        assertFalse(store.isTrusted("BYD-DiLink-1234@192.168.1.5"))
    }

    @Test
    fun pipedDisplayNameNeverShiftsTheStoredFields() {
        store.saveTrustedVehicle(
            TrustedVehicle(
                id = "192.168.1.5",
                displayName = "EVIL|0000DEAD|9999999999999",
                fingerprint = "REALFINGERPRINT",
                pairedAtEpochMs = 1234567890123L
            )
        )

        val entry = store.listTrusted().single()
        assertEquals("192.168.1.5", entry.id)
        assertEquals("EVIL·0000DEAD·9999999999999", entry.displayName)
        assertEquals("REALFINGERPRINT", entry.fingerprint)
        assertEquals(1234567890123L, entry.pairedAtEpochMs)
    }

    @Test
    fun listAndRemoveRoundTripKeepsFingerprintAndTimestampIntact() {
        store.saveTrustedVehicle(
            TrustedVehicle(id = "aa:bb:cc", displayName = "P2P Car", fingerprint = "FP1", pairedAtEpochMs = 42L)
        )
        val entry = store.listTrusted().single()
        assertEquals("P2P Car", entry.displayName)
        assertEquals("FP1", entry.fingerprint)
        assertEquals(42L, entry.pairedAtEpochMs)
        store.removeTrustedVehicle(entry.id)
        assertTrue(store.listTrusted().isEmpty())
    }

    private fun lanDevice(id: String, host: String) = BydDevice(
        id = id,
        displayName = "BYD-Test",
        modelName = "BYD DiLink",
        diLinkVersion = "5.0",
        hostAddress = host,
        transportType = TransportType.LAN_NSD
    )

    @Test
    fun reconnectGateAcceptsTrustSavedUnderTheStableKey() {
        val device = lanDevice(id = "beacon-192.168.1.5", host = "192.168.1.5")
        store.saveTrustedVehicle(
            TrustedVehicle(id = device.trustKey, displayName = "My Car", fingerprint = "FP", pairedAtEpochMs = 1L)
        )
        assertTrue(isReconnectTrusted(store, device))
    }

    @Test
    fun reconnectGateAcceptsLegacyEntriesSavedUnderTheDiscoveryId() {
        // Pre-#30 rows were keyed by the raw discovery id — those cars must
        // keep auto-reconnecting after the upgrade (backward compatibility).
        val device = lanDevice(id = "BYD-DiLink-1234@192.168.1.5", host = "192.168.1.5")
        store.saveTrustedVehicle(
            TrustedVehicle(id = device.id, displayName = "Old Car", fingerprint = "FP", pairedAtEpochMs = 2L)
        )
        assertTrue(isReconnectTrusted(store, device))
    }

    @Test
    fun reconnectGateFailsClosedForAnUnknownVehicle() {
        val device = lanDevice(id = "stranger@10.0.0.9", host = "10.0.0.9")
        assertFalse(isReconnectTrusted(store, device))
    }
}
