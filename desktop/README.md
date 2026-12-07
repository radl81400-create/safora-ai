# Safora desktop MVP

From the repository root, run `python desktop_app.py`. It opens a native window when optional `pywebview` is installed; otherwise it opens the local Safora page in your default browser. Optional native shell: `python -m pip install -r desktop/requirements.txt`.

Safora uses the configured local Ollama model. Ask answers without project changes; Plan develops ideas without project changes; Build discusses implementation, while the existing Unity/Blender builder remains a separate workflow. Effort levels affect prompting and time, not guaranteed model quality.

When uncertain, Safora can use the existing free DuckDuckGo search tool. If still uncertain, it prepares copyable prompts for ChatGPT, Claude, Gemini, Perplexity, or Alexa. It does not silently transmit prompts to those services; some services need an account and API automation may cost money.

The sound-effects panel creates short procedural WAV sketches offline (coin, laser, jump, impact, whoosh, success). These are editable starting points, not studio-quality guarantees. Animation generation continues to rely on the repository's existing Blender animation helpers and your local Blender installation; no system can promise perfect animation automatically.

The desktop server binds to `127.0.0.1` and uses port 8710 by default. It requires the packages in `server/requirements.txt`, plus the configured Ollama model for chat. The procedural WAV generator itself uses only Python's standard library.
