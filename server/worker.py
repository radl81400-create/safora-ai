"""Join another PC to your Safora team as a helper computer.

On the extra PC (Safora installed, Ollama + Blender there too):
    safora worker http://<main-PC-IP>:8700
Type the pairing code the main PC's terminal shows. This PC then picks up
waiting helper Saforas, runs them with its OWN brain and its OWN Blender, and
sends results back. Finished .glb files are uploaded to the main PC.
"""
import json
import os
import socket
import sys
import threading
import time

import requests

from brain import Brain
from tools import Tools
from swarm import AgentComputer, run_agent_loop

ROOT = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(ROOT, "config.json")))


def main():
    if len(sys.argv) < 2:
        print("Usage: safora worker http://<main-PC-IP>:8700")
        return
    host = sys.argv[1].rstrip("/")
    s = requests.Session()
    while True:
        code = input("  Pairing code from the main PC's terminal: ").strip()
        if s.post(host + "/api/pair", data={"code": code}, timeout=15).ok:
            break
        print("  Wrong code, try again.")
    name = socket.gethostname()
    brain, tools = Brain(CFG), Tools(CFG)
    slots = max(1, int(CFG.get("swarm", {}).get("parallel", 2)))
    print(f"  Joined Safora's team as '{name}', running {slots} helper(s) at a time. Ctrl+C to leave.")

    def slot():
        while True:
            try:
                a = s.post(host + "/api/swarm/claim", data={"worker": name}, timeout=30).json()
            except Exception:
                time.sleep(10)
                continue
            if not a:
                time.sleep(5)
                continue
            print(f"  Helper #{a['n']} started: {a['task'][:60]}")
            a["folder"] = os.path.join(ROOT, "agents_remote", a["id"])
            a["files"] = []
            stopped = {"v": False}

            def report(agent):
                r = s.post(f"{host}/api/swarm/{agent['id']}/report",
                           json={k: agent.get(k) for k in ("status", "phase", "steps", "summary", "files")},
                           timeout=30)
                if r.ok and (r.json() or {}).get("status") == "stopped":
                    stopped["v"] = True

            run_agent_loop(a, brain, AgentComputer(CFG, tools, a["folder"]),
                           on_step=report, should_stop=lambda: stopped["v"])
            sent = []
            a["files"] = a.get("files", [])
            for f in a.get("files", []):
                if os.path.isfile(f):
                    with open(f, "rb") as fh:
                        r = s.post(f"{host}/api/swarm/{a['id']}/upload",
                                   files={"file": (os.path.basename(f), fh)}, timeout=600)
                    if r.ok:
                        sent.append(r.json().get("path", f))
            if sent:
                a["files"] = sent
            s.post(f"{host}/api/swarm/{a['id']}/report", timeout=30,
                   json={**{k: a.get(k) for k in ("status", "phase", "steps", "summary", "files",
                                                  "checks", "verify_rounds")}, "final": True})
            print(f"  Helper #{a['n']} {a['status']}.")

    for _ in range(slots):
        threading.Thread(target=slot, daemon=True).start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("  Left the team.")


if __name__ == "__main__":
    main()
