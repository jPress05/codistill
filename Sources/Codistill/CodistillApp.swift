import AppKit
import SwiftUI

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }
}

@main
struct CodistillApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @State private var store = AppStore()

    var body: some Scene {
        WindowGroup("Codistill") {
            MainContentView(store: store)
                .frame(minWidth: 920, maxWidth: .infinity, minHeight: 560, maxHeight: .infinity)
                .task {
                    await store.loadSessions()
                }
        }
        .defaultSize(width: 1180, height: 740)
        .windowStyle(.hiddenTitleBar)
        .commands {
            CommandGroup(replacing: .newItem) {}

            CommandGroup(after: .saveItem) {
                Button("Export Selected") {
                    store.exportSelected(chooseDirectory: false)
                }
                .keyboardShortcut("e", modifiers: .command)
                .disabled(store.selectedSessionIDs.isEmpty || store.isExporting)

                Button("Export Selected To…") {
                    store.exportSelected(chooseDirectory: true)
                }
                .keyboardShortcut("e", modifiers: [.command, .shift])
                .disabled(store.selectedSessionIDs.isEmpty || store.isExporting)

                Divider()

                Button("Choose Default Export Folder…") {
                    store.chooseDefaultExportDirectory()
                }

                Button("Reveal Default Export Folder") {
                    store.revealDefaultExportDirectory()
                }
            }

            CommandMenu("Sessions") {
                Button("Find Sessions…") {
                    store.focusSearch()
                }
                .keyboardShortcut("f", modifiers: .command)

                Button("Refresh Sessions") {
                    Task { await store.loadSessions() }
                }
                .keyboardShortcut("r", modifiers: .command)

                Divider()

                Button("Expand / Collapse Side Sessions") {
                    store.expandOrCollapseSelectedParent()
                }
                .keyboardShortcut("/", modifiers: .command)

                Divider()

                Toggle("Group by Date", isOn: $store.groupByDate)
                Toggle("Nest Side Sessions under Parent", isOn: $store.nestSideSessions)
                Toggle("Show Archived", isOn: $store.showArchived)

                Divider()

                Toggle("Codex App", isOn: $store.showAppSource)
                Toggle("Codex CLI", isOn: $store.showCLISource)
                Toggle("Codex IDE", isOn: $store.showIDESource)
                if store.otherSourceCount > 0 {
                    Toggle("Other Codex", isOn: $store.showOtherSource)
                }
            }
        }

        Settings {
            SettingsView(store: store)
        }
    }
}

struct MainContentView: View {
    @Bindable var store: AppStore
    @State private var columnVisibility: NavigationSplitViewVisibility = .all

    var body: some View {
        NavigationSplitView(columnVisibility: $columnVisibility) {
            SidebarView(store: store)
        } content: {
            SessionListView(store: store)
        } detail: {
            DetailView(store: store)
        }
        .navigationSplitViewStyle(.balanced)
        .background(WindowChromeConfigurator())
    }
}

private struct WindowChromeConfigurator: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        DispatchQueue.main.async {
            Self.configure(view.window)
        }
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        DispatchQueue.main.async {
            Self.configure(nsView.window)
        }
    }

    private static func configure(_ window: NSWindow?) {
        guard let window else { return }
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.titlebarSeparatorStyle = .none
        if window.toolbar != nil {
            window.toolbar = nil
        }
    }
}
