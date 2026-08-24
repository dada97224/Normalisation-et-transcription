"""Recadrage 9:16 : cuts de plan, suivi de visage, locuteur en multi-fenêtre."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import requests
import soundfile as sf

from app.config import settings


def _cv2():
    import cv2

    return cv2


YUNET_NAME = "face_detection_yunet_2023mar.onnx"
YUNET_URLS = [
    "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
]

CUT_MIN_GAP = 0.38
CUT_HIST = 0.36
CUT_PIX = 12.5
PIN_MATCH = 0.32
FOLLOW_DT = 0.04
SPEAKER_HOLD = 1.05
SMOOTH_SIGMA = 0.34
LERP_DT = 0.28
HOLD_HEAD = 0.10


@dataclass
class FaceHit:
    t: float
    track: int
    cx: float
    cy: float
    x: int
    y: int
    w: int
    h: int
    shot: int = 0
    flow: float = 0.0
    mouth: float = 0.0
    sharp: float = 0.0
    on_screen: bool = False
    conf: float = 0.0
    # Point stable (milieu des yeux) pour le suivi
    ax: float = 0.0
    ay: float = 0.0


@dataclass
class TrackState:
    last: FaceHit
    mouth_prev: np.ndarray | None = None
    samples: list[tuple[float, float]] = field(default_factory=list)


@dataclass
class PinFollow:
    nx: float
    ny: float
    t: float
    tpl: np.ndarray | None = None
    cx: float = 0.0
    cy: float = 0.0
    shot: int | None = None
    active: bool = False
    track: int | None = None
    path: list[tuple[float, float, float]] = field(default_factory=list)


def model_path() -> Path:
    folder = settings.data_dir / "models"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / YUNET_NAME


def ensure_yunet() -> Path:
    """Télécharge YuNet une seule fois (détection de visages OpenCV)."""
    dest = model_path()
    if dest.exists() and dest.stat().st_size > 50_000:
        return dest
    last_err = None
    for url in YUNET_URLS:
        try:
            r = requests.get(url, timeout=60, allow_redirects=True)
            r.raise_for_status()
            dest.write_bytes(r.content)
            if dest.stat().st_size > 50_000:
                return dest
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    raise RuntimeError(f"Impossible de télécharger le modèle visages YuNet ({last_err}).")


def analyze_speakers(
    video: Path,
    wav: Path,
    audio_start: float,
    duration: float,
    progress=None,
    anchors: list[dict] | None = None,
) -> list[dict]:
    """
    Retourne des clés de crop {t, x, y, w, h, jump}.
    jump=True = cut franc (changement de plan ou d'interlocuteur).
    """
    if progress:
        progress(0.58, "Cuts et visages…")
    cv2 = _cv2()
    detector = _make_detector()
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    if width < 64 or height < 64:
        cap.release()
        return []

    step = max(1, int(round(fps / 8.0)))
    rms = _audio_rms(wav, audio_start, duration)
    pins = [_pin_from_anchor(a) for a in _normalize_anchors(anchors)]
    pins = [p for p in pins if p is not None]

    tracks: dict[int, TrackState] = {}
    next_id = 1
    hits: list[FaceHit] = []
    shot_index = 0
    last_cut_t = 0.0
    cut_times = [0.0]
    prev_hist = None
    prev_small = None
    frame_i = 0
    last_progress = 0.0
    gray = None

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t = frame_i / fps
        if t > duration + 0.08:
            break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (64, 64))
        hsv = cv2.cvtColor(cv2.resize(frame, (64, 64)), cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        if prev_hist is not None:
            bh = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
            pix = float(np.mean(np.abs(small.astype(np.float32) - prev_small.astype(np.float32))))
            if bh >= CUT_HIST and pix >= CUT_PIX and (t - last_cut_t) >= CUT_MIN_GAP:
                cut_times.append(round(t, 3))
                last_cut_t = t
                shot_index += 1
                for pin in pins:
                    pin.active = False
        prev_hist, prev_small = hist, small

        if frame_i % step == 0:
            detector.setInputSize((frame.shape[1], frame.shape[0]))
            _ret, faces = detector.detect(frame)
            screens = _screen_rects(gray, width, height)
            detected: list[FaceHit] = []
            if faces is not None:
                for row in faces:
                    hit = _row_to_hit(row, t, width, height, shot_index)
                    if not hit:
                        continue
                    hit.sharp = _sharpness(gray, hit)
                    hit.on_screen = _face_on_screen(hit, screens)
                    detected.append(hit)
            detected = _filter_background_faces(detected, height, width, pins, t)
            used: set[int] = set()
            for det in detected:
                tid, dist = _nearest_track(det, tracks, width)
                if tid is None or dist > 0.16 * width:
                    tid = next_id
                    next_id += 1
                    tracks[tid] = TrackState(last=det)
                det.track = tid
                st = tracks[tid]
                det.flow, st.mouth_prev = _mouth_flow(st.mouth_prev, gray, det)
                st.last = det
                st.samples.append((t, det.flow))
                used.add(tid)
                hits.append(det)
            _update_pins(pins, gray, detected, t, shot_index, width, height)
            if progress and t - last_progress > 1.4:
                last_progress = t
                progress(0.58 + 0.16 * min(1.0, t / max(duration, 0.1)), "Plans et visages…")
        frame_i += 1

    cap.release()
    if duration not in cut_times and abs(cut_times[-1] - duration) > 0.05:
        cut_times.append(round(duration, 3))
    else:
        cut_times[-1] = round(duration, 3)

    if progress:
        progress(0.76, "Suivi et locuteur…")
    keys = _build_crop_keys(
        hits, tracks, pins, cut_times, rms, width, height, duration
    )
    return keys


def _make_detector():
    cv2 = _cv2()
    path = str(ensure_yunet())
    return cv2.FaceDetectorYN.create(path, "", (320, 320), 0.55, 0.3, 5000)


def _row_to_hit(row, t: float, fw: int, fh: int, shot: int) -> FaceHit | None:
    x, y, w, h = [float(v) for v in row[:4]]
    if w < 12 or h < 12:
        return None
    x0 = max(0, int(x))
    y0 = max(0, int(y))
    x1 = min(fw, int(x + w))
    y1 = min(fh, int(y + h))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    conf = float(row[14]) if len(row) > 14 else 0.0
    cx = (x0 + x1) / 2
    cy = (y0 + y1) / 2
    ax, ay = cx, cy - (y1 - y0) * 0.08
    if len(row) >= 10:
        ax = (float(row[4]) + float(row[6])) / 2
        ay = (float(row[5]) + float(row[7])) / 2
    return FaceHit(
        t=t,
        track=0,
        cx=cx,
        cy=cy,
        x=x0,
        y=y0,
        w=x1 - x0,
        h=y1 - y0,
        shot=shot,
        mouth=_mouth_width(row),
        conf=conf,
        ax=ax,
        ay=ay,
    )


def _mouth_width(row) -> float:
    if len(row) < 15:
        return 0.0
    return float(math.hypot(float(row[10]) - float(row[12]), float(row[11]) - float(row[13])))


def _normalize_anchors(anchors: list[dict] | None) -> list[dict]:
    out = []
    for raw in anchors or []:
        try:
            nx = float(raw.get("nx", raw.get("x", 0.5)))
            ny = float(raw.get("ny", raw.get("y", 0.5)))
            t = float(raw.get("t", 0.0))
        except (TypeError, ValueError):
            continue
        if 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0:
            out.append({"nx": nx, "ny": ny, "t": max(0.0, t)})
    return out


def _pin_from_anchor(raw: dict) -> PinFollow | None:
    try:
        return PinFollow(nx=float(raw["nx"]), ny=float(raw["ny"]), t=float(raw["t"]))
    except (KeyError, TypeError, ValueError):
        return None


def _sharpness(gray: np.ndarray, hit: FaceHit) -> float:
    cv2 = _cv2()
    y0, y1 = max(0, hit.y), min(gray.shape[0], hit.y + hit.h)
    x0, x1 = max(0, hit.x), min(gray.shape[1], hit.x + hit.w)
    roi = gray[y0:y1, x0:x1]
    if roi.size < 40:
        return 0.0
    if roi.shape[0] > 64 or roi.shape[1] > 64:
        roi = cv2.resize(roi, (48, 48))
    return float(cv2.Laplacian(roi, cv2.CV_64F).var())


def _screen_rects(gray: np.ndarray, fw: int, fh: int) -> list[tuple[int, int, int, int]]:
    cv2 = _cv2()
    scale = 4
    small = cv2.resize(gray, (max(8, fw // scale), max(8, fh // scale)))
    edges = cv2.Canny(small, 55, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    min_area = (small.shape[0] * small.shape[1]) * 0.05
    max_area = (small.shape[0] * small.shape[1]) * 0.82
    rects: list[tuple[int, int, int, int]] = []
    for contour in contours:
        peri = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.04 * peri, True)
        if len(approx) != 4:
            continue
        x, y, w, h = cv2.boundingRect(approx)
        area = w * h
        if area < min_area or area > max_area:
            continue
        ratio = w / max(h, 1)
        if ratio < 0.45 or ratio > 2.6:
            continue
        rects.append((x * scale, y * scale, w * scale, h * scale))
    return rects


def _face_on_screen(hit: FaceHit, rects: list[tuple[int, int, int, int]]) -> bool:
    face_a = max(1, hit.w * hit.h)
    for rx, ry, rw, rh in rects:
        if not (rx <= hit.cx <= rx + rw and ry <= hit.cy <= ry + rh):
            continue
        screen_a = max(1, rw * rh)
        if face_a < 0.48 * screen_a:
            return True
    return False


def _anchor_hit(hit: FaceHit, pins: list[PinFollow], width: int, height: int, t: float) -> bool:
    for pin in pins:
        if abs(t - pin.t) > 3.5 and pin.shot is None:
            continue
        ax, ay = pin.nx * width, pin.ny * height
        if pin.cx and pin.cy:
            ax, ay = pin.cx, pin.cy
        if math.hypot(hit.ax - ax, hit.ay - ay) < 0.14 * width:
            return True
    return False


def _filter_background_faces(
    detected: list[FaceHit],
    height: int,
    width: int,
    pins: list[PinFollow],
    t: float,
) -> list[FaceHit]:
    if not detected:
        return []
    kept: list[FaceHit] = []
    for hit in detected:
        pinned = _anchor_hit(hit, pins, width, height, t)
        if pinned:
            kept.append(hit)
            continue
        rel_h = hit.h / max(height, 1)
        if hit.on_screen and (hit.sharp < 90 or rel_h < 0.22):
            continue
        if hit.sharp < 18 and rel_h < 0.12:
            continue
        kept.append(hit)
    if not kept:
        return detected
    if len(kept) == 1:
        return kept
    qualities = [h.sharp * ((h.h / max(height, 1)) ** 1.15) for h in kept]
    best = max(qualities) or 1.0
    sharpest = max(h.sharp for h in kept) or 1.0
    out = []
    for hit, q in zip(kept, qualities):
        if _anchor_hit(hit, pins, width, height, t):
            out.append(hit)
            continue
        if q >= 0.36 * best and hit.sharp >= 0.20 * sharpest:
            out.append(hit)
    return out or kept


def _mouth_flow(prev: np.ndarray | None, gray: np.ndarray, hit: FaceHit) -> tuple[float, np.ndarray]:
    cv2 = _cv2()
    y0 = hit.y + int(hit.h * 0.50)
    roi = gray[y0 : hit.y + hit.h, hit.x : hit.x + hit.w]
    if roi.size < 20:
        return 0.0, prev if prev is not None else np.zeros((32, 48), np.uint8)
    roi = cv2.resize(roi, (48, 32))
    if prev is None or prev.shape != roi.shape:
        return 0.0, roi
    flow = cv2.calcOpticalFlowFarneback(prev, roi, None, 0.5, 2, 11, 3, 5, 1.1, 0)
    mag = np.sqrt(flow[..., 0] ** 2 + flow[..., 1] ** 2)
    return float(np.mean(mag)), roi


def _nearest_track(det: FaceHit, tracks: dict[int, TrackState], width: int) -> tuple[int | None, float]:
    best_id, best_d = None, 1e9
    for tid, st in tracks.items():
        if st.last.shot != det.shot:
            continue
        if det.t - st.last.t > 0.85:
            continue
        d = math.hypot(det.ax - st.last.ax, det.ay - st.last.ay)
        size = abs(det.w - st.last.w) / max(st.last.w, 1)
        if size > 0.85:
            continue
        if d < best_d:
            best_d, best_id = d, tid
    return best_id, best_d


def _extract_patch(gray: np.ndarray, cx: float, cy: float, bw: float, bh: float) -> np.ndarray | None:
    pw = int(np.clip(bw * 1.1, 40, 128))
    ph = int(np.clip(bh * 1.25, 48, 150))
    x0 = max(0, int(cx - pw / 2))
    y0 = max(0, int(cy - ph / 2))
    x1 = min(gray.shape[1], x0 + pw)
    y1 = min(gray.shape[0], y0 + ph)
    if x1 - x0 < 16 or y1 - y0 < 16:
        return None
    return gray[y0:y1, x0:x1].copy()


def _match_patch(
    gray: np.ndarray, tpl: np.ndarray, cx: float, cy: float
) -> tuple[tuple[float, float] | None, float]:
    cv2 = _cv2()
    th, tw = tpl.shape[:2]
    if th < 8 or tw < 8:
        return None, 0.0
    pad_x, pad_y = int(tw * 1.1), int(th * 1.1)
    x0 = max(0, int(cx - pad_x))
    y0 = max(0, int(cy - pad_y))
    x1 = min(gray.shape[1], int(cx + pad_x))
    y1 = min(gray.shape[0], int(cy + pad_y))
    roi = gray[y0:y1, x0:x1]
    if roi.shape[0] < th or roi.shape[1] < tw:
        return None, 0.0
    res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
    _, maxv, _, maxloc = cv2.minMaxLoc(res)
    if float(maxv) < PIN_MATCH:
        return None, float(maxv)
    nx = x0 + maxloc[0] + tw / 2
    ny = y0 + maxloc[1] + th / 2
    return (float(nx), float(ny)), float(maxv)


def _update_pins(
    pins: list[PinFollow],
    gray: np.ndarray,
    detected: list[FaceHit],
    t: float,
    shot: int,
    width: int,
    height: int,
) -> None:
    """Active un pin dans son plan et suit le visage (détection + patch)."""
    cv2 = _cv2()
    for pin in pins:
        if pin.shot is not None and pin.shot != shot:
            pin.active = False
            continue
        if not pin.active and t + 0.08 >= pin.t:
            pin.active = True
            pin.shot = shot
            ax, ay = pin.nx * width, pin.ny * height
            near = min(detected, key=lambda h: math.hypot(h.ax - ax, h.ay - ay), default=None)
            if near is not None and math.hypot(near.ax - ax, near.ay - ay) < 0.16 * width:
                pin.cx, pin.cy = near.ax, near.ay
                pin.track = near.track
                pin.tpl = _extract_patch(gray, near.ax, near.ay, near.w, near.h)
            else:
                pin.cx, pin.cy = ax, ay
                pin.tpl = _extract_patch(gray, ax, ay, 72, 90)
            if pin.tpl is not None:
                pin.path.append((t, pin.cx, pin.cy))
            continue
        if not pin.active or pin.tpl is None:
            continue
        chosen: FaceHit | None = None
        if detected:
            chosen = min(detected, key=lambda h: math.hypot(h.ax - pin.cx, h.ay - pin.cy))
            if math.hypot(chosen.ax - pin.cx, chosen.ay - pin.cy) > 0.14 * width:
                chosen = None
        if chosen is not None:
            pin.cx, pin.cy = chosen.ax, chosen.ay
            pin.track = chosen.track
            fresh = _extract_patch(gray, chosen.ax, chosen.ay, chosen.w, chosen.h)
            if fresh is not None and fresh.shape == pin.tpl.shape:
                pin.tpl = cv2.addWeighted(pin.tpl, 0.88, fresh, 0.12, 0)
        else:
            pos, score = _match_patch(gray, pin.tpl, pin.cx, pin.cy)
            if pos is None:
                continue
            pin.cx, pin.cy = pos
        pin.path.append((t, pin.cx, pin.cy))


def _audio_rms(wav: Path, start: float, duration: float) -> np.ndarray:
    data, sr = sf.read(str(wav), always_2d=True)
    mono = np.mean(data, axis=1)
    a0 = max(0, int(start * sr))
    a1 = min(mono.size, int((start + duration) * sr))
    sl = mono[a0:a1]
    hop = max(1, int(0.1 * sr))
    n = max(1, int(math.ceil(duration / 0.1)))
    out = np.zeros(n, dtype=np.float32)
    for i in range(n):
        s = i * hop
        chunk = sl[s : s + hop]
        if chunk.size:
            out[i] = float(np.sqrt(np.mean(chunk**2)))
    return out


def _rms_at(rms: np.ndarray, t: float) -> float:
    i = int(t / 0.1)
    if i < 0 or i >= len(rms):
        return 0.0
    return float(rms[i])


def _talk_at(st: TrackState, t: float) -> float:
    window = [v for ts, v in st.samples if t - 0.45 <= ts <= t]
    if len(window) < 2:
        return window[0] if window else 0.0
    return float(np.std(window) + 0.35 * np.mean(window))


def _shot_windows(cut_times: list[float], duration: float) -> list[tuple[float, float, int]]:
    edges = sorted({round(max(0.0, min(duration, c)), 3) for c in cut_times})
    if edges[0] != 0.0:
        edges.insert(0, 0.0)
    if edges[-1] < duration - 0.02:
        edges.append(round(duration, 3))
    else:
        edges[-1] = round(duration, 3)
    out = []
    for i in range(len(edges) - 1):
        a, b = edges[i], edges[i + 1]
        if b - a >= 0.12:
            out.append((a, b, i))
    return out or [(0.0, round(duration, 3), 0)]


def _hits_in_shot(hits: list[FaceHit], t0: float, t1: float) -> list[FaceHit]:
    return [h for h in hits if t0 - 0.02 <= h.t < t1 + 0.02]


def _durable_tracks(shot_hits: list[FaceHit], min_n: int = 3) -> list[int]:
    by: dict[int, int] = defaultdict(int)
    for h in shot_hits:
        by[h.track] += 1
    return [tid for tid, n in by.items() if n >= min_n] or list(by)


def _infer_layout(shot_hits: list[FaceHit], width: int, height: int) -> str:
    durable = _durable_tracks(shot_hits, 4)
    if len(durable) < 2:
        return "single"
    by_track: dict[int, list[FaceHit]] = defaultdict(list)
    for h in shot_hits:
        if h.track in durable:
            by_track[h.track].append(h)
    med_x = {tid: float(np.median([h.cx for h in hs])) / width for tid, hs in by_track.items()}
    med_y = {tid: float(np.median([h.cy for h in hs])) / height for tid, hs in by_track.items()}
    xs, ys = list(med_x.values()), list(med_y.values())
    if max(xs) - min(xs) > 0.28 and min(xs) < 0.42 and max(xs) > 0.58:
        return "split_lr"
    if max(ys) - min(ys) > 0.28 and min(ys) < 0.42 and max(ys) > 0.58:
        return "split_tb"
    return "single"


def _pick_speaker_shot(
    shot_hits: list[FaceHit],
    tracks: dict[int, TrackState],
    allowed: set[int],
    rms: np.ndarray,
    t0: float,
    t1: float,
) -> list[tuple[float, int]]:
    by_t: dict[float, list[FaceHit]] = defaultdict(list)
    for h in shot_hits:
        if h.track in allowed:
            by_t[round(h.t, 2)].append(h)
    times = sorted(by_t)
    silence = max(0.008, float(np.median(rms) * 0.85)) if rms.size else 0.01
    current: int | None = None
    held_since = t0
    series: list[tuple[float, int]] = []
    for t in times:
        faces = [h for h in by_t[t] if h.track in allowed]
        scores = {h.track: _talk_at(tracks[h.track], t) for h in faces if h.track in tracks}
        if not scores:
            continue
        audio = _rms_at(rms, t)
        winner = max(scores, key=scores.get)
        if current is None:
            current = winner
            held_since = t
        elif audio < silence:
            pass
        elif winner != current:
            cur_s = scores.get(current, 0.0)
            win_s = scores[winner]
            held = t - held_since
            if win_s > cur_s * 1.25 and (held >= SPEAKER_HOLD or win_s > cur_s * 2.0):
                current = winner
                held_since = t
        if current is not None:
            series.append((t, current))
    if not series:
        biggest = max((h for h in shot_hits if h.track in allowed), key=lambda h: h.w * h.h, default=None)
        tid = biggest.track if biggest else (next(iter(allowed)) if allowed else 0)
        return [(t0, tid), (t1, tid)]
    return series


def _centers_for_track(
    shot_hits: list[FaceHit],
    tid: int,
    pin: PinFollow | None,
    t0: float,
    t1: float,
) -> list[tuple[float, float, float]]:
    pts = [(h.t, h.ax, h.ay) for h in shot_hits if h.track == tid]
    if pin and pin.path:
        merged = {round(t, 2): (t, x, y) for t, x, y in pts}
        for t, x, y in pin.path:
            if t0 - 0.05 <= t <= t1 + 0.05:
                merged[round(t, 2)] = (t, x, y)
        pts = [merged[k] for k in sorted(merged)]
    if not pts:
        return []
    if pts[0][0] > t0 + 0.08:
        pts = [(t0, pts[0][1], pts[0][2])] + pts
    if pts[-1][0] < t1 - 0.08:
        pts = pts + [(t1, pts[-1][1], pts[-1][2])]
    ts = np.array([p[0] for p in pts], dtype=np.float64)
    xs = np.array([p[1] for p in pts], dtype=np.float64)
    ys = np.array([p[2] for p in pts], dtype=np.float64)
    grid = np.arange(t0, t1 + 1e-4, FOLLOW_DT)
    xi = np.interp(grid, ts, xs)
    yi = np.interp(grid, ts, ys)
    return _smooth_path(grid, xi, yi, t0)


def _gauss_1d(arr: np.ndarray, sigma_s: float, dt: float) -> np.ndarray:
    """Lissage gaussien hors-ligne (pas de saut d’échantillon)."""
    if arr.size < 4:
        return arr
    sigma = max(0.7, sigma_s / max(dt, 1e-3))
    radius = int(math.ceil(3.0 * sigma))
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    k = np.exp(-(x * x) / (2.0 * sigma * sigma))
    k /= k.sum()
    pad = len(k) // 2
    padded = np.pad(arr, pad, mode="reflect")
    return np.convolve(padded, k, mode="valid")


def _smooth_path(
    grid: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    t0: float,
) -> list[tuple[float, float, float]]:
    """Filtre le tremblement YuNet et fige les premières images sur un crop stable."""
    xs = _gauss_1d(xs, SMOOTH_SIGMA, FOLLOW_DT)
    ys = _gauss_1d(ys, SMOOTH_SIGMA, FOLLOW_DT)
    head = grid <= (t0 + 0.55)
    if head.any():
        mx = float(np.median(xs[head]))
        my = float(np.median(ys[head]))
        blend_end = t0 + HOLD_HEAD + 0.22
        for i, t in enumerate(grid):
            if t <= t0 + HOLD_HEAD:
                xs[i], ys[i] = mx, my
            elif t < blend_end:
                a = (t - (t0 + HOLD_HEAD)) / 0.22
                xs[i] = mx * (1.0 - a) + xs[i] * a
                ys[i] = my * (1.0 - a) + ys[i] * a
    return list(zip(grid.tolist(), xs.tolist(), ys.tolist()))


def _crop_at(cx: float, cy: float, width: int, height: int, layout: str) -> dict:
    if layout == "split_lr":
        left = cx < width / 2
        x0 = 0 if left else width // 2
        return _fit_916(width, height, cx, cy, box=(x0, 0, width // 2, height))
    if layout == "split_tb":
        top = cy < height / 2
        y0 = 0 if top else height // 2
        return _fit_916(width, height, cx, cy, box=(0, y0, width, height // 2))
    return _fit_916(width, height, cx, cy, box=(0, 0, width, height))


def _key(t: float, crop: dict, jump: bool) -> dict:
    return {
        "t": round(float(t), 3),
        "x": int(crop["x"]),
        "y": int(crop["y"]),
        "w": int(crop["w"]),
        "h": int(crop["h"]),
        "jump": bool(jump),
    }


def _append_follow(
    keys: list[dict],
    centers: list[tuple[float, float, float]],
    width: int,
    height: int,
    layout: str,
    jump_first: bool,
) -> None:
    if not centers:
        return
    raw = [_key(t, _crop_at(cx, cy, width, height, layout), False) for t, cx, cy in centers]
    raw[0]["jump"] = jump_first
    keys.extend(_downsample_lerp(raw))


def _downsample_lerp(keys: list[dict]) -> list[dict]:
    """Garde assez de clés pour interpoler, sans recopier chaque frame."""
    if len(keys) <= 2:
        return keys
    out = [keys[0]]
    for k in keys[1:-1]:
        prev = out[-1]
        dt = float(k["t"]) - float(prev["t"])
        dist = abs(int(k["x"]) - int(prev["x"])) + abs(int(k["y"]) - int(prev["y"]))
        if k.get("jump") or dt >= LERP_DT or dist >= 18:
            out.append(k)
    last = keys[-1]
    if last["t"] - out[-1]["t"] > 0.04:
        out.append(last)
    else:
        out[-1] = last
    return out


def _build_crop_keys(
    hits: list[FaceHit],
    tracks: dict[int, TrackState],
    pins: list[PinFollow],
    cut_times: list[float],
    rms: np.ndarray,
    width: int,
    height: int,
    duration: float,
) -> list[dict]:
    keys: list[dict] = []
    windows = _shot_windows(cut_times, duration)
    center = _center_916(width, height)

    for t0, t1, _idx in windows:
        shot_hits = _hits_in_shot(hits, t0, t1)
        shot_pins = [p for p in pins if p.shot is not None and t0 - 0.05 <= p.t <= t1 + 0.05]
        if not shot_pins:
            shot_pins = [p for p in pins if p.path and any(t0 <= t <= t1 for t, _, _ in p.path)]
        layout = _infer_layout(shot_hits, width, height)
        durable = set(_durable_tracks(shot_hits, 3))
        pinned_tracks = {p.track for p in shot_pins if p.track is not None}

        if shot_pins and len(pinned_tracks) <= 1:
            pin = shot_pins[0]
            tid = pin.track if pin.track is not None else (next(iter(durable)) if durable else 0)
            centers = _centers_for_track(shot_hits, tid, pin, t0, t1)
            if centers:
                _append_follow(keys, centers, width, height, "single", jump_first=True)
            else:
                keys.append(_key(t0, _crop_at(pin.cx or width / 2, pin.cy or height / 2, width, height, "single"), True))
            continue

        allowed = pinned_tracks or durable
        n_faces = len(allowed)
        if n_faces <= 1:
            tid = next(iter(allowed)) if allowed else 0
            pin = shot_pins[0] if shot_pins else None
            centers = _centers_for_track(shot_hits, tid, pin, t0, t1)
            if centers:
                _append_follow(keys, centers, width, height, layout if n_faces else "single", True)
            else:
                keys.append(_key(t0, center, True))
            continue

        series = _pick_speaker_shot(shot_hits, tracks, allowed, rms, t0, t1)
        raw: list[tuple[float, float, int]] = []
        a, tid = t0, series[0][1]
        for t, cur in series:
            if cur != tid:
                raw.append((a, t, tid))
                a, tid = t, cur
        raw.append((a, t1, tid))
        merged: list[tuple[float, float, int]] = []
        for a, b, tid in raw:
            if merged and (b - a) < 0.85:
                pa, pb, ptid = merged[-1]
                merged[-1] = (pa, b, ptid)
            else:
                merged.append((a, b, tid))
        if merged:
            merged[0] = (t0, merged[0][1], merged[0][2])
            merged[-1] = (merged[-1][0], t1, merged[-1][2])
        pin_by_track = {p.track: p for p in shot_pins if p.track is not None}
        for a, b, tid in merged:
            pin = pin_by_track.get(tid)
            centers = _centers_for_track(shot_hits, tid, pin, a, b)
            if centers:
                _append_follow(keys, centers, width, height, layout, jump_first=True)
            else:
                keys.append(_key(a, center, True))

    if not keys:
        keys = [_key(0.0, center, False), _key(duration, center, False)]
    else:
        if keys[0]["t"] > 0.04:
            keys.insert(0, {**keys[0], "t": 0.0, "jump": False})
        keys[0]["jump"] = False
        if keys[-1]["t"] < duration - 0.05:
            keys.append({**keys[-1], "t": round(duration, 3), "jump": False})
    return keys


def _center_916(width: int, height: int) -> dict:
    return _fit_916(width, height, width / 2, height / 2, box=(0, 0, width, height))


def _fit_916(
    frame_w: int,
    frame_h: int,
    cx: float,
    cy: float,
    box: tuple[int, int, int, int],
) -> dict:
    """Crop 9:16 dans `box`, centré un peu au-dessus du visage (front)."""
    bx, by, bw, bh = box
    target = 9 / 16
    ch = bh
    cw = ch * target
    if cw > bw:
        cw = bw
        ch = cw / target
    cy = cy - ch * 0.06
    x = cx - cw / 2
    y = cy - ch / 2
    x = min(max(x, bx), bx + bw - cw)
    y = min(max(y, by), by + bh - ch)
    x, y, cw, ch = _even_rect(x, y, cw, ch, frame_w, frame_h)
    return {"x": x, "y": y, "w": cw, "h": ch}


def _even_rect(x, y, w, h, fw, fh) -> tuple[int, int, int, int]:
    def even(v: float) -> int:
        return int(v) // 2 * 2

    x, y, w, h = even(x), even(y), even(w), even(h)
    w = max(2, w)
    h = max(2, h)
    if x + w > fw:
        x = even(fw - w)
    if y + h > fh:
        y = even(fh - h)
    x = max(0, x)
    y = max(0, y)
    return x, y, w, h
