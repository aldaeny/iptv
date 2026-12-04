// swift-tools-version: 5.10
import PackageDescription

let package = Package(
    name: "BydWirelessMirror",
    platforms: [
        .iOS(.v16),
        .macOS(.v13)
    ],
    products: [
        .library(
            name: "BydMirrorCore",
            targets: ["BydMirrorCore"]
        )
    ],
    targets: [
        .target(
            name: "BydMirrorCore",
            path: "Sources/Core",
            // iOS-only leaf modules: no other Core file references them, and
            // they import frameworks unavailable on macOS (UIKit, ActivityKit,
            // NetworkExtension, ReplayKit, VideoToolbox, AVKit, UserNotifications).
            // Excluding them lets `swift test` compile the platform-neutral
            // core on macOS CI; the Xcode app build still compiles every file.
            exclude: [
                "Models/BydLiveActivityAttributes.swift",
                "Network/AutoConnectCoordinator.swift",
                "Network/AutoConnectNotificationHelper.swift",
                "Session/DirectMirrorSession.swift",
                "Streaming/HardwareVideoEncoder.swift",
                "Streaming/LiveActivityManager.swift",
                "Streaming/PipOverlayController.swift",
            ]
        ),
        .testTarget(
            name: "BydMirrorCoreTests",
            dependencies: ["BydMirrorCore"],
            path: "Tests/BydMirrorCoreTests"
        )
    ]
)
