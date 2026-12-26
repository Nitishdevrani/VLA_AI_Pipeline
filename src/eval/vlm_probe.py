"""Send camera frames to the Ultralytics hosted VLM (vlm-2b / vlm-4b) and save its boxes.

Zero-shot: no training data, the classes are plain text prompts.
The model is hosted only (no local weights), so frames leave the machine.
Run from a node with internet (login node), not inside a compute job.

  export ULTRALYTICS_API_KEY=ul_...      # or --key-file ~/.ultralytics_key (chmod 600)
  python3 vlm_probe.py --images DIR_OR_FILES... --out OUT --model vlm-4b \
      --classes "grape cluster" --half right

Writes OUT/vlm_<model>.json ({image: [{name, box:[x1,y1,x2,y2]}]}, plus timing)
and OUT/overlay/<image>_<model>.jpg with the boxes drawn.
"""
import argparse, io, json, os, sys, time
from pathlib import Path

import requests
from PIL import Image, ImageDraw

URL = "https://api.ultralytics.com/v1/predict"


def load_key(path):
    if os.environ.get("ULTRALYTICS_API_KEY"):
        return os.environ["ULTRALYTICS_API_KEY"].strip()
    if path and Path(path).expanduser().is_file():
        return Path(path).expanduser().read_text().strip()
    sys.exit("no API key: set ULTRALYTICS_API_KEY or pass --key-file")


def crop(img, half):
    w, h = img.size
    if half == "left":
        return img.crop((0, 0, w // 2, h))
    if half == "right":
        return img.crop((w // 2, 0, w, h))
    return img


def predict(key, model, img, classes, retries=4):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    data = [("model", model)] + [("classes", c) for c in classes]
    for attempt in range(retries):
        t0 = time.time()
        r = requests.post(URL, headers={"Authorization": f"Bearer {key}"}, data=data,
                          files={"file": ("frame.jpg", buf.getvalue(), "image/jpeg")}, timeout=130)
        dt = time.time() - t0
        if r.status_code == 429:
            time.sleep(float(r.headers.get("Retry-After", 5)))
            continue
        if r.status_code >= 500 and attempt < retries - 1:
            time.sleep(5)
            continue
        r.raise_for_status()
        res = r.json()["images"][0]["results"]
        out = [{"name": d["name"], "box": [round(d["box"][k], 1) for k in ("x1", "y1", "x2", "y2")]}
               for d in res]
        return out, dt
    raise RuntimeError(f"gave up after {retries} tries ({r.status_code})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", nargs="+", required=True, help="image files or folders")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="vlm-4b")
    ap.add_argument("--classes", nargs="+", default=["grape cluster"])
    ap.add_argument("--half", choices=["full", "left", "right"], default="full",
                    help="monitoring photos are two views side by side; right = sign view")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--key-file", default="~/.ultralytics_key")
    a = ap.parse_args()

    files = []
    for p in map(Path, a.images):
        files += sorted(p.glob("*.png")) + sorted(p.glob("*.jpg")) if p.is_dir() else [p]
    if a.limit:
        files = files[: a.limit]
    key = load_key(a.key_file)
    out = Path(a.out)
    (out / "overlay").mkdir(parents=True, exist_ok=True)

    result = {"model": a.model, "classes": a.classes, "half": a.half, "images": {}}
    for f in files:
        img = crop(Image.open(f).convert("RGB"), a.half)
        try:
            dets, dt = predict(key, a.model, img, a.classes)
        except Exception as e:  # keep going, record the failure
            result["images"][f.name] = {"error": str(e)}
            print(f"{f.name}: ERROR {e}", flush=True)
            continue
        result["images"][f.name] = {"size": list(img.size), "latency_s": round(dt, 2), "dets": dets}
        d = ImageDraw.Draw(img)
        for det in dets:
            d.rectangle(det["box"], outline=(255, 0, 255), width=3)
            d.text((det["box"][0] + 3, det["box"][1] + 3), det["name"], fill=(255, 0, 255))
        img.save(out / "overlay" / f"{f.stem}_{a.model}.jpg", quality=85)
        print(f"{f.name}: {len(dets)} boxes, {dt:.2f}s", flush=True)

    (out / f"vlm_{a.model}.json").write_text(json.dumps(result, indent=1))
    lat = [v["latency_s"] for v in result["images"].values() if "latency_s" in v]
    n = [len(v["dets"]) for v in result["images"].values() if "dets" in v]
    print(json.dumps({"images": len(files), "ok": len(lat), "boxes_total": sum(n),
                      "median_latency_s": sorted(lat)[len(lat) // 2] if lat else None}))


if __name__ == "__main__":
    main()
