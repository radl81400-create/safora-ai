// Put this file in your Unity project at Assets/Editor/SaforaBridge.cs
// It starts automatically when the Unity Editor opens and lets Safora AI
// import models, place objects, write scripts, animate and save scenes.
using System;
using System.Collections.Concurrent;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Linq;
using UnityEditor;
using UnityEditor.Animations;
using UnityEditor.SceneManagement;
using UnityEngine;

[InitializeOnLoad]
public static class SaforaBridge
{
    const int Port = 6400;
    static TcpListener listener;
    static readonly ConcurrentQueue<Action> mainThread = new ConcurrentQueue<Action>();

    [Serializable]
    class Cmd
    {
        public string cmd, name, target, path, code, primitive, clip;
        public float[] position, rotation, scale, keys;
        public bool loop = true;
    }

    [Serializable]
    class Reply { public bool ok; public string message; }

    static SaforaBridge()
    {
        EditorApplication.update += Pump;
        new Thread(Listen) { IsBackground = true }.Start();
    }

    static void Pump()
    {
        while (mainThread.TryDequeue(out var a)) a();
    }

    static void Listen()
    {
        try
        {
            listener = new TcpListener(IPAddress.Loopback, Port);
            listener.Start();
            Debug.Log("Safora Bridge listening on " + Port);
            while (true)
            {
                var client = listener.AcceptTcpClient();
                new Thread(() => Handle(client)) { IsBackground = true }.Start();
            }
        }
        catch (Exception e) { Debug.LogWarning("Safora Bridge stopped: " + e.Message); }
    }

    static void Handle(TcpClient client)
    {
        using (client)
        {
            var stream = client.GetStream();
            var reader = new StreamReader(stream, Encoding.UTF8);
            var line = reader.ReadLine();
            var cmd = JsonUtility.FromJson<Cmd>(line);
            var done = new ManualResetEvent(false);
            var reply = new Reply();
            mainThread.Enqueue(() =>
            {
                try { reply.message = Execute(cmd); reply.ok = true; }
                catch (Exception e) { reply.ok = false; reply.message = e.ToString(); }
                done.Set();
            });
            done.WaitOne(300000);
            var bytes = Encoding.UTF8.GetBytes(JsonUtility.ToJson(reply) + "\n");
            stream.Write(bytes, 0, bytes.Length);
        }
    }

    static Vector3 V(float[] a, Vector3 d) => a != null && a.Length == 3 ? new Vector3(a[0], a[1], a[2]) : d;

