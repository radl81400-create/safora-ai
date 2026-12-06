bl_info = {
    "name": "Safora Bridge",
    "author": "Forge",
    "version": (1, 0, 0),
    "blender": (3, 6, 0),
    "category": "System",
    "description": "Lets Safora AI build scenes and characters in Blender",
}

import bpy
import io
import json
import queue
import socket
import threading
import traceback
import contextlib
import math

# ---------- Safora animation toolkit (available inside every code run) ----------
HUMANOID = {  # bone: (parent, head_fraction, tail_fraction) along height; x set per side
    "hips": None, "spine": "hips", "chest": "spine", "neck": "chest", "head": "neck",
}


def safora_autorig(mesh_name, name="SaforaRig"):
    """Builds a humanoid skeleton fitted to a standing mesh (Z up) and skins it
    with automatic weights. Returns the armature object."""
    mesh = bpy.data.objects[mesh_name]
    bpy.context.view_layer.update()
    pts = [mesh.matrix_world @ v.co for v in mesh.data.vertices]
    xs, ys, zs = [p.x for p in pts], [p.y for p in pts], [p.z for p in pts]
    z0, h = min(zs), max(zs) - min(zs)
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    tpose = (max(xs) - min(xs)) > 0.6 * h
    Z = lambda f: z0 + f * h
    bones = {
        "hips": ((cx, cy, Z(.50)), (cx, cy, Z(.58)), None),
        "spine": ((cx, cy, Z(.58)), (cx, cy, Z(.70)), "hips"),
        "chest": ((cx, cy, Z(.70)), (cx, cy, Z(.82)), "spine"),
        "neck": ((cx, cy, Z(.82)), (cx, cy, Z(.88)), "chest"),
        "head": ((cx, cy, Z(.88)), (cx, cy, Z(1.0)), "neck"),
    }
    for side, sx in (("L", 1), ("R", -1)):
        if tpose:
            bones[f"upper_arm.{side}"] = ((cx + sx * .10 * h, cy, Z(.80)), (cx + sx * .27 * h, cy, Z(.80)), "chest")
            bones[f"forearm.{side}"] = ((cx + sx * .27 * h, cy, Z(.80)), (cx + sx * .43 * h, cy, Z(.80)), f"upper_arm.{side}")
        else:
            bones[f"upper_arm.{side}"] = ((cx + sx * .10 * h, cy, Z(.80)), (cx + sx * .14 * h, cy, Z(.62)), "chest")
            bones[f"forearm.{side}"] = ((cx + sx * .14 * h, cy, Z(.62)), (cx + sx * .16 * h, cy, Z(.45)), f"upper_arm.{side}")
        bones[f"thigh.{side}"] = ((cx + sx * .06 * h, cy, Z(.50)), (cx + sx * .06 * h, cy - .01 * h, Z(.27)), "hips")
        bones[f"shin.{side}"] = ((cx + sx * .06 * h, cy - .01 * h, Z(.27)), (cx + sx * .06 * h, cy, Z(.04)), f"thigh.{side}")
    arm_data = bpy.data.armatures.new(name)
    arm = bpy.data.objects.new(name, arm_data)
    bpy.context.collection.objects.link(arm)
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    made = {}
    for bname, (head, tail, parent) in bones.items():
        b = arm_data.edit_bones.new(bname)
        b.head, b.tail = head, tail
        made[bname] = b
    for bname, (_, _, parent) in bones.items():
        if parent:
            made[bname].parent = made[parent]
            made[bname].use_connect = (tuple(made[bname].head) == tuple(made[parent].tail))
    bpy.ops.object.mode_set(mode="OBJECT")
    mesh.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    return arm


def _new_action(arm, name):
    arm.animation_data_create()
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    arm.animation_data.action = act
    return act


_LAST = {}


