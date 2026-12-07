"""Launch Safora in a native desktop window; falls back to the default browser."""
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "server" / "config.json").read_text(encoding="utf-8"))
PORT = int(CONFIG.get("desktop_port", 8710))
URL = f"http://127.0.0.1:{PORT}/"


def ready():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=1) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def main():
    if not ready():
        subprocess.Popen([sys.executable, str(ROOT / "server" / "desktop.py")], cwd=ROOT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for _ in range(100):
            if ready():
                break
            time.sleep(0.2)
    if not ready():
        raise SystemExit("Safora's local desktop server did not start. Check Python dependencies and Ollama.")
    try:
        import webview
        webview.create_window("Safora AI", URL, width=1180, height=800, min_size=(760, 560))
        webview.start()
    except ImportError:
        import webbrowser
        print("Optional native window: python -m pip install -r desktop/requirements.txt")
        webbrowser.open(URL)


if __name__ == "__main__":
    main()
