import Foundation

enum BridgeError: LocalizedError {
    case pythonNotFound(String)
    case bridgeScriptNotFound
    case processFailed(Int32, String)
    case invalidJSON(String)

    var errorDescription: String? {
        switch self {
        case .pythonNotFound(let detail):
            return "Could not find a Python 3 executable. \(detail)"
        case .bridgeScriptNotFound:
            return "Bundled session_bridge.py script could not be located."
        case .processFailed(let code, let stderr):
            let trimmed = stderr.trimmingCharacters(in: .whitespacesAndNewlines)
            return trimmed.isEmpty ? "Extractor bridge exited with status \(code)." : trimmed
        case .invalidJSON(let detail):
            return "Failed to decode extractor output: \(detail)"
        }
    }
}

actor BridgeService {
    private let fileManager = FileManager.default

    func resolvePythonPath(customOverride: String?) -> String? {
        if let custom = customOverride?.trimmingCharacters(in: .whitespacesAndNewlines),
           !custom.isEmpty,
           fileManager.isExecutableFile(atPath: custom) {
            return custom
        }

        let candidates = [
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
            "/Library/Developer/CommandLineTools/usr/bin/python3"
        ]
        for path in candidates where fileManager.isExecutableFile(atPath: path) {
            return path
        }

        if let pathEnv = ProcessInfo.processInfo.environment["PATH"] {
            for dir in pathEnv.split(separator: ":") {
                let candidate = URL(fileURLWithPath: String(dir)).appendingPathComponent("python3").path
                if fileManager.isExecutableFile(atPath: candidate) {
                    return candidate
                }
            }
        }

        let fallback = "/usr/bin/python3"
        if fileManager.isExecutableFile(atPath: fallback) {
            return fallback
        }
        return nil
    }

    func resolveBridgeScriptPath() -> String? {
        if let resourcePath = Bundle.main.resourcePath {
            let bundled = (resourcePath as NSString).appendingPathComponent("session_bridge.py")
            if fileManager.fileExists(atPath: bundled) {
                return bundled
            }
        }

        if let execURL = Bundle.main.executableURL {
            var dir = execURL.deletingLastPathComponent()
            for _ in 0..<5 {
                let candidate = dir.appendingPathComponent("bridge/session_bridge.py").path
                if fileManager.fileExists(atPath: candidate) {
                    return candidate
                }
                dir.deleteLastPathComponent()
            }
        }

        let cwdCandidate = (fileManager.currentDirectoryPath as NSString)
            .appendingPathComponent("bridge/session_bridge.py")
        if fileManager.fileExists(atPath: cwdCandidate) {
            return cwdCandidate
        }

        return nil
    }

    private func runBridge(
        arguments: [String],
        stdinData: Data? = nil,
        pythonOverride: String?
    ) async throws -> Data {
        guard let pythonPath = resolvePythonPath(customOverride: pythonOverride) else {
            throw BridgeError.pythonNotFound("Checked Homebrew, system paths, PATH, and /usr/bin/python3.")
        }
        guard let scriptPath = resolveBridgeScriptPath() else {
            throw BridgeError.bridgeScriptNotFound
        }

        return try await withCheckedThrowingContinuation { continuation in
            DispatchQueue.global(qos: .userInitiated).async {
                let process = Process()
                process.executableURL = URL(fileURLWithPath: pythonPath)
                process.arguments = [scriptPath] + arguments

                var env = ProcessInfo.processInfo.environment
                env["PYTHONUTF8"] = "1"
                process.environment = env

                let stdoutPipe = Pipe()
                let stderrPipe = Pipe()
                process.standardOutput = stdoutPipe
                process.standardError = stderrPipe

                let stdinPipe = Pipe()
                if stdinData != nil {
                    process.standardInput = stdinPipe
                }

                do {
                    try process.run()
                } catch {
                    continuation.resume(throwing: error)
                    return
                }

                if let data = stdinData {
                    stdinPipe.fileHandleForWriting.write(data)
                    try? stdinPipe.fileHandleForWriting.close()
                }

                let group = DispatchGroup()
                var outData = Data()
                var errData = Data()

                group.enter()
                DispatchQueue.global(qos: .userInitiated).async {
                    outData = stdoutPipe.fileHandleForReading.readDataToEndOfFile()
                    group.leave()
                }

                group.enter()
                DispatchQueue.global(qos: .userInitiated).async {
                    errData = stderrPipe.fileHandleForReading.readDataToEndOfFile()
                    group.leave()
                }

                process.waitUntilExit()
                group.wait()

                if process.terminationStatus != 0 {
                    let errStr = String(data: errData, encoding: .utf8) ?? ""
                    continuation.resume(throwing: BridgeError.processFailed(process.terminationStatus, errStr))
                    return
                }

                continuation.resume(returning: outData)
            }
        }
    }

    func fetchSessions(pythonOverride: String?) async throws -> [SessionRecord] {
        let data = try await runBridge(arguments: ["list"], pythonOverride: pythonOverride)
        do {
            let decoded = try JSONDecoder().decode(SessionListResponse.self, from: data)
            return decoded.sessions
        } catch {
            throw BridgeError.invalidJSON(error.localizedDescription)
        }
    }

    func fetchPreview(jsonlPath: String, detailed: Bool, pythonOverride: String?) async throws -> PreviewResponse {
        var args = ["preview", "--jsonl", jsonlPath]
        if detailed {
            args.append("--detailed")
        }
        let data = try await runBridge(arguments: args, pythonOverride: pythonOverride)
        do {
            var decoded = try JSONDecoder().decode(PreviewResponse.self, from: data)
            let indexed = decoded.messages.enumerated().map { idx, msg in
                ConversationMessage(index: idx, role: msg.role, content: msg.content, timestamp: msg.timestamp)
            }
            decoded = PreviewResponse(
                jsonlPath: decoded.jsonlPath,
                detailed: decoded.detailed,
                messageCount: decoded.messageCount,
                userCount: decoded.userCount,
                assistantCount: decoded.assistantCount,
                toolCount: decoded.toolCount,
                messages: indexed,
                error: decoded.error
            )
            return decoded
        } catch {
            throw BridgeError.invalidJSON(error.localizedDescription)
        }
    }

    func exportSessions(
        sessions: [SessionRecord],
        outputDir: String,
        format: ExportFormat,
        detailed: Bool,
        dateBasis: DateBasis,
        organizeByProject: Bool,
        includeStructureMap: Bool,
        structureMapFormat: StructureMapFormat,
        structureMapLocation: StructureMapLocation,
        pythonOverride: String?
    ) async throws -> ExportResponse {
        struct ExportPayload: Encodable {
            let outputDir: String
            let format: String
            let detailed: Bool
            let dateField: String
            let organizeByProject: Bool
            let includeStructureMap: Bool
            let structureMapFormat: String
            let structureMapLocation: String
            let sessions: [SessionRecord]
        }

        let payload = ExportPayload(
            outputDir: outputDir,
            format: format.rawValue,
            detailed: detailed,
            dateField: dateBasis.rawValue,
            organizeByProject: organizeByProject,
            includeStructureMap: includeStructureMap,
            structureMapFormat: structureMapFormat.rawValue,
            structureMapLocation: structureMapLocation.rawValue,
            sessions: sessions
        )
        let stdinData = try JSONEncoder().encode(payload)
        let data = try await runBridge(arguments: ["export"], stdinData: stdinData, pythonOverride: pythonOverride)
        do {
            return try JSONDecoder().decode(ExportResponse.self, from: data)
        } catch {
            throw BridgeError.invalidJSON(error.localizedDescription)
        }
    }

    func searchContent(query: String, pythonOverride: String?) async throws -> Set<String> {
        let data = try await runBridge(arguments: ["search", "--query", query], pythonOverride: pythonOverride)
        do {
            let decoded = try JSONDecoder().decode(SearchResponse.self, from: data)
            return Set(decoded.matches.map(\.id))
        } catch {
            throw BridgeError.invalidJSON(error.localizedDescription)
        }
    }
}
