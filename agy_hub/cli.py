import sys
import os
import webbrowser
import subprocess
import time
from .app import app, init_db, sync_brain_with_db

def main():
    port = int(os.environ.get("PORT", 8888))
    init_db()
    sync_brain_with_db()
    
    # Open browser
    url = f"http://127.0.0.1:{port}"
    print(f"🚀 Launching Antigravity Session Hub on {url} ...")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    
    app.run(host="0.0.0.0", port=port, debug=False)

if __name__ == "__main__":
    main()
