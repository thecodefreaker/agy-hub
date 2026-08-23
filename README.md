<div align="center">

# ⚛️ Antigravity Session Hub (`agy-hub`)

**The local session manager, full transcript viewer, and 1-click launcher for Google Antigravity CLI (`agy`).**

[![Python Version](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Antigravity CLI](https://img.shields.io/badge/Antigravity-CLI%20Compatible-indigo.svg)](https://antigravity.google)

</div>

---

## 🌟 Why `agy-hub`?

When using Google Antigravity CLI (`agy`), conversations are stored as raw UUID strings (e.g. `a9c79e62-644f-484e-baff-61bb3b377878`). As you work on dozens of projects, finding a specific conversation or recalling past decisions becomes challenging.

**`agy-hub`** transforms your raw session logs into an **interactive, searchable AI command center & notebook**:

* 🏷️ **Name & Tag Any Session**: Assign human-readable titles (e.g., *"Fedora Kernel Fix"*, *"Audiobook Creator Dev"*) and custom tags.
* 📜 **Full Chronological Chat History**: View complete formatted conversation transcripts, user prompts, agent responses, reasoning/thought blocks, and tool executions.
* 🚀 **1-Click Terminal Resume**: Launch your favorite terminal (`kitty`, `alacritty`, `wezterm`, `ptyxis`, `gnome-terminal`) loaded directly into the selected session.
* 📄 **1-Click Markdown Export**: Download any complete session transcript as a clean `.md` document.
* ⭐ **Pin & Star**: Keep critical project sessions pinned at the top.
* 🔍 **Instant Search & Filter**: Sub-5ms search across names, tags, IDs, and prompt text.
* ⚡ **Zero-Config Auto-Discovery**: Automatically indexes all past and new AGY conversations on startup into a local SQLite database (`conversations.db`).

---

## 📦 Installation

### Option 1: Install with `pipx` (Recommended)
```bash
pipx install git+https://github.com/thecodefreaker/agy-hub.git
```

### Option 2: Install from Source
```bash
git clone https://github.com/thecodefreaker/agy-hub.git
cd agy-hub
pip install .
```

---

## 🚀 Usage

Simply launch `agy-hub` from any terminal:

```bash
agy-hub
```

Your default browser will instantly open the dashboard at **`http://localhost:8888`**.

### Resuming in Terminal
* Click **"▶️ Resume in Kitty"** (or your default terminal) on any session card to open an active `agy --conversation <id>` interactive session.
* Or click **"Copy"** to copy the terminal command directly to your clipboard.

---

## 🏗️ Architecture

```text
~/.gemini/antigravity-cli/
├── brain/                         <-- Auto-discovered AGY transcripts (JSONL)
│   └── <uuid>/.system_generated/logs/transcript.jsonl
├── conversations.db               <-- Local SQLite DB (Titles, Tags, Stars, Notes)
└── hub/
    └── app.py                     <-- Lightweight Flask + Vanilla JS/Tailwind UI
```

---

## ⚙️ Configuration & Environment

| Environment Variable | Default | Description |
| :--- | :---: | :--- |
| `PORT` | `8888` | Port for the local web dashboard |

---

## 🤝 Contributing

Contributions, issues, and feature requests are welcome! Feel free to check the [issues page](https://github.com/thecodefreaker/agy-hub/issues).

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).
