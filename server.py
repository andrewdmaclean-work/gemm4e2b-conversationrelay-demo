"""
Minimal ConversationRelay <-> Gemma 4 demo, powered by Ollama.

Twilio ConversationRelay handles speech-to-text and text-to-speech.
This server is the brain in the middle: it serves the TwiML that starts
the call, then receives transcribed caller text over a WebSocket and
streams Gemma's reply back as text, which ConversationRelay speaks.

The model runs in Ollama (a separate local process). This server talks to
it over HTTP, so the same code runs on a Mac (Metal) or a cloud GPU without
changes. Because it's just an HTTP call, you can swap Ollama for any other
runtime that exposes a compatible chat endpoint (see the README).

TwiML endpoint and WebSocket share one FastAPI app on one port, so a
single tunnel (e.g. ngrok) exposes the whole demo.

Prereqs:  ollama serve  &&  ollama pull gemma4:e2b-it-qat
Run:      uvicorn server:app --host 0.0.0.0 --port 8080
"""

import json
import os
from pathlib import Path

import httpx
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import Response

# --- Ollama config ------------------------------------------------------------
# Pick the model tag with OLLAMA_MODEL. Two good Gemma 4 E2B choices:
#   gemma4:e2b-it-qat  (GGUF, QAT, ~4.3GB)  — works on Mac AND cloud GPUs
#   gemma4:e2b-mlx     (MLX, ~7.1GB)        — Mac-only, faster on Apple Silicon
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "gemma4:e2b-it-qat")
OLLAMA_URL   = os.environ.get("OLLAMA_URL", "http://localhost:11434")

# --- ConversationRelay config -------------------------------------------------
CR_WELCOME       = "Hi! Ask me anything."
CR_TTS_PROVIDER  = "ElevenLabs"
CR_VOICE         = "EozfaQ3ZX0esAp1cW5nG-flash_v2_5-0.88_0.38_0.89"  # ElevenLabs voice ID
CR_LANGUAGE      = "en-US"
CR_INTERRUPTIBLE = "true"                    # allow caller to barge in

# --- Generation config --------------------------------------------------------
GEN_MAX_TOKENS   = 128   # voice responses are short
GEN_TEMPERATURE  = 1.0
GEN_TOP_P        = 0.95
GEN_TOP_K        = 64


SYSTEM = (Path(__file__).parent / "system_prompt.txt").read_text().strip()

print(f"Using Ollama: {OLLAMA_MODEL} @ {OLLAMA_URL}")
app = FastAPI()


@app.post("/twiml")
async def twiml(request: Request):
    """Twilio Voice webhook hits this; we tell it to open a CR session.

    The WebSocket URL is derived from the request host so the same TwiML
    works behind whatever tunnel/domain is in front of the server.
    """
    host = request.url.hostname
    ws_url = f"wss://{host}/ws"
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <ConversationRelay url="{ws_url}" welcomeGreeting="{CR_WELCOME}" ttsProvider="{CR_TTS_PROVIDER}" voice="{CR_VOICE}" language="{CR_LANGUAGE}" interruptible="{CR_INTERRUPTIBLE}" />
  </Connect>
</Response>"""
    return Response(content=xml, media_type="text/xml")


async def stream_reply(ws: WebSocket, history: list) -> str:
    """Generate a reply and stream tokens to ConversationRelay as they arrive.

    Streaming means CR can start speaking the first words while the model is
    still generating the rest, cutting perceived latency significantly.
    """
    full_reply = ""
    payload = {
        "model": OLLAMA_MODEL,
        "messages": history,
        "stream": True,
        "think": False,   # Gemma 4 thinks by default; disable so all tokens are spoken answer
        "options": {
            "temperature": GEN_TEMPERATURE,
            "top_p": GEN_TOP_P,
            "top_k": GEN_TOP_K,
            "num_predict": GEN_MAX_TOKENS,
        },
    }
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            async with client.stream("POST", f"{OLLAMA_URL}/api/chat", json=payload) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread()).decode(errors="replace")
                    print(f"Ollama error {resp.status_code}: {body}")
                    raise RuntimeError(f"Ollama returned {resp.status_code}")
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    if data.get("error"):
                        print(f"Ollama error: {data['error']}")
                        raise RuntimeError(data["error"])
                    token = data.get("message", {}).get("content", "")
                    if token:
                        full_reply += token
                        await ws.send_text(json.dumps({"type": "text", "token": token, "last": False}))
                    if data.get("done"):
                        break
    except Exception as e:
        print(f"Generation failed: {e}")
        if not full_reply:
            # Make sure the caller hears something instead of silence.
            full_reply = "Sorry, I'm having trouble responding right now."
            await ws.send_text(json.dumps({"type": "text", "token": full_reply, "last": False}))

    await ws.send_text(json.dumps({"type": "text", "token": "", "last": True}))
    return full_reply


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    # One conversation per call. Reset history on each new connection.
    history = [{"role": "system", "content": SYSTEM}]

    while True:
        try:
            raw = await ws.receive_text()
        except Exception:
            break  # caller hung up / socket closed
        msg = json.loads(raw)

        if msg["type"] == "setup":
            print(f"Call started: {msg.get('callSid')}")

        elif msg["type"] == "prompt":
            caller_text = msg["voicePrompt"]
            print(f"Caller: {caller_text}")
            history.append({"role": "user", "content": caller_text})

            reply = await stream_reply(ws, history)
            history.append({"role": "assistant", "content": reply})
            print(f"Gemma: {reply}")

        elif msg["type"] == "interrupt":
            print("Caller interrupted.")
