"""Optional classroom media gateway. Media is processed in memory and never persisted."""
import asyncio
import base64
import binascii
import json
import os
from threading import Event
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from knowledge_web import _request
import local_classroom_speech as local_speech
import private_speech
from curriculum import UNIT_OBJECT_PREFIX

MAX_MEDIA = 400_000
MIMES = {"speech": {"audio/webm", "audio/mp4", "audio/ogg"}, "vision": {"image/jpeg"}}


class MediaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["speech", "vision"]
    consent: Literal[True]
    mime: str
    payload: str = Field(max_length=540_000)


class LocalSpeechRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["speech"]
    consent: Literal[True]
    activity_id: str = Field(min_length=1,max_length=100)
    private_ticket: str | None = Field(default=None,pattern=r"^[A-Za-z0-9_-]{43}$")
    conversation_revision: str | None = Field(default=None,pattern=r"^[0-9]{1,19}$")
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
    if activity.get("unit_object") or str(room.get("phase","")).startswith(UNIT_OBJECT_PREFIX):
        return False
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
        if kind=="speech" and private_speech.requested():
            return False  # No silent external speech fallback in this mode.
        if kind == "vision":
            room = await current_room(sid, request)
            if not room or not ball_cloud_activity(room):
                return False
        return bool(guardian_media_allowed and await asyncio.to_thread(
            guardian_media_allowed,sid,request,kind))

    def local_host(request):
        # User's private loopback runtime only. No hosted/public or provider
        # fallback even if another media capability is configured.
        return (request.url.hostname in {"localhost","127.0.0.1","::1"} and
                request.client is not None and request.client.host in {"127.0.0.1","::1"})

    def native_mode(request):
        if private_speech.enabled_for(request):
            return "private_server"
        if local_host(request) and local_speech.configured():
            return "own_computer"
        return None

    async def local_turn_allowed(sid, request, activity_id=None, mode=None):
        actual=native_mode(request)
        if not actual or (mode is not None and actual!=mode):
            return False
        room=await current_room(sid,request)
        activity=(room or {}).get("activity") or {}
        return bool(activity.get("kind") in {"speaking","reading","workbook","pupil_activity"} and room["phase"]==activity.get("id")
                    and (activity_id is None or activity_id==activity["id"])
                    and await permitted(sid,request,"private_speech" if actual=="private_server" else "local_speech"))

    async def choice_turn_allowed(sid, request, activity_id=None, mode=None):
        # Device and server choices require distinct guardian grants.
        actual=native_mode(request)
        if not actual or (mode is not None and actual!=mode):
            return False
        room=await current_room(sid,request)
        activity=(room or {}).get("activity") or {}
        return bool(room and not room.get("caption_source_missing") and
                    private_speech.choice_activity(activity) and room["phase"]==activity.get("id")
                    and (activity_id is None or activity_id==activity["id"])
                    and await permitted(sid,request,"private_choice_speech" if actual=="private_server" else "choice_speech"))

    @app.get("/api/classrooms/{sid}/media")
    async def capabilities(sid: UUID, request: Request):
        if not await current_room(sid,request):
            raise HTTPException(404,"Classroom unavailable")
        result={kind: bool(provider(kind)) and await permitted(sid,request,kind) for kind in MIMES}
        result["local_speech"]=await local_turn_allowed(sid,request)
        if result["local_speech"] and native_mode(request)=="private_server":
            result["local_speech_target"]="private_server"
        if await choice_turn_allowed(sid,request):
            result["choice_speech"]=True
            if native_mode(request)=="private_server":
                result["choice_speech_target"]="private_server"
        return result

    @app.get("/api/classrooms/{sid}/media/conversation")
    async def conversation_capability(sid:UUID,request:Request,activity_id:str):
        room=await current_room(sid,request)
        if not room:
            raise HTTPException(404,"Classroom unavailable.")
        activity=room.get("activity") or {}
        mode=native_mode(request)
        if (not mode or activity.get("kind")!="reading" or room["phase"]!=activity_id
                or activity.get("id")!=activity_id or not await local_turn_allowed(sid,request,activity_id,mode)):
            return {"available":False}
        revision=await asyncio.to_thread(private_speech.ungraded_revision,database,sid,activity_id,
            request.cookies.get(cookie_name(sid)),mode)
        return {"available":True,"target":mode,"revision":revision} if revision is not None else {"available":False}

    @app.websocket("/api/classrooms/{sid}/media/local-speech")
    async def local_turn(socket:WebSocket,sid:UUID):
        await native_turn(socket,sid,False)

    @app.websocket("/api/classrooms/{sid}/media/choice-speech")
    async def choice_turn(socket:WebSocket,sid:UUID):
        await native_turn(socket,sid,True)

    async def native_turn(socket:WebSocket,sid:UUID,choice:bool):
        allowed=choice_turn_allowed if choice else local_turn_allowed
        scheme="https" if socket.url.scheme=="wss" else "http"
        expected=f"{scheme}://{socket.url.netloc}"
        mode=native_mode(socket)
        if socket.headers.get("origin")!=expected or not mode or not await allowed(sid,socket,mode=mode):
            await socket.close(code=1008)
            return
        await socket.accept()
        cancel=Event()
        worker=watcher=None
        try:
            raw=await asyncio.wait_for(socket.receive_text(),15)
            if len(raw)>545_000:
                raise ValueError("Request too large.")
            item=LocalSpeechRequest.model_validate_json(raw)
            config=local_speech.private_configured() if mode=="private_server" else local_speech.configured()
            if not config or not await allowed(sid,socket,item.activity_id,mode):
                raise ValueError("Current activity and specific guardian permission required.")
            authorization=None
            browser_cookie=socket.cookies.get(cookie_name(sid))
            revision=None
            if item.conversation_revision is not None:
                room=await current_room(sid,socket)
                if choice or not room or (room.get("activity") or {}).get("kind")!="reading":
                    raise ValueError("Conversation speech requires the active original reading page.")
            if not choice:
                revision=await asyncio.to_thread(private_speech.ungraded_revision,database,sid,item.activity_id,browser_cookie,mode)
                if revision is None or (item.conversation_revision is not None and item.conversation_revision!=revision):
                    raise ValueError("Native speech consent changed.")
            if mode=="private_server":
                authorization=await asyncio.to_thread(private_speech.consume_ticket,database,sid,item.activity_id,item.private_ticket,browser_cookie,choice=choice)
                if not authorization:
                    raise ValueError("Current guardian ticket required.")
            elif item.private_ticket is not None:
                raise ValueError("Private server ticket is not valid in own-computer mode.")
            worker=asyncio.create_task(asyncio.to_thread(local_speech.recognize,item.payload,item.mime,config,cancel))
            watcher=asyncio.create_task(socket.receive())
            done,_=await asyncio.wait({worker,watcher},return_when=asyncio.FIRST_COMPLETED)
            if watcher in done:
                # A disconnected browser (or excess message) must not get
                # results; signal the bounded local child process to stop.
                cancel.set()
                await worker
                return
            result=worker.result()
            if (not await allowed(sid,socket,item.activity_id,mode) or
                (not choice and revision!=await asyncio.to_thread(private_speech.ungraded_revision,database,sid,item.activity_id,browser_cookie,mode)) or
                (mode=="private_server" and not await asyncio.to_thread(private_speech.still_authorized,database,sid,item.activity_id,authorization,browser_cookie,choice=choice))):
                result={"status":"unverified"}
            await socket.send_json(result)
        except WebSocketDisconnect:
            return
        except (ValidationError, ValueError, binascii.Error, TimeoutError, KeyError, TypeError,
                local_speech.Unverified,local_speech.Cancelled):
            await socket.send_json({"status":"unverified"})
        finally:
            cancel.set()
            if watcher:
                watcher.cancel()
                await asyncio.gather(watcher,return_exceptions=True)
            if worker and not worker.done():
                await asyncio.gather(worker,return_exceptions=True)
            try:
                await socket.close()
            except (RuntimeError,WebSocketDisconnect,OSError):
                pass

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
