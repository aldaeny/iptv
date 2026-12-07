package app.drivelink.cast.core.network

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.wifi.WifiInfo
import android.net.wifi.WifiManager
import android.os.Build
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Watches Wi-Fi network transitions to trigger Auto-Connect as soon as the phone
 * enters the BYD vehicle Wi-Fi coverage range.
 */
class AutoConnectMonitor(context: Context) {

    private val connectivityManager =
        context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager

    @Suppress("DEPRECATION")
    private val wifiManager =
        context.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager

    private val _inBydWifiRange = MutableStateFlow(false)
    val inBydWifiRange: StateFlow<Boolean> = _inBydWifiRange.asStateFlow()

    private val _detectedSsid = MutableStateFlow<String?>(null)
    val detectedSsid: StateFlow<String?> = _detectedSsid.asStateFlow()

    private val networkCallback = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        object : ConnectivityManager.NetworkCallback(FLAG_INCLUDE_LOCATION_INFO) {
            override fun onCapabilitiesChanged(network: Network, capabilities: NetworkCapabilities) {
                val ssid = extractSsid(capabilities)
                _detectedSsid.value = ssid
                _inBydWifiRange.value = ssid != null && isBydSsid(ssid)
            }

            override fun onLost(network: Network) {
                _detectedSsid.value = null
                _inBydWifiRange.value = false
            }
        }
    } else {
        object : ConnectivityManager.NetworkCallback() {
            override fun onCapabilitiesChanged(network: Network, capabilities: NetworkCapabilities) {
                val ssid = extractSsid(capabilities)
                _detectedSsid.value = ssid
                _inBydWifiRange.value = ssid != null && isBydSsid(ssid)
            }

            override fun onLost(network: Network) {
                _detectedSsid.value = null
                _inBydWifiRange.value = false
            }
        }
    }

    fun startMonitoring() {
        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .build()
        connectivityManager.registerNetworkCallback(request, networkCallback)
        // Seed the current network: registerNetworkCallback only reports future
        // transitions, so without this the state stays false until the next event.
        refresh()
    }

    fun stopMonitoring() {
        runCatching { connectivityManager.unregisterNetworkCallback(networkCallback) }
    }

    /**
     * Re-evaluates the current Wi-Fi right after the location/nearby runtime
     * permission is granted (#49): capabilities callbacks do not re-fire on a
     * permission change, so the SSID would otherwise stay unknown forever.
     */
    fun refresh() {
        val active = connectivityManager.activeNetwork
        val caps = active?.let { connectivityManager.getNetworkCapabilities(it) }
        if (caps == null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
            _detectedSsid.value = null
            _inBydWifiRange.value = false
            return
        }
        @Suppress("DEPRECATION")
        val ssid = normalizeSsid(wifiManager?.connectionInfo?.ssid)
        _detectedSsid.value = ssid
        _inBydWifiRange.value = ssid != null && isBydSsid(ssid)
    }

    private fun extractSsid(capabilities: NetworkCapabilities): String? {
        val transportSsid = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            // Requires FLAG_INCLUDE_LOCATION_INFO (S+ callback) plus the
            // runtime location/nearby permission; redacted otherwise.
            (capabilities.transportInfo as? WifiInfo)?.ssid
        } else {
            null
        }
        @Suppress("DEPRECATION")
        val legacySsid = wifiManager?.connectionInfo?.ssid
        return resolveSsid(Build.VERSION.SDK_INT, transportSsid, legacySsid)
    }

    internal companion object {
        private val BYD_SSID_PREFIXES = listOf("BYD-DiLink-", "BYD-Auto-", "BYD-Link-", "DIRECT-BYD-")

        /**
         * Picks the SSID source for the given SDK range: Q and above prefer
         * transportInfo (network-scoped, accurate across networks), falling back
         * to WifiManager.connectionInfo when it is redacted or absent; older
         * APIs have no transportInfo and use connectionInfo only.
         */
        internal fun resolveSsid(sdkInt: Int, transportSsid: String?, legacySsid: String?): String? {
            if (sdkInt >= Build.VERSION_CODES.Q) {
                normalizeSsid(transportSsid)?.let { return it }
            }
            return normalizeSsid(legacySsid)
        }

        /** Strips quoting; treats redacted/empty SSIDs as absent. */
        internal fun normalizeSsid(raw: String?): String? {
            val ssid = raw?.trim()?.trim('"') ?: return null
            if (ssid.isEmpty() || ssid == "<unknown ssid>" || ssid == "<none>") return null
            return ssid
        }

        internal fun isBydSsid(ssid: String): Boolean =
            BYD_SSID_PREFIXES.any { prefix -> ssid.startsWith(prefix, ignoreCase = true) }
    }
}
