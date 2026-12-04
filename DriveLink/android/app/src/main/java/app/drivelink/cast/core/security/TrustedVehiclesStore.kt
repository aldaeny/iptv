package app.drivelink.cast.core.security

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

data class TrustedVehicle(
    val id: String,
    val displayName: String,
    val fingerprint: String,
    val pairedAtEpochMs: Long
)

/**
 * Persists user-verified BYD vehicles inside Android Keystore-backed EncryptedSharedPreferences
 * for secure Auto-Connect without repeated pairing prompts.
 */
class TrustedVehiclesStore internal constructor(private val prefs: SharedPreferences) {

    // A factory instead of runCatching inside the delegation expression:
    // there `runCatching` would resolve to Any?.runCatching and capture <this>
    // before the instance is initialized.
    constructor(context: Context) : this(createTrustedVehiclesPrefs(context))

    fun saveTrustedVehicle(vehicle: TrustedVehicle) {
        // #36: the stored value is pipe-delimited and the display name comes from
        // discovery (server-controlled) — a '|' in it must never shift the fields.
        val safeName = vehicle.displayName.replace('|', '·')
        prefs.edit()
            .putString(keyFor(vehicle.id), "$safeName|${vehicle.fingerprint}|${vehicle.pairedAtEpochMs}")
            .apply()
    }

    fun isTrusted(deviceId: String): Boolean = prefs.contains(keyFor(deviceId))

    fun listTrusted(): List<TrustedVehicle> {
        return prefs.all.mapNotNull { (key, value) ->
            if (!key.startsWith(PREFIX)) return@mapNotNull null
            val parts = (value as? String)?.split("|") ?: return@mapNotNull null
            if (parts.size < 3) return@mapNotNull null
            TrustedVehicle(
                id = key.removePrefix(PREFIX),
                displayName = parts[0],
                fingerprint = parts[1],
                pairedAtEpochMs = parts[2].toLongOrNull() ?: 0L
            )
        }
    }

    fun removeTrustedVehicle(deviceId: String) {
        prefs.edit().remove(keyFor(deviceId)).apply()
    }

    private fun keyFor(deviceId: String): String = "$PREFIX$deviceId"

    companion object {
        private const val PREFIX = "veh_"
    }
}

/** Keystore-backed prefs with a private fallback on legacy/broken TEEs (#36/#30 storage). */
private fun createTrustedVehiclesPrefs(context: Context): SharedPreferences = runCatching {
    val masterKey = MasterKey.Builder(context)
        .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
        .build()
    EncryptedSharedPreferences.create(
        context,
        "byd_trusted_vehicles_enc",
        masterKey,
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
    )
}.getOrElse {
    context.getSharedPreferences("byd_trusted_vehicles_fallback", Context.MODE_PRIVATE)
}
