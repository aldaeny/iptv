package app.drivelink.cast

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import app.drivelink.cast.core.network.AutoConnectMonitor
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf

/**
 * Phase 3D gap-closing behavioral tests for AutoConnectMonitor (was0% line
 * coverage apart from the pure SSID helpers in AutoConnectSsidTest).
 *
 * Covers: refresh() with no active network, refresh() with a non-Wi-Fi
 * active network (must clear state), and start/stop lifecycle idempotence.
 */
@RunWith(RobolectricTestRunner::class)
class AutoConnectMonitorTest {

    private val context: Context
        get() = RuntimeEnvironment.getApplication()

    @Test
    fun refresh_withoutActiveNetwork_clearsState() {
        val monitor = AutoConnectMonitor(context)
        monitor.refresh()
        assertNull(monitor.detectedSsid.value)
        assertFalse(monitor.inBydWifiRange.value)
    }

    @Test
    fun refresh_nonWifiActiveNetwork_clearsState() {
        val connectivityManager =
            context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val shadow = shadowOf(connectivityManager)
        val network = Network()
        shadow.setNetworkCapabilities(
            network,
            NetworkCapabilities().addTransportType(NetworkCapabilities.TRANSPORT_CELLULAR),
        )
        shadow.setActiveNetwork(network)

        val monitor = AutoConnectMonitor(context)
        monitor.refresh()
        assertNull(monitor.detectedSsid.value)
        assertFalse(monitor.inBydWifiRange.value)
    }

    @Test
    fun startAndStopMonitoring_areIdempotentAndNeverThrow() {
        val monitor = AutoConnectMonitor(context)
        monitor.startMonitoring()
        monitor.stopMonitoring()
        // Second stop runs against an unregistered callback — must be a no-op.
        monitor.stopMonitoring()
        assertNull(monitor.detectedSsid.value)
        assertFalse(monitor.inBydWifiRange.value)
    }
}
