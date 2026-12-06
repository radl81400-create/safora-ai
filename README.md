# Safora AI — free AI game builder for Unity + Blender

100% free, no credits, no API keys. Everything runs on your own PC.

## Install with one command

Open **PowerShell** on your Windows PC and run:

```powershell
irm https://raw.githubusercontent.com/radl81400-create/safora-ai/main/install.ps1 | iex
```

It downloads Safora AI and everything it needs (Git, Python, Ollama, the Safora model, TripoSR), finds Blender and Unity, installs the Blender add-on, and adds the `safora` command. Then:

```
safora unity C:\path\to\YourGame    # connect a Unity project (once)
safora                                # wake Safora up (asks for your access code)
safora update                         # get the newest version
safora worker http://<main-PC-IP>:8700   # on an extra PC: join as a helper computer
```

### Publishing it (one time, free)
The command downloads from GitHub, so put this folder there first:
1. Make a free account at github.com and create a public repo named `safora-ai`.
2. Upload everything in this folder to it (drag and drop on the repo page works).
3. Upload must keep `install.ps1` at the top level of the repo (not inside a subfolder).

Now anyone with the command can install Safora, and each copy still needs its own access code.

## What you need
- A Windows/Linux PC (a phone or tablet can't run Unity or Blender).
- NVIDIA GPU with 8 GB+ VRAM recommended (12 GB+ for the best models).
- Free software: Python 3.10+, Blender 3.6+, Unity 2022+ (Personal is free), Ollama.

## Manual install (if you prefer)
1. **Safora AI (the brain, one model):** install Ollama from ollama.com, then in `server/` run:
   `ollama pull qwen2.5-coder:14b` then `ollama create safora -f Modelfile`
   (Weaker GPU? Change the FROM line in `Modelfile` to `qwen2.5-coder:7b`.)
2. **Image-to-3D (free, TripoSR):** `git clone https://github.com/VAST-AI-Research/TripoSR C:/Safora/TripoSR`,
   then `pip install -r requirements.txt` inside it. Paths live in `server/config.json`.
3. **Blender:** Edit → Preferences → Add-ons → Install → pick `blender_addon/safora_bridge.py`, enable it. Keep Blender open.
4. **Unity:** copy `unity/Editor/SaforaBridge.cs` to `Assets/Editor/` in your project. In Package Manager add
   `com.unity.cloud.gltfast` (free) so .glb models import. Use the HDRP template for photorealism.
5. **Sprite:** `pip install -r sprite/requirements.txt`, and set `blender_exe`, `unity_exe` and `unity_project` in `server/config.json`.
6. **Safora server:** `cd server && pip install -r requirements.txt && python app.py`
   The terminal asks for your **Safora access code** (first run: you create it). Nothing starts until it's right. Forgot it? `python app.py --reset-code`.
7. Open `http://localhost:8700` — or from your phone/tablet on the same Wi‑Fi, `http://<PC-IP>:8700`. Enter the 6-digit pairing code the terminal shows (new every start).

## Helper Saforas (sub agents, up to 553)
- **Unlock:** in Safora's terminal type `Get access to sub agents//get now`. You can type it, or let Safora do it: when a job is big, the sprite says "Need help! brb", leaves its laptop open at the top of the screen with a brb note, climbs down your app windows ledge by ledge to its terminal, opens it, types the command with real key presses and hits Enter, then jetpacks back to its laptop. It's remembered after that.
- **What a helper is:** a full Safora that takes one piece of the job (a model, a prop, an animation). Each has its **own computer**: its own private Blender running in the background with its own scene file, and its own folder. Helpers can't touch Unity; they hand their .glb files to the main Safora, which puts everything into Unity.
- **How many:** up to **553 at once**. Your GPU decides how many work at the same moment (`"swarm": {"parallel": 4}` in `server/config.json`); the rest wait in line. Add real extra computers with `safora worker http://<main-PC-IP>:8700` on any other PC that has Safora installed; it picks up waiting helpers and runs them on its own GPU and Blender, then sends the files back.
- **Every helper gets a different job:** Safora starts each job by writing a task board (every model, material, rig, animation, script, lighting setup and test). Pieces that can be built at the same time are handed out automatically, each to a new helper with the role that piece needs: 🧊 modeler, 🎨 material artist, 🦴 rigger, 🎬 animator, 🌲 environment artist, 💡 lighting artist, 💻 gameplay programmer, 🔎 researcher, 🧪 tester. Each role has its own know-how and its own "done" rule (a finished .glb, .cs, lighting file or report).
- **10 double-checks:** when a helper thinks it's done, it has to pass 10 checks: files exist, models re-import cleanly in a fresh separate Blender, transforms and real-world scale are sane, every mesh has a material, animations/skeleton present (or a game-friendly polygon count), C# is well-formed, then four strict self-reviews (task fully done, hidden bugs, performance, ready for Unity). Any fail sends it back to fix, and all 10 run again (up to 5 rounds).
- **Report, then next job:** when a helper passes its checks it reports to the main Safora ("Helper #4 (animator): done with the wolf run cycle, passed 10/10 checks, files: wolf.glb, ready for more work"). The report shows in Safora's inbox, the Agents tab and as a note by the desktop sprite. Then the helper grabs the next open job on the board itself (switching role if needed) instead of shutting down. Helpers with nothing to do wait 10 minutes for new work before retiring, and Safora hands new tasks to waiting helpers before spawning new ones.
- **Works hard:** Safora can't finish until every board item is imported into Unity and verified with proof, all helpers are done, and, if more than a quarter of the time is left, it has done up to 3 polish passes first.
- **Watch them:** the **Agents** tab shows every helper with a mini Safora, its task, which computer it's on, its steps and files, with Stop buttons, and you can send helpers out yourself. The desktop sprite shows an "x12" badge for how many are out. In the terminal, type `agents` to list them or `help` for commands.

## How it works
- **Hand-drawn look:** Safora is a little ink-drawn space bot: a helmet with glowing LED visor eyes that change with its mood, a scarf streaming in the wind, a twin-flame jetpack and a sprout antenna. Outlines wobble like a sketchbook animation.
- **Its own laptop, facing it:** while working, the laptop's back faces you with a glowing S logo; the screen lights Safora's visor in the colour of the job (green coding, orange animating, cyan modeling, yellow searching), fingertips tap over the lid and symbols drift up.
- **Safora sprite:** press Summon Safora. A robot pops out of the browser, scans your desktop, opens Blender and Unity if needed, grabs each window by its title bar and throws it into place side by side.
- **One model, double thinking:** Safora plans an action, then reviews its own plan and fixes it. Only the reviewed action runs.
- **Blender:** Safora writes and runs Python inside Blender to model scenes and characters, then exports .glb.
- **Pictures:** upload one and Safora turns it into a 3D model first, then refines it in Blender.
- **Sprite's own computer:** while Safora works, the sprite stays on your desktop. When it codes, models, animates or searches, it flies to the top of the screen, pulls out its own laptop and types with moving fingers; the laptop shows the real code, a spinning model, a walking figure on a timeline, or the search. Thinking or building, it hovers top right; idle, it naps in the corner.
- **Code tab:** watch the code being written live, plus every earlier snippet and whether it worked.
- **Computer tab:** shows exactly what Safora is doing (animating, making a 3D model, coding, searching the web, thinking, building in Unity) with a live mini Safora typing on its laptop. The live view follows Safora into Blender or Unity: watch it build the model, and when it animates, the new animation plays on loop in Blender's viewport so you can watch it full time. Switch to Blender, Unity or the whole screen anytime.
- **Free web search:** Safora can look up techniques and references (no key, no credits).
- **Animation (Blender + Unity):** Safora rigs characters with a humanoid skeleton and skin weights, then animates walk, run, idle, jump or any custom move, plus props like doors and cars. Clips export with the model; in Unity it builds an Animator with a trigger per clip, writes the controller script and hooks it to player input.
- **Unity:** Safora imports models, places objects, adds lights, writes C# gameplay scripts and saves the scene.
- **Clock + time limit:** the server reads the PC's system clock every step; when the limit hits, it saves the Unity scene and stops.
- **Keeps working with your device off:** the work runs on the PC. Turn off your phone or close the browser and it keeps going. If the PC restarts, jobs resume from saved progress.

## Honest limits
- Quality depends on your GPU and the free models. Expect to polish assets by hand.
- The PC itself must stay on (sleep disabled) for work to continue.
