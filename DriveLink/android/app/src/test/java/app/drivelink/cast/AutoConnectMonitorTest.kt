package app.drivelink.cast

import android.content.Context
import android.net.ConnectivityManager
import app.drivelink.cast.core.network.AutoConnectMonitor
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

/**
 * Phase 3D gap-closing behavioral tests for AutoConnectMonitor (the class
 * itself was0% line coverage apart from the pure SSID helpers already
 * covered by AutoConnectSsidTest).
 *
 * Covers the observable state machine of refresh()/start()/stop() under
 * Robolectric's default connectivity shadow (no active Wi-Fi network):
 * state must stay cleared, and the monitoring lifecycle must be idempotent.
 * The NetworkCallback lambdas need an NSD/ConnectivityManager event harness
 * and remain an open P1 gap (see PHASE3 report §8).
 */
@RunWith(RobolectricTestRunner::class)
class AutoConnectMonitorTest {

    private val context: Context
        get() = RuntimeEnvironment.getApplication()

    @Test
    fun refresh_defaultState_keepsStateCleared() {
        val monitor = AutoConnectMonitor(context)
        monitor.refresh()
        assertNull(monitor.detectedSsid.value)
        assertFalse(monitor.inBydWifiRange.value)
    }

    @Test
    fun refresh_repeatedCalls_neverProduceRangeWithoutWifi() {
        val monitor = AutoConnectMonitor(context)
        repeat(3) { monitor.refresh() }
        assertNull(monitor.detectedSsid.value)
        assertFalse(monitor.inBydWifiRange.value)
    }

    @Test
    fun startMonitoring_registersAndRefreshes_withoutThrowing() {
        val monitor = AutoConnectMonitor(context)
        monitor.startMonitoring()
        // startMonitoring() seeds state via refresh(); with no Wi-Fi network
        // the range flag must remain false rather than defaulting to true.
        assertFalse(monitor.inBydWifiRange.value)
        monitor.stopMonitoring()
    }

    @Test
    fun stopMonitoring_isIdempotent_andSafeWithoutStart() {
        val monitor = AutoConnectMonitor(context)
        monitor.stopMonitoring() // never started — runCatching no-op
        monitor.startMonitoring()
        monitor.stopMonitoring()
        monitor.stopMonitoring() // second stop against unregistered callback
        assertNull(monitor.detectedSsid.value)
        assertFalse(monitor.inBydWifiRange.value)
    }
}
