import SwiftUI

struct DetailView: View {
    @Environment(\.openSettings) private var openSettings
    @Bindable var store: AppStore

    var body: some View {
        VStack(spacing: 0) {
            Group {
                if store.selectedSessionIDs.isEmpty {
                    emptySelectionView
                } else if let session = store.primarySelectedSession {
                    singleSessionView(session)
                } else {
                    multiSelectionView(store.selectedSessions)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            if let banner = store.exportBanner {
                exportBannerView(banner)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }

            Divider()

            exportBar
        }
        .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
        .clipped()
        .background(Color(nsColor: .windowBackgroundColor))
        .animation(.easeOut(duration: 0.18), value: store.exportBanner)
    }

    private var emptySelectionView: some View {
        VStack(spacing: 10) {
            Image(systemName: "doc.text")
                .font(.system(size: 32, weight: .light))
                .foregroundStyle(.quaternary)
            Text("Select a Conversation")
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(.secondary)
            Text("Use ↑ and ↓ to browse sessions, or ⌘-click to export multiple at once.")
                .font(.system(size: 12.5))
                .foregroundStyle(.tertiary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 320)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func singleSessionView(_ session: SessionRecord) -> some View {
        let linkedChildren = store.childSessions(for: session.id)

        return VStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .top, spacing: 10) {
                    Text(session.formattedDisplayTitle(dateBasis: store.dateBasis))
                        .font(.system(size: 18, weight: .semibold))
                        .textSelection(.enabled)
                        .lineLimit(2)

                    Spacer(minLength: 8)

                    Toggle("Tool Details", isOn: $store.previewDetailed)
                        .toggleStyle(.checkbox)
                        .controlSize(.small)
                        .help("Show tool calls, tool results, and system events in preview")
                }

                HStack(spacing: 12) {
                    Label(session.projectName, systemImage: session.isScratch ? "square.dashed" : "folder")
                        .help(session.projectPath)

                    Label(
                        session.sessionKind.fullLabel,
                        systemImage: session.isSideSession ? "arrow.branch" : "bubble.left.and.bubble.right"
                    )
                    .foregroundStyle(session.isSideSession ? Color(nsColor: .systemIndigo) : .secondary)

                    Text(DateFormatters.mediumDateTime.string(from: session.date(for: store.dateBasis)))

                    Text("\(session.messageCount) msgs · \(session.formattedFileSize)")
                        .monospacedDigit()

                    Spacer()
                }
                .font(.system(size: 11.5))
                .foregroundStyle(.secondary)

                if session.isSideSession, let pid = session.parentSessionId, let pTitle = session.parentTitle {
                    HStack(spacing: 6) {
                        Image(systemName: "arrow.turn.up.left")
                            .font(.system(size: 10.5))
                            .foregroundStyle(.secondary)
                        Text("Branched from:")
                            .font(.system(size: 11.5))
                            .foregroundStyle(.secondary)
                        Button(pTitle) {
                            store.jumpToSession(pid)
                        }
                        .buttonStyle(.link)
                        .font(.system(size: 11.5, weight: .medium))
                        .lineLimit(1)
                    }
                    .padding(.top, 2)
                } else if !linkedChildren.isEmpty {
                    HStack(spacing: 8) {
                        Image(systemName: "arrow.branch")
                            .font(.system(size: 10.5))
                            .foregroundStyle(Color(nsColor: .systemIndigo))

                        Menu {
                            ForEach(linkedChildren) { child in
                                Button(child.formattedDisplayTitle(dateBasis: store.dateBasis)) {
                                    store.jumpToSession(child.id)
                                }
                            }
                            Divider()
                            Button("Export Main + \(linkedChildren.count) Side Session\(linkedChildren.count == 1 ? "" : "s")") {
                                store.exportSessions([session] + linkedChildren, chooseDirectory: false)
                            }
                        } label: {
                            Text("\(linkedChildren.count) linked side session\(linkedChildren.count == 1 ? "" : "s")")
                                .font(.system(size: 11.5, weight: .medium))
                        }
                        .menuStyle(.borderlessButton)
                        .fixedSize()
                    }
                    .padding(.top, 2)
                }
            }
            .padding(.horizontal, 24)
            .padding(.vertical, 16)

            Divider()

            if store.isLoadingPreview {
                VStack(spacing: 8) {
                    ProgressView()
                        .controlSize(.small)
                    Text("Loading transcript…")
                        .font(.system(size: 12.5))
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if let err = store.previewError {
                ContentUnavailableView {
                    Label("Preview Unavailable", systemImage: "exclamationmark.triangle")
                } description: {
                    Text(err)
                }
            } else if store.previewMessages.isEmpty {
                ContentUnavailableView {
                    Label("No Messages", systemImage: "text.bubble")
                } description: {
                    Text("This session transcript does not contain displayable conversation messages.")
                }
            } else {
                Color.clear
                    .overlay {
                        List(store.previewMessages) { msg in
                            MessageBlockView(message: msg)
                                .frame(maxWidth: 820, alignment: .leading)
                                .frame(maxWidth: .infinity, alignment: .center)
                                .listRowSeparator(.hidden)
                                .listRowBackground(Color.clear)
                                .listRowInsets(EdgeInsets(top: 6, leading: 24, bottom: 6, trailing: 24))
                        }
                        .listStyle(.plain)
                        .scrollContentBackground(.hidden)
                        .id("\(session.id)-\(store.previewDetailed)")
                    }
                    .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
                    .clipped()
            }
        }
        .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
    }

    private func multiSelectionView(_ sessions: [SessionRecord]) -> some View {
        let sideCount = sessions.filter(\.isSideSession).count
        let mainCount = sessions.count - sideCount
        let totalMsgs = sessions.reduce(0) { $0 + $1.messageCount }

        return Color.clear
            .overlay {
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("\(sessions.count) Sessions Selected")
                                .font(.system(size: 20, weight: .semibold))
                            Text("\(mainCount) main · \(sideCount) side · \(totalMsgs) total messages")
                                .font(.system(size: 12.5))
                                .foregroundStyle(.secondary)
                                .monospacedDigit()
                        }

                        VStack(alignment: .leading, spacing: 8) {
                            Text("Files to Export (.\(store.exportFormat.fileExtension))")
                                .font(.system(size: 11.5, weight: .semibold))
                                .foregroundStyle(.secondary)

                            VStack(alignment: .leading, spacing: 0) {
                                ForEach(Array(sessions.prefix(30).enumerated()), id: \.element.id) { idx, s in
                                    HStack(spacing: 8) {
                                        Image(systemName: s.isSideSession ? "arrow.branch" : "doc.text")
                                            .font(.system(size: 11))
                                            .foregroundStyle(s.isSideSession ? Color(nsColor: .systemIndigo) : .secondary)
                                            .frame(width: 14)

                                        Text("\(s.formattedDisplayTitle(dateBasis: store.dateBasis)).\(store.exportFormat.fileExtension)")
                                            .font(.system(size: 12.5))
                                            .lineLimit(1)
                                            .truncationMode(.middle)

                                        Spacer()

                                        Text(s.projectName)
                                            .font(.system(size: 11))
                                            .foregroundStyle(.tertiary)
                                            .lineLimit(1)
                                    }
                                    .padding(.horizontal, 12)
                                    .padding(.vertical, 7)

                                    if idx < min(sessions.count, 30) - 1 {
                                        Divider().padding(.leading, 34)
                                    }
                                }

                                if sessions.count > 30 {
                                    Divider()
                                    Text("and \(sessions.count - 30) more…")
                                        .font(.system(size: 11.5))
                                        .foregroundStyle(.secondary)
                                        .padding(.horizontal, 12)
                                        .padding(.vertical, 8)
                                }
                            }
                            .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 8))
                            .overlay(
                                RoundedRectangle(cornerRadius: 8)
                                    .strokeBorder(Color.primary.opacity(0.08), lineWidth: 1)
                            )
                        }

                        Toggle("Organize exports into Project subfolders", isOn: $store.organizeByProject)
                            .toggleStyle(.checkbox)
                            .font(.system(size: 12.5))
                    }
                    .padding(28)
                    .frame(maxWidth: 680, alignment: .leading)
                    .frame(maxWidth: .infinity, alignment: .center)
                }
            }
            .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
            .clipped()
    }

    private var exportBar: some View {
        HStack(spacing: 9) {
            Menu {
                Button {
                    store.chooseDefaultExportDirectory()
                } label: {
                    Label("Change Default Export Folder…", systemImage: "folder.badge.gearshape")
                }

                Button {
                    store.revealDefaultExportDirectory()
                } label: {
                    Label("Reveal Folder in Finder", systemImage: "finder")
                }

                Divider()

                Toggle("Organize exports into Project subfolders", isOn: $store.organizeByProject)

                Divider()

                Button {
                    openSettings()
                } label: {
                    Label("Settings…", systemImage: "gearshape")
                }
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: "folder")
                        .font(.system(size: 11.5))
                        .foregroundStyle(.secondary)
                    Text(shortExportFolderLabel)
                        .font(.system(size: 12))
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .frame(maxWidth: 135, alignment: .leading)
                }
            }
            .menuStyle(.borderlessButton)
            .help("Default export directory: \(store.defaultExportDir)")

            Divider()
                .frame(height: 16)

            Picker("Format", selection: $store.exportFormat) {
                ForEach(ExportFormat.allCases) { fmt in
                    Text(fmt.label).tag(fmt)
                }
            }
            .labelsHidden()
            .controlSize(.small)
            .frame(width: 88)

            Toggle("Detailed", isOn: $store.detailedExport)
                .toggleStyle(.checkbox)
                .controlSize(.small)
                .fixedSize()
                .help("Include tool calls, tool results, and system events in exported file")

            Toggle("Map", isOn: $store.includeStructureMap)
                .toggleStyle(.checkbox)
                .controlSize(.small)
                .fixedSize()
                .help("Export a companion structure map alongside the transcript")

            Spacer()

            Button("Export To…") {
                store.exportSelected(chooseDirectory: true)
            }
            .controlSize(.regular)
            .fixedSize()
            .disabled(store.selectedSessionIDs.isEmpty || store.isExporting)

            Button {
                store.exportSelected(chooseDirectory: false)
            } label: {
                HStack(spacing: 5) {
                    if store.isExporting {
                        ProgressView()
                            .controlSize(.mini)
                    } else {
                        Image(systemName: "square.and.arrow.up")
                            .font(.system(size: 11.5))
                    }
                    Text(exportButtonTitle)
                }
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.regular)
            .fixedSize()
            .disabled(store.selectedSessionIDs.isEmpty || store.isExporting)
            .keyboardShortcut("e", modifiers: .command)
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 10)
        .background(Color(nsColor: .controlBackgroundColor).opacity(0.6))
    }

    private var exportButtonTitle: String {
        let n = store.selectedSessionIDs.count
        if n > 1 { return "Export \(n)" }
        return "Export"
    }

    private var shortExportFolderLabel: String {
        let path = store.defaultExportDir
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        if path.hasPrefix(home) {
            return "~" + path.dropFirst(home.count)
        }
        return URL(fileURLWithPath: path).lastPathComponent
    }

    private func exportBannerView(_ banner: ExportBanner) -> some View {
        HStack(spacing: 10) {
            Image(systemName: banner.isError ? "exclamationmark.circle.fill" : "checkmark.circle.fill")
                .foregroundStyle(banner.isError ? Color.red : Color.green)
                .font(.system(size: 13))

            Text(banner.message)
                .font(.system(size: 12))
                .lineLimit(1)
                .truncationMode(.middle)

            Spacer()

            if banner.revealURL != nil {
                Button("Reveal in Finder") {
                    store.revealBannerTarget()
                }
                .buttonStyle(.link)
                .font(.system(size: 12, weight: .medium))
            }

            Button {
                store.dismissBanner()
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(.secondary)
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .background(
            banner.isError
                ? Color.red.opacity(0.08)
                : Color.accentColor.opacity(0.08)
        )
    }
}

private struct MessageBlockView: View {
    let message: ConversationMessage

    private var isUser: Bool { message.role == "user" }
    private var isAssistant: Bool { message.role == "assistant" }
    private var isToolOrSystem: Bool { !isUser && !isAssistant }

    private var roleTitle: String {
        switch message.role {
        case "user": return "User"
        case "assistant": return "Codex"
        case "tool_use": return "Tool Use"
        case "tool_result": return "Tool Result"
        case "system": return "System"
        default: return message.role.capitalized
        }
    }

    private var accentColor: Color {
        switch message.role {
        case "user": return .accentColor
        case "assistant": return .secondary
        default: return Color(nsColor: .tertiaryLabelColor)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Text(roleTitle.uppercased())
                    .font(.system(size: 10.5, weight: .semibold))
                    .tracking(0.5)
                    .foregroundStyle(isUser ? Color.accentColor : .secondary)

                if let time = DateFormatters.formatMessageTimestamp(message.timestamp) {
                    Text(time)
                        .font(.system(size: 10.5))
                        .foregroundStyle(.tertiary)
                        .monospacedDigit()
                }
            }

            Text(message.content)
                .font(isToolOrSystem ? .system(size: 12, design: .monospaced) : .system(size: 13.5))
                .lineSpacing(3.5)
                .foregroundStyle(isToolOrSystem ? .secondary : .primary)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.vertical, 12)
        .padding(.horizontal, 16)
        .background(
            isUser
                ? Color.accentColor.opacity(0.055)
                : (isToolOrSystem ? Color.primary.opacity(0.03) : Color(nsColor: .controlBackgroundColor)),
            in: RoundedRectangle(cornerRadius: 8)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 8)
                .strokeBorder(accentColor.opacity(isUser ? 0.16 : 0.08), lineWidth: 1)
        )
    }
}
