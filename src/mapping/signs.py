"""Read the seven-segment number signs on a straightened picture of one row side.

The picture (see mosaic.py) has a known scale, so signs are found as dark panels carrying green digits and each
number is read by comparing the panel with rendered numbers. Numbers along a row side run in steps of one, so the
reads vote for one sequence; that also numbers signs whose picture is cut off or overlapping. If the reads do not
agree on a sequence, only the individually confident ones are used.
"""
from collections import Counter

import cv2
import numpy as np

DIGIT_H, DIGIT_W, PITCH = 0.080, 0.048, 0.064  # m, as seen on the signs
PANEL_W = 0.200
SEG = {"a": ((-18, 80), (18, 80)), "b": ((24, 72), (24, 46)), "c": ((24, 34), (24, 8)), "d": ((-18, 0), (18, 0)),
       "e": ((-24, 8), (-24, 34)), "f": ((-24, 46), (-24, 72)), "g": ((-18, 40), (18, 40))}  # mm
DIGITS = dict(zip("0123456789", ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")))
MIN_READ = 0.6      # correlation of a confident read
MIN_AGREE = 0.6     # share of confident reads that must fit one sequence


def greenness(img):
    b, g, r = [img[..., i].astype(np.float32) for i in range(3)]
    return np.clip(g - np.maximum(b, r), 0, 255)


def render(number, ppm, pad=0.008):
    """Rendered number, digits centred, same scale as the picture."""
    text = str(number)
    w, h = int(round((3 * PITCH + 2 * pad) * ppm)), int(round((DIGIT_H + 2 * pad) * ppm))
    out = np.zeros((h, w), np.uint8)
    for i, d in enumerate(text):
        cx = (i - (len(text) - 1) / 2) * PITCH
        for s in DIGITS[d]:
            p = [(int(round(w / 2 + (cx + u / 1000) * ppm)), int(round(h - (pad + v / 1000) * ppm))) for u, v in SEG[s]]
            cv2.line(out, p[0], p[1], 255, max(1, int(round(0.006 * ppm))))
    return cv2.GaussianBlur(out, (5, 5), 0).astype(np.float32)


class Reader:
    def __init__(self, ppm, max_number=999):
        self.ppm = ppm
        self.templates = {n: render(n, ppm) for n in range(1, max_number + 1)}
        self.shape = self.templates[1].shape
        t = np.stack([v.ravel() for v in self.templates.values()])
        t = t - t.mean(1, keepdims=True)
        self.bank = t / np.linalg.norm(t, axis=1, keepdims=True)
        self.numbers = np.array(list(self.templates))

    def read(self, green, cx, cy, slack=6):
        """(number, correlation) of the best match around the panel centre."""
        h, w = self.shape
        best = (None, 0.0)
        for dy in range(-slack, slack + 1, 2):
            for dx in range(-slack, slack + 1, 2):
                y0, x0 = int(cy - h / 2 + dy), int(cx - w / 2 + dx)
                if y0 < 0 or x0 < 0 or y0 + h > green.shape[0] or x0 + w > green.shape[1]:
                    continue
                p = green[y0:y0 + h, x0:x0 + w].ravel()
                p = p - p.mean()
                n = np.linalg.norm(p)
                if n < 1e-3:
                    continue
                c = self.bank @ (p / n)
                k = int(c.argmax())
                if c[k] > best[1]:
                    best = (int(self.numbers[k]), float(c[k]))
        return best


def panels(img, valid, ppm):
    """(centres in px, y centre in px) of the sign panels, left to right."""
    b, g, r = [img[..., i].astype(int) for i in range(3)]
    lit = (g > 110) & (g - np.maximum(b, r) > 70) & (np.maximum(b, r) < 90)  # digit strokes
    # sign band: the height with most digit strokes, over the whole row
    prof = np.convolve(lit.sum(axis=1), np.ones(int(round(DIGIT_H * ppm))), "same")
    cy, half = int(prof.argmax()), int(0.055 * ppm)
    y0, y1 = max(0, cy - half), min(img.shape[0], cy + half)
    # panels are black with green strokes, so their darkest channel is low; what lies between them is light
    on = (img[y0:y1].min(axis=2) < 100).mean(axis=0) > 0.8
    seen = valid[y0:y1].mean(axis=0) > 0.15
    strokes = lit[y0:y1].sum(axis=0)
    out, pw = [], PANEL_W * ppm
    edges = np.diff(np.r_[0, on.astype(int), 0])
    for a, z in zip(np.where(edges == 1)[0], np.where(edges == -1)[0]):
        w = z - a
        if w < 0.7 * pw or w > 2.2 * pw or strokes[a:z].sum() < 10 or seen[a:z].mean() < 0.5:
            continue
        if w < 1.3 * pw:
            out.append((a + z) / 2)
        else:  # two signs overlapping at a row end
            out += [a + pw / 2, z - pw / 2]
    return out, (y0 + y1) / 2


def read_row(img, valid, ppm, reader=None):
    """Signs of one row side: [{"px", "number", "read", "score"}], left to right; number None if unknown."""
    reader = reader or Reader(ppm)
    xs, cy = panels(img, valid, ppm)
    green = greenness(img)
    signs = [dict(zip(("read", "score"), reader.read(green, x, cy)), px=float(x)) for x in xs]
    return number_sequence(signs)


def number_sequence(signs):
    """Adds "number": the voted step-of-one sequence, else the confident individual reads."""
    good = [(k, s["read"]) for k, s in enumerate(signs) if s["read"] and s["score"] >= MIN_READ]
    votes = Counter((d, r - d * k) for k, r in good for d in (1, -1))
    top = votes.most_common(1)
    if top and len(good) >= 5 and top[0][1] >= MIN_AGREE * len(good):
        (d, c), _ = top[0]
        for k, s in enumerate(signs):
            s["number"] = c + d * k if c + d * k > 0 else None
    else:
        for s in signs:
            s["number"] = s["read"] if s["score"] >= MIN_READ else None
    return signs