def _finish_action(arm, act, start, end):
    _LAST.update(obj=arm.name, action=act.name, start=int(start), end=int(end))
    track = arm.animation_data.nla_tracks.new()
    track.name = act.name
    track.strips.new(act.name, int(start), act)
    arm.animation_data.action = None
    bpy.context.scene.frame_end = max(bpy.context.scene.frame_end, int(end))


def safora_key(arm, bone, frame, rot=None, loc=None):
    """Keyframe one bone. rot = (x,y,z) degrees, loc = (x,y,z) local offset."""
    pb = arm.pose.bones[bone]
    pb.rotation_mode = "XYZ"
    if rot is not None:
        pb.rotation_euler = [math.radians(a) for a in rot]
        pb.keyframe_insert("rotation_euler", frame=frame)
    if loc is not None:
        pb.location = loc
        pb.keyframe_insert("location", frame=frame)


def safora_clip(arm, name, keys, start=1):
    """Generic animation: keys = {frame: {bone: {"rot":(x,y,z), "loc":(x,y,z)}}}.
    Saved as its own action/clip that exports to Unity."""
    act = _new_action(arm, name)
    for frame, pose in sorted(keys.items()):
        for bone, k in pose.items():
            safora_key(arm, bone, start + frame, k.get("rot"), k.get("loc"))
    _finish_action(arm, act, start, start + max(keys))
    return act


