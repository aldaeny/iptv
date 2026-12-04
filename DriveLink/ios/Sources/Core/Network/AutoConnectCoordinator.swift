import Combine
import CoreLocation
import Foundation
import Network

#if canImport(NetworkExtension)
import NetworkExtension
#endif

/// Monitors Wi-Fi reachability to detect BYD vehicle Wi-Fi coverage
/// and surface Auto-Connect readiness.
///
/// NEHotspotNetwork.fetchCurrent only returns a non-nil SSID while the app is
/// *using* CoreLocation with precise-location authorization (plus the Access
/// Wi-Fi Information entitlement, present only in the paid build). This type
/// owns both halves: it requests WhenInUse authorization and takes a one-shot
/// fix so the lookup requirement holds; without authorization fetchCurrent
/// stays nil and `inBydWifiRange` remains false (manual connect still works).
public final class AutoConnectCoordinator: NSObject, ObservableObject, CLLocationManagerDelegate {

    @Published public private(set) var inBydWifiRange: Bool = false
    @Published public private(set) var currentSsid: String?

    private let monitor = NWPathMonitor(requiredInterfaceType: .wifi)
    private let queue = DispatchQueue(label: "app.drivelink.cast.autoconnect")
    private let locationManager = CLLocationManager()

    private static let bydSsidPrefixes = ["BYD-DiLink-", "BYD-Auto-", "BYD-Link-", "DIRECT-BYD-"]

    public override init() {
        super.init()
        locationManager.delegate = self
        locationManager.desiredAccuracy = kCLLocationAccuracyHundredMeters
    }

    public func startMonitoring() {
        requestLocationAccessForHotspotLookup()
        monitor.pathUpdateHandler = { [weak self] path in
            guard path.status == .satisfied else {
                DispatchQueue.main.async {
                    self?.currentSsid = nil
                    self?.inBydWifiRange = false
                }
                return
            }
            self?.checkCurrentWifiSsid()
        }
        monitor.start(queue: queue)
    }

    public func stopMonitoring() {
        monitor.cancel()
        locationManager.stopUpdatingLocation()
    }

    /// fetchCurrent returns nil until CoreLocation authorization is granted —
    /// request it, then take a one-shot fix when already authorized so the
    /// "app is using the CoreLocation API" requirement holds (#29).
    private func requestLocationAccessForHotspotLookup() {
        switch locationManager.authorizationStatus {
        case .notDetermined:
            locationManager.requestWhenInUseAuthorization()
        case .authorizedWhenInUse, .authorizedAlways:
            locationManager.requestLocation()
        default:
            // Denied/restricted: fetchCurrent stays nil → auto-connect stays off.
            break
        }
    }

    public func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        switch manager.authorizationStatus {
        case .authorizedWhenInUse, .authorizedAlways:
            manager.requestLocation()
        default:
            // Denied: the SSID lookup keeps returning nil; degrade to manual connect.
            break
        }
    }

    public func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        checkCurrentWifiSsid()
    }

    public func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        // Location unavailable (denied, services off): fetchCurrent returns nil
        // and inBydWifiRange stays false — auto-connect degrades to manual.
    }

    private func checkCurrentWifiSsid() {
        #if canImport(NetworkExtension) && !os(macOS)
        NEHotspotNetwork.fetchCurrent { [weak self] network in
            let ssid = network?.ssid
            let matches = ssid.map { s in
                Self.bydSsidPrefixes.contains { s.localizedCaseInsensitiveContains($0) }
            } ?? false
            DispatchQueue.main.async {
                self?.currentSsid = ssid
                self?.inBydWifiRange = matches
            }
        }
        #endif
    }
}
