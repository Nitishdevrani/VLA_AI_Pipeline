#!/usr/bin/env python3
"""Speech to text on the GPU node: POST a WAV file to /transcribe, get {"text", "language", "latency_s"}.

    $HEAVY/envs/vllm/bin/python src/speech/asr_server.py --model $HEAVY/checkpoints/whisper-large-v3-turbo \
        --port 9000 --url-file $OUT/speech_url

Whisper (open weights, runs on our own node: no audio leaves the cluster). Other languages than English come out in
English when --task translate is given. A few domain words are given as context so that "spray grape 12" is heard right.
"""
import argparse
import io
import json
import socket
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

RATE = 16000
MAX_BYTES = 4_000_000  # ~2 min of 16 kHz mono
MIN_LEVEL = 0.003      # peak below this: silence (Whisper invents text for silence)
CONTEXT = "Vineyard robot. Spray grape 12. Photograph grapes 45 and 137 in row 2. Map the vineyard, then return to base."


def read_wav(data):
    """WAV bytes (16-bit PCM, any rate, mono or stereo) -> float32 mono at 16 kHz."""
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2:
            raise ValueError("need 16-bit PCM")
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        if w.getnchannels() > 1:
            x = x.reshape(-1, w.getnchannels()).mean(1)
        rate = w.getframerate()
    if rate != RATE and len(x):
        n = int(len(x) * RATE / rate)
        x = np.interp(np.arange(n) * rate / RATE, np.arange(len(x)), x).astype(np.float32)
    return x


class Recognizer:
    def __init__(self, path, task, language):
        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor
        self.torch, self.lock = torch, threading.Lock()
        self.kw = {"task": task, "language": None if language == "auto" else language}
        self.proc = WhisperProcessor.from_pretrained(path)
        self.model = WhisperForConditionalGeneration.from_pretrained(path, dtype=torch.float16).to("cuda").eval()
        self.prompt = self.proc.get_prompt_ids(CONTEXT, return_tensors="pt").to("cuda")

    def __call__(self, x):
        f = self.proc(x, sampling_rate=RATE, return_tensors="pt").input_features.to("cuda", self.torch.float16)
        with self.lock, self.torch.no_grad():
            out = self.model.generate(f, **self.kw, prompt_ids=self.prompt, max_new_tokens=200)
        text = self.proc.batch_decode(out, skip_special_tokens=True)[0].strip()
        return text[len(CONTEXT):].strip() if text.startswith(CONTEXT) else text


def handler(recognize):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, code, obj):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self.reply(200, {"ok": True})

        def do_POST(self):
            t0 = time.monotonic()
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= MAX_BYTES:
                return self.reply(400, {"error": "empty or too long recording"})
            try:
                x = read_wav(self.rfile.read(n))
            except Exception as e:
                return self.reply(400, {"error": "not a usable WAV file: %s" % e})
            if not len(x) or abs(x).max() < MIN_LEVEL:
                return self.reply(200, {"text": "", "latency_s": 0.0})
            try:
                text = recognize(x)
            except Exception as e:
                return self.reply(500, {"error": "%s: %s" % (type(e).__name__, e)})
            self.reply(200, {"text": text, "audio_s": round(len(x) / RATE, 2),
                             "latency_s": round(time.monotonic() - t0, 3)})
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--task", default="transcribe", choices=["transcribe", "translate"])
    ap.add_argument("--language", default="en", help="'auto' lets Whisper guess (short, accented commands get guessed wrong)")
    ap.add_argument("--url-file", help="the server's address is written here once it is ready")
    a = ap.parse_args()
    rec = Recognizer(a.model, a.task, a.language)
    rec(np.random.default_rng(0).normal(0, .01, RATE).astype(np.float32))  # first call builds the GPU kernels
    srv = ThreadingHTTPServer(("0.0.0.0", a.port), handler(rec))
    if a.url_file:
        with open(a.url_file, "w") as f:
            f.write("http://%s:%d\n" % (socket.gethostname(), a.port))
    print("speech server ready on port %d" % a.port, flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
