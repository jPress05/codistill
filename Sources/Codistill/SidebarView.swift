import SwiftUI

struct SidebarView: View {
    @Bindable var store: AppStore

    var body: some View {
        List(selection: $store.sidebarSelection) {
            Section {
                SidebarRow(
                    title: "All Sessions",
                    icon: "tray.full",
                    tint: .accentColor,
                    count: store.allCount
                )
                .tag(SidebarSelection.all)

                SidebarRow(
                    title: "Main Sessions",
                    icon: "bubble.left.and.bubble.right",
                    tint: Color(nsColor: .systemTeal),
                    count: store.mainCount
                )
                .tag(SidebarSelection.main)

                SidebarRow(
                    title: "Side Sessions",
                    icon: "arrow.branch",
                    tint: Color(nsColor: .systemIndigo),
                    count: store.sideCount
                )
                .tag(SidebarSelection.side)

                if store.starredCount > 0 {
                    SidebarRow(
                        title: "Starred",
                        icon: "star.fill",
                        tint: Color(nsColor: .systemOrange),
                        count: store.starredCount
                    )
                    .tag(SidebarSelection.starred)
                }
            } header: {
                Text("Library")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(.secondary)
            }

            if !store.projects.isEmpty {
                Section {
                    ForEach(store.projects) { project in
                        SidebarRow(
                            title: project.name,
                            icon: project.isScratch ? "square.dashed" : "folder",
                            tint: project.isScratch ? .secondary : Color(nsColor: .systemBlue).opacity(0.85),
                            count: project.totalCount
                        )
                        .help(project.isScratch ? "Sessions created in temporary scratch workspaces" : project.path)
                        .tag(SidebarSelection.project(project.id))
                    }
                } header: {
                    Text("Projects")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.secondary)
                }
            }
        }
        .listStyle(.sidebar)
        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 0) {
                Divider()

                VStack(alignment: .leading, spacing: 6) {
                    Toggle(isOn: $store.showArchived) {
                        HStack(spacing: 6) {
                            Image(systemName: "archivebox")
                                .font(.system(size: 11.5))
                                .foregroundStyle(.secondary)
                                .frame(width: 15)
                            Text("Archived")
                                .font(.system(size: 12))
                            Spacer()
                            if store.archivedCount > 0 {
                                Text("\(store.archivedCount)")
                                    .font(.system(size: 11))
                                    .monospacedDigit()
                                    .foregroundStyle(.tertiary)
                            }
                        }
                    }
                    .toggleStyle(.checkbox)
                    .controlSize(.small)

                    Divider()
                        .padding(.vertical, 2)

                    Text("Sources")
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(.secondary)

                    sourceToggle(
                        title: SessionSource.app.label,
                        icon: SessionSource.app.iconName,
                        isOn: $store.showAppSource,
                        count: store.appSourceCount
                    )

                    sourceToggle(
                        title: SessionSource.cli.label,
                        icon: SessionSource.cli.iconName,
                        isOn: $store.showCLISource,
                        count: store.cliSourceCount
                    )

                    sourceToggle(
                        title: SessionSource.ide.label,
                        icon: SessionSource.ide.iconName,
                        isOn: $store.showIDESource,
                        count: store.ideSourceCount
                    )

                    if store.otherSourceCount > 0 {
                        sourceToggle(
                            title: "Other Codex",
                            icon: SessionSource.other.iconName,
                            isOn: $store.showOtherSource,
                            count: store.otherSourceCount
                        )
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
            }
        }
        .navigationSplitViewColumnWidth(min: 205, ideal: 235, max: 300)
    }

    private func sourceToggle(
        title: String,
        icon: String,
        isOn: Binding<Bool>,
        count: Int
    ) -> some View {
        Toggle(isOn: isOn) {
            HStack(spacing: 6) {
                Image(systemName: icon)
                    .font(.system(size: 11.5))
                    .foregroundStyle(.secondary)
                    .frame(width: 15)
                Text(title)
                    .font(.system(size: 12))
                Spacer()
                if count > 0 {
                    Text("\(count)")
                        .font(.system(size: 11))
                        .monospacedDigit()
                        .foregroundStyle(.tertiary)
                }
            }
        }
        .toggleStyle(.checkbox)
        .controlSize(.small)
    }
}

private struct SidebarRow: View {
    let title: String
    let icon: String
    let tint: Color
    let count: Int

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: icon)
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(tint)
                .frame(width: 18, alignment: .center)

            Text(title)
                .font(.system(size: 13))
                .lineLimit(1)
                .truncationMode(.middle)

            Spacer(minLength: 6)

            if count > 0 {
                Text("\(count)")
                    .font(.system(size: 11.5))
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 1)
    }
}