def safora_walk(arm, name="Walk", length=24, stride=28):
    k = {}
    for f, s in ((0, 1), (length // 2, -1), (length, 1)):
        k[f] = {
            "thigh.L": {"rot": (stride * s, 0, 0)}, "thigh.R": {"rot": (-stride * s, 0, 0)},
            "shin.L": {"rot": (-10, 0, 0)}, "shin.R": {"rot": (-10, 0, 0)},
            "upper_arm.L": {"rot": (-stride * .7 * s, 0, 0)}, "upper_arm.R": {"rot": (stride * .7 * s, 0, 0)},
            "hips": {"loc": (0, 0, 0)},
        }
    for f, s in ((length // 4, 1), (3 * length // 4, -1)):
        k[f] = {"shin.L" if s > 0 else "shin.R": {"rot": (-45, 0, 0)}, "hips": {"loc": (0, .03, 0)}}
    return safora_clip(arm, name, k)


def safora_run(arm, name="Run"):
    return safora_walk(arm, name, length=16, stride=45)


def safora_idle(arm, name="Idle", length=60):
    return safora_clip(arm, name, {
        0: {"chest": {"rot": (0, 0, 0)}, "head": {"rot": (0, 0, 0)}},
        length // 2: {"chest": {"rot": (3, 0, 0)}, "head": {"rot": (-2, 4, 0)}},
        length: {"chest": {"rot": (0, 0, 0)}, "head": {"rot": (0, 0, 0)}},
    })


def safora_jump(arm, name="Jump"):
    return safora_clip(arm, name, {
        0: {"hips": {"loc": (0, 0, 0)}, "thigh.L": {"rot": (0, 0, 0)}, "thigh.R": {"rot": (0, 0, 0)}},
        6: {"hips": {"loc": (0, -.15, 0)}, "thigh.L": {"rot": (40, 0, 0)}, "thigh.R": {"rot": (40, 0, 0)},
            "shin.L": {"rot": (-70, 0, 0)}, "shin.R": {"rot": (-70, 0, 0)}},
        14: {"hips": {"loc": (0, .5, 0)}, "thigh.L": {"rot": (-10, 0, 0)}, "thigh.R": {"rot": (-10, 0, 0)},
             "shin.L": {"rot": (0, 0, 0)}, "shin.R": {"rot": (0, 0, 0)},
             "upper_arm.L": {"rot": (0, 0, 60)}, "upper_arm.R": {"rot": (0, 0, -60)}},
        26: {"hips": {"loc": (0, 0, 0)}, "thigh.L": {"rot": (0, 0, 0)}, "thigh.R": {"rot": (0, 0, 0)},
             "upper_arm.L": {"rot": (0, 0, 0)}, "upper_arm.R": {"rot": (0, 0, 0)}},
    })


def safora_object_anim(obj_name, name, keys):
    """Animate any object (doors, cars, props): keys = {frame: {"loc":(..),"rot":(deg..),"scale":(..)}}"""
    obj = bpy.data.objects[obj_name]
    obj.animation_data_create()
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    obj.animation_data.action = act
    for f, k in sorted(keys.items()):
        if "loc" in k:
            obj.location = k["loc"]; obj.keyframe_insert("location", frame=f)
        if "rot" in k:
            obj.rotation_euler = [math.radians(a) for a in k["rot"]]; obj.keyframe_insert("rotation_euler", frame=f)
        if "scale" in k:
            obj.scale = k["scale"]; obj.keyframe_insert("scale", frame=f)
    _finish_action(obj, act, min(keys), max(keys))
    return act


def _views():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == "VIEW_3D":
                yield w, a


def safora_stop_preview():
    for w, a in _views():
        if w.screen.is_animation_playing:
            with bpy.context.temp_override(window=w, area=a):
                bpy.ops.screen.animation_cancel(restore_frame=False)
        break


def safora_preview(obj_name=None, action_name=None):
    """Plays an animation on loop in Blender's viewport so you can watch it live."""
    obj = bpy.data.objects[obj_name or _LAST["obj"]]
    act = bpy.data.actions[action_name or _LAST["action"]]
    for t in obj.animation_data.nla_tracks:
        t.mute = True
    obj.animation_data.action = act
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = int(act.frame_range[0]), int(act.frame_range[1])
    sc.frame_current = sc.frame_start
    safora_stop_preview()
    for w, a in _views():
        with bpy.context.temp_override(window=w, area=a):
            bpy.ops.view3d.view_selected() if obj.select_get() else None
            bpy.ops.screen.animation_play()
        break


def safora_preview_last():
    if _LAST:
        safora_preview()


def safora_prepare_export():
    """Stops preview and restores every clip so all of them export to Unity."""
    safora_stop_preview()
    for o in bpy.data.objects:
        if o.animation_data:
            o.animation_data.action = None
            for t in o.animation_data.nla_tracks:
                t.mute = False


TOOLKIT = {n: f for n, f in globals().items() if n.startswith("safora_")}

PORT = 9876
_jobs = queue.Queue()
_server = None


def _run_on_main():
    """Blender only allows bpy calls on the main thread, so run them here."""
    while not _jobs.empty():
        payload, holder, done = _jobs.get()
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                exec(payload.get("code", ""), {"bpy": bpy, "math": math, "__name__": "__safora__", **TOOLKIT})
            holder["result"] = {"ok": True, "output": out.getvalue()[-4000:],
                                "objects": [o.name for o in bpy.data.objects][:200]}
        except Exception as e:
            holder["result"] = {"ok": False, "error": str(e),
                                "trace": traceback.format_exc()[-2000:],
                                "output": out.getvalue()[-2000:]}
        done.set()
    return 0.1


def _serve():
    global _server
    _server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    _server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    _server.bind(("127.0.0.1", PORT))
    _server.listen(5)
    while True:
        try:
            conn, _ = _server.accept()
        except OSError:
            break
        with conn:
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                buf += chunk
            holder, done = {}, threading.Event()
            _jobs.put((json.loads(buf.decode()), holder, done))
            done.wait(600)
            conn.sendall((json.dumps(holder.get("result", {"ok": False, "error": "timeout"})) + "\n").encode())


def register():
    threading.Thread(target=_serve, daemon=True).start()
    bpy.app.timers.register(_run_on_main, persistent=True)
    print(f"Safora Bridge listening on {PORT}")


def unregister():
    if _server:
        _server.close()
    if bpy.app.timers.is_registered(_run_on_main):
        bpy.app.timers.unregister(_run_on_main)
