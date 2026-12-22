#!/usr/bin/env python3
"""Dyna's local voice. Whisper hears you, Kokoro speaks. Everything runs on this computer.

It listens on 127.0.0.1 only, and only answers the dashboard (shared secret in DYNA_VOICE_TOKEN).
It has no access to Amazon, your keys or your orders: it only turns audio into text and text into audio.
"""
import argparse, hmac, io, json, os, sys, threading, time, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = os.environ.get("DYNA_VOICE_HOME") or os.path.expanduser("~/dyna-voice")
MODELS = os.path.join(HOME, "models")
TOKEN = os.environ.get("DYNA_VOICE_TOKEN", "")
STUB = os.environ.get("DYNA_STT_STUB", "")        # tests only: read the "heard" text from a file
VOICE = os.environ.get("DYNA_VOICE", "af_heart")
WHISPER = os.environ.get("DYNA_WHISPER", "tiny.en")
PROMPT = "Hey Dyna. Dyna helps run an Amazon store: orders, stock, sales, restock, buyers."
VERSION = 6
status = {"stt": False, "tts": False, "error": "", "version": VERSION}
whisper = kokoro = None
STT_LOCK, TTS_LOCK = threading.Lock(), threading.Lock()


def die_with_parent():
    """If the dashboard is killed, this worker stops too (Linux)."""
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").prctl(1, 9)
    except Exception:
        pass


def load():
    global whisper, kokoro
    import numpy as np
    try:
        if STUB:
            status["stt"] = True
        else:
            from faster_whisper import WhisperModel
            print("cpus:", os.cpu_count(), "whisper model:", WHISPER, flush=True)
            threads = max(2, min(4, os.cpu_count() or 2))
            try:
                whisper = WhisperModel(WHISPER, device="cpu", compute_type="int8", cpu_threads=threads,
                                       download_root=os.path.join(MODELS, "whisper"))
            except Exception as problem:
                print("model failed, using base.en:", problem, flush=True)
                whisper = WhisperModel("base.en", device="cpu", compute_type="int8", cpu_threads=threads,
                                       download_root=os.path.join(MODELS, "whisper"))
            list(whisper.transcribe(np.zeros(8000, dtype=np.float32), language="en", beam_size=1)[0])
            status["stt"] = True
    except Exception as problem:
        status["error"] += "hearing: %s. " % problem
    try:
        from kokoro_onnx import Kokoro
        kokoro = Kokoro(os.path.join(MODELS, "kokoro-v1.0.onnx"), os.path.join(MODELS, "voices-v1.0.bin"))
        kokoro.create("Ready.", voice=VOICE, speed=1.0, lang="en-us")
        status["tts"] = True
    except Exception as problem:
        status["error"] += "speaking: %s. " % problem
    if whisper is not None and kokoro is not None and not STUB:
        try:      # warm up on real speech, then keep the model awake, so the first question is not slow
            samples, rate = kokoro.create("Hey Dyna, how are sales today?", voice=VOICE, speed=1.0, lang="en-us")
            n = int(len(samples) * 16000 / rate)
            clip = np.interp(np.linspace(0, len(samples) - 1, n), np.arange(len(samples)), samples).astype("float32")
            for _ in range(2):
                list(whisper.transcribe(clip, language="en", beam_size=1)[0])
            while True:
                time.sleep(15)
                if STT_LOCK.acquire(blocking=False):
                    try:
                        list(whisper.transcribe(clip, language="en", beam_size=1)[0])
                    finally:
                        STT_LOCK.release()
        except Exception as problem:
            print("warm-up stopped:", problem, flush=True)


def to_wav(samples, rate):
    import numpy as np
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
    return out.getvalue()


def speak(text):
    with TTS_LOCK:
        samples, rate = kokoro.create(text[:600], voice=VOICE, speed=1.0, lang="en-us")
    return to_wav(samples, rate)


def hear(body):
    """16 kHz mono 16-bit WAV in, text out. Noise and silence give an empty text."""
    import numpy as np
    with wave.open(io.BytesIO(body)) as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, 16000) or w.getnframes() > 16000 * 25:
            raise ValueError("expected 16 kHz mono 16-bit audio up to 25 seconds")
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("float32") / 32768
    started = time.time()
    if STUB:
        try:
            lines = open(STUB).read().split("\n")
            text, rest = lines[0], lines[1:]
            open(STUB, "w").write("\n".join(rest))
        except OSError:
            text = ""
        return {"text": text.strip(), "ms": 0, "seconds": round(len(audio) / 16000, 2)}
    with STT_LOCK:
        parts, _ = whisper.transcribe(audio, language="en", beam_size=1, temperature=0.0,
                                      condition_on_previous_text=False, initial_prompt=PROMPT,
                                      no_speech_threshold=0.6, log_prob_threshold=-1.0, vad_filter=False)
        kept = [p for p in parts if p.no_speech_prob < 0.6 and p.avg_logprob > -1.2]   # drops noise made into words
    text = " ".join(p.text.strip() for p in kept).strip()
    print("heard %.1fs of audio -> \"%s\"" % (len(audio) / 16000, text), flush=True)
    return {"text": text, "ms": int((time.time() - started) * 1000), "seconds": round(len(audio) / 16000, 2)}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        if not TOKEN or not hmac.compare_digest(self.headers.get("X-Voice-Token", ""), TOKEN):
            self.send(403, {"error": "no"})
            return False
        return True

    def do_GET(self):
        if self.allowed() and self.path == "/ping":
            self.send(200, status)

    def do_POST(self):
        if not self.allowed():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1_600_000:
                raise ValueError("bad size")
            body = self.rfile.read(size)
            if self.path == "/stt" and status["stt"]:
                return self.send(200, hear(body))
            if self.path == "/tts" and status["tts"]:
                return self.send(200, speak(str(json.loads(body).get("text", ""))), "audio/wav")
            self.send(503, {"error": "not ready"})
        except Exception as problem:
            self.send(400, {"error": str(problem)})


def selftest():
    """Say a sentence, then listen to it again. Proves both halves work on this computer."""
    import numpy as np
    while not (status["stt"] and status["tts"]) and not status["error"]:
        time.sleep(0.5)
    print("Loaded.", status)
    if status["error"]:
        print("SELFTEST FAILED:", status["error"]); return 1
    phrase = "Hey Dyna, how many orders do I have today?"
    t = time.time(); wav = speak(phrase); said = time.time() - t
    print("Speaking: %.1f seconds to make %.1f seconds of audio" % (said, (len(wav) - 44) / 2 / 24000))
    with wave.open(io.BytesIO(wav)) as w:
        rate, frames = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("float32")
    n = int(len(frames) * 16000 / rate)
    small = np.interp(np.linspace(0, len(frames) - 1, n), np.arange(len(frames)), frames).astype("<i2")
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(small.tobytes())
    heard = hear(out.getvalue())
    print("Hearing: said \"%s\" -> heard \"%s\" in %d ms" % (phrase, heard["text"], heard["ms"]))
    noise = (np.random.RandomState(1).randn(16000) * 3000).astype("<i2")
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(noise.tobytes())
    print("Noise heard as: \"%s\" (should be empty)" % hear(out.getvalue())["text"])
    ok = "orders" in heard["text"].lower()
    print("SELFTEST OK" if ok else "SELFTEST FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    if os.environ.get("DYNA_VOICE_DIE") == "1" or args.selftest:
        die_with_parent()
    threading.Thread(target=load, daemon=True).start()
    if args.selftest:
        sys.exit(selftest())
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
