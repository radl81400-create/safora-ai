"""Bridges from Safora AI to Blender, Unity and the free image-to-3D model."""
import json
import os
import socket
import subprocess
import glob
import html
import re

import requests


def _send(host, port, payload, timeout=300):
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall((json.dumps(payload) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    return json.loads(buf.decode() or "{}")


class Tools:
    def __init__(self, cfg):
        self.cfg = cfg
        self.out = os.path.abspath(cfg.get("output_dir", "forge_output"))
        os.makedirs(self.out, exist_ok=True)

    def blender_python(self, code):
        return _send("127.0.0.1", self.cfg.get("blender_port", 9876),
                     {"type": "exec", "code": code})

    def blender_export(self, path):
        path = path or os.path.join(self.out, "model.glb")
        code = (
            "import bpy\n"
            "safora_prepare_export()\n"
            f"bpy.ops.export_scene.gltf(filepath=r'{path}', export_format='GLB')\n"
            f"print('exported {path}')\n"
        )
        res = self.blender_python(code)
        res["path"] = path
        return res

    def unity(self, command):
        return _send("127.0.0.1", self.cfg.get("unity_port", 6400), command)

    def image_to_3d(self, image):
        """Runs the free, open-source image-to-3D model on your GPU.
        Command is set in config.json (TripoSR by default)."""
        job_out = os.path.join(self.out, "img3d_" + os.path.splitext(os.path.basename(image))[0])
        os.makedirs(job_out, exist_ok=True)
        cmd = [c.format(image=image, out=job_out) for c in self.cfg["image_to_3d_cmd"]]
        p = subprocess.run(cmd, cwd=self.cfg.get("image_to_3d_dir") or None,
                           capture_output=True, text=True, timeout=3600)
        models = glob.glob(os.path.join(job_out, "**", "*.glb"), recursive=True) + \
                 glob.glob(os.path.join(job_out, "**", "*.obj"), recursive=True)
        return {"ok": p.returncode == 0 and bool(models), "models": models,
                "log": (p.stdout + p.stderr)[-1500:]}

    def web_search(self, query):
        """Free web search (DuckDuckGo HTML, no key, no credits)."""
        r = requests.get("https://html.duckduckgo.com/html/", params={"q": query},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        links = re.findall(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', r.text)
        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', r.text, re.S)
        clean = lambda x: html.unescape(re.sub("<.*?>", "", x)).strip()
        results = [{"title": clean(ti), "url": u, "snippet": clean(snippets[i]) if i < len(snippets) else ""}
                   for i, (u, ti) in enumerate(links[:5])]
        return {"ok": bool(results), "results": results}
