"""Safora AI server: web dashboard + autonomous job runner.

Runs on your PC. Close the browser or turn off your phone/tablet and it
keeps working. Every step is saved to disk, so if the PC restarts the job
resumes where it left off (until its deadline).
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
import uvicorn

import secrets

import auth
from brain import Brain
from tools import Tools
import swarm as swarm_mod

ROOT = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(ROOT, "config.json")))
JOBS_DIR = os.path.join(ROOT, "jobs")
os.makedirs(JOBS_DIR, exist_ok=True)

brain = Brain(CFG)
tools = Tools(CFG)
app = FastAPI()
PAIR_CODE = None          # shown in the terminal after you unlock
SESSIONS = set()
OPEN = {"/", "/api/pair"}                 # reachable before pairing
LOCAL_ONLY = {"/api/live"}                # the desktop sprite reads this


@app.middleware("http")
async def gate(request: Request, call_next):
    path = request.url.path
    local = request.client and request.client.host in ("127.0.0.1", "::1")
    if path in OPEN or (path in LOCAL_ONLY and local) or request.cookies.get("safora") in SESSIONS:
        return await call_next(request)
    return JSONResponse({"locked": True}, status_code=401)


@app.post("/api/pair")
async def pair(code: str = Form(...)):
    if PAIR_CODE and secrets.compare_digest(code.strip(), PAIR_CODE):
        token = secrets.token_urlsafe(24)
        SESSIONS.add(token)
        r = JSONResponse({"ok": True})
        r.set_cookie("safora", token, httponly=True, samesite="strict", max_age=60 * 60 * 24 * 30)
        return r
    return JSONResponse({"ok": False}, status_code=403)
lock = threading.Lock()
LIVE = {"phase": "idle"}      # what Safora is doing right now (sprite + tabs read this)
swarm = swarm_mod.Swarm(CFG, brain, tools, ROOT, LIVE)   # helper Saforas
BOARD_EVENTS = []                                          # helpers finishing -> task board
swarm.on_done = BOARD_EVENTS.append


def find_work(agent, claims):
    """A helper that just finished asks: what's next? Its own job's open
    board items first, then any other running job's."""
    jobs = [j for j in load_all() if j["status"] == "running"]
    jobs.sort(key=lambda j: j["id"] != agent.get("job"))
    for j in jobs:
        for b in j.get("board", []):
            if b["status"] == "todo" and b.get("parallel") and not b.get("owner") \
                    and (j["id"], b["id"]) not in claims:
                return j["id"], b
    return None


swarm.find_work = find_work
SPRITE = None

LABELS = {"blender_export": "Exporting model", "image_to_3d": "Making 3D from picture",
          "note": "Planning", "unity": "Working in Unity"}


ANIM_WORDS = ("safora_autorig", "safora_walk", "safora_run", "safora_idle", "safora_jump",
              "safora_clip", "safora_object_anim", "keyframe_insert", "animation_data")


def activity_of(action):
    """What the sprite is doing, for the Computer tab and the sprite's laptop."""
    a = action.get("action")
    cmd = (action.get("command") or {}).get("cmd", "")
    code = action.get("code", "")
    if a == "blender_python":
        return ("animating", "blender") if any(w in code for w in ANIM_WORDS) else ("modeling", "blender")
    if a == "image_to_3d":
        return "modeling", "blender"
    if a == "blender_export":
        return "exporting", "blender"
    if a == "web_search":
        return "searching", "web"
    if a == "unity":
        if cmd in ("setup_animator", "create_animation_clip"):
            return "animating", "unity"
        if cmd == "create_script":
            return "coding", "unity"
        return "building", "unity"
    return "planning", None


