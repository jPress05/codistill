import SwiftUI

struct SessionListView: View {
    @Bindable var store: AppStore
    @FocusState private var isSearchFocused: Bool

    var body: some View {
        VStack(spacing: 0) {
            headerBar

            Divider()

            if store.isLoadingSessions && store.allSessions.isEmpty {
                VStack(spacing: 10) {
                    ProgressView()
                        .controlSize(.regular)
                    Text("Loading Codex sessions…")
                        .font(.system(size: 13))
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if let error = store.loadError, store.allSessions.isEmpty {
                ContentUnavailableView {
                    Label("Unable to Load Sessions", systemImage: "exclamationmark.triangle")
                } description: {
                    Text(error)
                } actions: {
                    Button("Retry") {
                        Task { await store.loadSessions() }
                    }
                    .buttonStyle(.borderedProminent)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if store.sectionedRows.isEmpty {
                ContentUnavailableView {
                    Label(
                        store.searchText.isEmpty ? "No Sessions" : "No Matching Sessions",
                        systemImage: store.searchText.isEmpty ? "tray" : "magnifyingglass"
                    )
                } description: {
                    if !store.searchText.isEmpty && !store.deepContentSearch {
                        Text("Try enabling transcript content search or adjusting your filters.")
                    } else if !store.allSessions.isEmpty && store.baseSessions.isEmpty && store.hasDisabledSources {
                        Text("Selected Codex sources are currently hidden.")
                    } else if !store.showArchived && store.archivedCount > 0 {
                        Text("Archived sessions are currently hidden.")
                    } else {
                        Text("No conversations match the current view.")
                    }
                } actions: {
                    if !store.searchText.isEmpty && !store.deepContentSearch {
                        Button("Search Inside Transcripts") {
                            store.deepContentSearch = true
                        }
                    } else if !store.allSessions.isEmpty && store.baseSessions.isEmpty && store.hasDisabledSources {
                        Button("Show All Sources") {
                            store.enableAllSources()
                        }
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                List(selection: $store.selectedSessionIDs) {
                    ForEach(store.sectionedRows) { section in
                        if section.title.isEmpty {
                            ForEach(section.rows) { row in
                                rowView(for: row)
                            }
                        } else {
                            Section {
                                ForEach(section.rows) { row in
                                    rowView(for: row)
                                }
                            } header: {
                                Text(section.title)
                                    .font(.system(size: 11.5, weight: .semibold))
                                    .foregroundStyle(.secondary)
                                    .padding(.top, 4)
                                    .padding(.bottom, 1)
                            }
                        }
                    }
                }
                .listStyle(.inset)
                .frame(minHeight: 0, maxHeight: .infinity)
                .onKeyPress(.rightArrow) {
                    guard store.isNestingActive, let current = store.primarySelectedSession else {
                        return .ignored
                    }
                    if !store.childSessions(for: current.id).isEmpty && !store.expandedParentIDs.contains(current.id) {
                        store.expandedParentIDs.insert(current.id)
                        return .handled
                    }
                    return .ignored
                }
                .onKeyPress(.leftArrow) {
                    guard store.isNestingActive, let current = store.primarySelectedSession else {
                        return .ignored
                    }
                    if store.expandedParentIDs.contains(current.id) {
                        store.expandedParentIDs.remove(current.id)
                        return .handled
                    }
                    if current.isSideSession, let pid = current.parentSessionId, store.expandedParentIDs.contains(pid) {
                        store.selectedSessionIDs = [pid]
                        return .handled
                    }
                    return .ignored
                }
                .contextMenu(forSelectionType: String.self) { ids in
                    contextMenuItems(for: ids)
                } primaryAction: { ids in
                    if ids.count == 1, let id = ids.first, !store.childSessions(for: id).isEmpty, store.isNestingActive {
                        store.toggleParentExpanded(id)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Color(nsColor: .controlBackgroundColor))
        .navigationSplitViewColumnWidth(min: 310, ideal: 380, max: 520)
        .onChange(of: store.searchFocusRequestID) { _, _ in
            isSearchFocused = true
        }
    }

    private var headerBar: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(store.currentHeaderTitle)
                        .font(.system(size: 19, weight: .semibold))
                        .lineLimit(1)
                        .truncationMode(.tail)

                    if let subtitle = store.currentHeaderSubtitle {
                        Text(subtitle)
                            .font(.system(size: 11.5))
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .truncationMode(.middle)
                    }
                }

                Spacer()

                Text(countSummary)
                    .font(.system(size: 11.5))
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }

            HStack(spacing: 8) {
                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass")
                        .font(.system(size: 11.5))
                        .foregroundStyle(.secondary)

                    TextField("Search sessions or projects", text: $store.searchText)
                        .textFieldStyle(.plain)
                        .font(.system(size: 12.5))
                        .focused($isSearchFocused)
                        .onExitCommand {
                            if !store.searchText.isEmpty {
                                store.searchText = ""
                            }
                            isSearchFocused = false
                        }

                    if !store.searchText.isEmpty {
                        Button {
                            store.searchText = ""
                        } label: {
                            Image(systemName: "xmark.circle.fill")
                                .font(.system(size: 12))
                                .foregroundStyle(.secondary)
                        }
                        .buttonStyle(.plain)
                        .help("Clear search")
                    }
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 5)
                .background(Color.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: 7))

                Button {
                    Task { await store.loadSessions() }
                } label: {
                    Image(systemName: "arrow.clockwise")
                        .font(.system(size: 12))
                        .frame(width: 24, height: 24)
                }
                .buttonStyle(.borderless)
                .help("Refresh sessions (⌘R)")
                .disabled(store.isLoadingSessions)
            }

            HStack(spacing: 8) {
                if store.showScopeSegmentedControl {
                    Picker("Session Scope", selection: $store.scopeFilter) {
                        ForEach(SessionScopeFilter.allCases) { scope in
                            Text(scope.rawValue).tag(scope)
                        }
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .controlSize(.small)
                    .frame(maxWidth: 185)
                }

                if !store.searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    Toggle(isOn: $store.deepContentSearch) {
                        HStack(spacing: 4) {
                            if store.isSearchingContent {
                                ProgressView()
                                    .controlSize(.mini)
                            }
                            Text("Full Text")
                                .font(.system(size: 11.5))
                        }
                    }
                    .toggleStyle(.button)
                    .controlSize(.small)
                    .help("Also search inside conversation message bodies")
                }

                Spacer()

                Menu {
                    Section("Sort By") {
                        ForEach(SortField.allCases) { field in
                            Button {
                                store.setSortField(field)
                            } label: {
                                if store.sortField == field {
                                    Label(field.rawValue, systemImage: "checkmark")
                                } else {
                                    Text(field.rawValue)
                                }
                            }
                        }
                    }

                    Divider()

                    Button {
                        store.sortAscending.toggle()
                    } label: {
                        Label(
                            sortDirectionLabel,
                            systemImage: store.sortAscending ? "arrow.up" : "arrow.down"
                        )
                    }

                    Divider()

                    Section("Organization") {
                        Toggle("Group by Date", isOn: $store.groupByDate)
                            .disabled(!store.sortField.isDateBased)

                        Toggle("Nest Side Sessions under Parent", isOn: $store.nestSideSessions)
                    }

                    Divider()

                    Section("Date Shown in Title") {
                        Picker("Date Basis", selection: $store.dateBasis) {
                            ForEach(DateBasis.allCases) { basis in
                                Text(basis.label).tag(basis)
                            }
                        }
                    }
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: "arrow.up.arrow.down")
                            .font(.system(size: 11))
                        Text(store.sortField.rawValue)
                            .font(.system(size: 11.5))
                    }
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .help("Sorting and grouping options")
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 14)
        .padding(.bottom, 10)
    }

    private var countSummary: String {
        let total = store.filteredSessions.count
        if total == 0 { return "0 sessions" }
        let sides = store.filteredSessions.filter(\.isSideSession).count
        let mains = total - sides
        if store.sidebarSelection == .main || store.scopeFilter == .main {
            return "\(mains) main"
        }
        if store.sidebarSelection == .side || store.scopeFilter == .side {
            return "\(sides) side"
        }
        if sides > 0 && mains > 0 {
            return "\(mains) main · \(sides) side"
        }
        return total == 1 ? "1 session" : "\(total) sessions"
    }

    private var sortDirectionLabel: String {
        switch store.sortField {
        case .lastActivity, .created:
            return store.sortAscending ? "Oldest First" : "Newest First"
        case .title:
            return store.sortAscending ? "A to Z" : "Z to A"
        case .messageCount:
            return store.sortAscending ? "Fewest First" : "Most First"
        }
    }

    private func rowView(for row: DisplayRow) -> some View {
        SessionRowCell(
            row: row,
            dateBasis: store.dateBasis,
            showProjectName: !isProjectSelected,
            showParentSubtitle: row.session.isSideSession && !row.isIndentedChild,
            showSourceCapsule: row.session.source != .app || store.hasMultipleBaseSources,
            onToggleExpand: {
                store.toggleParentExpanded(row.id)
            }
        )
        .tag(row.id)
    }

    private var isProjectSelected: Bool {
        if case .project = store.sidebarSelection { return true }
        return false
    }

    @ViewBuilder
    private func contextMenuItems(for ids: Set<String>) -> some View {
        let targets: [SessionRecord] = {
            if ids.isEmpty { return store.selectedSessions }
            return ids.compactMap { store.sessionByID($0) }
        }()

        if !targets.isEmpty {
            Button {
                store.exportSessions(targets, chooseDirectory: false)
            } label: {
                Label(
                    targets.count == 1 ? "Export to Default Folder" : "Export \(targets.count) Sessions to Default Folder",
                    systemImage: "square.and.arrow.up"
                )
            }

            Button {
                store.exportSessions(targets, chooseDirectory: true)
            } label: {
                Label("Export To…", systemImage: "folder.badge.plus")
            }

            if targets.count == 1, let single = targets.first {
                let kids = store.childSessions(for: single.id)
                if !kids.isEmpty {
                    Button {
                        store.exportSessions([single] + kids, chooseDirectory: false)
                    } label: {
                        Label("Export with \(kids.count) Side Session\(kids.count == 1 ? "" : "s")", systemImage: "arrow.branch")
                    }
                }

                Divider()

                if single.isSideSession, let pid = single.parentSessionId, store.sessionByID(pid) != nil {
                    Button {
                        store.jumpToSession(pid)
                    } label: {
                        Label("Go to Parent Session", systemImage: "arrow.up.left")
                    }
                }

                Button {
                    store.copyTitle(single)
                } label: {
                    Label("Copy Display Name", systemImage: "doc.on.doc")
                }

                Button {
                    store.revealSourceFile(single)
                } label: {
                    Label("Reveal Source JSONL in Finder", systemImage: "finder")
                }
            }
        }
    }
}

private struct SessionRowCell: View {
    let row: DisplayRow
    let dateBasis: DateBasis
    let showProjectName: Bool
    let showParentSubtitle: Bool
    let showSourceCapsule: Bool
    let onToggleExpand: () -> Void

    private var session: SessionRecord { row.session }

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            if row.isIndentedChild {
                Image(systemName: "arrow.turn.down.right")
                    .font(.system(size: 10.5, weight: .medium))
                    .foregroundStyle(.tertiary)
                    .padding(.leading, 12)
                    .padding(.top, 3)
            } else {
                sessionLeadingMarker
                    .padding(.top, 3)
            }

            VStack(alignment: .leading, spacing: 3) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(session.formattedDisplayTitle(dateBasis: dateBasis))
                        .font(.system(size: 13, weight: row.isIndentedChild ? .regular : .medium))
                        .foregroundStyle(session.isArchived ? .secondary : .primary)
                        .lineLimit(2)

                    Spacer(minLength: 4)

                    if session.isStarred {
                        Image(systemName: "star.fill")
                            .font(.system(size: 10))
                            .foregroundStyle(.orange)
                    }
                }

                HStack(spacing: 6) {
                    if showParentSubtitle, let parent = session.parentTitle {
                        HStack(spacing: 3) {
                            Image(systemName: "arrow.turn.up.left")
                                .font(.system(size: 9))
                            Text(parent)
                                .lineLimit(1)
                                .truncationMode(.tail)
                        }
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                    } else if showProjectName {
                        Text(session.projectName)
                            .font(.system(size: 11))
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .truncationMode(.tail)
                    }

                    if session.isSideSession {
                        Text(session.sessionKind.label)
                            .font(.system(size: 10, weight: .medium))
                            .foregroundStyle(.primary.opacity(0.8))
                            .padding(.horizontal, 5)
                            .padding(.vertical, 1)
                            .background(Color.primary.opacity(0.10), in: Capsule())
                    }

                    if showSourceCapsule {
                        HStack(spacing: 3) {
                            Image(systemName: session.source.iconName)
                                .font(.system(size: 8.5))
                            Text(session.source.label)
                        }
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(.primary.opacity(0.8))
                        .padding(.horizontal, 5)
                        .padding(.vertical, 1)
                        .background(Color.primary.opacity(0.10), in: Capsule())
                    }

                    if session.isArchived {
                        Text("Archived")
                            .font(.system(size: 10))
                            .foregroundStyle(.tertiary)
                    }

                    Spacer(minLength: 4)

                    Text("\(session.messageCount) msgs")
                        .font(.system(size: 11))
                        .foregroundStyle(.tertiary)
                        .monospacedDigit()

                    if row.childCount > 0 {
                        Button(action: onToggleExpand) {
                            HStack(spacing: 2) {
                                Image(systemName: row.isExpanded ? "chevron.down" : "chevron.right")
                                    .font(.system(size: 9, weight: .semibold))
                                Text("\(row.childCount)")
                                    .font(.system(size: 10.5, weight: .medium))
                                    .monospacedDigit()
                            }
                            .foregroundStyle(.secondary)
                            .padding(.horizontal, 5)
                            .padding(.vertical, 1.5)
                            .background(Color.primary.opacity(0.06), in: Capsule())
                        }
                        .buttonStyle(.plain)
                        .help(row.isExpanded ? "Hide linked side sessions" : "Show \(row.childCount) linked side session(s)")
                    }
                }
            }
        }
        .padding(.vertical, 5)
    }

    @ViewBuilder
    private var sessionLeadingMarker: some View {
        if session.isSideSession {
            Image(systemName: "arrow.branch")
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(Color(nsColor: .systemIndigo).opacity(0.85))
                .frame(width: 14, alignment: .center)
        } else {
            Circle()
                .strokeBorder(Color.accentColor.opacity(session.isArchived ? 0.35 : 0.75), lineWidth: 1.5)
                .frame(width: 10, height: 10)
                .frame(width: 14, height: 14, alignment: .center)
        }
    }
}
