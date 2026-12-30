#!/usr/bin/env python3
"""A speaker for the video engine on the Gemini API (gemini-3.8-flash-tts). Standard library only.

Not part of the engine: the engine calls whatever POPOST_TTS_CMD names (see src/video/voice/index.ts).

    export GEMINI_API_KEY=...
    export POPOST_TTS_CMD="python3 -I <repo>/skills/popost/tools/video/tts-gemini/tts.py --words"

Called as: tts.py [--words] [--model NAME] <text.txt> <out.wav> [voice] [speed]
  voice    a voice name or id, and after a colon how it speaks: "Sulafat" or "Sulafat:warm teacher, unhurried"
           (default POPOST_TTS_VOICE, else Kore)
  speed    1.0 is normal; another speed is made with ffmpeg, the pitch kept
  --words  also writes <out.wav>.words.json, the time of every word, heard by gemini-transcribe-1 (a second request)
Or as:     tts.py --voices [language] [gender]     lists the voices, e.g. --voices ar-EG female
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# Speech generation and transcription are served by v1beta only.
API = "https://generativelanguage.googleapis.com/v1beta/"
SPEAKS = "gemini-3.8-flash-tts"
HEARS = "gemini-transcribe-1"
TRIES = 4
LONGEST_WAIT = 60.0


class Failed(Exception):
    """What went wrong, in one line for the user."""


def reason(error: urllib.error.HTTPError) -> str:
    raw = error.read().decode("utf-8", "replace")
    try:
        body = json.loads(raw)
        body = body[0] if isinstance(body, list) else body
        return " ".join(str(body["error"]["message"]).split())[:400]
    except (ValueError, KeyError, IndexError, TypeError):
        return " ".join(raw.split())[:200] or str(error.reason)


def call(path: str, body: dict | None = None) -> dict:
    """One API call. A limit or a server error is tried again; a refused request is not."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise Failed("GEMINI_API_KEY is not set: create a key at https://aistudio.google.com/apikey")
    data = None if body is None else json.dumps(body).encode()
    headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
    for attempt in range(1, TRIES + 1):
        wait = 2.0**attempt
        try:
            with urllib.request.urlopen(urllib.request.Request(API + path, data=data, headers=headers), timeout=300) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            why = f"Gemini answered {e.code}: {reason(e)}"
            if e.code != 429 and e.code < 500:
                raise Failed(why) from None
            try:
                wait = max(wait, float(e.headers.get("Retry-After") or 0))
            except ValueError:
                pass
        except (OSError, ValueError) as e:
            why = f"Gemini could not be reached: {e}"
        if attempt == TRIES or wait > LONGEST_WAIT:
            raise Failed(why)
        time.sleep(wait)
    raise AssertionError("unreachable")


def ask(model: str, content: dict, config: dict, **more: object) -> list[dict]:
    """The content the model answered with. store: False, so that Google keeps no copy of the interaction."""
    answer = call("interactions", {
        "model": model, "store": False, "generation_config": config,
        "input": [{"type": "user_input", "content": [content]}], **more,
    })
    status = answer.get("status", "completed")
    if status != "completed":
        raise Failed(f"{model} did not finish (status: {status}); a shorter text may help")
    return [c for s in answer.get("steps") or [] if s.get("type") == "model_output" for c in s.get("content") or []]


def speak(text: str, voice: str, style: str, model: str) -> bytes:
    # The text is read word for word; how to say it goes into the metadata, or it would be spoken too.
    said: dict = {"type": "text", "text": text}
    if style:
        said["annotations"] = [{"type": "speech_metadata", "style": style}]
    answer = ask(model, said, {"speech_config": [{"voice": voice}]}, response_format={"type": "audio", "mime_type": "audio/wav"})
    audio = [c["data"] for c in answer if c.get("type") == "audio" and c.get("data")]
    wav = base64.b64decode(audio[-1]) if audio else b""
    if not wav.startswith(b"RIFF"):
        raise Failed(f"{model} returned no WAV audio")
    return wav


def at_speed(wav: bytes, speed: float, out: str) -> None:
    if speed == 1:
        with open(out, "wb") as fh:
            fh.write(wav)
        return
    ffmpeg = os.environ.get("POPOST_FFMPEG") or "ffmpeg"
    try:
        r = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", "pipe:0", "-af", f"atempo={speed}", "-c:a", "pcm_s16le", "-f", "wav", out],
                           input=wav, capture_output=True, check=False)
    except OSError as e:
        raise Failed(f"ffmpeg, needed for a speed other than 1, could not be started: {e}") from None
    if r.returncode:
        raise Failed("ffmpeg could not change the speed: " + " ".join(r.stderr.decode("utf-8", "replace").split())[:200])


def hear(file: str) -> list[dict]:
    with open(file, "rb") as fh:
        audio = {"type": "audio", "data": base64.b64encode(fh.read()).decode(), "mime_type": "audio/wav"}
    answer = ask(HEARS, audio, {"transcription_config": {"mode": {"type": "verbatim", "timestamp_granularities": ["word"]}}})
    return [
        {"text": w["text"], "start": float(w["start_offset"].rstrip("s")), "end": float(w["end_offset"].rstrip("s"))}
        for c in answer for w in c.get("annotations") or []
        if w.get("type") == "word_info" and w.get("text") and w.get("start_offset") and w.get("end_offset")
    ]


def list_voices(filters: list[str]) -> None:
    query = [("page_size", "1000"), *zip(("language_code", "gender"), filters)]
    token = ""
    while True:
        page = call("voices?" + urllib.parse.urlencode([*query, *([("page_token", token)] if token else [])]))
        for v in page.get("voices") or []:
            print("\t".join(str(v.get(k) or "") for k in ("id", "display_name", "language_code", "accent", "gender", "description")))
        token = page.get("next_page_token") or ""
        if not token:
            return


def main() -> int:
    p = argparse.ArgumentParser(usage="tts.py [--words] [--model NAME] <text.txt> <out.wav> [voice] [speed]\n       tts.py --voices [language] [gender]")
    p.add_argument("--words", action="store_true")
    p.add_argument("--model", default=SPEAKS)
    p.add_argument("--voices", action="store_true")
    p.add_argument("args", nargs="*")
    o = p.parse_args()
    if o.voices:
        list_voices(o.args)
        return 0
    if not 2 <= len(o.args) <= 4:
        p.error("a text file and an output file are needed")
    source, out, voice, speed = [*o.args, "", ""][:4]
    name, _, style = (voice or os.environ.get("POPOST_TTS_VOICE") or "Kore").partition(":")
    try:
        rate = float(speed or 1)
    except ValueError:
        rate = 0.0
    if not 0.5 <= rate <= 2:
        p.error("speed must be a number from 0.5 to 2")
    with open(source, encoding="utf-8") as fh:
        text = fh.read().strip()
    if not text:
        raise Failed("the text is empty")
    at_speed(speak(text, name.strip(), style.strip(), o.model), rate, out)
    if o.words:
        # The voice is made and may be paid for: without word times the engine estimates them, so this never fails the line.
        try:
            words = hear(out)
        except (Failed, ValueError) as e:
            print(f"no word times: {e}", file=sys.stderr)
            words = []
        if words:
            with open(out + ".words.json", "w", encoding="utf-8") as fh:
                json.dump({"words": words}, fh, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Failed, OSError) as e:
        print(e, file=sys.stderr)
        sys.exit(1)
