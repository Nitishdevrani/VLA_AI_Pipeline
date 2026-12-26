"""Run the organizers' YOLO grape detector on the same frames as vlm_probe.py, same output format.

Runs inside the simulator container (ultralytics + weights there):
  python3 yolo_probe.py --images DIR --out OUT --half right [--conf 0.25]
"""
import argparse, json, time
from pathlib import Path

from PIL import Image, ImageDraw
from ultralytics import YOLO

W = "/home/frasky_ws_container/catkin_ws/src/frasky_ws/frasky_detection/config/weights.pt"


def crop(img, half):
    w, h = img.size
    boxes = {"left": (0, 0, w // 2, h), "right": (w // 2, 0, w, h)}
    return img.crop(boxes[half]) if half in boxes else img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--half", choices=["full", "left", "right"], default="full")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--weights", default=W)
    a = ap.parse_args()

    files = []
    for p in map(Path, a.images):
        files += (sorted(p.glob("*.png")) + sorted(p.glob("*.jpg"))) if p.is_dir() else [p]
    if a.limit:
        files = files[: a.limit]
    out = Path(a.out)
    (out / "overlay").mkdir(parents=True, exist_ok=True)
    model = YOLO(a.weights)
    result = {"model": "yolo", "weights": a.weights, "conf": a.conf, "half": a.half,
              "names": model.names, "images": {}}
    for f in files:
        img = crop(Image.open(f).convert("RGB"), a.half)
        t0 = time.time()
        r = model.predict(img, conf=a.conf, verbose=False)[0]
        dt = time.time() - t0
        dets = [{"name": model.names[int(c)], "conf": round(float(s), 3),
                 "box": [round(float(v), 1) for v in b]}
                for b, s, c in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist())]
        result["images"][f.name] = {"size": list(img.size), "latency_s": round(dt, 3), "dets": dets}
        d = ImageDraw.Draw(img)
        for det in dets:
            d.rectangle(det["box"], outline=(0, 160, 255), width=3)
            d.text((det["box"][0] + 3, det["box"][1] + 3), f'{det["conf"]:.2f}', fill=(0, 160, 255))
        img.save(out / "overlay" / f"{f.stem}_yolo.jpg", quality=85)
        print(f"{f.name}: {len(dets)} boxes", flush=True)
    (out / "yolo.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