def set_live(job, phase, action=None):
    global LIVE
    action = action or {}
    code = action.get("code") or (action.get("command") or {}).get("code") or ""
    label = LABELS.get(action.get("action"), "")
    if action.get("action") == "unity":
        label = "Unity: " + (action.get("command") or {}).get("cmd", "")
    activity, app_name = activity_of(action) if action else (("thinking" if phase == "thinking" else "idle"), None)
    if action.get("action") == "web_search":
        label = "Searching: " + action.get("query", "")
    LIVE = {"phase": phase, "activity": activity, "app": app_name,
            "query": action.get("query", ""),
            "job": job["id"] if job else None, "action": action.get("action"),
            "why": action.get("why", ""), "code": code, "label": label,
            "time": now().isoformat(timespec="seconds")}


def is_coding(action):
    # anything where Safora writes code: the sprite gets out its laptop
    return action.get("action") == "blender_python" or (
        action.get("action") == "unity" and (action.get("command") or {}).get("cmd") == "create_script")


def launch_sprite():
    global SPRITE
    if SPRITE is None or SPRITE.poll() is not None:
        sprite = os.path.join(ROOT, "..", "sprite", "safora_sprite.py")
        SPRITE = subprocess.Popen([sys.executable, sprite])


def now():
    """Built-in clock: always UTC from the PC's system clock."""
    return datetime.now(timezone.utc)


def save(job):
    with lock:
        json.dump(job, open(os.path.join(JOBS_DIR, job["id"] + ".json"), "w"), indent=2)


def load_all():
    jobs = []
    for f in sorted(os.listdir(JOBS_DIR)):
        if f.endswith(".json"):
            jobs.append(json.load(open(os.path.join(JOBS_DIR, f))))
    return jobs


def context_for(job):
    deadline = datetime.fromisoformat(job["deadline"]) if job.get("deadline") else None
    t = now()
    lines = [f"GOAL: {job['goal']}",
             f"CURRENT TIME (UTC): {t.isoformat(timespec='seconds')}"]
    if deadline:
        left = (deadline - t).total_seconds()
        total = (deadline - datetime.fromisoformat(job["created"])).total_seconds()
        lines.append(f"DEADLINE: {deadline.isoformat()}  TIME LEFT: {int(left//60)} min "
                     f"({max(0, left/total*100):.0f}% of total)")
    if job.get("image"):
        lines.append(f"REFERENCE IMAGE: {job['image']} (use image_to_3d on it first)")
    lines.append(f"OUTPUT FOLDER: {tools.out}")
    if job["notes"]:
        lines.append("YOUR NOTES:\n" + "\n".join("- " + n for n in job["notes"][-15:]))
    board = job.get("board") or []
    if board:
        lines.append("TASK BOARD (you can't finish until every item is 'verified'):")
        for b in board:
            lines.append(f"- {b['id']} [{b['status']}] ({b.get('role', '')}) {b['item']}"
                         + (f"  owner: {b['owner']}" if b.get("owner") else "")
                         + (f"  files: {', '.join(b['files'][:4])}" if b.get("files") else ""))
    else:
        lines.append("TASK BOARD: empty. Your first action must be plan_board: break the goal into "
                     "every concrete piece of work (models, materials, rigs, animations, scripts, "
                     "lighting, testing), marking pieces that can be built in parallel.")
    if job.get("inbox"):
        lines.append("MESSAGES FROM YOUR HELPERS (newest last):")
        lines += ["- " + m for m in job["inbox"][-8:]]
    helpers = swarm.summary_for(job["id"])
    if helpers:
        lines.append(helpers)
    lines.append("RECENT STEPS:")
    for s in job["steps"][-8:]:
        lines.append(json.dumps({"action": s["action"], "result": s["result"]})[:1500])
    lines.append("Decide the single best next action.")
    return "\n".join(lines)


