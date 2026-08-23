import os
import sys
import json
import sqlite3
import datetime
import subprocess
import re
import shutil
from flask import Flask, jsonify, request, render_template_string, Response

APP_DIR = os.path.expanduser("~/.gemini/antigravity-cli")
BRAIN_DIR = os.path.join(APP_DIR, "brain")
DB_PATH = os.path.join(APP_DIR, "conversations.db")

app = Flask(__name__)

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                custom_name TEXT,
                tags TEXT,
                first_prompt TEXT,
                last_prompt TEXT,
                created_at TEXT,
                updated_at TEXT,
                message_count INTEGER DEFAULT 0,
                is_starred INTEGER DEFAULT 0,
                notes TEXT DEFAULT ''
            )
        """)
        # Add is_starred column if missing in older schema
        try:
            conn.execute("ALTER TABLE conversations ADD COLUMN is_starred INTEGER DEFAULT 0")
        except Exception:
            pass
        conn.commit()

def clean_user_prompt(text):
    if not text:
        return ""
    text = re.sub(r'<CONTEXT_SUMMARY>.*?</CONTEXT_SUMMARY>', '', text, flags=re.DOTALL)
    match = re.search(r'<USER_REQUEST>(.*?)</USER_REQUEST>', text, flags=re.DOTALL)
    if match:
        text = match.group(1)
    text = re.sub(r'<[^>]+>', '', text)
    return text.strip()

def sync_brain_with_db():
    if not os.path.exists(BRAIN_DIR):
        os.makedirs(BRAIN_DIR, exist_ok=True)
        return
    
    with get_db() as conn:
        existing_rows = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM conversations").fetchall()}
        
        for cid in os.listdir(BRAIN_DIR):
            cp = os.path.join(BRAIN_DIR, cid)
            if not os.path.isdir(cp):
                continue
            
            transcript_path = os.path.join(cp, ".system_generated/logs/transcript.jsonl")
            first_prompt = ""
            last_prompt = ""
            created_at = ""
            updated_at = ""
            msg_count = 0
            
            if os.path.exists(transcript_path):
                try:
                    with open(transcript_path, "r", encoding="utf-8", errors="ignore") as f:
                        for line in f:
                            if not line.strip():
                                continue
                            try:
                                entry = json.loads(line)
                                msg_count += 1
                                ts = entry.get("created_at", "")
                                if not created_at and ts:
                                    created_at = ts
                                if ts:
                                    updated_at = ts
                                
                                stype = entry.get("type", "")
                                if stype == "USER_INPUT":
                                    raw_content = entry.get("content", "")
                                    cleaned = clean_user_prompt(raw_content)
                                    if cleaned:
                                        if not first_prompt:
                                            first_prompt = cleaned[:300]
                                        last_prompt = cleaned[:300]
                            except Exception:
                                pass
                except Exception:
                    pass
            
            mtime_dt = datetime.datetime.fromtimestamp(os.path.getmtime(cp))
            if not created_at:
                created_at = mtime_dt.isoformat()
            if not updated_at:
                updated_at = mtime_dt.isoformat()
            if not first_prompt:
                first_prompt = "New conversation session"
            
            default_name = ""
            if first_prompt and first_prompt != "New conversation session":
                first_line = first_prompt.split("\n")[0].strip()
                default_name = first_line[:55]
                if len(first_line) > 55:
                    default_name += "..."
            else:
                default_name = f"Session {cid[:8]}"
            
            if cid in existing_rows:
                conn.execute("""
                    UPDATE conversations 
                    SET first_prompt = ?, last_prompt = ?, updated_at = ?, message_count = ?
                    WHERE id = ?
                """, (first_prompt, last_prompt, updated_at, msg_count, cid))
            else:
                tags = []
                lp_lower = (first_prompt + " " + last_prompt).lower()
                if "kernel" in lp_lower or "fedora" in lp_lower or "disk" in lp_lower or "os" in lp_lower:
                    tags.append("System")
                if "wifi" in lp_lower or "hunter" in lp_lower or "evil" in lp_lower or "security" in lp_lower:
                    tags.append("Security")
                if "audio" in lp_lower or "story" in lp_lower or "hinglish" in lp_lower or "media" in lp_lower:
                    tags.append("AI-Media")
                if "code" in lp_lower or "git" in lp_lower or "project" in lp_lower or "web" in lp_lower or "python" in lp_lower:
                    tags.append("Dev")
                tag_str = ", ".join(tags) if tags else "General"
                
                conn.execute("""
                    INSERT INTO conversations (id, custom_name, tags, first_prompt, last_prompt, created_at, updated_at, message_count, is_starred, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """, (cid, default_name, tag_str, first_prompt, last_prompt, created_at, updated_at, msg_count, ""))
        
        conn.commit()

@app.route("/api/conversations")
def list_conversations():
    sync_brain_with_db()
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM conversations ORDER BY is_starred DESC, updated_at DESC").fetchall()
        return jsonify([dict(r) for r in rows])

@app.route("/api/conversations/<cid>/update", methods=["POST"])
def update_conversation(cid):
    data = request.json or {}
    custom_name = data.get("custom_name")
    tags = data.get("tags")
    notes = data.get("notes")
    is_starred = data.get("is_starred")
    
    with get_db() as conn:
        if custom_name is not None:
            conn.execute("UPDATE conversations SET custom_name = ? WHERE id = ?", (custom_name.strip(), cid))
        if tags is not None:
            conn.execute("UPDATE conversations SET tags = ? WHERE id = ?", (tags.strip(), cid))
        if notes is not None:
            conn.execute("UPDATE conversations SET notes = ? WHERE id = ?", (notes.strip(), cid))
        if is_starred is not None:
            conn.execute("UPDATE conversations SET is_starred = ? WHERE id = ?", (1 if is_starred else 0, cid))
        conn.commit()
    return jsonify({"success": True})

@app.route("/api/conversations/<cid>/transcript")
def get_transcript(cid):
    transcript_path = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript.jsonl")
    transcript_full_path = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript_full.jsonl")
    
    target_file = transcript_full_path if os.path.exists(transcript_full_path) else transcript_path
    if not os.path.exists(target_file):
        return jsonify({"error": "Transcript file not found", "messages": []})
    
    messages = []
    try:
        with open(target_file, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                    stype = entry.get("type", "")
                    content = entry.get("content", "")
                    ts = entry.get("created_at", "")
                    
                    if stype == "USER_INPUT":
                        cleaned = clean_user_prompt(content)
                        messages.append({
                            "role": "user",
                            "type": "USER_INPUT",
                            "content": cleaned if cleaned else content,
                            "timestamp": ts
                        })
                    elif stype == "PLANNER_RESPONSE":
                        thinking = entry.get("thinking", "")
                        tool_calls = entry.get("tool_calls", [])
                        messages.append({
                            "role": "agent",
                            "type": "PLANNER_RESPONSE",
                            "content": content,
                            "thinking": thinking,
                            "tool_calls": tool_calls,
                            "timestamp": ts
                        })
                except Exception:
                    pass
    except Exception as e:
        return jsonify({"error": str(e), "messages": []})
    
    return jsonify({"cid": cid, "messages": messages})

@app.route("/api/conversations/<cid>/export/markdown")
def export_markdown(cid):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
        name = row["custom_name"] if row else f"Session_{cid[:8]}"
    
    transcript_path = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript_full.jsonl")
    if not os.path.exists(transcript_path):
        transcript_path = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript.jsonl")
    
    md_lines = [
        f"# AGY Session Transcript: {name}",
        f"- **Session ID**: `{cid}`",
        f"- **Exported On**: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "\n---\n"
    ]
    
    if os.path.exists(transcript_path):
        with open(transcript_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if not line.strip(): continue
                try:
                    entry = json.loads(line)
                    stype = entry.get("type", "")
                    content = entry.get("content", "")
                    ts = entry.get("created_at", "")
                    
                    if stype == "USER_INPUT":
                        cleaned = clean_user_prompt(content)
                        md_lines.append(f"### 👤 User ({ts})\n\n{cleaned}\n\n---")
                    elif stype == "PLANNER_RESPONSE":
                        md_lines.append(f"### 🤖 Antigravity ({ts})\n\n{content}\n\n---")
                except:
                    pass
    
    md_content = "\n".join(md_lines)
    return Response(
        md_content,
        mimetype="text/markdown",
        headers={"Content-disposition": f"attachment; filename=agy_session_{cid[:8]}.md"}
    )

@app.route("/api/conversations/<cid>/launch", methods=["POST"])
def launch_terminal(cid):
    term_cmds = [
        ["kitty", "--title", f"AGY - {cid[:8]}", "agy", "--conversation", cid],
        ["alacritty", "-e", "agy", "--conversation", cid],
        ["wezterm", "start", "--", "agy", "--conversation", cid],
        ["ptyxis", "--new-window", "--", "agy", "--conversation", cid],
        ["gnome-terminal", "--", "agy", "--conversation", cid],
        ["x-terminal-emulator", "-e", f"agy --conversation {cid}"],
        ["xterm", "-e", f"agy --conversation {cid}"]
    ]
    
    launched = False
    used_term = ""
    for cmd in term_cmds:
        if shutil.which(cmd[0]):
            try:
                subprocess.Popen(cmd, start_new_session=True)
                launched = True
                used_term = cmd[0]
                break
            except Exception:
                pass
    
    return jsonify({
        "success": launched, 
        "terminal": used_term,
        "command": f"agy --conversation {cid}",
        "message": f"Launched in {used_term}!" if launched else f"Command ready: agy --conversation {cid}"
    })

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Antigravity Session Hub</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <style>
        @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;700&family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');
        body { font-family: 'Plus Jakarta Sans', sans-serif; background-color: #0b0f17; color: #e2e8f0; }
        code, pre { font-family: 'JetBrains Mono', monospace; }
        .custom-scroll::-webkit-scrollbar { width: 6px; height: 6px; }
        .custom-scroll::-webkit-scrollbar-track { background: #0f172a; }
        .custom-scroll::-webkit-scrollbar-thumb { background: #334155; border-radius: 4px; }
        .custom-scroll::-webkit-scrollbar-thumb:hover { background: #475569; }
        .glass-card { background: rgba(17, 24, 39, 0.85); backdrop-filter: blur(12px); border: 1px solid rgba(255, 255, 255, 0.08); }
        .glass-card:hover { border-color: rgba(99, 102, 241, 0.4); }
        .active-session { background: rgba(30, 41, 59, 0.95); border-color: #6366f1 !important; box-shadow: 0 0 20px rgba(99, 102, 241, 0.2); }
    </style>
</head>
<body class="h-screen flex flex-col overflow-hidden">
    <!-- Top Header -->
    <header class="h-16 border-b border-slate-800/80 bg-slate-950/80 backdrop-blur px-6 flex items-center justify-between shrink-0">
        <div class="flex items-center space-x-3">
            <div class="w-9 h-9 rounded-xl bg-gradient-to-tr from-indigo-600 via-indigo-500 to-purple-500 flex items-center justify-center shadow-lg shadow-indigo-500/20">
                <i class="fa-solid fa-atom text-white text-lg animate-spin-slow"></i>
            </div>
            <div>
                <h1 class="text-lg font-bold bg-gradient-to-r from-white via-slate-200 to-slate-400 bg-clip-text text-transparent">Antigravity Session Hub</h1>
                <p class="text-xs text-slate-400">Manage, Name, Search & Resume AGY Conversations</p>
            </div>
        </div>
        <div class="flex items-center space-x-3">
            <button onclick="loadSessions()" class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-300 transition flex items-center space-x-2 border border-slate-700">
                <i class="fa-solid fa-rotate text-indigo-400"></i>
                <span>Refresh</span>
            </button>
            <button onclick="copyNewSession()" class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition flex items-center space-x-2 shadow-lg shadow-indigo-600/30">
                <i class="fa-solid fa-plus"></i>
                <span>New Session</span>
            </button>
        </div>
    </header>

    <!-- Main Layout -->
    <div class="flex-1 flex overflow-hidden">
        <!-- Sidebar: Sessions List -->
        <aside class="w-96 border-r border-slate-800/80 bg-slate-950/40 flex flex-col shrink-0">
            <!-- Search & Filters -->
            <div class="p-4 border-b border-slate-800/80 space-y-3">
                <div class="relative">
                    <i class="fa-solid fa-magnifying-glass absolute left-3 top-3 text-slate-400 text-xs"></i>
                    <input type="text" id="searchInput" oninput="filterSessions()" placeholder="Search conversations, tags, prompts..." class="w-full pl-9 pr-4 py-2 bg-slate-900/90 border border-slate-700/80 rounded-xl text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-indigo-500 transition">
                </div>
                <!-- Tags Filter -->
                <div class="flex flex-wrap gap-1.5" id="tagFilters">
                    <button onclick="setTagFilter('ALL')" class="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-indigo-600/30 text-indigo-300 border border-indigo-500/30">All</button>
                    <button onclick="setTagFilter('STARRED')" class="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-slate-800 text-amber-400 hover:text-amber-300 flex items-center space-x-1"><i class="fa-solid fa-star text-[10px]"></i><span>Starred</span></button>
                    <button onclick="setTagFilter('System')" class="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-slate-800 text-slate-400 hover:text-slate-200">System</button>
                    <button onclick="setTagFilter('Security')" class="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-slate-800 text-slate-400 hover:text-slate-200">Security</button>
                    <button onclick="setTagFilter('Dev')" class="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-slate-800 text-slate-400 hover:text-slate-200">Dev</button>
                    <button onclick="setTagFilter('AI-Media')" class="px-2.5 py-1 rounded-md text-[11px] font-semibold bg-slate-800 text-slate-400 hover:text-slate-200">AI-Media</button>
                </div>
            </div>

            <!-- Sessions List Container -->
            <div class="flex-1 overflow-y-auto custom-scroll p-3 space-y-2.5" id="sessionsList">
                <div class="text-center py-12 text-slate-500 text-xs">
                    <i class="fa-solid fa-spinner fa-spin text-indigo-400 text-xl mb-2"></i>
                    <p>Loading AGY conversations...</p>
                </div>
            </div>
            
            <!-- Bottom Stats -->
            <div class="p-3 border-t border-slate-800/80 bg-slate-950/60 text-xs text-slate-400 flex justify-between items-center">
                <span id="sessionStats">0 Sessions</span>
                <span class="text-[10px] text-slate-500 font-mono">SQLite: conversations.db</span>
            </div>
        </aside>

        <!-- Main Panel: Session Details & Transcript -->
        <main class="flex-1 flex flex-col bg-slate-900/30 overflow-hidden" id="mainContent">
            <!-- Empty State -->
            <div id="emptyState" class="flex-1 flex flex-col items-center justify-center text-center p-8">
                <div class="w-16 h-16 rounded-2xl bg-indigo-950/50 border border-indigo-800/40 flex items-center justify-center mb-4 text-indigo-400 text-2xl">
                    <i class="fa-solid fa-comments"></i>
                </div>
                <h3 class="text-base font-semibold text-slate-300">Select a Conversation</h3>
                <p class="text-xs text-slate-500 max-w-sm mt-1">Click any conversation from the sidebar to view its full transcript history, rename it, export to Markdown, or resume it directly in your terminal.</p>
            </div>

            <!-- Active Conversation View -->
            <div id="activeView" class="hidden flex-1 flex flex-col overflow-hidden">
                <!-- Action Bar -->
                <div class="p-5 border-b border-slate-800/80 bg-slate-950/50 backdrop-blur flex items-center justify-between shrink-0">
                    <div class="space-y-1.5 flex-1 pr-6">
                        <div class="flex items-center space-x-3">
                            <button id="starBtn" onclick="toggleStar()" class="text-slate-500 hover:text-amber-400 text-base transition">
                                <i class="fa-regular fa-star" id="starIcon"></i>
                            </button>
                            <input type="text" id="activeNameInput" onchange="saveNameChange()" class="text-lg font-bold text-white bg-transparent border-b border-transparent hover:border-slate-700 focus:border-indigo-500 focus:bg-slate-900/60 px-2 py-0.5 rounded transition focus:outline-none w-full" placeholder="Enter conversation title...">
                            <span id="activeTagBadge" class="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-indigo-900/40 text-indigo-300 border border-indigo-700/40 shrink-0">General</span>
                        </div>
                        <div class="flex items-center space-x-4 text-xs text-slate-400 pl-7">
                            <span class="flex items-center space-x-1.5">
                                <i class="fa-solid fa-fingerprint text-slate-500"></i>
                                <span class="font-mono text-[11px]" id="activeCid">...</span>
                            </span>
                            <span class="flex items-center space-x-1.5">
                                <i class="fa-regular fa-clock text-slate-500"></i>
                                <span id="activeDate">...</span>
                            </span>
                            <span class="flex items-center space-x-1.5">
                                <i class="fa-solid fa-message text-slate-500"></i>
                                <span id="activeMsgs">0 messages</span>
                            </span>
                        </div>
                    </div>
                    <!-- Action Buttons -->
                    <div class="flex items-center space-x-2 shrink-0">
                        <a id="exportMdBtn" href="#" class="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300 transition flex items-center space-x-2 border border-slate-700" title="Export full transcript as Markdown document">
                            <i class="fa-solid fa-download text-indigo-400"></i>
                            <span>Export .md</span>
                        </a>
                        <button onclick="copyResumeCommand()" class="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300 transition flex items-center space-x-2 border border-slate-700" title="Copy agy command to clipboard">
                            <i class="fa-regular fa-copy text-indigo-400"></i>
                            <span>Copy</span>
                        </button>
                        <button onclick="launchActiveTerminal()" class="px-4 py-2 rounded-xl bg-gradient-to-r from-indigo-600 to-indigo-500 hover:from-indigo-500 hover:to-indigo-400 text-xs font-bold text-white transition flex items-center space-x-2 shadow-lg shadow-indigo-600/30">
                            <i class="fa-solid fa-terminal"></i>
                            <span>Resume in Kitty</span>
                        </button>
                    </div>
                </div>

                <!-- Chat History Timeline -->
                <div class="flex-1 overflow-y-auto custom-scroll p-6 space-y-6" id="transcriptTimeline">
                    <!-- Transcript Messages Injected Here -->
                </div>
            </div>
        </main>
    </div>

    <!-- Notification Toast -->
    <div id="toast" class="fixed bottom-6 right-6 px-4 py-2.5 rounded-xl bg-indigo-600 text-white text-xs font-semibold shadow-2xl transition-all duration-300 translate-y-20 opacity-0 flex items-center space-x-2 z-50">
        <i class="fa-solid fa-check-circle"></i>
        <span id="toastMsg">Notification</span>
    </div>

    <script>
        let allSessions = [];
        let activeSession = null;
        let currentTag = 'ALL';

        function showToast(msg) {
            const toast = document.getElementById('toast');
            document.getElementById('toastMsg').innerText = msg;
            toast.classList.remove('translate-y-20', 'opacity-0');
            setTimeout(() => {
                toast.classList.add('translate-y-20', 'opacity-0');
            }, 2500);
        }

        async function loadSessions() {
            try {
                const res = await fetch('/api/conversations');
                allSessions = await res.json();
                renderSessionsList();
                if (activeSession) {
                    const updated = allSessions.find(s => s.id === activeSession.id);
                    if (updated) selectSession(updated);
                }
            } catch (err) {
                console.error(err);
            }
        }

        function setTagFilter(tag) {
            currentTag = tag;
            const buttons = document.querySelectorAll('#tagFilters button');
            buttons.forEach(b => {
                const bText = b.innerText.trim().toUpperCase();
                if (bText.includes(tag.toUpperCase())) {
                    b.className = "px-2.5 py-1 rounded-md text-[11px] font-semibold bg-indigo-600/30 text-indigo-300 border border-indigo-500/30 flex items-center space-x-1";
                } else {
                    b.className = "px-2.5 py-1 rounded-md text-[11px] font-semibold bg-slate-800 text-slate-400 hover:text-slate-200 flex items-center space-x-1";
                }
            });
            renderSessionsList();
        }

        function filterSessions() {
            renderSessionsList();
        }

        function renderSessionsList() {
            const query = document.getElementById('searchInput').value.toLowerCase();
            const container = document.getElementById('sessionsList');
            
            const filtered = allSessions.filter(s => {
                const matchesQuery = (s.custom_name && s.custom_name.toLowerCase().includes(query)) ||
                                     (s.id && s.id.toLowerCase().includes(query)) ||
                                     (s.tags && s.tags.toLowerCase().includes(query)) ||
                                     (s.first_prompt && s.first_prompt.toLowerCase().includes(query));
                let matchesTag = true;
                if (currentTag === 'STARRED') {
                    matchesTag = s.is_starred === 1;
                } else if (currentTag !== 'ALL') {
                    matchesTag = (s.tags && s.tags.toLowerCase().includes(currentTag.toLowerCase()));
                }
                return matchesQuery && matchesTag;
            });

            document.getElementById('sessionStats').innerText = `${filtered.length} of ${allSessions.length} Sessions`;

            if (filtered.length === 0) {
                container.innerHTML = `<div class="text-center py-12 text-slate-500 text-xs">No conversations found.</div>`;
                return;
            }

            container.innerHTML = filtered.map(s => {
                const isActive = activeSession && activeSession.id === s.id;
                const dateStr = s.updated_at ? s.updated_at.split('T')[0] : 'N/A';
                const tagList = (s.tags || 'General').split(',').map(t => t.trim());
                const starIcon = s.is_starred ? '<i class="fa-solid fa-star text-amber-400 text-[10px] mr-1"></i>' : '';
                return `
                    <div onclick="selectSessionById('${s.id}')" class="glass-card p-3.5 rounded-xl cursor-pointer transition flex flex-col space-y-2 ${isActive ? 'active-session' : ''}">
                        <div class="flex items-start justify-between">
                            <h4 class="text-xs font-bold text-white line-clamp-1 flex items-center">${starIcon}${escapeHtml(s.custom_name || 'Untitled Session')}</h4>
                            <span class="text-[10px] text-slate-400 font-mono shrink-0 ml-2">${dateStr}</span>
                        </div>
                        <p class="text-[11px] text-slate-400 line-clamp-2 leading-relaxed">${escapeHtml(s.first_prompt || 'No prompt')}</p>
                        <div class="flex items-center justify-between pt-1 text-[10px] text-slate-500">
                            <div class="flex gap-1">
                                ${tagList.map(t => `<span class="px-1.5 py-0.5 rounded bg-slate-800 text-indigo-400 font-semibold text-[9px]">${t}</span>`).join('')}
                            </div>
                            <span class="font-mono">${s.message_count || 0} msgs</span>
                        </div>
                    </div>
                `;
            }).join('');
        }

        function selectSessionById(cid) {
            const s = allSessions.find(x => x.id === cid);
            if (s) selectSession(s);
        }

        async function selectSession(s) {
            activeSession = s;
            renderSessionsList();
            
            document.getElementById('emptyState').classList.add('hidden');
            document.getElementById('activeView').classList.remove('hidden');

            document.getElementById('activeNameInput').value = s.custom_name || '';
            document.getElementById('activeCid').innerText = s.id;
            document.getElementById('activeDate').innerText = s.updated_at ? s.updated_at.replace('T', ' ').slice(0, 16) : 'N/A';
            document.getElementById('activeMsgs').innerText = `${s.message_count || 0} messages`;
            document.getElementById('activeTagBadge').innerText = s.tags || 'General';
            document.getElementById('exportMdBtn').href = `/api/conversations/${s.id}/export/markdown`;

            const starIcon = document.getElementById('starIcon');
            if (s.is_starred) {
                starIcon.className = 'fa-solid fa-star text-amber-400';
            } else {
                starIcon.className = 'fa-regular fa-star text-slate-500';
            }

            const timeline = document.getElementById('transcriptTimeline');
            timeline.innerHTML = `
                <div class="text-center py-16 text-slate-500 text-xs">
                    <i class="fa-solid fa-spinner fa-spin text-indigo-400 text-2xl mb-3"></i>
                    <p>Loading full chat history for ${s.id.slice(0, 8)}...</p>
                </div>
            `;

            try {
                const res = await fetch(`/api/conversations/${s.id}/transcript`);
                const data = await res.json();
                renderTimeline(data.messages || []);
            } catch (err) {
                timeline.innerHTML = `<div class="text-red-400 text-xs text-center py-8">Failed to load transcript.</div>`;
            }
        }

        function renderTimeline(messages) {
            const timeline = document.getElementById('transcriptTimeline');
            if (!messages || messages.length === 0) {
                timeline.innerHTML = `<div class="text-slate-500 text-xs text-center py-12">No messages recorded in this conversation transcript.</div>`;
                return;
            }

            timeline.innerHTML = messages.map(m => {
                if (m.role === 'user') {
                    return `
                        <div class="flex space-x-3 items-start">
                            <div class="w-8 h-8 rounded-xl bg-indigo-600/30 border border-indigo-500/40 text-indigo-300 flex items-center justify-center shrink-0 text-xs font-bold">
                                <i class="fa-solid fa-user"></i>
                            </div>
                            <div class="flex-1 bg-slate-800/80 border border-slate-700/70 rounded-2xl p-4 text-xs text-slate-200 leading-relaxed shadow-md">
                                <div class="flex justify-between items-center mb-1 text-[10px] text-slate-400 font-semibold">
                                    <span>USER</span>
                                    <span class="font-mono">${m.timestamp ? m.timestamp.slice(11, 19) : ''}</span>
                                </div>
                                <div class="whitespace-pre-wrap">${escapeHtml(m.content)}</div>
                            </div>
                        </div>
                    `;
                } else if (m.role === 'agent') {
                    let thinkingHtml = '';
                    if (m.thinking) {
                        thinkingHtml = `
                            <details class="mb-3 bg-slate-950/60 border border-slate-800 rounded-xl p-3 text-[11px] text-slate-400">
                                <summary class="cursor-pointer font-semibold text-indigo-400 flex items-center space-x-2">
                                    <i class="fa-solid fa-brain"></i>
                                    <span>Thought Process / Reasoning</span>
                                </summary>
                                <div class="mt-2 pt-2 border-t border-slate-800/80 whitespace-pre-wrap font-mono text-[10px] text-slate-400 leading-relaxed max-h-60 overflow-y-auto custom-scroll">${escapeHtml(m.thinking)}</div>
                            </details>
                        `;
                    }

                    let toolCallsHtml = '';
                    if (m.tool_calls && m.tool_calls.length > 0) {
                        toolCallsHtml = `
                            <div class="mb-3 flex flex-wrap gap-2">
                                ${m.tool_calls.map(tc => `
                                    <span class="px-2.5 py-1 rounded-lg bg-indigo-950/60 border border-indigo-800/50 text-indigo-300 text-[10px] font-mono flex items-center space-x-1.5">
                                        <i class="fa-solid fa-gear text-[9px] text-indigo-400"></i>
                                        <span>${tc.function ? tc.function.name : 'tool_call'}</span>
                                    </span>
                                `).join('')}
                            </div>
                        `;
                    }

                    return `
                        <div class="flex space-x-3 items-start">
                            <div class="w-8 h-8 rounded-xl bg-purple-600/30 border border-purple-500/40 text-purple-300 flex items-center justify-center shrink-0 text-xs font-bold">
                                <i class="fa-solid fa-atom"></i>
                            </div>
                            <div class="flex-1 bg-slate-900/90 border border-slate-800 rounded-2xl p-4 text-xs text-slate-200 leading-relaxed shadow-lg">
                                <div class="flex justify-between items-center mb-2 text-[10px] text-slate-400 font-semibold">
                                    <span class="text-purple-300 font-bold">ANTIGRAVITY</span>
                                    <span class="font-mono">${m.timestamp ? m.timestamp.slice(11, 19) : ''}</span>
                                </div>
                                ${thinkingHtml}
                                ${toolCallsHtml}
                                <div class="whitespace-pre-wrap text-slate-100">${escapeHtml(m.content)}</div>
                            </div>
                        </div>
                    `;
                }
                return '';
            }).join('');
        }

        async function toggleStar() {
            if (!activeSession) return;
            const newStarred = activeSession.is_starred ? 0 : 1;
            try {
                await fetch(`/api/conversations/${activeSession.id}/update`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ is_starred: newStarred })
                });
                activeSession.is_starred = newStarred;
                const starIcon = document.getElementById('starIcon');
                if (newStarred) {
                    starIcon.className = 'fa-solid fa-star text-amber-400';
                    showToast("Conversation Starred ⭐");
                } else {
                    starIcon.className = 'fa-regular fa-star text-slate-500';
                    showToast("Star removed");
                }
                loadSessions();
            } catch (err) {
                console.error(err);
            }
        }

        async function saveNameChange() {
            if (!activeSession) return;
            const newName = document.getElementById('activeNameInput').value;
            try {
                await fetch(`/api/conversations/${activeSession.id}/update`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ custom_name: newName })
                });
                activeSession.custom_name = newName;
                showToast("Conversation renamed successfully!");
                renderSessionsList();
            } catch (err) {
                console.error(err);
            }
        }

        function copyResumeCommand() {
            if (!activeSession) return;
            const cmd = `agy --conversation ${activeSession.id}`;
            navigator.clipboard.writeText(cmd);
            showToast("Copied: " + cmd);
        }

        async function launchActiveTerminal() {
            if (!activeSession) return;
            try {
                const res = await fetch(`/api/conversations/${activeSession.id}/launch`, { method: 'POST' });
                const data = await res.json();
                showToast(data.message || "Launched terminal!");
            } catch (err) {
                copyResumeCommand();
            }
        }

        function copyNewSession() {
            navigator.clipboard.writeText("agy");
            showToast("Copied: agy");
        }

        function escapeHtml(str) {
            if (!str) return '';
            return str
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;")
                .replace(/"/g, "&quot;")
                .replace(/'/g, "&#039;");
        }

        loadSessions();
    </script>
</body>
</html>
"""

@app.route("/")
def index():
    return render_template_string(HTML_PAGE)

if __name__ == "__main__":
    init_db()
    sync_brain_with_db()
    port = int(os.environ.get("PORT", 8888))
    print(f"🚀 Antigravity Session Hub running on http://127.0.0.1:{port}")
    app.run(host="0.0.0.0", port=port, debug=False)
