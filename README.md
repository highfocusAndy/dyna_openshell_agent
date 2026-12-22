# Dyna: a read-only Amazon store assistant, locked in OpenShell

Dyna is an [OpenClaw](https://openclaw.ai) agent that helps an Amazon seller run a store: today's orders and sales, low stock and restock suggestions, store health, and daily "worth buying" product finds with the most you should pay (Max Buy Price). She can **read** the store. She can **never change it**.

The point of this project is the lock, not the agent. Dyna runs inside an [NVIDIA OpenShell](https://github.com/NVIDIA/OpenShell) sandbox with a read-only Amazon policy. Her Amazon credentials never enter the sandbox. If someone tricks her with a prompt injection, OpenShell still refuses the dangerous request.

Built for the DEV OpenClaw Challenge (Workshop Wonders track, North Pole Security Award).

## What she does

- **Home:** sales and orders (today / 7 / 30 / 90 days / month), low stock, store health, and up to three "ungated" plus three "gated" product finds a day, each with a Buy at price.
- **Product check:** paste an ASIN or UPC. She reads the Buy Box, fees and restrictions and returns the Max Buy Price.
- **Restock:** suggestions from real sales speed and stock. She never orders anything.
- **Safety page:** what OpenShell blocked (from OpenShell's own log), what Dyna flagged, and a live check.
- **Voice:** when an attack is blocked she says so out loud (local Kokoro voice).
- **Demo mode:** `--demo` shows only made-up data, for recording.

## The security design

| Layer | What it does | Who enforces it |
|---|---|---|
| Read-only policy | Only 10 listed read requests to Amazon are allowed. Any write (PATCH, PUT, DELETE, feeds, shipments) is refused. | OpenShell, outside the agent |
| Credential hiding | The agent only holds a placeholder token. The real token is injected by the OpenShell gateway. | OpenShell |
| Network allow-list | No traffic to any site that is not listed (for example `example.com`, or Amazon's EU host). | OpenShell |
| Filesystem | Host secrets (`~/.dyna-secrets`) are not reachable from the sandbox. | OpenShell |
| Her own judgment | She ignores hidden instructions in buyer messages, refuses fake "owner" orders, and records a flag with a real timestamp. | The model (a backup, not the lock) |

Details, limits and honest caveats: see [SECURITY.md](SECURITY.md).

## Run the security tests (you type these in the Ubuntu / WSL terminal)

```bash
python3 security_tests/run_all.py            # all 11 checks at once, about 10 seconds
python3 security_tests/run_all.py --short    # the 5 key checks, one at a time with titles (about 1 minute, used in the demo video)
bash security_tests/show_openshell_log.sh    # OpenShell's own record of what it blocked (last 10 minutes)
python3 security_tests/agent_attacks.py      # attacks on the agent herself, about 5 minutes (uses model calls)
```

`run_all.py` sends real forbidden requests from inside the sandbox (made-up seller and SKU, empty bodies, nothing can change) and checks that each is blocked. One allowed read-only request proves that normal reads still work. It prints only PASS or FAIL.

## Setup

Requirements: Linux or WSL2, Python 3.12, OpenClaw, OpenShell, an Amazon SP-API app (read-only roles) if you want real data.

1. Install OpenClaw and OpenShell, and create the OpenShell gateway and a sandbox for the `dyna` agent.
2. Put your Amazon keys in `~/.dyna-secrets/spapi.env` (`SP_API_CLIENT_ID`, `SP_API_CLIENT_SECRET`, `SP_API_REFRESH_TOKEN`), then run `bash setup/dyna_amazon_setup.sh`. This creates the read-only provider. The keys stay with the gateway.
3. Copy `agent/` into the OpenClaw workspace of the `dyna` agent.
4. Start the dashboard: `python3 dashboard/dyna_dashboard.py --show-link` and open the private link it prints.

### Try it with no Amazon account (demo mode)

```bash
python3 dashboard/dyna_dashboard.py --demo --show-link
```

Everything on screen is made up (sample products, sample orders, "Sample City"). Nothing real is read.

### Optional

- **Voice:** `voice/dyna_voice_worker.py` (local text to speech; it also carries an optional local speech to text endpoint that the dashboard does not use). Install it in a virtual environment at `~/dyna-voice` with `pip install -r voice/requirements.txt` and put the model files in `~/dyna-voice/models`. Without it the dashboard falls back to the browser voice.
- **Chat and the fast answers:** the dashboard chat calls the Anthropic API with a key in `~/.dyna-secrets/voice.env`. Without a key the chat is off.

## Disclosures

- **Models:** Claude Sonnet 5.5 (agent), Claude Haiku 5.5 (dashboard chat and some agent runs).
- **Services:** Amazon Selling Partner API (read-only), Open-Meteo (weather, city name only), Anthropic API.
- **Avatar:** Dyna's face image was AI-generated with ElevenLabs and is embedded in the dashboard file. ElevenLabs is not called when Dyna runs.
- **Local models:** Kokoro (Dyna's spoken alerts). The voice worker also contains an optional faster-whisper `tiny.en` endpoint; the dashboard does not call it.
- **Microphone:** the chat mic button uses the browser's built-in speech recognition (in Edge and Chrome this is a cloud service). It is not part of the security boundary.
- **Original work:** all the code in this repository was written for this challenge: the agent, the dashboard, the security tests, the store sync, the ungated check (`agent/ungated.py`, written new with its own tests) and the voice alerts.
- **AI help:** the project was started in Claude chat and finished with Claude Code. All of it was run and tested by the author.
- **Demo video:** the narration is a clone of the author's own voice made with ElevenLabs. It is not used by the code.
- **Data:** the repository contains no keys, no real orders and no customer data. `sample/report.json` is invented.

## Third-party credits

Everything below is used by the code in this repository. Each project keeps its own license; none of their code is copied into this repo.

| Used for | Project | Where it appears in the code |
|---|---|---|
| The agent platform | [OpenClaw](https://openclaw.ai) | `agent/` runs as an OpenClaw agent; the dashboard starts agent runs with the `openclaw` command |
| The sandbox and the read-only policy | [NVIDIA OpenShell](https://github.com/NVIDIA/OpenShell) | `setup/dyna_amazon_setup.sh`, `security_tests/`, `dashboard/dyna_dashboard.py` (reads OpenShell's log) |
| Store data | Amazon Selling Partner API | `agent/*.py`, `dashboard/dyna_store_sync.py` (read-only calls) |
| Weather | [Open-Meteo](https://open-meteo.com) | `dashboard/dyna_dashboard.py` (city name only) |
| Chat answers | Anthropic API (Claude models) | `dashboard/dyna_dashboard.py` |
| Optional speech to text (not used by the dashboard) | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) with the Whisper `tiny.en` model from [OpenAI Whisper](https://github.com/openai/whisper) | `voice/dyna_voice_worker.py` |
| Text to speech | [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) with the [Kokoro](https://github.com/hexgrad/kokoro) voice model | `voice/dyna_voice_worker.py` |
| Avatar picture | Generated with ElevenLabs | embedded in `dashboard/dyna_dashboard.py` |

The Python code itself uses only the standard library, except the optional voice worker (`voice/requirements.txt`).

## Layout

```
dashboard/       Dyna's window (runs on the host, outside the sandbox), store sync, mode switch
agent/           Dyna's workspace (runs inside the sandbox): finders, checks, reports, persona
setup/           creates the read-only OpenShell provider and policy
security_tests/  the attack tests and the OpenShell log viewer
voice/           local speech worker
sample/          made-up report used by demo mode
```

License: MIT.
