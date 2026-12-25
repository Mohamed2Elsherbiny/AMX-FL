"""
RAIOS-backed VR chatroom server (FastAPI + WebSocket + A-Frame).

Orchestrates the RAR moderator, XR tutor, and pedagogical evaluator agents,
committing every decision to a RAIOS kernel for traceability.
"""
import os
import json
import asyncio
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from kernel import Kernel
from agents.rar_moderator import RARModerator
from agents.vr_tutor import XRTutor
from agents.evaluator import PedagogicalEvaluator

KERNEL_ROOT = Path(__file__).resolve().parent / "kernel_state"
KERNEL_ROOT.mkdir(parents=True, exist_ok=True)

kernel = Kernel(KERNEL_ROOT)
moderator = RARModerator(kernel)
tutor = XRTutor(kernel)
evaluator = PedagogicalEvaluator(kernel)

app = FastAPI()
ROOM: Dict[str, WebSocket] = {}
TRANSCRIPT: List[Dict[str, Any]] = []

INDEX_HTML = (Path(__file__).resolve().parent / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/")
async def index():
    return HTMLResponse(INDEX_HTML)


@app.get("/api/kernel/state")
async def kernel_state():
    return {
        "kernel": kernel.summary(),
        "room_users": list(ROOM.keys()),
        "transcript_len": len(TRANSCRIPT),
    }


@app.get("/api/kernel/rdl")
async def kernel_rdl():
    return {"decisions": kernel.rdl.get("decisions", [])}


async def broadcast(message: dict):
    dead = []
    for name, ws in list(ROOM.items()):
        try:
            await ws.send_text(json.dumps(message))
        except Exception:
            dead.append(name)
    for n in dead:
        ROOM.pop(n, None)


@app.websocket("/ws/{name}")
async def websocket_endpoint(websocket: WebSocket, name: str):
    await websocket.accept()
    ROOM[name] = websocket
    await broadcast({"type": "presence", "users": list(ROOM.keys())})
    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            if msg.get("type") == "chat":
                TRANSCRIPT.append({
                    "name": name,
                    "text": msg.get("text"),
                    "ts": asyncio.get_event_loop().time(),
                })
                await broadcast({"type": "chat", "name": name, "text": msg.get("text")})
                asyncio.create_task(run_agents())
    except WebSocketDisconnect:
        ROOM.pop(name, None)
        await broadcast({"type": "presence", "users": list(ROOM.keys())})


async def run_agents():
    """RAR moderation + evaluation triggered after chat turns."""
    ctx_msgs = TRANSCRIPT[-8:]
    transcript_text = "\n".join(f"{m['name']}: {m['text']}" for m in ctx_msgs)
    try:
        intervention = await moderator.generate_intervention(transcript_text)
        avatar_msg = tutor.render(intervention)
        await broadcast({"type": "avatar", **avatar_msg})
        TRANSCRIPT.append({
            "name": "TUTOR",
            "text": avatar_msg.get("text", ""),
            "ts": asyncio.get_event_loop().time(),
        })
        feedback = await evaluator.evaluate(TRANSCRIPT)
        await broadcast({"type": "evaluation", **feedback})
    except Exception as e:
        print("[ERROR] Agent pipeline failed (online-only):", e)
        raise


if __name__ == "__main__":
    uvicorn.run("server:app", host="127.0.0.1", port=8000, reload=False)