def run(action, job=None):
    a = action.get("action")
    if a == "get_help":
        return swarm.spawn(job or {}, action.get("tasks", []), by="safora")
    if a == "plan_board" and job is not None:
        board = job.setdefault("board", [])
        for it in action.get("items", []):
            if isinstance(it, str):
                it = {"item": it}
            if not (it.get("item") or "").strip():
                continue
            board.append({"id": f"b{len(board) + 1}", "item": it["item"].strip(),
                          "role": swarm_mod.role_for(it["item"], it.get("role")),
                          "parallel": bool(it.get("parallel", True)), "status": "todo",
                          "owner": "", "files": []})
        return {"ok": True, "board": board}
    if a == "update_board" and job is not None:
        for b in job.get("board", []):
            if b["id"] == action.get("id"):
                st = action.get("status", b["status"])
                if st == "verified" and not (action.get("proof") or "").strip():
                    return {"ok": False, "error": "To mark it verified, give proof: what you checked "
                                                  "(e.g. get_scene output, the script compiled, the clip plays)."}
                b["status"] = st
                if action.get("proof"):
                    b["proof"] = action["proof"][:300]
                return {"ok": True, "item": b}
        return {"ok": False, "error": "no such board item"}
    if a == "check_helpers":
        return {"ok": True, "helpers": swarm.summary_for(job["id"]) if job else ""}
    if a == "blender_python":
        return tools.blender_python(action.get("code", ""))
    if a == "blender_export":
        return tools.blender_export(action.get("path"))
    if a == "image_to_3d":
        return tools.image_to_3d(action.get("image"))
    if a == "unity":
        return tools.unity(action.get("command", {}))
    if a == "web_search":
        return tools.web_search(action.get("query", ""))
    if a == "note":
        return {"ok": True}
    return {"ok": False, "error": f"unknown action {a}"}


def apply_board_events(job):
    """Helpers that finished tick off their board item (Safora still has to
    import their work and verify it), their reports land in Safora's inbox,
    and helpers that grabbed a new item get marked as its owner."""
    while swarm.claim_events:
        ev = swarm.claim_events.pop(0)
        target = job if ev["job"] == job["id"] else None
        if target is None:
            path = os.path.join(JOBS_DIR, ev["job"] + ".json")
            if not os.path.exists(path):
                continue
            target = json.load(open(path))
        for b in target.get("board", []):
            if b["id"] == ev["board_id"] and b["status"] == "todo":
                b.update(status="doing", owner=f"helper #{ev['n']} ({ev['role']})")
        if target is not job:
            save(target)
    for m in [m for m in swarm.inbox if m.get("job") == job["id"] and not m.get("read")]:
        m["read"] = True
        job.setdefault("inbox", []).append(m["text"])
    while BOARD_EVENTS:
        a = BOARD_EVENTS.pop(0)
        target = job if a.get("job") == job["id"] else None
        if target is None:
            path = os.path.join(JOBS_DIR, (a.get("job") or "") + ".json")
            if not os.path.exists(path):
                continue
            target = json.load(open(path))
        for b in target.get("board", []):
            if b["id"] == a.get("board_id") and b["status"] in ("todo", "doing"):
                if a["status"] == "finished" and a.get("files"):
                    b.update(status="done", files=a["files"], owner=f"helper #{a['n']} (finished)")
                elif a["status"] != "finished":
                    b.update(status="todo", owner="")
        if target is not job:
            save(target)


def auto_delegate(job):
    """Each new helper gets a different task: the open board items that can be
    built in parallel, each with the role that item needs."""
    if not CFG.get("swarm", {}).get("auto_delegate", True):
        return
    free = [b for b in job.get("board", []) if b["status"] == "todo" and b.get("parallel") and not b.get("owner")
            and (job["id"], b["id"]) not in swarm.claims]
    if len(free) < 2:            # one piece of work: Safora just does it herself
        return
    res = swarm.spawn(job, [{"task": b["item"], "role": b["role"], "board_id": b["id"]} for b in free], by="safora")
    for made, b in zip(res.get("spawned", []), free):
        b.update(status="doing", owner=f"helper #{made['n']} ({made['role']})")
        swarm.claims[(job["id"], b["id"])] = made["n"]
    if res.get("spawned"):
        job["notes"].append(f"Sent out {len(res['spawned'])} helpers: " +
                            ", ".join(f"#{m['n']} {m['role']}" for m in res["spawned"]))
    save(job)


