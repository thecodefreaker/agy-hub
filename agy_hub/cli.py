#!/usr/bin/env python3
import os
import sys
import argparse
import json
import sqlite3
import datetime
import subprocess
import shutil
import webbrowser

try:
    from .app import (
        APP_DIR, BRAIN_DIR, DB_PATH, 
        get_db, init_db, sync_brain_with_db, 
        clean_user_prompt, app
    )
except (ImportError, ValueError):
    sys.path.insert(0, os.path.expanduser("~/.gemini/antigravity-cli/hub"))
    from app import (
        APP_DIR, BRAIN_DIR, DB_PATH, 
        get_db, init_db, sync_brain_with_db, 
        clean_user_prompt, app
    )

class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    RESET = '\033[0m'

def resolve_cid(identifier):
    sync_brain_with_db()
    with get_db() as conn:
        row = conn.execute("SELECT id FROM conversations WHERE id = ?", (identifier,)).fetchone()
        if row:
            return row["id"]
        rows = conn.execute("SELECT id, custom_name FROM conversations WHERE id LIKE ? OR custom_name LIKE ?", (f"{identifier}%", f"%{identifier}%")).fetchall()
        if len(rows) == 1:
            return rows[0]["id"]
        elif len(rows) > 1:
            print(f"{Colors.YELLOW}Multiple conversations match '{identifier}':{Colors.RESET}")
            for r in rows:
                print(f"  - {Colors.CYAN}{r['id'][:8]}{Colors.RESET} : {r['custom_name']}")
            sys.exit(1)
    return None

def cmd_list(args):
    sync_brain_with_db()
    query = "SELECT * FROM conversations WHERE 1=1"
    params = []

    if getattr(args, 'starred', False):
        query += " AND is_starred = 1"
    if getattr(args, 'tag', None):
        query += " AND tags LIKE ?"
        params.append(f"%{args.tag}%")
    if getattr(args, 'search', None):
        query += " AND (custom_name LIKE ? OR first_prompt LIKE ? OR id LIKE ?)"
        params.extend([f"%{args.search}%", f"%{args.search}%", f"%{args.search}%"])

    query += " ORDER BY is_starred DESC, updated_at DESC"
    if getattr(args, 'limit', None):
        query += f" LIMIT {int(args.limit)}"

    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()

    if not rows:
        print(f"{Colors.YELLOW}No conversations found.{Colors.RESET}")
        return

    print(f"\n{Colors.BOLD}{Colors.CYAN}⚛️  ANTIGRAVITY CONVERSATIONS ({len(rows)}){Colors.RESET}")
    print(f"{Colors.DIM}{'─'*95}{Colors.RESET}")
    print(f"{Colors.BOLD}{'ID':<10} {'STAR':<5} {'TAGS':<12} {'MSGS':<6} {'UPDATED':<12} {'TITLE / PROMPT'}{Colors.RESET}")
    print(f"{Colors.DIM}{'─'*95}{Colors.RESET}")

    for r in rows:
        cid_short = r["id"][:8]
        star = f"{Colors.YELLOW}★{Colors.RESET}" if r["is_starred"] else " "
        tags = (r["tags"] or "General")[:11]
        msgs = str(r["message_count"])
        date = (r["updated_at"] or "")[:10]
        title = r["custom_name"] or r["first_prompt"] or "Untitled"
        if len(title) > 46:
            title = title[:43] + "..."
        
        print(f"{Colors.CYAN}{cid_short:<10}{Colors.RESET} {star:<5} {Colors.BLUE}{tags:<12}{Colors.RESET} {msgs:<6} {date:<12} {Colors.BOLD}{title}{Colors.RESET}")
    print(f"{Colors.DIM}{'─'*95}{Colors.RESET}\n")

