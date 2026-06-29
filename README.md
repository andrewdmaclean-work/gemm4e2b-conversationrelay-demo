# It's Time to Stop Paying for Tokens

> A voice AI that runs entirely on your own hardware — no cloud LLM bill, no per-token
> pricing, no rate limits. Just you, a phone number, and a 2-billion-parameter model
> running on your laptop.

Built around **Gemma 4 E2B** — Google's 2-billion-parameter model with a built-in
reasoning mode. Twilio ConversationRelay handles speech↔text; `server.py` streams
replies from Gemma 4 E2B running in Ollama.

```
Caller → Twilio ConversationRelay (STT/TTS) → server.py (TwiML + WebSocket) → Ollama → Gemma 4 E2B
```

## Why Gemma 4 E2B?

Gemma 4 E2B is Google's 2B-parameter instruction-tuned model. For voice AI it hits a
useful sweet spot:

- **Runs on a laptop.** The QAT-quantised GGUF build is ~4.3 GB — fits comfortably in
  the unified memory of an M-series Mac or a modest cloud GPU.
- **Fast enough for real-time conversation.** At 2B parameters it generates tokens
  quickly, keeping response latency low for the caller.
- **Built-in thinking mode.** Gemma 4 E2B can emit a `<think>` block before its answer
  (structured reasoning). For voice we disable this — thinking tokens would get read
  aloud — but it's a single flag (`"think": False`) and can be re-enabled for
  text-based experiments.

## Requirements

- Python 3.10+
- A Twilio account with a phone number
- A tunnel tool such as [ngrok](https://ngrok.com)

(Ollama is installed automatically by the setup script below.)

## Setup

**1. Create and activate a virtual environment**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

**2. Install dependencies**

```bash
pip install -U -r requirements.txt
```

**3. Set up Ollama + pull Gemma 4 E2B**

```bash
./download_model.sh       # installs Ollama, starts it, pulls gemma4:e2b-it-qat
```

This one script:
1. Installs Ollama if it isn't already installed (Homebrew on macOS, install script on Linux)
2. Starts the Ollama server in the background if it isn't running
3. Pulls the Gemma 4 E2B model so it's cached locally

On Apple Silicon you can use the faster MLX build instead:

```bash
./download_model.sh mlx   # pulls gemma4:e2b-mlx (Mac-only, faster on Apple Silicon)
```

| Model tag           | Format | Size   | Notes                             |
|---------------------|--------|--------|-----------------------------------|
| `gemma4:e2b-it-qat` | GGUF   | 4.3 GB | Default. Works on Mac + cloud GPU |
| `gemma4:e2b-mlx`    | MLX    | 7.1 GB | Mac-only, faster on Apple Silicon |

**4. Customise the system prompt (optional)**

Edit `system_prompt.txt` to change how the assistant behaves. It is loaded
at startup — no code changes needed.

**5. Start the server**

```bash
uvicorn server:app --host 0.0.0.0 --port 8080
```

To switch between the two Gemma 4 E2B builds, set `OLLAMA_MODEL`:

```bash
OLLAMA_MODEL=gemma4:e2b-mlx uvicorn server:app --host 0.0.0.0 --port 8080
```

## Point Twilio at it

Expose the server and set your Twilio number's Voice webhook:

```bash
ngrok http 8080
```

Set the **Voice webhook (HTTP POST)** on your Twilio number to:

```
https://YOUR-NGROK-HOST/twiml
```

Call your Twilio number and talk to the model.

## What's intentionally left out

No DB, no auth, no multi-session state. History resets per call.