def finish_refusal(job):
    """Safora works hard: it can't stop until the board is fully verified, and
    if lots of time is left it must spend it polishing and testing first."""
    board = job.get("board") or []
    if not board:
        return "NOT DONE: you never made a task board. Use plan_board first."
    left = [b for b in board if b["status"] != "verified"]
    if left:
        return "NOT DONE: these board items aren't verified yet: " + \
               "; ".join(f"{b['id']} [{b['status']}] {b['item'][:60]}" for b in left)
    busy = [a for a in swarm.agents.values() if a.get("job") == job["id"] and a["status"] in ("queued", "working")]
    if busy:
        return f"NOT DONE: {len(busy)} helpers are still working. Wait for them, import their files and verify."
    if job.get("deadline"):
        total = (datetime.fromisoformat(job["deadline"]) - datetime.fromisoformat(job["created"])).total_seconds()
        remaining = (datetime.fromisoformat(job["deadline"]) - now()).total_seconds()
        polish = job.get("polish_passes", 0)
        if total > 0 and remaining / total > 0.25 and polish < 3:
            job["polish_passes"] = polish + 1
            return (f"You still have {int(remaining // 60)} min. Don't stop early: do a polish pass "
                    f"({polish + 1}/3): improve realism, lighting and animation quality, play-test the "
                    "scripts, fix anything weak, then finish again.")
    return None


def worker():
    """Forever loop: picks up any running job and advances it one step."""
    while True:
        busy = False
        for job in load_all():
            if job["status"] != "running":
                continue
            busy = True
            if job.get("deadline") and now() >= datetime.fromisoformat(job["deadline"]):
                try:
                    tools.unity({"cmd": "save_scene"})
                except Exception:
                    pass
                job["status"] = "deadline_reached"
                save(job)
                continue
            apply_board_events(job)
            auto_delegate(job)
            try:
                set_live(job, "thinking")
                plan, final = brain.next_action(context_for(job))
                if final.get("action") == "finish":
                    refusal = finish_refusal(job)
                    if refusal:
                        job["steps"].append({"time": now().isoformat(timespec="seconds"), "plan": plan,
                                             "action": final, "result": {"ok": False, "error": refusal}})
                        save(job)
                        continue
                set_live(job, "coding" if is_coding(final) else "building", final)
                if final.get("action") == "finish":
                    job["status"] = "finished"
                    job["summary"] = final.get("summary", "")
                    result = {"ok": True}
                else:
                    if final.get("action") == "note":
                        job["notes"].append(final.get("text", ""))
                    result = run(final, job)
                    if activity_of(final)[0] == "animating" and final.get("action") == "blender_python" \
                            and result.get("ok"):
                        try:  # play the new animation in Blender so you can watch it
                            tools.blender_python("safora_preview_last()")
                        except Exception:
                            pass
            except Exception as e:
                plan, final = {}, {"action": "error"}
                result = {"ok": False, "error": str(e), "trace": traceback.format_exc()[-800:]}
            job["steps"].append({"time": now().isoformat(timespec="seconds"),
                                 "plan": plan, "action": final, "result": result})
            save(job)
        if not busy:
            set_live(None, "idle")
            time.sleep(2)


@app.get("/")
def index():
    return FileResponse(os.path.join(ROOT, "..", "web", "index.html"))


@app.get("/api/clock")
def clock():
    return {"utc": now().isoformat()}


@app.get("/api/jobs")
def jobs():
    return load_all()


@app.post("/api/jobs")
async def create_job(goal: str = Form(...), minutes: int = Form(0),
                     image: UploadFile | None = File(None)):
    jid = uuid.uuid4().hex[:8]
    created = now()
    img_path = None
    if image and image.filename:
        img_path = os.path.join(tools.out, f"{jid}_{image.filename}")
        with open(img_path, "wb") as f:
            shutil.copyfileobj(image.file, f)
    deadline = None
    if minutes > 0:
        deadline = datetime.fromtimestamp(created.timestamp() + minutes * 60, timezone.utc).isoformat()
    job = {"id": jid, "goal": goal, "image": img_path, "created": created.isoformat(),
           "deadline": deadline, "status": "running", "notes": [], "steps": []}
    save(job)
    return job