    static string Execute(Cmd c)
    {
        switch (c.cmd)
        {
            case "import_model":
            {
                Directory.CreateDirectory("Assets/Forge/Models");
                var dest = "Assets/Forge/Models/" + Path.GetFileName(c.path);
                File.Copy(c.path, dest, true);
                AssetDatabase.ImportAsset(dest);
                var asset = AssetDatabase.LoadAssetAtPath<GameObject>(dest);
                if (asset == null) return "Imported " + dest + " (add glTFast package to load .glb)";
                var go = (GameObject)PrefabUtility.InstantiatePrefab(asset);
                go.name = string.IsNullOrEmpty(c.name) ? asset.name : c.name;
                Place(go, c);
                return "Placed " + go.name;
            }
            case "create_object":
            {
                var type = (PrimitiveType)Enum.Parse(typeof(PrimitiveType), string.IsNullOrEmpty(c.primitive) ? "Cube" : c.primitive, true);
                var go = GameObject.CreatePrimitive(type);
                go.name = c.name ?? type.ToString();
                Place(go, c);
                return "Created " + go.name;
            }
            case "set_transform":
            {
                var go = GameObject.Find(c.name) ?? throw new Exception("Not found: " + c.name);
                Place(go, c);
                return "Moved " + c.name;
            }
            case "add_light":
            {
                var go = new GameObject(c.name ?? "Safora Light");
                var l = go.AddComponent<Light>();
                l.type = LightType.Directional;
                l.shadows = LightShadows.Soft;
                Place(go, c);
                return "Added light";
            }
            case "create_script":
            {
                Directory.CreateDirectory("Assets/Forge/Scripts");
                var file = "Assets/Forge/Scripts/" + c.name + ".cs";
                File.WriteAllText(file, c.code);
                AssetDatabase.Refresh();
                return "Wrote " + file + " (Unity will compile it)";
            }
            case "add_component":
            {
                // name = object, code = component type (your script or e.g. Rigidbody, CharacterController)
                var go = GameObject.Find(c.name) ?? throw new Exception("Not found: " + c.name);
                var type = FindType(c.code) ?? throw new Exception("Type not found (still compiling?): " + c.code);
                go.AddComponent(type);
                EditorSceneManager.MarkSceneDirty(go.scene);
                return "Added " + c.code + " to " + c.name;
            }
            case "setup_animator":
            {
                // name = object in scene, path = model asset (Assets/Forge/Models/x.glb)
                var go = GameObject.Find(c.name) ?? throw new Exception("Not found: " + c.name);
                var clips = AssetDatabase.LoadAllAssetsAtPath(c.path).OfType<AnimationClip>()
                    .Where(a => !a.name.StartsWith("__preview__")).ToList();
                if (clips.Count == 0) throw new Exception("No animation clips in " + c.path);
                var ctrl = MakeController(c.name, clips);
                var anim = go.GetComponent<Animator>() ?? go.AddComponent<Animator>();
                anim.runtimeAnimatorController = ctrl;
                EditorSceneManager.MarkSceneDirty(go.scene);
                return "Animator on " + c.name + " with: " + string.Join(", ", clips.Select(a => a.name));
            }
            case "create_animation_clip":
            {
                // name = object, clip = clip name, keys = [t,px,py,pz,rx,ry,rz, ...]
                var go = GameObject.Find(c.name) ?? throw new Exception("Not found: " + c.name);
                if (c.keys == null || c.keys.Length % 7 != 0) throw new Exception("keys must be groups of 7");
                var clip = new AnimationClip { name = c.clip ?? "Clip" };
                string[] props = { "m_LocalPosition.x", "m_LocalPosition.y", "m_LocalPosition.z",
                                   "localEulerAnglesRaw.x", "localEulerAnglesRaw.y", "localEulerAnglesRaw.z" };
                for (int p = 0; p < 6; p++)
                {
                    var curve = new AnimationCurve();
                    for (int i = 0; i < c.keys.Length; i += 7) curve.AddKey(c.keys[i], c.keys[i + 1 + p]);
                    clip.SetCurve("", typeof(Transform), props[p], curve);
                }
                var settings = AnimationUtility.GetAnimationClipSettings(clip);
                settings.loopTime = c.loop;
                AnimationUtility.SetAnimationClipSettings(clip, settings);
                Directory.CreateDirectory("Assets/Forge/Anim");
                AssetDatabase.CreateAsset(clip, "Assets/Forge/Anim/" + clip.name + ".anim");
                var anim = go.GetComponent<Animator>() ?? go.AddComponent<Animator>();
                var existing = anim.runtimeAnimatorController as AnimatorController;
                if (existing == null) anim.runtimeAnimatorController = MakeController(c.name, new System.Collections.Generic.List<AnimationClip> { clip });
                else AddClip(existing, clip);
                EditorSceneManager.MarkSceneDirty(go.scene);
                return "Clip " + clip.name + " on " + c.name;
            }
            case "save_scene":
            {
                var scene = EditorSceneManager.GetActiveScene();
                if (string.IsNullOrEmpty(scene.path))
                {
                    Directory.CreateDirectory("Assets/Forge/Scenes");
                    EditorSceneManager.SaveScene(scene, "Assets/Forge/Scenes/ForgeScene.unity");
                }
                else EditorSceneManager.SaveScene(scene);
                return "Scene saved";
            }
            case "get_scene":
            {
                var sb = new StringBuilder();
                foreach (var go in EditorSceneManager.GetActiveScene().GetRootGameObjects())
                    sb.Append(go.name).Append(" @ ").Append(go.transform.position).Append('\n');
                return sb.ToString();
            }
            default:
                throw new Exception("Unknown cmd " + c.cmd);
        }
    }

    static AnimatorController MakeController(string name, System.Collections.Generic.List<AnimationClip> clips)
    {
        Directory.CreateDirectory("Assets/Forge/Anim");
        var ctrl = AnimatorController.CreateAnimatorControllerAtPath("Assets/Forge/Anim/" + name + ".controller");
        foreach (var clip in clips) AddClip(ctrl, clip);
        var idle = ctrl.layers[0].stateMachine.states.FirstOrDefault(s => s.state.name.ToLower().Contains("idle"));
        if (idle.state != null) ctrl.layers[0].stateMachine.defaultState = idle.state;
        AssetDatabase.SaveAssets();
        return ctrl;
    }

    static void AddClip(AnimatorController ctrl, AnimationClip clip)
    {
        var state = ctrl.AddMotion(clip);
        ctrl.AddParameter(clip.name, AnimatorControllerParameterType.Trigger);
        var t = ctrl.layers[0].stateMachine.AddAnyStateTransition(state);
        t.AddCondition(AnimatorConditionMode.If, 0, clip.name);
        t.duration = 0.15f;
        t.canTransitionToSelf = false;
    }

    static Type FindType(string name)
    {
        foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
        {
            var t = asm.GetTypes().FirstOrDefault(x => x.Name == name && typeof(Component).IsAssignableFrom(x));
            if (t != null) return t;
        }
        return null;
    }

    static void Place(GameObject go, Cmd c)
    {
        go.transform.position = V(c.position, go.transform.position);
        go.transform.eulerAngles = V(c.rotation, go.transform.eulerAngles);
        go.transform.localScale = V(c.scale, go.transform.localScale);
        EditorSceneManager.MarkSceneDirty(go.scene);
    }
}
