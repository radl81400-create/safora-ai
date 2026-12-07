"""Safora's local desktop conversation window server."""
import json
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
import uvicorn

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))
from assistant import Assistant
from brain import Brain
from media import PRESETS, generate_sound
from tools import Tools

with (SERVER / "config.json").open(encoding="utf-8") as f:
    CONFIG = json.load(f)
brain = Brain(CONFIG)
tools = Tools(CONFIG)
assistant = Assistant(brain, tools)
app = FastAPI(title="Safora AI Desktop", docs_url=None, redoc_url=None)


class ChatRequest(BaseModel):
    message: str = Field(max_length=12000)
    mode: str = "ask"
    effort: str = "standard"
    history: list[dict] = Field(default_factory=list)
    research: bool = True


class SoundRequest(BaseModel):
    preset: str


@app.get("/")
def home():
    return FileResponse(ROOT / "desktop" / "index.html")


@app.get("/api/health")
def health():
    return {"ok": True, "model": brain.model, "local_only": True,
            "sound_presets": sorted(PRESETS)}


@app.post("/api/chat")
def chat(req: ChatRequest):
    try:
        return assistant.respond(req.message, req.mode, req.effort, req.history, req.research)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=("Safora's local model is unavailable. "
                            "Start Ollama and make sure the configured model is installed. " + str(exc)[:300]))


@app.post("/api/sounds")
def make_sound(req: SoundRequest):
    try:
        path = generate_sound(req.preset, tools.out)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"preset": req.preset, "url": f"/api/sounds/{req.preset}",
            "filename": Path(path).name, "note": "Procedurally synthesized preview; quality is a starting point for iteration."}


@app.get("/api/sounds/{preset}")
def sound_file(preset: str):
    if preset not in PRESETS:
        raise HTTPException(status_code=404, detail="No such sound preset")
    path = Path(tools.out) / f"safora_{preset}.wav"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Generate this sound preview first")
    return FileResponse(path, media_type="audio/wav", filename=path.name)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(CONFIG.get("desktop_port", 8710)), log_level="warning")
