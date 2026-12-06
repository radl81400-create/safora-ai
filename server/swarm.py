"""Sub-Safora swarm: Safora spawns helper Saforas when a job is big.

Unlock: type   Get access to sub agents//get now   in Safora's terminal.
Safora can type it itself: the desktop sprite leaves its laptop, climbs down
your windows to the terminal, opens it and types the command.

Each helper is a full Safora with its own computer:
  * on this PC: its own private Blender (a background Blender process with
    its own .blend file) and its own folder under agents/<id>/
  * or a real extra PC that joined with   safora worker http://<this-PC>:8700
Up to 553 helpers can exist at once. How many work at the same moment on
this PC is set by "swarm.parallel" in config.json (your GPU is the limit);
the rest wait in line, or get picked up by joined PCs.
"""
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone

UNLOCK_PHRASE = "Get access to sub agents//get now"
MAX_AGENTS = 553

INK = "\033[38;5;216m"
RESET = "\033[0m"

# Every helper gets a job title. Safora picks the role from what the task needs,
# and each role has its own know-how, tools and "done" rule.
ROLES = {
    "modeler": {"icon": "🧊", "needs_file": ".glb",
        "skill": "You are a 3D MODELER. Build clean, game-ready meshes in Blender: real-world scale (1 unit = 1 m), "
                 "proper topology, bevels on hard edges, applied transforms, origin at the base. Then export a .glb."},
    "material_artist": {"icon": "🎨", "needs_file": ".glb",
        "skill": "You are a MATERIAL / TEXTURE ARTIST. Make photoreal PBR materials with Principled BSDF: base colour, "
                 "roughness and normal detail from procedural noise, wear on edges. Bake if needed, export a .glb."},
    "rigger": {"icon": "🦴", "needs_file": ".glb",
        "skill": "You are a RIGGER. Use safora_autorig(mesh) on the character, check every bone deforms the right part, "
                 "fix weights if needed, and export the rigged character as a .glb."},
    "animator": {"icon": "🎬", "needs_file": ".glb",
        "skill": "You are an ANIMATOR. Rig if needed, then animate with safora_walk/run/idle/jump or safora_clip for "
                 "custom moves, and safora_object_anim for props. Smooth loops, good timing. Export a .glb with all clips."},
    "environment_artist": {"icon": "🌲", "needs_file": ".glb",
        "skill": "You are an ENVIRONMENT ARTIST. Build terrain, rocks, foliage, buildings and set dressing as separate "
                 "named objects with realistic scale and materials. Export a .glb."},
    "lighting_artist": {"icon": "💡", "needs_file": ".json",
        "skill": "You are a LIGHTING ARTIST. Design the lighting: sun angle, colour temperature, intensity, fog, sky and "
                 "post-processing for Unity HDRP. Test it in Blender, then write lighting.json in your folder with "
                 "exact values the main Safora can apply in Unity."},
    "scripter": {"icon": "💻", "needs_file": ".cs",
        "skill": "You are a GAMEPLAY PROGRAMMER. Write complete, compiling Unity C# MonoBehaviours (player controller, "
                 "camera, AI, UI, game rules). Save each script with write_file into your folder. No placeholders."},
    "researcher": {"icon": "🔎", "needs_file": ".md",
        "skill": "You are a RESEARCHER. Use web_search to find techniques, references and real-world measurements for "
                 "the task, then write findings.md in your folder with clear, usable answers."},
    "tester": {"icon": "🧪", "needs_file": ".md",
        "skill": "You are a QA TESTER. Check the files and plan you're given for bugs: broken C#, missing animations, "
                 "wrong scale, unapplied transforms. Open models in your Blender to inspect them. Write report.md "
                 "with every problem and the exact fix."},
}

KEYWORDS = [
    ("tester", ("test", "check", "bug", "qa", "review", "verify")),
    ("scripter", ("script", "c#", "code", "controller", "ai ", "enemy ai", "ui", "menu", "logic", "mechanic", "camera")),
    ("animator", ("animate", "animation", "walk", "run cycle", "jump", "idle", "attack", "motion")),
    ("rigger", ("rig", "skeleton", "bones", "weight")),
    ("lighting_artist", ("light", "sky", "fog", "atmosphere", "mood", "post")),
    ("material_artist", ("material", "texture", "shader", "pbr", "paint")),
    ("environment_artist", ("terrain", "environment", "forest", "level", "landscape", "city", "village", "world")),
    ("researcher", ("research", "look up", "find out", "reference", "how to")),
]


