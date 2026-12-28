"""Optional classroom media gateway. Media is processed in memory and never persisted."""
import asyncio
import base64
import binascii
import json
import os
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from knowledge_web import _request

MAX_MEDIA = 400_000
MIMES = {"speech": {"audio/webm", "audio/mp4", "audio/ogg"}, "vision": {"image/jpeg"}}


class MediaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["speech", "vision"]
    consent: Literal[True]
    mime: str
    payload: str = Field(max_length=540_000)


class SpeechResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=300)
    confidence: float = Field(ge=0, le=1)


class VisionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Literal["ball","other","uncertain"]
    confidence: float = Field(ge=0, le=1)


def provider(kind):
    prefix = "STUDY_MEDIA_" + kind.upper()
    url, key = os.getenv(prefix + "_URL"), os.getenv(prefix + "_KEY")
    return (url, key) if url and key and "\r" not in key and "\n" not in key else None


def process(message):
    if message.mime not in MIMES[message.kind]:
        raise ValueError("Unsupported media.")
    data = base64.b64decode(message.payload, validate=True)
    if not 0 < len(data) <= MAX_MEDIA:
        raise ValueError("Invalid media length.")
    config = provider(message.kind)
    if not config:
        raise ValueError("Media provider disabled.")
    url, key = config
    # Pinned public HTTPS transport rejects private addresses and redirects.
    raw, _, _ = _request(url,"application/json",{"Authorization":f"Bearer {key}",
        "Content-Type":message.mime},body=data)
    result = (SpeechResult if message.kind=="speech" else VisionResult).model_validate_json(raw)
    if result.confidence < .70:
        return {"status":"unverified"}
    return {"status":"observed","observation":result.model_dump()}


def ball_cloud_activity(room):
    # Legacy camera steps omit kind/target; authored steps must explicitly
    # match the only target understood by the configured cloud classifier.
    activity = room.get("activity") or {}
    return (room.get("phase") == "vision" or
            (room.get("phase") == activity.get("id") and
             activity.get("kind") == "vision" and activity.get("target") == "ball"))


def install_media(app, database, cookie_name, guardian_media_allowed=None):
    async def current_room(sid, request):
        try:
            return await asyncio.to_thread(database.restore,sid,request.cookies.get(cookie_name(sid)),
                                           require_browser_token=True)
        except HTTPException:
            return None

    async def permitted(sid, request, kind):
        # A browser checkbox is a per-use acknowledgement, not identity or guardian authorization.
        if kind == "vision":
            room = await current_room(sid, request)
            if not room or not ball_cloud_activity(room):
                return False
        return bool(guardian_media_allowed and await asyncio.to_thread(
            guardian_media_allowed,sid,request,kind))

    @app.get("/api/classrooms/{sid}/media")
    async def capabilities(sid: UUID, request: Request):
        if not await current_room(sid,request):
            raise HTTPException(404,"Classroom unavailable")
        return {kind: bool(provider(kind)) and await permitted(sid,request,kind) for kind in MIMES}

    @app.websocket("/api/classrooms/{sid}/media/live")
    async def live(socket: WebSocket, sid: UUID):
        scheme = "https" if socket.url.scheme == "wss" else "http"
        expected = os.getenv("STUDY_PUBLIC_ORIGIN") or f"{scheme}://{socket.url.netloc}"
        if socket.headers.get("origin") != expected or not await current_room(sid,socket):
            await socket.close(code=1008)
            return
        if not any([await permitted(sid,socket,kind) for kind in MIMES]):
            await socket.close(code=1008)
            return
        await socket.accept()
        try:
            raw = await asyncio.wait_for(socket.receive_text(),15)
            if len(raw)>545_000:
                raise ValueError("Request too large.")
            item = MediaRequest.model_validate_json(raw)
            if not await permitted(sid,socket,item.kind):
                raise ValueError("Guardian authorization required.")
            await socket.send_json(await asyncio.to_thread(process,item))
        except WebSocketDisconnect:
            return
        except (ValidationError, ValueError, binascii.Error, TimeoutError, KeyError, TypeError):
            await socket.send_json({"status":"unverified"})
        await socket.close()
