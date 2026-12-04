package app.drivelink.receiver.security

import android.content.Context
import android.content.SharedPreferences

data class TrustedSender(
    val fingerprint: String,
    val displayName: String,
    val pairedAtEpochMs: Long,
    val alwaysTrust: Boolean = false
)

/**
 * Stores public-key fingerprints only; no private material and no plaintext PINs are persisted.
 * The app sandbox protects integrity, and an attacker able to rewrite this file already controls the
 * head unit. Removing an entry revokes automatic approval on the next connection.
 */
class TrustedSenderStore internal constructor(private val prefs: SharedPreferences) {

    constructor(context: Context) : this(
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    )

    @Synchronized
    fun trust(fingerprint: String, displayName: String, alwaysTrust: Boolean = false) {
        val normalized = fingerprint.uppercase()
        if (normalized.isBlank()) return
        prefs.edit()
            .putString(KEY_PREFIX + normalized, "$displayName|${System.currentTimeMillis()}|${if (alwaysTrust) 1 else 0}")
            .apply()
    }

    @Synchronized
    fun setAlwaysTrust(fingerprint: String, alwaysTrust: Boolean) {
        val normalized = fingerprint.uppercase()
        if (normalized.isBlank()) return
        // Retrieve the existing stored value safely via getString; avoids using the generic Map which yields Any.
        val existing = prefs.getString(KEY_PREFIX + normalized, null) ?: return
        val parts = existing.split('|', limit = 3)
        val name = parts.getOrNull(0).orEmpty()
        val pairedAt = parts.getOrNull(1)?.toLongOrNull() ?: System.currentTimeMillis()
        // Preserve existing flag if present, otherwise set based on the new argument.
        prefs.edit()
            .putString(KEY_PREFIX + normalized, "$name|$pairedAt|${if (alwaysTrust) 1 else 0}")
            .apply()
    }

    @Synchronized
    fun isTrusted(fingerprint: String): Boolean =
        prefs.contains(KEY_PREFIX + fingerprint.uppercase())

    /**
     * Whether [fingerprint] was stored with the always-trust flag (#28).
     * Auto-approval must key on this flag — mere presence in the store only means
     * "the device is known" and must never bypass the manual-approve flow.
     */
    @Synchronized
    fun isAlwaysTrusted(fingerprint: String): Boolean =
        parseAlwaysTrustFlag(prefs.getString(KEY_PREFIX + fingerprint.uppercase(), null))

    @Synchronized
    fun list(): List<TrustedSender> = prefs.all.mapNotNull { (key, value) ->
        if (!key.startsWith(KEY_PREFIX) || value !is String) return@mapNotNull null
        val parts = value.split('|', limit = 3)
        val name = parts.getOrNull(0).orEmpty().ifBlank { "BYD Phone" }
        val pairedAt = parts.getOrNull(1)?.toLongOrNull() ?: 0L
        val alwaysTrust = parts.getOrNull(2)?.toIntOrNull() == 1
        TrustedSender(key.removePrefix(KEY_PREFIX), name, pairedAt, alwaysTrust)
    }.sortedBy { it.displayName }

    @Synchronized
    fun remove(fingerprint: String) {
        prefs.edit().remove(KEY_PREFIX + fingerprint.uppercase()).apply()
    }

    @Synchronized
    fun clear() {
        val editor = prefs.edit()
        prefs.all.keys.filter { it.startsWith(KEY_PREFIX) }.forEach(editor::remove)
        editor.apply()
    }

    internal companion object {
        const val PREFS_NAME = "drivelink_trusted_senders"
        const val KEY_PREFIX = "sender."

        /**
         * Parses a stored "name|epochMs|flag" entry; auto-approve holds only for
         * an exact flag "1". Null/absent/malformed values yield false (fail-safe:
         * a broken entry degrades to one-time approval, never to auto-approve).
         */
        internal fun parseAlwaysTrustFlag(storedValue: String?): Boolean =
            storedValue?.split("|", limit = 3)?.getOrNull(2)?.toIntOrNull() == 1
    }
}
