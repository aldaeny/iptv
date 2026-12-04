package app.drivelink.cast

import android.Manifest
import app.drivelink.cast.core.network.WifiP2pTransport
import org.junit.Assert.*
import org.junit.Test

/**
 * #29 / A.5: the runtime permission required for Wi-Fi P2P must track the SDK
 * boundary — fine location (declared with maxSdkVersion=32) up to API 32,
 * NEARBY_WIFI_DEVICES (declared with neverForLocation) from API 33 on.
 * A wrong branch here means discoverPeers/connect fail with SecurityException
 * on some devices while passing on others.
 */
class WifiP2pPermissionTest {

    @Test
    fun preTiramisuSdkLevelsRequireFineLocation() {
        for (sdk in listOf(26, 28, 29, 31, 32)) {
            assertEquals(
                "SDK $sdk",
                Manifest.permission.ACCESS_FINE_LOCATION,
                WifiP2pTransport.requiredP2pPermission(sdk)
            )
        }
    }

    @Test
    fun tirisuAndAboveRequireNearbyWifiDevices() {
        for (sdk in listOf(33, 34, 35)) {
            assertEquals(
                "SDK $sdk",
                Manifest.permission.NEARBY_WIFI_DEVICES,
                WifiP2pTransport.requiredP2pPermission(sdk)
            )
        }
    }
}
