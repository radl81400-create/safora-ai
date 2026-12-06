"""Runs one step of a sub-Safora's work in its own private Blender.

Started by the Safora server as:
  blender -b [agent.blend] --factory-startup --python safora_agent_runner.py -- <bridge.py> <code.py> <out.json> <agent.blend>

Each sub-Safora keeps its own .blend file, so its scene survives between steps
and never touches your open Blender or another helper's work.
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import traceback

import bpy

bridge, code_file, out_file, blend = sys.argv[sys.argv.index("--") + 1:][:4]

spec = importlib.util.spec_from_file_location("safora_bridge_tools", bridge)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)          # loads the toolkit only; no socket server starts

if not os.path.exists(blend):         # brand-new computer: start from an empty scene
    bpy.ops.wm.read_factory_settings(use_empty=True)

ns = {"bpy": bpy, "__name__": "__safora_agent__"}
ns.update(mod.TOOLKIT)
buf = io.StringIO()
ok, err = True, ""
try:
    with contextlib.redirect_stdout(buf):
        exec(open(code_file, encoding="utf-8").read(), ns)
except Exception:
    ok, err = False, traceback.format_exc()[-1500:]

bpy.ops.wm.save_as_mainfile(filepath=blend)
with open(out_file, "w", encoding="utf-8") as f:
    json.dump({"ok": ok, "output": buf.getvalue()[-3000:], "error": err,
               "objects": [o.name for o in bpy.data.objects][:60]}, f)
