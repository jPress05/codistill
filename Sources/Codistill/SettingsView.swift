import SwiftUI

struct SettingsView: View {
    @Bindable var store: AppStore

    var body: some View {
        Form {
            Section("Default Export Directory") {
                VStack(alignment: .leading, spacing: 8) {
                    Text(store.defaultExportDir)
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .lineLimit(2)

                    HStack(spacing: 8) {
                        Button("Choose Folder…") {
                            store.chooseDefaultExportDirectory()
                        }
                        Button("Reveal in Finder") {
                            store.revealDefaultExportDirectory()
                        }
                        Spacer()
                        Button("Reset to Default") {
                            store.resetDefaultExportDirectory()
                        }
                        .disabled(store.defaultExportDir == AppStore.factoryDefaultExportDir)
                    }
                }
                .padding(.vertical, 2)
            }

            Section("Export Defaults") {
                Picker("Default Format", selection: $store.exportFormat) {
                    ForEach(ExportFormat.allCases) { fmt in
                        Text(fmt.label).tag(fmt)
                    }
                }
                .pickerStyle(.segmented)

                Toggle("Include tool calls & system messages (Detailed)", isOn: $store.detailedExport)
                Toggle("Export companion structure map", isOn: $store.includeStructureMap)
                Picker("Map Format", selection: $store.structureMapFormat) {
                    ForEach(StructureMapFormat.allCases) { fmt in
                        Text(fmt.label).tag(fmt)
                    }
                }
                .disabled(!store.includeStructureMap)
                Picker("Map Location", selection: $store.structureMapLocation) {
                    ForEach(StructureMapLocation.allCases) { loc in
                        Text(loc.label).tag(loc)
                    }
                }
                .disabled(!store.includeStructureMap)
                Toggle("Organize exports into Project subfolders", isOn: $store.organizeByProject)
            }

            Section("Naming & Display") {
                Picker("Date in Name (DD_MM_YYYY)", selection: $store.dateBasis) {
                    ForEach(DateBasis.allCases) { basis in
                        Text(basis.label).tag(basis)
                    }
                }
                Toggle("Group sessions by Date headers", isOn: $store.groupByDate)
                Toggle("Nest Side Sessions under their Parent session", isOn: $store.nestSideSessions)
                Toggle("Show Archived sessions", isOn: $store.showArchived)
            }

            Section("Codex Sources") {
                Toggle("Codex App", isOn: $store.showAppSource)
                Toggle("Codex CLI", isOn: $store.showCLISource)
                Toggle("Codex IDE", isOn: $store.showIDESource)
                if store.otherSourceCount > 0 {
                    Toggle("Other Codex", isOn: $store.showOtherSource)
                }
            }

            Section("Python Runtime") {
                LabeledContent("Active Python") {
                    Text(store.resolvedPythonPath ?? "Not detected")
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(store.resolvedPythonPath == nil ? .red : .secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }

                TextField("Custom Python 3 path override (optional)", text: $store.customPythonPath)
                    .font(.system(size: 12, design: .monospaced))
            }
        }
        .formStyle(.grouped)
        .frame(width: 520, height: 610)
    }
}
