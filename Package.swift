// swift-tools-version: 5.10
import PackageDescription

let package = Package(
    name: "Codistill",
    platforms: [
        .macOS(.v14)
    ],
    products: [
        .executable(
            name: "Codistill",
            targets: ["Codistill"]
        )
    ],
    targets: [
        .executableTarget(
            name: "Codistill",
            path: "Sources/Codistill"
        )
    ]
)
