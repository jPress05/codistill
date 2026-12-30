# Codistill

A native macOS SwiftUI app to extract, browse, search, preview, and export local OpenAI Codex Desktop App, Codex CLI, and Codex IDE conversation transcripts stored under `~/.codex/`. Runs 100% locally with zero external Python packages.

## Features

- **3-pane native macOS UI:** Browse by library category, project, or date with keyboard navigation and multi-select batch export.
- **Side session awareness:** Groups subagent and fork threads under their parent conversations with jump-to-parent and combined export support.
- **Flexible exports:** Export clean transcripts as **Markdown**, **HTML**, or **JSON**, with optional tool call and system event details.
- **Companion structure maps:** Optionally emit compact **Markdown** (`.map.md`) or **JSON** (`.map.json`) turn/line indexes beside each transcript or inside a `Maps/` subfolder.
- **Project subfolder organization:** Optionally sort both single and batch exports into per-project subfolders in your default export directory.
- **Fast search:** Filter by title/project instantly, or toggle full-text search across transcript JSONL files.
- **Per-source filtering:** Shows all local Codex sources (`Codex App`, `Codex CLI`, `Codex IDE`) by default with clean sidebar checkboxes and live counts.

## Requirements

- **macOS 14.0+ (Sonoma)**
- **Python 3** (pre-installed via Xcode Command Line Tools or Homebrew)
- Local session logs from OpenAI Codex Desktop App, Codex CLI, or Codex IDE under `~/.codex/`

## Install via Homebrew

```bash
brew tap jPress05/tap
brew install --cask codistill
```

Or install in one command:

```bash
brew install --cask jPress05/tap/codistill
```

> **First launch (Gatekeeper):** Releases are ad-hoc signed rather than Apple-notarized. If macOS blocks the app on first launch, run:
> ```bash
> xattr -dr com.apple.quarantine "/Applications/Codistill.app"
> ```

## Build from Source

```bash
git clone https://github.com/jPress05/codistill.git
cd codistill
./scripts/build_app.sh --install
```

To produce a universal (`arm64` + `x86_64`) release archive:

```bash
./scripts/build_app.sh --universal --zip
```

## Privacy

All discovery, search, preview, and export operations read local files on your Mac strictly read-only (`~/.codex/sessions/`, `~/.codex/archived_sessions/`, and optional `session_index.jsonl` and read-only `state_*.sqlite`) and never send data over the network.

## Acknowledgments

Built by porting the native macOS SwiftUI architecture and bridge pattern from [Claudistill](https://github.com/jPress05/claudistill) (MIT License), whose JSONL transcript parsing concepts were inspired by [ZeroSumQuant/claude-conversation-extractor](https://github.com/ZeroSumQuant/claude-conversation-extractor) (MIT License) by Dustin Kirby.

## License

MIT — see [LICENSE](LICENSE). This is an independent project and is not affiliated with OpenAI.