def cmd_show(args):
    cid = resolve_cid(args.id)
    if not cid:
        print(f"{Colors.RED}Conversation '{args.id}' not found.{Colors.RESET}")
        return

    with get_db() as conn:
        meta = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()

    print(f"\n{Colors.BOLD}{Colors.HEADER}=== CONVERSATION TRANSCRIPT ==={Colors.RESET}")
    print(f"{Colors.BOLD}Title:{Colors.RESET}  {meta['custom_name']}")
    print(f"{Colors.BOLD}ID:{Colors.RESET}     {meta['id']}")
    print(f"{Colors.BOLD}Tags:{Colors.RESET}   {meta['tags']} | {Colors.BOLD}Messages:{Colors.RESET} {meta['message_count']}")
    print(f"{Colors.DIM}{'='*80}{Colors.RESET}\n")

    transcript_path = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript_full.jsonl")
    if not os.path.exists(transcript_path):
        transcript_path = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript.jsonl")

    if not os.path.exists(transcript_path):
        print(f"{Colors.RED}No transcript log file found on disk.{Colors.RESET}")
        return

    with open(transcript_path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line.strip(): continue
            try:
                entry = json.loads(line)
                stype = entry.get("type", "")
                content = entry.get("content", "")
                ts = entry.get("created_at", "")[:19].replace("T", " ")

                if stype == "USER_INPUT":
                    cleaned = clean_user_prompt(content)
                    print(f"{Colors.BOLD}{Colors.GREEN}👤 USER [{ts}]:{Colors.RESET}")
                    print(f"{cleaned}\n")
                elif stype == "PLANNER_RESPONSE":
                    print(f"{Colors.BOLD}{Colors.CYAN}🤖 ANTIGRAVITY [{ts}]:{Colors.RESET}")
                    if args.show_thinking and entry.get("thinking"):
                        print(f"{Colors.DIM}[Thinking: {entry.get('thinking')[:300]}...]{Colors.RESET}")
                    print(f"{content}\n")
                    print(f"{Colors.DIM}{'-'*60}{Colors.RESET}\n")
            except Exception:
                pass

def cmd_rename(args):
    cid = resolve_cid(args.id)
    if not cid:
        print(f"{Colors.RED}Conversation '{args.id}' not found.{Colors.RESET}")
        return

    new_title = args.title.strip()
    with get_db() as conn:
        conn.execute("UPDATE conversations SET custom_name = ? WHERE id = ?", (new_title, cid))
        conn.commit()
    print(f"{Colors.GREEN}✓ Renamed [{cid[:8]}] to:{Colors.RESET} '{new_title}'")

def cmd_tag(args):
    cid = resolve_cid(args.id)
    if not cid:
        print(f"{Colors.RED}Conversation '{args.id}' not found.{Colors.RESET}")
        return

    new_tags = args.tags.strip()
    with get_db() as conn:
        conn.execute("UPDATE conversations SET tags = ? WHERE id = ?", (new_tags, cid))
        conn.commit()
    print(f"{Colors.GREEN}✓ Updated tags for [{cid[:8]}] to:{Colors.RESET} [{new_tags}]")

def cmd_star(args):
    cid = resolve_cid(args.id)
    if not cid:
        print(f"{Colors.RED}Conversation '{args.id}' not found.{Colors.RESET}")
        return

    val = 0 if args.remove else 1
    with get_db() as conn:
        conn.execute("UPDATE conversations SET is_starred = ? WHERE id = ?", (val, cid))
        conn.commit()
    status_str = "Starred ★" if val == 1 else "Unstarred"
    print(f"{Colors.GREEN}✓ Conversation [{cid[:8]}] is now {status_str}.{Colors.RESET}")

def cmd_delete(args):
    cid = resolve_cid(args.id)
    if not cid:
        print(f"{Colors.RED}Conversation '{args.id}' not found.{Colors.RESET}")
        return

    if not args.force:
        confirm = input(f"{Colors.YELLOW}Are you sure you want to delete conversation [{cid[:8]}]? [y/N]: {Colors.RESET}")
        if confirm.lower() != 'y':
            print("Cancelled.")
            return

    with get_db() as conn:
        conn.execute("DELETE FROM conversations WHERE id = ?", (cid,))
        conn.commit()

    brain_path = os.path.join(BRAIN_DIR, cid)
    if os.path.exists(brain_path):
        trash_dir = os.path.join(APP_DIR, "trash")
        os.makedirs(trash_dir, exist_ok=True)
        shutil.move(brain_path, os.path.join(trash_dir, cid))

    print(f"{Colors.GREEN}✓ Deleted conversation [{cid[:8]}]. (Archived to {APP_DIR}/trash/){Colors.RESET}")

def cmd_export(args):
    cid = resolve_cid(args.id)
    if not cid:
        print(f"{Colors.RED}Conversation '{args.id}' not found.{Colors.RESET}")
        return

    out_file = args.output or f"agy_session_{cid[:8]}.md"
    
    with get_db() as conn:
        meta = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
        name = meta["custom_name"] if meta else f"Session_{cid[:8]}"

    transcript_path = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript_full.jsonl")
    if not os.path.exists(transcript_path):
        transcript_path = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript.jsonl")

    lines = [
        f"# AGY Session: {name}",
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
                        lines.append(f"### 👤 User ({ts})\n\n{clean_user_prompt(content)}\n\n---")
                    elif stype == "PLANNER_RESPONSE":
                        lines.append(f"### 🤖 Antigravity ({ts})\n\n{content}\n\n---")
                except:
                    pass

    with open(out_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"{Colors.GREEN}✓ Exported full session transcript to:{Colors.RESET} {out_file}")

def cmd_resume(args):
    cid = resolve_cid(args.id) if args.id else None
    if not cid:
        with get_db() as conn:
            row = conn.execute("SELECT id, custom_name FROM conversations ORDER BY updated_at DESC LIMIT 1").fetchone()
            if row:
                cid = row["id"]
            else:
                print(f"{Colors.RED}No existing conversation to resume.{Colors.RESET}")
                return

    term = args.terminal
    if term == "here":
        os.execvp("agy", ["agy", "--conversation", cid])
    else:
        cmd = [term, "--title", f"AGY - {cid[:8]}", "agy", "--conversation", cid]
        if not shutil.which(term):
            cmd = ["agy", "--conversation", cid]
        subprocess.Popen(cmd)
        print(f"{Colors.GREEN}🚀 Resuming session [{cid[:8]}] in {term}...{Colors.RESET}")

def cmd_pick(args):
    sync_brain_with_db()
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM conversations ORDER BY is_starred DESC, updated_at DESC LIMIT 15").fetchall()

    if not rows:
        print(f"{Colors.YELLOW}No conversations found.{Colors.RESET}")
        return

    print(f"\n{Colors.BOLD}{Colors.CYAN}🎯 SELECT A CONVERSATION TO RESUME:{Colors.RESET}\n")
    for i, r in enumerate(rows, 1):
        star = "★" if r["is_starred"] else " "
        title = r["custom_name"] or r["first_prompt"] or "Untitled"
        print(f" {Colors.BOLD}[{i:2d}]{Colors.RESET} {star} {Colors.CYAN}{r['id'][:8]}{Colors.RESET} │ {Colors.BOLD}{title[:50]}{Colors.RESET}")

    print()
    choice = input(f"{Colors.YELLOW}Enter session number (1-{len(rows)}) or 'q' to quit: {Colors.RESET}").strip()
    if choice.isdigit() and 1 <= int(choice) <= len(rows):
        selected = rows[int(choice)-1]
        cmd_resume(argparse.Namespace(id=selected["id"], terminal=args.terminal))

def cmd_web(args):
    port = int(args.port or os.environ.get("PORT", 8888))
    init_db()
    sync_brain_with_db()
    url = f"http://127.0.0.1:{port}"
    print(f"{Colors.GREEN}🚀 Starting AGY Hub Web UI at {url} ...{Colors.RESET}")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    app.run(host="0.0.0.0", port=port, debug=False)

def main():
    parser = argparse.ArgumentParser(
        prog="agy-hub",
        description="⚛️  Antigravity Session Hub: Complete CLI & Web UI for managing AGY conversations"
    )
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    p_ls = subparsers.add_parser("ls", aliases=["list"], help="List all AGY conversations")
    p_ls.add_argument("-s", "--search", help="Search text in titles, prompts, IDs")
    p_ls.add_argument("-t", "--tag", help="Filter by tag (System, Security, Dev, AI-Media)")
    p_ls.add_argument("--starred", action="store_true", help="Show only starred sessions")
    p_ls.add_argument("-n", "--limit", type=int, default=20, help="Number of items to show (default 20)")
    p_ls.set_defaults(func=cmd_list)

    p_show = subparsers.add_parser("show", aliases=["cat", "view"], help="View full conversation transcript")
    p_show.add_argument("id", help="Conversation ID or partial ID/name")
    p_show.add_argument("--show-thinking", action="store_true", help="Include model internal thinking blocks")
    p_show.set_defaults(func=cmd_show)

    p_rename = subparsers.add_parser("rename", aliases=["mv"], help="Rename a conversation")
    p_rename.add_argument("id", help="Conversation ID or partial ID")
    p_rename.add_argument("title", help="New friendly title")
    p_rename.set_defaults(func=cmd_rename)

    p_tag = subparsers.add_parser("tag", help="Add or update tags")
    p_tag.add_argument("id", help="Conversation ID or partial ID")
    p_tag.add_argument("tags", help="Comma-separated tags (e.g. 'Dev, Python, Security')")
    p_tag.set_defaults(func=cmd_tag)

    p_star = subparsers.add_parser("star", help="Star / Favorite a conversation")
    p_star.add_argument("id", help="Conversation ID or partial ID")
    p_star.add_argument("-u", "--remove", action="store_true", help="Remove star")
    p_star.set_defaults(func=cmd_star)

    p_rm = subparsers.add_parser("rm", aliases=["delete"], help="Delete a conversation")
    p_rm.add_argument("id", help="Conversation ID or partial ID")
    p_rm.add_argument("-f", "--force", action="store_true", help="Do not prompt for confirmation")
    p_rm.set_defaults(func=cmd_delete)

    p_exp = subparsers.add_parser("export", help="Export transcript to Markdown (.md)")
    p_exp.add_argument("id", help="Conversation ID or partial ID")
    p_exp.add_argument("-o", "--output", help="Output markdown file path")
    p_exp.set_defaults(func=cmd_export)

    p_res = subparsers.add_parser("resume", aliases=["run"], help="Resume a conversation")
    p_res.add_argument("id", nargs="?", help="Conversation ID (defaults to most recent)")
    p_res.add_argument("--terminal", default="kitty", help="Terminal emulator (kitty, ptyxis, here)")
    p_res.set_defaults(func=cmd_resume)

    p_pick = subparsers.add_parser("pick", aliases=["p"], help="Interactive session picker")
    p_pick.add_argument("--terminal", default="kitty", help="Terminal emulator to open session in")
    p_pick.set_defaults(func=cmd_pick)

    p_web = subparsers.add_parser("web", aliases=["ui", "gui"], help="Open Web Dashboard")
    p_web.add_argument("-p", "--port", default="8888", help="Web server port")
    p_web.set_defaults(func=cmd_web)

    args = parser.parse_args()

    if not args.command:
        cmd_list(argparse.Namespace(starred=False, tag=None, search=None, limit=10))
        return

    args.func(args)

if __name__ == "__main__":
    main()
