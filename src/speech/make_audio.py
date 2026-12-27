#!/usr/bin/env python3
"""Spoken versions of the planner instructions, for testing speech input (synthetic voices, Piper).

    $HEAVY/envs/tts/bin/python src/speech/make_audio.py --gold a.jsonl b.jsonl --split test --voices $HEAVY/checkpoints/piper \
        --out $EXP/speech_test

Each instruction is spoken by one voice (many native speakers from two voice sets, and 24 non-native
ones from L2-ARCTIC), numbers spelled out (the voices read "999" oddly), every third one with background noise at about 10 dB SNR. Writes <id>.wav and index.jsonl.
"""
import argparse
import json
import os
import random
import re
import wave
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from piper import PiperVoice, SynthesisConfig

VOICES = (("en_US-libritts_r-medium", 900), ("en_GB-vctk-medium", 109), ("en_US-l2arctic-medium", 24))


ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
        "eighteen nineteen").split()
TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()


def words(n):
    """12 -> 'twelve', 264 -> 'two hundred and sixty four' (up to 999)."""
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + (" " + ONES[n % 10] if n % 10 else "")
    return ONES[n // 100] + " hundred" + (" and " + words(n % 100) if n % 100 else "")


def spoken(text):
    text = re.sub(r"\bno\. ?(?=\d)|\bn\. ?(?=\d)|#", "number ", text.replace("pls", "please"))
    text = re.sub(r"(\d+)-(\d+)", r"\1 to \2", text)
    text = re.sub(r"(\d+)(st|nd|rd|th)\b", r"number \1", text)
    text = re.sub(r"(?<=\d) (?=\d)", ", ", text)
    return re.sub(r"\d{1,3}", lambda m: words(int(m.group())), text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", nargs="+", required=True)
    ap.add_argument("--split", default="test")
    ap.add_argument("--voices", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rows = [r for f in a.gold for r in map(json.loads, open(f)) if a.split in ("all", r["split"])]
    voices = [PiperVoice.load(os.path.join(a.voices, n + ".onnx")) for n, _ in VOICES]

    def one(k):
        r, rng = rows[k], random.Random(k)
        v = 2 if k % 5 == 4 else k % 2
        cfg = SynthesisConfig(speaker_id=rng.randrange(VOICES[v][1]) if VOICES[v][1] else None,
                              length_scale=rng.uniform(0.85, 1.15))
        text = spoken(r["text"])
        parts = list(voices[v].synthesize(text, syn_config=cfg))
        x = np.concatenate([p.audio_float_array for p in parts])
        noisy = k % 3 == 2
        if noisy:
            n = np.random.default_rng(k).normal(0, 1, len(x))
            n = np.convolve(n, np.ones(8) / 8, "same")  # dull rumble, like wind and motors
            x = x + n / n.std() * x.std() * 10 ** (-10 / 20)
        with wave.open(os.path.join(a.out, r["id"] + ".wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(parts[0].sample_rate)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
        return {"id": r["id"], "voice": VOICES[v][0], "noisy": noisy, "spoken": text}

    with ThreadPoolExecutor(4) as ex, open(os.path.join(a.out, "index.jsonl"), "w") as f:
        for d in ex.map(one, range(len(rows))):
            f.write(json.dumps(d) + "\n")
    print("%d recordings -> %s" % (len(rows), a.out))


if __name__ == "__main__":
    main()
