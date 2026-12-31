"""Byte ranges for already verified, bounded original PCM; no disk derivative."""
import re

from fastapi import Request, Response

# Browsers commonly probe with bytes=0-1 before requesting a playable range.
# Ignore unsupported multipart ranges and unrecognized/malformed units. Limit
# decimal parsing before conversion; even 16 digits exceed any bounded WAV.
SINGLE_RANGE=re.compile(r"bytes=([0-9]{0,16})-([0-9]{0,16})",re.IGNORECASE)


def verified_wav_response(request: Request, data: bytes) -> Response:
    """Call only after owner/phase/source/PCM verification succeeds."""
    headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
             "Accept-Ranges":"bytes"}
    size=len(data)
    values=request.headers.getlist("range")
    # No validators are advertised for these ephemeral responses. Any
    # If-Range condition therefore falls back to the verified full response.
    match=SINGLE_RANGE.fullmatch(values[0].strip()) if len(values)==1 and not request.headers.get("if-range") else None
    if not match or not (match[1] or match[2]):
        return Response(data,media_type="audio/wav",headers=headers)
    first,last=match.groups()
    if first:
        start=int(first)
        end=min(int(last),size-1) if last else size-1
    else:
        start=size-min(int(last),size)
        end=size-1
    if start>=size or start>end:
        headers["Content-Range"]=f"bytes */{size}"
        return Response(status_code=416,headers={**headers,"Content-Length":"0"})
    headers["Content-Range"]=f"bytes {start}-{end}/{size}"
    return Response(data[start:end+1],status_code=206,media_type="audio/wav",headers=headers)