def role_for(task, role=None):
    if role in ROLES:
        return role
    t = " " + task.lower() + " "
    for r, words in KEYWORDS:
        if any(w in t for w in words):
            return r
    return "modeler"


AGENT_RULES = """You are a SUB-SAFORA, helper #{n} of a bigger Safora team.
{skill}
You have your OWN computer: a private Blender (blender_python runs there and
your scene is kept between steps) and your own folder: {folder}
Only do YOUR task below, and do it properly: work step by step, check each
result, fix errors, and keep improving quality until it is truly finished.
You may also use {{"action":"write_file","name":"<file name>","content":"..."}}
to save scripts, notes or settings in your folder.
Do NOT use "unity" or "get_help": the main Safora puts everything into Unity.
You can't finish until your folder has a finished {needs} file.
Finish with a summary listing the files you made and how to use them.
YOUR TASK: {task}"""


def now():
    return datetime.now(timezone.utc)


def _match(line):
    norm = lambda s: " ".join(s.lower().replace(" //", "//").replace("// ", "//").split())
    return norm(line) == norm(UNLOCK_PHRASE)


class AgentComputer:
    """One helper's own computer on this PC: private Blender + folder."""

    def __init__(self, cfg, tools, folder):
        self.cfg, self.tools, self.folder = cfg, tools, folder
        os.makedirs(folder, exist_ok=True)
        self.blend = os.path.join(folder, "scene.blend")
        here = os.path.dirname(os.path.abspath(__file__))
        addon = os.path.join(os.path.dirname(here), "blender_addon")
        self.bridge = os.path.join(addon, "safora_bridge.py")
        self.runner = os.path.join(addon, "safora_agent_runner.py")

    def blender_python(self, code, scratch=False):
        """scratch=True runs in a fresh empty scene that is thrown away (used for checks)."""
        exe = self.cfg.get("blender_exe", "blender")
        with tempfile.TemporaryDirectory() as tmp:
            code_file, out_file = os.path.join(tmp, "step.py"), os.path.join(tmp, "out.json")
            open(code_file, "w", encoding="utf-8").write(code)
            blend = os.path.join(tmp, "check.blend") if scratch else self.blend
            cmd = [exe, "-b"] + ([blend] if os.path.exists(blend) else []) + \
                  ["--factory-startup", "--python", self.runner, "--",
                   self.bridge, code_file, out_file, blend]
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if os.path.exists(out_file):
                return json.load(open(out_file, encoding="utf-8"))
            return {"ok": False, "error": (p.stdout + p.stderr)[-1500:]}

    def blender_export(self, path):
        name = os.path.basename(path or "model.glb")
        path = os.path.join(self.folder, name if name.endswith(".glb") else name + ".glb")
        res = self.blender_python(
            "safora_prepare_export()\n"
            f"bpy.ops.export_scene.gltf(filepath=r'{path}', export_format='GLB')\n")
        res["path"] = path
        return res

    def run(self, action):
        a = action.get("action")
        if a == "blender_python":
            return self.blender_python(action.get("code", ""))
        if a == "blender_export":
            return self.blender_export(action.get("path"))
        if a == "image_to_3d":
            return self.tools.image_to_3d(action.get("image"))
        if a == "web_search":
            return self.tools.web_search(action.get("query", ""))
        if a == "write_file":
            name = os.path.basename(action.get("name") or "notes.md")
            path = os.path.join(self.folder, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(action.get("content", ""))
            return {"ok": True, "path": path}
        if a == "note":
            return {"ok": True}
        return {"ok": False, "error": f"helpers can't use '{a}'. Use blender_python, blender_export, "
                                      "write_file, image_to_3d, web_search, note or finish."}


# ---------- the 10 double-checks a helper must pass before it's done ----------
GLB_CHECK = r"""
import bpy, json, math
report = {"files": {}}
for path in PATHS:
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    try:
        bpy.ops.import_scene.gltf(filepath=path)
    except Exception as e:
        report["files"][path] = {"import_error": str(e)[:300]}
        continue
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    bad_xf, no_mat, polys, big = [], [], 0, []
    for o in bpy.data.objects:
        vals = list(o.location) + list(o.rotation_euler) + list(o.scale)
        if any(math.isnan(v) or math.isinf(v) for v in vals):
            bad_xf.append(o.name)
    for o in meshes:
        polys += len(o.data.polygons)
        if not o.data.materials or not any(o.data.materials):
            no_mat.append(o.name)
        d = max(o.dimensions) if o.dimensions else 0
        if d > 500 or (0 < d < 0.005):
            big.append(f"{o.name}={d:.3f}m")
    report["files"][path] = {"meshes": len(meshes), "polys": polys, "bad_transforms": bad_xf,
                             "no_material": no_mat, "odd_scale": big,
                             "actions": [a.name for a in bpy.data.actions],
                             "armatures": [o.name for o in bpy.data.objects if o.type == "ARMATURE"]}
print("SAFORA_CHECK" + json.dumps(report))
"""

REVIEW_CHECKS = [
    "Does the work FULLY do the task, with nothing missing or half-finished?",
    "Hunt for hidden bugs: null references, missing components, wrong names, typos, wrong file paths.",
    "Performance: too many polygons, heavy textures, allocations in Update(), anything that would lag a game.",
    "Integration: can the main Safora import and use these files in Unity as-is (names, scale, clip names, script names)?",
]


def _cs_problems(path):
    src = open(path, encoding="utf-8", errors="ignore").read()
    probs = []
    for a, b in ("{}", "()", "[]"):
        if src.count(a) != src.count(b):
            probs.append(f"unbalanced {a}{b}")
    cls = os.path.splitext(os.path.basename(path))[0]
    if f"class {cls}" not in src:
        probs.append(f"class name doesn't match file name '{cls}'")
    if "using UnityEngine" not in src:
        probs.append("missing 'using UnityEngine;'")
    if "TODO" in src or "..." in src.replace("...\"", ""):
        probs.append("has TODO/placeholder code")
    return probs


def double_check(agent, brain, computer):
    """Runs 10 checks. Returns (passed, list of check results)."""
    files = [f for f in agent["files"] if os.path.exists(f)]
    glbs = [f for f in files if f.lower().endswith(".glb")]
    scripts = [f for f in files if f.lower().endswith(".cs")]
    role = agent.get("role", "modeler")
    checks = []

    def add(name, ok, detail=""):
        checks.append({"n": len(checks) + 1, "check": name, "ok": bool(ok), "detail": str(detail)[:400]})

    # 1. files exist and aren't empty
    empty = [f for f in files if os.path.getsize(f) == 0]
    add("Files exist and aren't empty", files and not empty, empty or f"{len(files)} files")

    # 2-5. models re-imported in a fresh, separate Blender
    rep = {}
    if glbs:
        code = "PATHS = " + json.dumps(glbs) + "\n" + GLB_CHECK
        res = computer.blender_python(code, scratch=True)
        out = res.get("output", "")
        if "SAFORA_CHECK" in out:
            rep = json.loads(out.split("SAFORA_CHECK", 1)[1].strip().splitlines()[0])["files"]
        else:
            rep = {g: {"import_error": res.get("error", "check failed to run")[:300]} for g in glbs}
    errs = {f: r["import_error"] for f, r in rep.items() if "import_error" in r}
    add("Models re-import cleanly in a fresh Blender", not errs, errs or ("n/a" if not glbs else "ok"))
    ok_rep = {f: r for f, r in rep.items() if "import_error" not in r}
    bad = {f: r["bad_transforms"] + r["odd_scale"] for f, r in ok_rep.items() if r["bad_transforms"] or r["odd_scale"]}
    add("Transforms and real-world scale are sane", not bad, bad or "ok")
    nomat = {f: r["no_material"] for f, r in ok_rep.items() if r["no_material"]}
    add("Every mesh has a material", not nomat, nomat or "ok")
    if role in ("animator", "rigger"):
        need = "actions" if role == "animator" else "armatures"
        missing = [f for f, r in ok_rep.items() if not r[need]]
        add(f"Model has its {'animations' if role == 'animator' else 'skeleton'}", ok_rep and not missing,
            missing or {f: r[need] for f, r in ok_rep.items()})
    else:
        add("Polygon budget is game-friendly", all(r["polys"] < 300_000 for r in ok_rep.values()),
            {os.path.basename(f): r["polys"] for f, r in ok_rep.items()} or "n/a")

    # 6. C# scripts
    cs = {os.path.basename(f): p for f in scripts if (p := _cs_problems(f))}
    add("C# scripts are well-formed", not cs, cs or ("n/a" if not scripts else "ok"))

    # 7-10. Safora re-reads its own work with fresh eyes, one angle at a time
    peek = []
    for f in files[:6]:
        if not f.lower().endswith(".glb"):
            peek.append(f"--- {os.path.basename(f)} ---\n" + open(f, encoding="utf-8", errors="ignore").read()[:3000])
    evidence = (f"TASK: {agent['task']}\nROLE: {role}\nFILES: {files}\nMODEL CHECK: {json.dumps(rep)[:1500]}\n"
                f"LAST STEPS: {json.dumps(agent['steps'][-4:])[:2500]}\n" + "\n".join(peek))
    for q in REVIEW_CHECKS:
        try:
            v = brain._chat(brain.model, [
                {"role": "system", "content": "You are Safora's strict QA reviewer. Be picky: if anything is wrong, "
                 "fail it. Reply ONE JSON object: {\"pass\": true|false, \"problem\": \"what's wrong and the exact fix\"}"},
                {"role": "user", "content": evidence + "\n\nCHECK: " + q}])
            add(q, v.get("pass") is True, v.get("problem", ""))
        except Exception as e:
            add(q, False, f"review failed to run: {e}")
    return all(c["ok"] for c in checks), checks


def agent_context(agent):
    role = ROLES[agent.get("role", "modeler")]
    lines = [AGENT_RULES.format(n=agent["n"], folder=agent["folder"], task=agent["task"],
                                skill=role["skill"], needs=role["needs_file"]),
             f"MAIN GOAL (for context): {agent['goal']}",
             f"CURRENT TIME (UTC): {now().isoformat(timespec='seconds')}"]
    if agent.get("deadline"):
        left = (datetime.fromisoformat(agent["deadline"]) - now()).total_seconds()
        lines.append(f"TIME LEFT: {int(left // 60)} min")
    for s in agent["steps"][-6:]:
        lines.append(json.dumps({"action": s["action"], "result": s["result"]})[:1200])
    lines.append("Decide the single best next action.")
    return "\n".join(lines)


def run_agent_loop(agent, brain, computer, on_step=lambda a: None, should_stop=lambda: False):
    """Shared by local helpers and joined PCs (worker.py)."""
    agent["status"] = "working"
    on_step(agent)
    for _ in range(agent.get("max_steps", 40)):
        if should_stop() or agent["status"] == "stopped":
            agent["status"] = "stopped"
            break
        if agent.get("deadline") and now() >= datetime.fromisoformat(agent["deadline"]):
            agent["status"] = "deadline_reached"
            break
        try:
            agent["phase"] = "thinking"
            _, final = brain.next_action(agent_context(agent))
            need = ROLES[agent.get("role", "modeler")]["needs_file"]
            have = [f for f in agent["files"] if f.lower().endswith(need) and os.path.exists(f)] \
                if agent.get("local", True) else agent["files"]
            if final.get("action") == "finish" and not have:
                result = {"ok": False, "error": f"NOT DONE: you haven't made a finished {need} file yet. Keep working."}
            elif final.get("action") == "finish":
                agent["phase"] = "double-checking"
                on_step(agent)
                passed, checks = double_check(agent, brain, computer)
                agent["checks"] = checks
                agent["verify_rounds"] = agent.get("verify_rounds", 0) + 1
                if passed:
                    agent["status"], agent["summary"] = "finished", final.get("summary", "")
                    result = {"ok": True, "checks": "10/10 passed"}
                elif agent["verify_rounds"] >= agent.get("max_verify_rounds", 5):
                    agent["status"] = "finished"
                    agent["summary"] = final.get("summary", "") + " | STILL FAILING CHECKS: " + "; ".join(
                        c["check"] for c in checks if not c["ok"])
                    result = {"ok": False, "checks": checks}
                else:
                    fails = [c for c in checks if not c["ok"]]
                    result = {"ok": False, "error": f"DOUBLE-CHECK FAILED {len(fails)}/10. Fix these, then "
                              "finish again (all 10 checks run again):", "failed": fails}
            else:
                agent["phase"] = final.get("action", "")
                result = computer.run(final)
                for key in ("path", "models"):
                    v = result.get(key)
                    for f in ([v] if isinstance(v, str) else v or []):
                        if f and result.get("ok") and f not in agent["files"]:
                            agent["files"].append(f)
        except Exception as e:
            final, result = {"action": "error"}, {"ok": False, "error": str(e)[:800]}
        agent["steps"].append({"time": now().isoformat(timespec="seconds"),
                               "action": final, "result": result})
        on_step(agent)
        if agent["status"] == "finished":
            break
    else:
        agent["status"] = "finished"
        agent.setdefault("summary", "Ran out of steps.")
    agent["phase"] = ""
    on_step(agent)
    return agent


class Swarm:
    def __init__(self, cfg, brain, tools, root, live):
        self.cfg, self.brain, self.tools, self.live = cfg, brain, tools, live
        self.dir = os.path.join(root, "agents")
        os.makedirs(self.dir, exist_ok=True)
        self.state_file = os.path.join(root, "swarm.json")
        self.state = json.load(open(self.state_file)) if os.path.exists(self.state_file) else {"unlocked": False}
        sc = cfg.get("swarm", {})
        self.parallel = max(1, int(sc.get("parallel", 4)))
        self.self_unlock = sc.get("self_unlock", True)
        self.agents = {}
        self.on_done = None          # app.py hooks this to tick off task-board items
        self.find_work = None        # app.py hooks this: next open board item for a free helper
        self.inbox = []              # helper reports for the main Safora
        self.claims = {}             # (job, board item) -> helper number
        self.claim_events = []
        self._done_keys = set()
        self.queue = queue.Queue()
        self.lock = threading.Lock()
        self.unlocked_event = threading.Event()
        if self.state["unlocked"]:
            self.unlocked_event.set()
        self.counter = 0
        self._load()
        for _ in range(self.parallel):
            threading.Thread(target=self._local_worker, daemon=True).start()

    # ---------- unlock ----------
    @property
    def unlocked(self):
        return self.state.get("unlocked", False)

    def try_unlock(self, line, by="you"):
        if not _match(line):
            return False
        if not self.unlocked:
            self.state.update(unlocked=True, by=by, when=now().isoformat(timespec="seconds"))
            json.dump(self.state, open(self.state_file, "w"))
        self.unlocked_event.set()
        print(f"{INK}  Sub agents unlocked. Safora can now spawn up to {MAX_AGENTS} helper Saforas, "
              f"each with its own computer.{RESET}")
        return True

    def ask_sprite_to_unlock(self, timeout=150):
        """Safora goes and types the command herself. The sprite climbs down to
        the terminal and types it; if the sprite isn't running, the server
        types it into its own terminal."""
        self.live["errand"] = {"kind": "unlock_terminal", "phrase": UNLOCK_PHRASE,
                               "pid": os.getpid(), "since": time.time()}
        if self.unlocked_event.wait(timeout):
            self.live.pop("errand", None)
            return True
        self.live.pop("errand", None)
        self.type_in_terminal()
        return self.unlocked

    def type_in_terminal(self):
        sys.stdout.write(f"\n{INK}safora@terminal>{RESET} ")
        for ch in UNLOCK_PHRASE:
            sys.stdout.write(ch)
            sys.stdout.flush()
            time.sleep(0.06)
        sys.stdout.write("\n")
        self.try_unlock(UNLOCK_PHRASE, by="safora")

    # ---------- agents ----------
    def _save(self, agent):
        with open(os.path.join(self.dir, agent["id"] + ".json"), "w") as f:
            json.dump(agent, f, indent=1)

    def _load(self):
        for name in os.listdir(self.dir):
            if name.endswith(".json"):
                a = json.load(open(os.path.join(self.dir, name)))
                self.agents[a["id"]] = a
                self.counter = max(self.counter, a.get("n", 0))
                if a["status"] in ("queued", "working"):      # PC restarted: put back in line
                    a["status"] = "queued"
                    self.queue.put(a["id"])

    def active(self):
        self._retire_idle()
        return [a for a in self.agents.values() if a["status"] in ("queued", "working", "idle")]

    def _retire_idle(self):
        limit = float(self.cfg.get("swarm", {}).get("idle_minutes", 10)) * 60
        for a in self.agents.values():
            if a["status"] == "idle" and time.time() - a.get("idle_since", time.time()) > limit:
                a["status"] = "retired"
                self._save(a)

    # ---------- "I'm done, what's next?" ----------
    def report_done(self, agent):
        """The helper tells the main Safora it's done, with proof."""
        checks = agent.get("checks") or []
        passed = sum(c["ok"] for c in checks)
        msg = (f"Helper #{agent['n']} ({agent.get('role')}) to main Safora: done with \"{agent['task'][:80]}\". "
               f"Passed {passed}/{len(checks) or 10} checks. Files: {', '.join(agent['files'][:5]) or 'none'}. "
               f"{agent.get('summary', '')[:200]} Ready for more work.")
        if agent.get("status") == "finished":
            self.inbox.append({"job": agent.get("job"), "n": agent["n"], "text": msg,
                               "time": now().isoformat(timespec="seconds")})
            self.live["last_report"] = {"text": f"#{agent['n']}: done! {passed}/10 ✓", "at": time.time()}
            print(f"{INK}  {msg[:160]}{RESET}")

    def take_next(self, agent):
        """After reporting, the helper grabs the next open job from Safora's
        board (any role; it switches role to match). Returns True if it got one."""
        if not self.find_work:
            return False
        work = self.find_work(agent, self.claims)
        if not work:
            return False
        jid, item = work
        self.claims[(jid, item["id"])] = agent["n"]
        agent.setdefault("history", []).append(
            {"task": agent["task"], "role": agent.get("role"), "files": agent["files"],
             "summary": agent.get("summary", ""), "checks": sum(c["ok"] for c in agent.get("checks") or [])})
        agent.update(task=item["item"], role=role_for(item["item"], item.get("role")), board_id=item["id"],
                     job=jid, steps=[], files=[], checks=[], verify_rounds=0, summary="", phase="",
                     status="queued")
        self.claim_events.append({"job": jid, "board_id": item["id"], "n": agent["n"], "role": agent["role"]})
        self._save(agent)
        return True

    def after_finish(self, agent):
        self.report_done(agent)
        if agent["status"] == "finished" and self.take_next(agent):
            return True
        if agent["status"] == "finished":
            agent.update(status="idle", idle_since=time.time(), phase="waiting for work")
            self._save(agent)
            self._publish()
        return False

    def spawn(self, job, tasks, by="safora"):
        norm = []
        for t in tasks:
            if isinstance(t, dict) and (t.get("task") or "").strip():
                norm.append((t["task"].strip(), role_for(t["task"], t.get("role")), t.get("board_id")))
            elif isinstance(t, str) and t.strip():
                norm.append((t.strip(), role_for(t), None))
        tasks = norm
        if not tasks:
            return {"ok": False, "error": "no tasks given"}
        if not self.unlocked:
            if by == "safora" and self.self_unlock:
                self.ask_sprite_to_unlock()
            if not self.unlocked:
                return {"ok": False, "error": f"Sub agents are locked. Type '{UNLOCK_PHRASE}' in the terminal."}
        with self.lock:
            room = MAX_AGENTS - len(self.active())
            made = []
            idle = [a for a in self.agents.values() if a["status"] == "idle"]
            for task, role, board_id in list(tasks):
                if not idle:
                    break
                a = idle.pop(0)
                tasks.remove((task, role, board_id))
                a.setdefault("history", []).append({"task": a["task"], "role": a.get("role"), "files": a["files"],
                                                    "summary": a.get("summary", "")})
                a.update(task=task, role=role, board_id=board_id, job=job.get("id") if job else None,
                         goal=job.get("goal", "") if job else task, steps=[], files=[], checks=[],
                         verify_rounds=0, summary="", phase="", status="queued")
                self._save(a)
                self.queue.put(a["id"])
                made.append({"id": a["id"], "n": a["n"], "role": role, "task": task, "reused": True})
            for task, role, board_id in tasks[:room]:
                self.counter += 1
                aid = uuid.uuid4().hex[:8]
                agent = {"id": aid, "n": self.counter, "task": task, "role": role, "board_id": board_id,
                         "goal": job.get("goal", "") if job else task,
                         "job": job.get("id") if job else None,
                         "deadline": job.get("deadline") if job else None,
                         "folder": os.path.join(self.dir, aid), "computer": "waiting",
                         "status": "queued", "phase": "", "steps": [], "files": [],
                         "max_steps": int(self.cfg.get("swarm", {}).get("max_steps_per_helper", 80)),
                         "max_verify_rounds": int(self.cfg.get("swarm", {}).get("max_verify_rounds", 5)),
                         "created": now().isoformat(timespec="seconds")}
                self.agents[aid] = agent
                self._save(agent)
                self.queue.put(aid)
                made.append({"id": aid, "n": agent["n"], "role": role, "task": task})
        self._publish()
        skipped = len(tasks) - len(made)
        return {"ok": bool(made), "spawned": made,
                "note": f"{skipped} not spawned: the max is {MAX_AGENTS} at once." if skipped else ""}

    def _local_worker(self):
        while True:
            aid = self.queue.get()
            agent = self.agents.get(aid)
            if not agent or agent["status"] != "queued":
                continue
            while True:
                agent["computer"] = f"this PC · Blender #{agent['n']}"
                comp = AgentComputer(self.cfg, self.tools, agent["folder"])
                run_agent_loop(agent, self.brain, comp, on_step=self._step)
                if not self.after_finish(agent):
                    break

    def _step(self, agent):
        self._save(agent)
        self._publish()
        key = (agent["id"], agent.get("board_id"), len(agent.get("history", [])))
        if agent["status"] in ("finished", "stopped", "deadline_reached") and self.on_done \
                and key not in self._done_keys:
            self._done_keys.add(key)
            self.on_done(dict(agent))

    def _publish(self):
        act = self.active()
        self.live["helpers"] = {"total": len(act),
                                "working": sum(a["status"] == "working" for a in act)}

    def stop(self, aid):
        a = self.agents.get(aid)
        if a and a["status"] in ("queued", "working"):
            a["status"] = "stopped"
            self._step(a)
        return a

    # ---------- joined PCs ----------
    def claim(self, worker_name):
        try:
            while True:
                aid = self.queue.get_nowait()
                a = self.agents.get(aid)
                if a and a["status"] == "queued":
                    a["status"], a["computer"] = "working", f"joined PC · {worker_name}"
                    self._step(a)
                    return a
        except queue.Empty:
            return None

    def report(self, aid, data):
        a = self.agents.get(aid)
        if not a:
            return None
        if a["status"] == "stopped":
            return a
        for k in ("status", "phase", "steps", "summary", "files", "checks", "verify_rounds"):
            if k in data:
                a[k] = data[k]
        self._step(a)
        if data.get("final") and a["status"] == "finished":
            if self.after_finish(a):
                self.queue.put(a["id"])        # its next job; any computer can pick it up
        return a

    # ---------- for the main Safora ----------
    def summary_for(self, job_id):
        mine = [a for a in self.agents.values() if a.get("job") == job_id]
        if not mine:
            return ""
        out = ["YOUR HELPERS:"]
        for a in sorted(mine, key=lambda x: x["n"])[-30:]:
            line = f"- #{a['n']} {a.get('role', 'modeler')} [{a['status']}] {a['task'][:80]}"
            if a.get("files"):
                line += " FILES: " + ", ".join(a["files"][:4])
            if a.get("summary"):
                line += " SUMMARY: " + a["summary"][:160]
            out.append(line)
        return "\n".join(out)

    def public(self):
        rows = sorted(self.agents.values(), key=lambda x: -x["n"])[:MAX_AGENTS]
        last = self.live.get("last_report") or {}
        return {"roles": {k: v["icon"] for k, v in ROLES.items()}, "unlocked": self.unlocked,
                "inbox": self.inbox[-15:][::-1], "last_report": last, "max": MAX_AGENTS, "parallel": self.parallel,
                "phrase": UNLOCK_PHRASE, "active": len(self.active()),
                "agents": [{k: a.get(k) for k in ("id", "n", "task", "role", "status", "phase",
                                                   "computer", "files", "summary")} | {"steps": len(a["steps"]),
                    "checks": sum(c["ok"] for c in a.get("checks", [])) if a.get("checks") else None,
                    "rounds": a.get("verify_rounds", 0), "jobs_done": len(a.get("history", []))}
                           for a in rows]}


def console(swarm):
    """Reads what you type in Safora's terminal while it runs."""
    while True:
        try:
            line = input()
        except (EOFError, KeyboardInterrupt):
            return
        if not line.strip():
            continue
        if swarm.try_unlock(line):
            continue
        cmd = line.strip().lower()
        if cmd == "agents":
            act = swarm.active()
            print(f"  {len(act)}/{MAX_AGENTS} helpers active, {swarm.parallel} at a time on this PC")
            for a in act[:20]:
                print(f"   #{a['n']:<4} {a.get('role', ''):<18} {a['status']:<8} {a['computer']:<28} {a['task'][:40]}")
        elif cmd == "help":
            print(f"  Commands:  {UNLOCK_PHRASE}   |   agents   |   help")
        else:
            print("  Unknown command. Type 'help'.")
