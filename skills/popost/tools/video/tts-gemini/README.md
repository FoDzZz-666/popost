# A speaker on the Gemini API

Not part of the engine. `POPOST_TTS_CMD` names a command that speaks a line (`src/video/voice/index.ts`, `Speaker`);
this directory is one such command, on `gemini-3.8-flash-tts`. It needs Python 3.9 or later and nothing else. The text
of every line is sent to Google. For a speaker that stays on the machine, see `../tts-sherpa-kokoro`.

```bash
export GEMINI_API_KEY=...   # https://aistudio.google.com/apikey; never write it into a file of the repository
export POPOST_TTS_CMD="python3 -I $PWD/skills/popost/tools/video/tts-gemini/tts.py --words"
popost video retarget <reference-dir> --plan plan.json --out <project-dir> --speak
```

## Voice

The voice is a name or an id, and after a colon how it speaks: `"voice": "Sulafat:warm teacher, unhurried"` in the
plan. The style belongs there and not in the text, which is read word for word. Moments go into the text, in angle
brackets: `<laugh>`, `<sigh>`, `<breath>`, `<short pause>`. Without a voice, `POPOST_TTS_VOICE` is used, else `Kore`.

The language is recognised from the text. `tts.py --voices ar-EG female` lists the voices of a language and a gender.
Others to start from: `Sulafat` (warm), `Achird` (friendly), `Charon` (informative), `Puck` (upbeat).

A speed other than 1 (0.5 to 2) is made with ffmpeg and keeps the pitch.

## Word times

`--words` has `gemini-transcribe-1` listen to each line and writes the time of every word, so that captions light up
with the voice. It is a second request a line. When it fails, the line is kept, and the engine falls back to a
transcriber or estimates the times.

## Cost and privacy

Checked on 2026-12-30 at https://aistudio.google.com/docs/pricing.md: both models have a free tier, whose content
Google may use to improve its products. On the paid tier, 10 seconds of speech cost about $0.00225, and $0.0045 from
2027-01-01; word times cost less than that. The popost credit limits (`--max-credits`) do not cover this command.
Requests are sent with `store: false`.

The engine keeps spoken lines by command, voice, words and speed, so a line that did not change is not sent again.
A limit (429) or a server error is tried up to four times.