@app.post("/api/summon")
def summon():
    """Launches the Safora sprite on this PC's desktop."""
    launch_sprite()
    return {"ok": True}


@app.get("/api/live")
def live():
    return LIVE


def app_rect(app_name):
    """Screen rectangle of the Blender or Unity window (Windows)."""
    try:
        import psutil
        import win32gui
        import win32process
    except ImportError:
        return None
    exe = {"blender": "blender.exe", "unity": "unity.exe"}.get(app_name)
    found = []

    def cb(hwnd, _):
        if not found and win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd):
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if psutil.Process(pid).name().lower() == exe and "hub" not in win32gui.GetWindowText(hwnd).lower():
                    l, t, r, b = win32gui.GetWindowRect(hwnd)
                    if r - l > 300:
                        found.append({"left": max(0, l), "top": max(0, t), "width": r - max(0, l), "height": b - max(0, t)})
            except Exception:
                pass
    if exe:
        win32gui.EnumWindows(cb, None)
    return found[0] if found else None


@app.get("/api/screen")
def screen(focus: str = "auto"):
    """Live picture for the Computer tab. focus=auto zooms into Blender while
    Safora models or animates there, Unity while it works in Unity."""
    import io
    import mss
    from PIL import Image
    target = LIVE.get("app") if focus == "auto" else focus
    with mss.mss() as m:
        region = app_rect(target) if target in ("blender", "unity") else None
        shot = m.grab(region or m.monitors[1])
        img = Image.frombytes("RGB", shot.size, shot.rgb)
    img.thumbnail((1280, 1280))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return Response(buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/swarm")
def swarm_state():
    return swarm.public()


@app.get("/api/swarm/{aid}")
def swarm_agent(aid: str):
    return swarm.agents.get(aid) or JSONResponse({"error": "no such helper"}, status_code=404)


@app.post("/api/swarm/spawn")
def swarm_spawn(tasks: str = Form(...), job: str = Form("")):
    j = {}
    if job and os.path.exists(os.path.join(JOBS_DIR, job + ".json")):
        j = json.load(open(os.path.join(JOBS_DIR, job + ".json")))
    return swarm.spawn(j, tasks.splitlines(), by="you")


@app.post("/api/swarm/{aid}/stop")
def swarm_stop(aid: str):
    return swarm.stop(aid) or {}


@app.post("/api/swarm/claim")
def swarm_claim(worker: str = Form("PC")):
    return swarm.claim(worker) or {}


@app.post("/api/swarm/{aid}/report")
async def swarm_report(aid: str, request: Request):
    return swarm.report(aid, await request.json()) or {}


@app.post("/api/swarm/{aid}/upload")
async def swarm_upload(aid: str, file: UploadFile = File(...)):
    a = swarm.agents.get(aid)
    if not a:
        return JSONResponse({"error": "no such helper"}, status_code=404)
    os.makedirs(a["folder"], exist_ok=True)
    path = os.path.join(a["folder"], os.path.basename(file.filename))
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"ok": True, "path": path}


@app.post("/api/jobs/{jid}/{op}")
def control(jid: str, op: str):
    path = os.path.join(JOBS_DIR, jid + ".json")
    job = json.load(open(path))
    job["status"] = {"pause": "paused", "resume": "running", "stop": "stopped"}.get(op, job["status"])
    save(job)
    return job


if __name__ == "__main__":
    if "--reset-code" in sys.argv:
        auth.reset()
    if os.name == "nt":
        os.system("title Safora AI terminal")   # the sprite finds this window by its title
    PAIR_CODE = auth.unlock()          # nothing runs until the code is right
    print("  Type 'help' here for terminal commands.\n")
    threading.Thread(target=swarm_mod.console, args=(swarm,), daemon=True).start()
    threading.Thread(target=worker, daemon=True).start()
    uvicorn.run(app, host="0.0.0.0", port=CFG.get("web_port", 8700), log_level="warning")
