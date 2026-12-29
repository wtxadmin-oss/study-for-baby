"""Cache teacher-generated, non-personal fixed utterances; no child audio is uploaded."""
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import UUID,uuid4

from fastapi import HTTPException,Request
from fastapi.responses import FileResponse

from knowledge_web import KnowledgeWebError,_request

VOICE="multi_female_tuanzi_v3_uranus_bigtts"
MODEL="doubao-seed-tts-3.0"
URL=f"https://voice.cn-beijing.volces.com/api/v3/text-to-speech/{VOICE}/streaming"


def _path(text:str) -> Path | None:
    root=os.getenv("STUDY_TTS_STORAGE")
    if not root:
        return None
    key=sha256((VOICE+"\n"+MODEL+"\n"+text).encode()).hexdigest()
    return Path(root)/f"{key}.mp3"


def decode_stream(raw: bytes) -> bytes:
    chunks=[]
    final=False
    for line in raw.splitlines():
        if not line.strip():
            continue
        event=json.loads(line)
        if event.get("event")=="error":
            raise ValueError("Speech generation failed.")
        if event.get("event")=="audio":
            chunks.append(base64.b64decode(event["audio"],validate=True))
        if event.get("event")=="final":
            final=event.get("is_final") is True
    data=b"".join(chunks)
    if not final or not 100<len(data)<=393216 or not (data.startswith(b"ID3") or data[0]==255):
        raise ValueError("Incomplete or invalid audio.")
    return data


def prepare_narration(text:str) -> bool:
    path=_path(text)
    if path is None:
        return False
    if path.is_file():
        return True
    token=os.getenv("STUDY_VOLCENGINE_SPEECH_API_KEY")
    if not token or not 1<=len(text)<=160:
        return False
    body={"text":text,"model_id":MODEL,"enable_subtitle":False,
          "output_format":{"format":"mp3","sample_rate":24000}}
    try:
        raw,_,_=_request(URL,"text/plain, application/json, application/x-ndjson",
            {"X-Api-Key":token,"Content-Type":"application/json","X-Request-Id":str(uuid4())},
            body=json.dumps(body).encode(),timeout=25)
        audio=decode_stream(raw)
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix("."+uuid4().hex+".tmp")
        tmp.write_bytes(audio)
        tmp.replace(path)
        return True
    except (KnowledgeWebError,ValueError,KeyError,TypeError,OSError):
        return False


def install_family_narration(app,database,cookie_name):
    @app.get("/api/classrooms/{sid}/narration/{activity_id}")
    def narration(sid:UUID,activity_id:str,request:Request):
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        activity=room["activity"]
        if (not room["course"]["course_id"].startswith("family-") or activity["id"]!=activity_id
                or room.get("narration_local_only") or activity.get("reader_id")=="family-pdf" or not activity.get("prompt")):
            raise HTTPException(404,"Narration not available.")
        path=_path(activity["prompt"])
        if path is None or not path.is_file():
            raise HTTPException(404,"Narration not prepared.")
        return FileResponse(path,media_type="audio/mpeg")
