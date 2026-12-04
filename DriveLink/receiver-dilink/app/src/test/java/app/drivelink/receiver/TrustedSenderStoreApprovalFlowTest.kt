package app.drivelink.receiver

import android.content.SharedPreferences
import app.drivelink.receiver.security.TrustedSenderStore
import org.junit.Assert.*
import org.junit.Test

/**
 * #28 / A.3 behavioral proof: a one-time PIN approval (alwaysTrust=false, the
 * default approve button) must NEVER become permanent trust. These tests drive
 * the real TrustedSenderStore write/read/parse pipeline over an in-memory
 * SharedPreferences; the receiver wiring that keys `sessionApproved` on
 * [TrustedSenderStore.isAlwaysTrusted] is locked by verify_phase1_invariants.
 */
class TrustedSenderStoreApprovalFlowTest {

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
                pending[key] = this // marker: remove
                return this
            }

            override fun clear(): SharedPreferences.Editor {
                clearRequested = true
                return this
            }

            override fun commit(): Boolean {
                if (clearRequested) map.clear()
                for ((k, v) in pending) {
                    if (v === this) map.remove(k) else map[k] = v
                }
                pending.clear()
                clearRequested = false
                return true
            }

            override fun apply() {
                commit()
            }
        }
    }

    private val prefs = InMemoryPrefs()
    private val store = TrustedSenderStore(prefs)

    @Test
    fun oneTimeApprovalNeverBecomesPermanentTrustAcrossSessions() {
        // Session 1: the user taps the default approve button (alwaysTrust=false).
        store.trust("AA:BB:CC:DD", "My Car") // default parameter is false
        assertTrue(store.isTrusted("AA:BB:CC:DD"))
        // The receiver's next-session decision — one-time approval must not
        // auto-approve, no matter how many times the known device reconnects.
        repeat(5) {
            assertFalse(
                "session ${it + 1} must still require manual approval",
                store.isAlwaysTrusted("AA:BB:CC:DD")
            )
        }
    }

    @Test
    fun explicitAlwaysTrustOptInEnablesAutoApprove() {
        store.trust("AA:BB:CC:DD", "My Car", alwaysTrust = true)
        assertTrue(store.isAlwaysTrusted("AA:BB:CC:DD"))
        // A fresh session decision for the same entry stays auto-approve.
        assertTrue(store.isAlwaysTrusted("AA:BB:CC:DD"))
    }

    @Test
    fun revokingAlwaysTrustRestoresManualApprovalWithoutForgettingDevice() {
        store.trust("AA:BB:CC:DD", "My Car", alwaysTrust = true)
        assertTrue(store.isAlwaysTrusted("AA:BB:CC:DD"))

        store.setAlwaysTrust("AA:BB:CC:DD", alwaysTrust = false)

        // Known device (still listed), but auto-approve is gone for good.
        assertTrue(store.isTrusted("AA:BB:CC:DD"))
        assertFalse(store.isAlwaysTrusted("AA:BB:CC:DD"))
        assertEquals(1, store.list().size)
        assertFalse(store.list().single().alwaysTrust)
    }

    @Test
    fun reApprovingAfterRevocationStaysOneTimeUnlessExplicitlyOptedIn() {
        store.trust("AA:BB:CC:DD", "My Car", alwaysTrust = true)
        store.setAlwaysTrust("AA:BB:CC:DD", alwaysTrust = false)

        // User approves again with the default button.
        store.trust("AA:BB:CC:DD", "My Car")
        assertFalse("re-approval with default button must not restore auto-approve",
            store.isAlwaysTrusted("AA:BB:CC:DD"))
    }

    @Test
    fun corruptedStoredEntryDegradesToOneTimeApprovalNeverAutoApprove() {
        // Simulate on-disk corruption / a truncated write.
        prefs.edit()
            .putString(TrustedSenderStore.KEY_PREFIX + "AA:BB:CC:DD", "My Car|not-a-timestamp|banana")
            .apply()
        assertTrue(store.isTrusted("AA:BB:CC:DD"))
        assertFalse(store.isAlwaysTrusted("AA:BB:CC:DD"))
    }

    @Test
    fun storedFlagSurvivesListRoundTripWithoutPromotingTrust() {
        store.trust("11:22:33:44", "One-time car")       // flag 0
        store.trust("55:66:77:88", "Always car", true)    // flag 1

        val byFp = store.list().associateBy { it.fingerprint }
        assertFalse(byFp.getValue("11:22:33:44").alwaysTrust)
        assertTrue(byFp.getValue("55:66:77:88").alwaysTrust)
        assertFalse(store.isAlwaysTrusted("11:22:33:44"))
        assertTrue(store.isAlwaysTrusted("55:66:77:88"))
    }
}
