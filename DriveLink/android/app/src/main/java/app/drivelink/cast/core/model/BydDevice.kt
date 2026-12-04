package app.drivelink.cast.core.model

enum class TransportType {
    WIFI_DIRECT,
    LAN_NSD,
    MIRACAST_SINK
}

data class BydDevice(
    val id: String,
    val displayName: String,
    val modelName: String,
    val diLinkVersion: String,
    val hostAddress: String,
    val controlPort: Int = 47810,
    val mediaPort: Int = 47811,
    val transportType: TransportType = TransportType.WIFI_DIRECT,
    val signalStrengthDbm: Int = -50,
    val supportsRotatingScreen: Boolean = true,
    val supportsHevc: Boolean = true
) {
    /**
     * Stable key for trust decisions (#30). The same LAN car alternates between
     * the NSD id (`serviceName@host`) and the UDP-beacon id (`beacon-host`) as
     * the two discovery sources refresh, so LAN trust keys on the host address;
     * P2P (peer MAC) and Miracast (route name) ids are already transport-stable.
     */
    val trustKey: String
        get() = when (transportType) {
            TransportType.LAN_NSD -> hostAddress.ifBlank { id }
            else -> id
        }
}
