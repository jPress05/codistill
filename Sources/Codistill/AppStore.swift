import AppKit
import Foundation
import Observation
import SwiftUI

@MainActor
@Observable
final class AppStore {
    var allSessions: [SessionRecord] = []
    var isLoadingSessions: Bool = false
    var loadError: String? = nil
    var resolvedPythonPath: String? = nil

    var sidebarSelection: SidebarSelection = .all {
        didSet {
            if sidebarSelection == .main || sidebarSelection == .side {
                scopeFilter = .all
            }
            pruneSelection()
        }
    }
    var scopeFilter: SessionScopeFilter = .all {
        didSet { pruneSelection() }
    }
    var selectedSessionIDs: Set<String> = [] {
        didSet { schedulePreviewLoad() }
    }
    var expandedParentIDs: Set<String> = []

    var searchText: String = "" {
        didSet {
            if searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                contentSearchMatches = nil
                contentSearchTask?.cancel()
            } else if deepContentSearch {
                scheduleContentSearch()
            }
        }
    }
    var deepContentSearch: Bool = false {
        didSet {
            if deepContentSearch && !searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                scheduleContentSearch()
            } else if !deepContentSearch {
                contentSearchMatches = nil
                contentSearchTask?.cancel()
            }
        }
    }
    var isSearchingContent: Bool = false
    var contentSearchMatches: Set<String>? = nil
    var searchFocusRequestID: Int = 0

    func focusSearch() {
        searchFocusRequestID &+= 1
    }

    var previewMessages: [ConversationMessage] = []
    var isLoadingPreview: Bool = false
    var previewError: String? = nil
    var previewDetailed: Bool = false {
        didSet {
            UserDefaults.standard.set(previewDetailed, forKey: Keys.previewDetailed)
            schedulePreviewLoad(immediate: true)
        }
    }

    var isExporting: Bool = false
    var exportBanner: ExportBanner? = nil

    var defaultExportDir: String {
        didSet { UserDefaults.standard.set(defaultExportDir, forKey: Keys.defaultExportDir) }
    }
    var exportFormat: ExportFormat {
        didSet { UserDefaults.standard.set(exportFormat.rawValue, forKey: Keys.exportFormat) }
    }
    var detailedExport: Bool {
        didSet { UserDefaults.standard.set(detailedExport, forKey: Keys.detailedExport) }
    }
    var includeStructureMap: Bool {
        didSet { UserDefaults.standard.set(includeStructureMap, forKey: Keys.includeStructureMap) }
    }
    var structureMapFormat: StructureMapFormat {
        didSet { UserDefaults.standard.set(structureMapFormat.rawValue, forKey: Keys.structureMapFormat) }
    }
    var structureMapLocation: StructureMapLocation {
        didSet { UserDefaults.standard.set(structureMapLocation.rawValue, forKey: Keys.structureMapLocation) }
    }
    var organizeByProject: Bool {
        didSet { UserDefaults.standard.set(organizeByProject, forKey: Keys.organizeByProject) }
    }
    var dateBasis: DateBasis {
        didSet { UserDefaults.standard.set(dateBasis.rawValue, forKey: Keys.dateBasis) }
    }
    var sortField: SortField {
        didSet { UserDefaults.standard.set(sortField.rawValue, forKey: Keys.sortField) }
    }
    var sortAscending: Bool {
        didSet { UserDefaults.standard.set(sortAscending, forKey: Keys.sortAscending) }
    }
    var groupByDate: Bool {
        didSet { UserDefaults.standard.set(groupByDate, forKey: Keys.groupByDate) }
    }
    var nestSideSessions: Bool {
        didSet { UserDefaults.standard.set(nestSideSessions, forKey: Keys.nestSideSessions) }
    }
    var showArchived: Bool {
        didSet {
            UserDefaults.standard.set(showArchived, forKey: Keys.showArchived)
            pruneSelection()
        }
    }
    var showAppSource: Bool {
        didSet {
            UserDefaults.standard.set(showAppSource, forKey: Keys.showAppSource)
            pruneSelection()
        }
    }
    var showCLISource: Bool {
        didSet {
            UserDefaults.standard.set(showCLISource, forKey: Keys.showCLISource)
            pruneSelection()
        }
    }
    var showIDESource: Bool {
        didSet {
            UserDefaults.standard.set(showIDESource, forKey: Keys.showIDESource)
            pruneSelection()
        }
    }
    var showOtherSource: Bool {
        didSet {
            UserDefaults.standard.set(showOtherSource, forKey: Keys.showOtherSource)
            pruneSelection()
        }
    }
    var customPythonPath: String {
        didSet { UserDefaults.standard.set(customPythonPath, forKey: Keys.customPythonPath) }
    }

    private let bridge = BridgeService()
    private var previewCache: [String: [ConversationMessage]] = [:]
    private var previewTask: Task<Void, Never>?
    private var contentSearchTask: Task<Void, Never>?
    private var bannerDismissTask: Task<Void, Never>?

    private enum Keys {
        static let defaultExportDir = "defaultExportDir"
        static let exportFormat = "exportFormat"
        static let detailedExport = "detailedExport"
        static let includeStructureMap = "includeStructureMap"
        static let structureMapFormat = "structureMapFormat"
        static let structureMapLocation = "structureMapLocation"
        static let organizeByProject = "organizeByProject"
        static let dateBasis = "dateBasis"
        static let sortField = "sortField"
        static let sortAscending = "sortAscending"
        static let groupByDate = "groupByDate"
        static let nestSideSessions = "nestSideSessions"
        static let showArchived = "showArchived"
        static let showAppSource = "showAppSource"
        static let showCLISource = "showCLISource"
        static let showIDESource = "showIDESource"
        static let showOtherSource = "showOtherSource"
        static let previewDetailed = "previewDetailed"
        static let customPythonPath = "customPythonPath"
    }

    static var factoryDefaultExportDir: String {
        let desktop = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Desktop/Codex logs")
        return desktop.path
    }

    init() {
        let ud = UserDefaults.standard
        self.defaultExportDir = ud.string(forKey: Keys.defaultExportDir) ?? Self.factoryDefaultExportDir
        self.exportFormat = ExportFormat(rawValue: ud.string(forKey: Keys.exportFormat) ?? "") ?? .markdown
        self.detailedExport = ud.object(forKey: Keys.detailedExport) as? Bool ?? false
        self.includeStructureMap = ud.object(forKey: Keys.includeStructureMap) as? Bool ?? false
        self.structureMapFormat = StructureMapFormat(rawValue: ud.string(forKey: Keys.structureMapFormat) ?? "") ?? .markdown
        self.structureMapLocation = StructureMapLocation(rawValue: ud.string(forKey: Keys.structureMapLocation) ?? "") ?? .besideTranscript
        self.organizeByProject = ud.object(forKey: Keys.organizeByProject) as? Bool ?? false
        self.dateBasis = DateBasis(rawValue: ud.string(forKey: Keys.dateBasis) ?? "") ?? .lastActivity
        self.sortField = SortField(rawValue: ud.string(forKey: Keys.sortField) ?? "") ?? .lastActivity
        self.sortAscending = ud.object(forKey: Keys.sortAscending) as? Bool ?? false
        self.groupByDate = ud.object(forKey: Keys.groupByDate) as? Bool ?? true
        self.nestSideSessions = ud.object(forKey: Keys.nestSideSessions) as? Bool ?? true
        self.showArchived = ud.object(forKey: Keys.showArchived) as? Bool ?? false
        self.showAppSource = ud.object(forKey: Keys.showAppSource) as? Bool ?? true
        self.showCLISource = ud.object(forKey: Keys.showCLISource) as? Bool ?? true
        self.showIDESource = ud.object(forKey: Keys.showIDESource) as? Bool ?? true
        self.showOtherSource = ud.object(forKey: Keys.showOtherSource) as? Bool ?? true
        self.previewDetailed = ud.object(forKey: Keys.previewDetailed) as? Bool ?? false
        self.customPythonPath = ud.string(forKey: Keys.customPythonPath) ?? ""
    }

    func isSourceEnabled(_ source: SessionSource) -> Bool {
        switch source {
        case .app: return showAppSource
        case .cli: return showCLISource
        case .ide: return showIDESource
        case .other: return showOtherSource
        }
    }

    func sourceCount(for source: SessionSource) -> Int {
        allSessions.filter { (showArchived || !$0.isArchived) && $0.source == source }.count
    }

    var appSourceCount: Int { sourceCount(for: .app) }
    var cliSourceCount: Int { sourceCount(for: .cli) }
    var ideSourceCount: Int { sourceCount(for: .ide) }
    var otherSourceCount: Int { sourceCount(for: .other) }

    var hasDisabledSources: Bool {
        !showAppSource || !showCLISource || !showIDESource || (otherSourceCount > 0 && !showOtherSource)
    }

    var hasMultipleBaseSources: Bool {
        Set(baseSessions.map(\.source)).count > 1
    }

    func enableAllSources() {
        showAppSource = true
        showCLISource = true
        showIDESource = true
        showOtherSource = true
    }

    var baseSessions: [SessionRecord] {
        allSessions.filter { s in
            if !showArchived && s.isArchived { return false }
            if !isSourceEnabled(s.source) { return false }
            return true
        }
    }

    var allCount: Int { baseSessions.count }
    var mainCount: Int { baseSessions.filter { !$0.isSideSession }.count }
    var sideCount: Int { baseSessions.filter { $0.isSideSession }.count }
    var starredCount: Int { baseSessions.filter { $0.isStarred }.count }
    var archivedCount: Int {
        allSessions.filter { isSourceEnabled($0.source) && $0.isArchived }.count
    }

    var projects: [ProjectGroup] {
        var grouped: [String: [SessionRecord]] = [:]
        for s in baseSessions {
            grouped[s.projectKey, default: []].append(s)
        }
        return grouped.compactMap { key, list -> ProjectGroup? in
            guard let first = list.first else { return nil }
            let mains = list.filter { !$0.isSideSession }.count
            let sides = list.count - mains
            let latest = list.map(\.lastActivityAt).max() ?? 0
            return ProjectGroup(
                id: key,
                name: first.projectName,
                path: first.projectPath,
                isScratch: first.isScratch,
                totalCount: list.count,
                mainCount: mains,
                sideCount: sides,
                latestActivity: latest
            )
        }.sorted { a, b in
            if a.isScratch != b.isScratch { return !a.isScratch }
            if a.latestActivity != b.latestActivity { return a.latestActivity > b.latestActivity }
            return a.name.localizedCaseInsensitiveCompare(b.name) == .orderedAscending
        }
    }

    var currentHeaderTitle: String {
        switch sidebarSelection {
        case .all: return "All Sessions"
        case .main: return "Main Sessions"
        case .side: return "Side Sessions"
        case .starred: return "Starred"
        case .project(let key):
            return projects.first(where: { $0.id == key })?.name ?? "Project"
        }
    }

    var currentHeaderSubtitle: String? {
        if case .project(let key) = sidebarSelection,
           let proj = projects.first(where: { $0.id == key }),
           !proj.isScratch,
           !proj.path.isEmpty {
            let home = FileManager.default.homeDirectoryForCurrentUser.path
            return proj.path.hasPrefix(home)
                ? "~" + proj.path.dropFirst(home.count)
                : proj.path
        }
        return nil
    }

    var showScopeSegmentedControl: Bool {
        switch sidebarSelection {
        case .all, .starred, .project:
            return true
        case .main, .side:
            return false
        }
    }

    var filteredSessions: [SessionRecord] {
        var list = baseSessions

        switch sidebarSelection {
        case .all:
            break
        case .main:
            list = list.filter { !$0.isSideSession }
        case .side:
            list = list.filter { $0.isSideSession }
        case .starred:
            list = list.filter { $0.isStarred }
        case .project(let key):
            list = list.filter { $0.projectKey == key }
        }

        if showScopeSegmentedControl {
            switch scopeFilter {
            case .all: break
            case .main: list = list.filter { !$0.isSideSession }
            case .side: list = list.filter { $0.isSideSession }
            }
        }

        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        if !query.isEmpty {
            let lower = query.lowercased()
            list = list.filter { s in
                if s.title.lowercased().contains(lower) { return true }
                if s.projectName.lowercased().contains(lower) { return true }
                if let pt = s.parentTitle, pt.lowercased().contains(lower) { return true }
                if s.formattedDisplayTitle(dateBasis: dateBasis).lowercased().contains(lower) { return true }
                if let matches = contentSearchMatches, matches.contains(s.id) { return true }
                return false
            }
        }

        return sortSessions(list)
    }

    var isNestingActive: Bool {
        guard nestSideSessions else { return false }
        guard searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return false }
        if sidebarSelection == .side || sidebarSelection == .main { return false }
        if showScopeSegmentedControl && scopeFilter != .all { return false }
        return true
    }

    var isDateGroupingActive: Bool {
        groupByDate && sortField.isDateBased
    }

    var displayRows: [DisplayRow] {
        let filtered = filteredSessions
        guard isNestingActive else {
            return filtered.map {
                DisplayRow(id: $0.id, session: $0, isIndentedChild: false, childCount: 0, isExpanded: false)
            }
        }

        let presentIDs = Set(filtered.map(\.id))
        var childrenByParent: [String: [SessionRecord]] = [:]
        var topLevel: [SessionRecord] = []

        for s in filtered {
            if s.isSideSession, let pid = s.parentSessionId, presentIDs.contains(pid), pid != s.id {
                childrenByParent[pid, default: []].append(s)
            } else {
                topLevel.append(s)
            }
        }

        var rows: [DisplayRow] = []
        rows.reserveCapacity(filtered.count)
        for parent in topLevel {
            let children = childrenByParent[parent.id] ?? []
            let expanded = !children.isEmpty && expandedParentIDs.contains(parent.id)
            rows.append(
                DisplayRow(
                    id: parent.id,
                    session: parent,
                    isIndentedChild: false,
                    childCount: children.count,
                    isExpanded: expanded
                )
            )
            if expanded {
                for child in sortSessions(children) {
                    rows.append(
                        DisplayRow(
                            id: child.id,
                            session: child,
                            isIndentedChild: true,
                            childCount: 0,
                            isExpanded: false
                        )
                    )
                }
            }
        }
        return rows
    }

    var sectionedRows: [DateSectionGroup] {
        let rows = displayRows
        guard isDateGroupingActive else {
            return rows.isEmpty ? [] : [DateSectionGroup(id: "all", title: "", rows: rows)]
        }

        let cal = Calendar.current
        let now = Date()
        var groups: [DateSectionGroup] = []
        var currentKey: String? = nil
        var currentTitle: String = ""
        var currentRows: [DisplayRow] = []

        let activeDateBasis: DateBasis = (sortField == .created) ? .created : .lastActivity

        for row in rows {
            if row.isIndentedChild {
                currentRows.append(row)
                continue
            }
            let d = row.session.date(for: activeDateBasis)
            let (bucketKey, bucketTitle) = dateBucket(for: d, now: now, calendar: cal)
            if bucketKey != currentKey {
                if let prevKey = currentKey, !currentRows.isEmpty {
                    groups.append(DateSectionGroup(id: prevKey, title: currentTitle, rows: currentRows))
                }
                currentKey = bucketKey
                currentTitle = bucketTitle
                currentRows = [row]
            } else {
                currentRows.append(row)
            }
        }

        if let lastKey = currentKey, !currentRows.isEmpty {
            groups.append(DateSectionGroup(id: lastKey, title: currentTitle, rows: currentRows))
        }
        return groups
    }

    var selectedSessions: [SessionRecord] {
        let lookup = Dictionary(uniqueKeysWithValues: allSessions.map { ($0.id, $0) })
        let ordered = displayRows.compactMap { row -> SessionRecord? in
            selectedSessionIDs.contains(row.id) ? row.session : nil
        }
        if ordered.count == selectedSessionIDs.count {
            return ordered
        }
        let orderedSet = Set(ordered.map(\.id))
        let extras = selectedSessionIDs.subtracting(orderedSet).compactMap { lookup[$0] }
        return ordered + extras
    }

    var primarySelectedSession: SessionRecord? {
        guard selectedSessionIDs.count == 1, let id = selectedSessionIDs.first else { return nil }
        return allSessions.first(where: { $0.id == id })
    }

    func childSessions(for parentID: String) -> [SessionRecord] {
        baseSessions.filter { $0.isSideSession && $0.parentSessionId == parentID }
    }

    func sessionByID(_ id: String) -> SessionRecord? {
        allSessions.first(where: { $0.id == id })
    }

    func loadSessions() async {
        isLoadingSessions = true
        loadError = nil
        let pyOverride = customPythonPath.isEmpty ? nil : customPythonPath
        resolvedPythonPath = await bridge.resolvePythonPath(customOverride: pyOverride)

        do {
            let loaded = try await bridge.fetchSessions(pythonOverride: pyOverride)
            self.allSessions = loaded
            self.isLoadingSessions = false

            if selectedSessionIDs.isEmpty, let first = displayRows.first {
                selectedSessionIDs = [first.id]
            } else {
                pruneSelection()
                schedulePreviewLoad(immediate: true)
            }
        } catch {
            self.loadError = error.localizedDescription
            self.isLoadingSessions = false
        }
    }

    func toggleParentExpanded(_ parentID: String) {
        if expandedParentIDs.contains(parentID) {
            expandedParentIDs.remove(parentID)
        } else {
            expandedParentIDs.insert(parentID)
        }
    }

    func expandOrCollapseSelectedParent() {
        guard let session = primarySelectedSession else { return }
        if !childSessions(for: session.id).isEmpty {
            toggleParentExpanded(session.id)
        }
    }

    func jumpToSession(_ sessionID: String) {
        guard let target = sessionByID(sessionID) else { return }
        if target.isArchived && !showArchived {
            showArchived = true
        }
        if !isSourceEnabled(target.source) {
            switch target.source {
            case .app: showAppSource = true
            case .cli: showCLISource = true
            case .ide: showIDESource = true
            case .other: showOtherSource = true
            }
        }
        if sidebarSelection == .side && !target.isSideSession {
            sidebarSelection = .all
        } else if sidebarSelection == .main && target.isSideSession {
            sidebarSelection = .all
        }
        if showScopeSegmentedControl && ((scopeFilter == .side && !target.isSideSession) || (scopeFilter == .main && target.isSideSession)) {
            scopeFilter = .all
        }
        if let pid = target.parentSessionId {
            expandedParentIDs.insert(pid)
        }
        selectedSessionIDs = [target.id]
    }

    func selectAllVisible() {
        selectedSessionIDs = Set(displayRows.map(\.id))
    }

    func setSortField(_ field: SortField) {
        if sortField == field {
            sortAscending.toggle()
        } else {
            sortField = field
            sortAscending = (field == .title)
        }
    }

    private func schedulePreviewLoad(immediate: Bool = false) {
        previewTask?.cancel()
        guard let session = primarySelectedSession else {
            previewMessages = []
            previewError = nil
            isLoadingPreview = false
            return
        }

        let cacheKey = "\(session.jsonlPath)|\(previewDetailed)"
        if let cached = previewCache[cacheKey] {
            previewMessages = cached
            previewError = nil
            isLoadingPreview = false
            return
        }

        let detailed = previewDetailed
        let pyOverride = customPythonPath.isEmpty ? nil : customPythonPath

        previewTask = Task { [weak self] in
            if !immediate {
                try? await Task.sleep(nanoseconds: 65_000_000)
            }
            guard !Task.isCancelled, let self else { return }
            self.isLoadingPreview = true
            self.previewError = nil

            do {
                let response = try await self.bridge.fetchPreview(
                    jsonlPath: session.jsonlPath,
                    detailed: detailed,
                    pythonOverride: pyOverride
                )
                guard !Task.isCancelled else { return }
                if let err = response.error {
                    self.previewError = err
                    self.previewMessages = []
                } else {
                    self.previewCache[cacheKey] = response.messages
                    self.previewMessages = response.messages
                }
                self.isLoadingPreview = false
            } catch {
                guard !Task.isCancelled else { return }
                self.previewError = error.localizedDescription
                self.previewMessages = []
                self.isLoadingPreview = false
            }
        }
    }

    private func scheduleContentSearch() {
        contentSearchTask?.cancel()
        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else {
            contentSearchMatches = nil
            isSearchingContent = false
            return
        }
        let pyOverride = customPythonPath.isEmpty ? nil : customPythonPath
        contentSearchTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 300_000_000)
            guard !Task.isCancelled, let self else { return }
            self.isSearchingContent = true
            do {
                let matches = try await self.bridge.searchContent(query: query, pythonOverride: pyOverride)
                guard !Task.isCancelled else { return }
                self.contentSearchMatches = matches
                self.isSearchingContent = false
            } catch {
                guard !Task.isCancelled else { return }
                self.isSearchingContent = false
            }
        }
    }

    func chooseDefaultExportDirectory() {
        let panel = NSOpenPanel()
        panel.title = "Choose Default Export Directory"
        panel.message = "Exported conversations will be saved here by default."
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        panel.directoryURL = URL(fileURLWithPath: defaultExportDir)

        if panel.runModal() == .OK, let url = panel.url {
            defaultExportDir = url.path
        }
    }

    func resetDefaultExportDirectory() {
        defaultExportDir = Self.factoryDefaultExportDir
    }

    func revealDefaultExportDirectory() {
        let url = URL(fileURLWithPath: defaultExportDir)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        NSWorkspace.shared.open(url)
    }

    func revealSourceFile(_ session: SessionRecord) {
        let url = URL(fileURLWithPath: session.jsonlPath)
        NSWorkspace.shared.activateFileViewerSelecting([url])
    }

    func copyTitle(_ session: SessionRecord) {
        let pb = NSPasteboard.general
        pb.clearContents()
        pb.setString(session.formattedDisplayTitle(dateBasis: dateBasis), forType: .string)
    }

    func exportSelected(chooseDirectory: Bool = false) {
        let targets = selectedSessions
        guard !targets.isEmpty else { return }
        exportSessions(targets, chooseDirectory: chooseDirectory)
    }

    func exportSessions(_ targets: [SessionRecord], chooseDirectory: Bool = false) {
        guard !targets.isEmpty else { return }

        var destination = defaultExportDir
        if chooseDirectory {
            let panel = NSOpenPanel()
            panel.title = targets.count == 1 ? "Export Conversation To…" : "Export \(targets.count) Conversations To…"
            panel.canChooseFiles = false
            panel.canChooseDirectories = true
            panel.canCreateDirectories = true
            panel.allowsMultipleSelection = false
            panel.directoryURL = URL(fileURLWithPath: defaultExportDir)
            guard panel.runModal() == .OK, let url = panel.url else { return }
            destination = url.path
        }

        let fmt = exportFormat
        let detailed = detailedExport
        let includeMap = includeStructureMap
        let mapFormat = structureMapFormat
        let mapLocation = structureMapLocation
        let basis = dateBasis
        let organize = organizeByProject
        let pyOverride = customPythonPath.isEmpty ? nil : customPythonPath

        isExporting = true
        Task {
            do {
                let result = try await bridge.exportSessions(
                    sessions: targets,
                    outputDir: destination,
                    format: fmt,
                    detailed: detailed,
                    dateBasis: basis,
                    organizeByProject: organize,
                    includeStructureMap: includeMap,
                    structureMapFormat: mapFormat,
                    structureMapLocation: mapLocation,
                    pythonOverride: pyOverride
                )
                self.isExporting = false
                if let err = result.error {
                    self.showBanner(ExportBanner(message: err, isError: true, revealURL: nil))
                    return
                }
                let count = result.exported.count
                let folderName = URL(fileURLWithPath: destination).lastPathComponent
                let revealURL: URL? = if count == 1, let firstPath = result.exported.first?.path {
                    URL(fileURLWithPath: firstPath)
                } else {
                    URL(fileURLWithPath: destination)
                }

                if count > 0 {
                    let mapSuffix = includeMap ? (count == 1 ? " (+ structure map)" : " (+ structure maps)") : ""
                    var msg = count == 1
                        ? "Exported \(URL(fileURLWithPath: result.exported[0].path).lastPathComponent)\(mapSuffix)"
                        : "Exported \(count) sessions\(mapSuffix) to \(folderName)"
                    if !result.skipped.isEmpty {
                        msg += " (\(result.skipped.count) empty skipped)"
                    }
                    self.showBanner(ExportBanner(message: msg, isError: false, revealURL: revealURL))
                } else if !result.errors.isEmpty {
                    self.showBanner(ExportBanner(message: result.errors.first ?? "Export failed", isError: true, revealURL: nil))
                } else {
                    self.showBanner(ExportBanner(message: "No messages to export in selected session(s).", isError: true, revealURL: nil))
                }
            } catch {
                self.isExporting = false
                self.showBanner(ExportBanner(message: error.localizedDescription, isError: true, revealURL: nil))
            }
        }
    }

    func revealBannerTarget() {
        guard let url = exportBanner?.revealURL else { return }
        var isDir: ObjCBool = false
        if FileManager.default.fileExists(atPath: url.path, isDirectory: &isDir), isDir.boolValue {
            NSWorkspace.shared.open(url)
        } else {
            NSWorkspace.shared.activateFileViewerSelecting([url])
        }
    }

    func dismissBanner() {
        bannerDismissTask?.cancel()
        exportBanner = nil
    }

    private func showBanner(_ banner: ExportBanner) {
        bannerDismissTask?.cancel()
        exportBanner = banner
        bannerDismissTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 6_000_000_000)
            guard !Task.isCancelled else { return }
            self?.exportBanner = nil
        }
    }

    private func pruneSelection() {
        let valid = Set(filteredSessions.map(\.id))
        let kept = selectedSessionIDs.intersection(valid)
        if kept != selectedSessionIDs {
            selectedSessionIDs = kept
        }
    }

    private func sortSessions(_ list: [SessionRecord]) -> [SessionRecord] {
        list.sorted { a, b in
            let comparison: ComparisonResult
            switch sortField {
            case .lastActivity:
                if a.lastActivityAt == b.lastActivityAt {
                    comparison = a.title.localizedCaseInsensitiveCompare(b.title)
                } else {
                    comparison = a.lastActivityAt < b.lastActivityAt ? .orderedAscending : .orderedDescending
                }
            case .created:
                if a.createdAt == b.createdAt {
                    comparison = a.title.localizedCaseInsensitiveCompare(b.title)
                } else {
                    comparison = a.createdAt < b.createdAt ? .orderedAscending : .orderedDescending
                }
            case .title:
                comparison = a.title.localizedCaseInsensitiveCompare(b.title)
            case .messageCount:
                if a.messageCount == b.messageCount {
                    comparison = a.lastActivityAt < b.lastActivityAt ? .orderedAscending : .orderedDescending
                } else {
                    comparison = a.messageCount < b.messageCount ? .orderedAscending : .orderedDescending
                }
            }
            return sortAscending ? (comparison == .orderedAscending) : (comparison == .orderedDescending)
        }
    }

    private func dateBucket(for date: Date, now: Date, calendar: Calendar) -> (String, String) {
        if calendar.isDateInToday(date) {
            return ("0_today", "Today")
        }
        if calendar.isDateInYesterday(date) {
            return ("1_yesterday", "Yesterday")
        }
        if let sevenDaysAgo = calendar.date(byAdding: .day, value: -7, to: calendar.startOfDay(for: now)),
           date >= sevenDaysAgo {
            return ("2_week", "Earlier This Week")
        }
        let comps = calendar.dateComponents([.year, .month], from: date)
        let key = String(format: "3_%04d_%02d", comps.year ?? 0, comps.month ?? 0)
        return (key, DateFormatters.monthYear.string(from: date))
    }
}
