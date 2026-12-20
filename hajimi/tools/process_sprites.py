"""Studio-grade transparent PNG cutout & spine-axis alignment pipeline (v2).

Improvements in v2:
- Imports all newly generated high-res sprites cleanly into assets/raw/.
- Computes each sprite's true body spine center X (face + shoes median, immune to
  swinging tails or outstretched sleeves) and stores `axis_x_ratio` in manifest.json
  so switching poses NEVER shifts Hakimi horizontally (eliminates twitching!).
- Pixel-matches `idle_blink.png` to `idle.png` dimensions and spine axis for seamless blinking.
- Preserves 100% of white socks, white skirts, eye sclera, and the white kitten.
"""

from __future__ import annotations

from collections import deque
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "assets" / "raw"
REF_DIR = PROJECT_ROOT / "assets" / "references"
OUT_DIR = PROJECT_ROOT / "assets" / "sprites"

SPRITE_MANIFEST_VERSION = 2

# Auto-import table for newly generated v2 sprites if not yet copied into assets/raw/
_ARTIFACT_IMPORT_MAP: dict[str, str] = {
    "idle_blink": r"C:\Users\Admin（无密码）\.gemini\antigravity\brain\ce228a2d-b13b-40d9-a44d-ad95f871a24f\catgirl_idle_blink_1797765874500.jpg",
    "wink_peace": r"C:\Users\Admin（无密码）\.gemini\antigravity\brain\ce228a2d-b13b-40d9-a44d-ad95f871a24f\catgirl_wink_peace_1797765860396.jpg",
    "eat_fish": r"C:\Users\Admin（无密码）\.gemini\antigravity\brain\ce228a2d-b13b-40d9-a44d-ad95f871a24f\catgirl_eat_fish_1797765861599.jpg",
    "thinking": r"C:\Users\Admin（无密码）\.gemini\antigravity\brain\ce228a2d-b13b-40d9-a44d-ad95f871a24f\catgirl_thinking_1797765936614.jpg",
    "shy_sad": r"C:\Users\Admin（无密码）\.gemini\antigravity\brain\ce228a2d-b13b-40d9-a44d-ad95f871a24f\catgirl_shy_sad_1797765944107.jpg",
    "music_vibe": r"C:\Users\Admin（无密码）\.gemini\antigravity\brain\ce228a2d-b13b-40d9-a44d-ad95f871a24f\catgirl_music_vibe_1797765943575.jpg",
    "stretch_yawn": r"C:\Users\Admin（无密码）\.gemini\antigravity\brain\ce228a2d-b13b-40d9-a44d-ad95f871a24f\catgirl_stretch_yawn_1797766021796.jpg",
    "walk_1": r"C:\Users\Admin（无密码）\.gemini\antigravity\brain\ce228a2d-b13b-40d9-a44d-ad95f871a24f\catgirl_walk_1_1797766022575.jpg",
    "walk_2": r"C:\Users\Admin（无密码）\.gemini\antigravity\brain\ce228a2d-b13b-40d9-a44d-ad95f871a24f\catgirl_walk_2_1797766019555.jpg",
}


def sync_generated_raw_assets() -> list[str]:
    """Copy newly generated raw illustrations into assets/raw/ if available."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name, src_str in _ARTIFACT_IMPORT_MAP.items():
        dst = RAW_DIR / f"{name}.jpg"
        src = Path(src_str)
        if not dst.exists() and src.exists():
            shutil.copy2(src, dst)
            copied.append(name)
    return copied


def _bfs_border_bg(
    rgb: np.ndarray,
    seed_edges: tuple[str, ...] = ("top", "bottom", "left", "right"),
    min_ch_thresh: int = 232,
    sat_thresh: int = 28,
) -> np.ndarray:
    h, w, _ = rgb.shape
    r = rgb[:, :, 0].astype(np.int16)
    g = rgb[:, :, 1].astype(np.int16)
    b = rgb[:, :, 2].astype(np.int16)
    min_c = np.minimum(np.minimum(r, g), b)
    max_c = np.maximum(np.maximum(r, g), b)
    is_bg_cand = (min_c >= min_ch_thresh) & ((max_c - min_c) <= sat_thresh)

    bg = np.zeros((h, w), dtype=bool)
    q: deque[tuple[int, int]] = deque()

    def try_seed(y: int, x: int) -> None:
        if is_bg_cand[y, x] and not bg[y, x]:
            bg[y, x] = True
            q.append((y, x))

    if "top" in seed_edges:
        for x in range(w):
            try_seed(0, x)
    if "bottom" in seed_edges:
        for x in range(w):
            try_seed(h - 1, x)
    if "left" in seed_edges:
        for y in range(h):
            try_seed(y, 0)
    if "right" in seed_edges:
        for y in range(h):
            try_seed(y, w - 1)

    while q:
        y, x = q.popleft()
        if y > 0 and is_bg_cand[y - 1, x] and not bg[y - 1, x]:
            bg[y - 1, x] = True
            q.append((y - 1, x))
        if y + 1 < h and is_bg_cand[y + 1, x] and not bg[y + 1, x]:
            bg[y + 1, x] = True
            q.append((y + 1, x))
        if x > 0 and is_bg_cand[y, x - 1] and not bg[y, x - 1]:
            bg[y, x - 1] = True
            q.append((y, x - 1))
        if x + 1 < w and is_bg_cand[y, x + 1] and not bg[y, x + 1]:
            bg[y, x + 1] = True
            q.append((y, x + 1))

    return bg


def _bfs_pastel_bg(rgb: np.ndarray, bg_dist_thresh: float = 30.0) -> np.ndarray:
    h, w, _ = rgb.shape
    f = rgb.astype(np.float32)
    luma = 0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]
    sat = np.max(f, axis=2) - np.min(f, axis=2)
    is_bg_cand = (luma >= 216.0) & (sat <= 34.0)

    bg = np.zeros((h, w), dtype=bool)
    q: deque[tuple[int, int]] = deque()

    def try_seed(y: int, x: int) -> None:
        if is_bg_cand[y, x] and not bg[y, x]:
            bg[y, x] = True
            q.append((y, x))

    for x in range(w):
        try_seed(0, x)
        try_seed(h - 1, x)
    for y in range(h):
        try_seed(y, 0)
        try_seed(y, w - 1)

    while q:
        y, x = q.popleft()
        cur = f[y, x]
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and not bg[ny, nx] and is_bg_cand[ny, nx]:
                if float(np.abs(f[ny, nx] - cur).max()) <= bg_dist_thresh:
                    bg[ny, nx] = True
                    q.append((ny, nx))

    return bg


def _remove_pure_white_pockets(
    rgb: np.ndarray,
    bg: np.ndarray,
    min_area: int = 200,
    strict_white: int = 251,
    max_y_ratio: float = 0.68,
) -> np.ndarray:
    h, w, _ = rgb.shape
    y_limit = int(h * max_y_ratio)
    min_c = np.min(rgb, axis=2)
    max_c = np.max(rgb, axis=2)

    pure = (~bg) & (min_c >= strict_white) & ((max_c - min_c) <= 6)
    pure[y_limit:, :] = False

    visited = np.zeros((h, w), dtype=bool)
    out_bg = bg.copy()

    ys, xs = np.where(pure)
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if visited[sy, sx]:
            continue
        comp: list[tuple[int, int]] = []
        q: deque[tuple[int, int]] = deque([(sy, sx)])
        visited[sy, sx] = True
        while q:
            y, x = q.popleft()
            comp.append((y, x))
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < y_limit and 0 <= nx < w and pure[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    q.append((ny, nx))

        if len(comp) < min_area:
            continue

        cy = np.array([p[0] for p in comp])
        cx = np.array([p[1] for p in comp])
        patch = rgb[cy, cx]
        if float(np.mean(patch)) < 253.8:
            continue

        mean_y_ratio = float(cy.mean()) / h
        mean_x_ratio = float(cx.mean()) / w
        if 0.14 <= mean_y_ratio <= 0.62 and 0.36 <= mean_x_ratio <= 0.64 and len(comp) < 1200:
            continue

        for y, x in comp:
            out_bg[y, x] = True
        q2 = deque(comp)
        while q2:
            y, x = q2.popleft()
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < y_limit and 0 <= nx < w and not out_bg[ny, nx]:
                    px = rgb[ny, nx]
                    mn = int(min(px[0], px[1], px[2]))
                    mx = int(max(px[0], px[1], px[2]))
                    if mn >= 240 and (mx - mn) <= 14:
                        out_bg[ny, nx] = True
                        q2.append((ny, nx))

    return out_bg


def _decontaminate_and_build_rgba(rgb: np.ndarray, bg: np.ndarray) -> Image.Image:
    h, w, _ = rgb.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, :3] = rgb
    alpha = np.where(bg, 0, 255).astype(np.float32)

    bg_dil1 = bg.copy()
    bg_dil1[1:, :] |= bg[:-1, :]
    bg_dil1[:-1, :] |= bg[1:, :]
    bg_dil1[:, 1:] |= bg[:, :-1]
    bg_dil1[:, :-1] |= bg[:, 1:]
    edge1 = bg_dil1 & (~bg)

    bg_dil2 = bg_dil1.copy()
    bg_dil2[1:, :] |= bg_dil1[:-1, :]
    bg_dil2[:-1, :] |= bg_dil1[1:, :]
    bg_dil2[:, 1:] |= bg_dil1[:, :-1]
    bg_dil2[:, :-1] |= bg_dil1[:, 1:]
    edge2 = bg_dil2 & (~bg_dil1)

    r = rgb[:, :, 0].astype(np.float32)
    g = rgb[:, :, 1].astype(np.float32)
    b = rgb[:, :, 2].astype(np.float32)
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    sat = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)

    for mask, luma_cut, strength in ((edge1, 185.0, 1.0), (edge2, 226.0, 0.50)):
        fringe = mask & (luma >= luma_cut) & (sat <= 42.0)
        ys, xs = np.where(fringe)
        if len(ys) == 0:
            continue
        lv = luma[ys, xs]
        a_norm = np.clip((252.0 - lv) / max(1.0, (252.0 - luma_cut)), 0.0, 1.0)
        a_final = 1.0 - strength * (1.0 - a_norm)
        alpha[ys, xs] = a_final * 255.0

        denom = np.maximum(a_final, 0.22)
        for ch in range(3):
            c_obs = rgba[ys, xs, ch].astype(np.float32)
            c_rec = np.clip((c_obs - (1.0 - a_final) * 255.0) / denom, 0.0, 255.0)
            rgba[ys, xs, ch] = c_rec.astype(np.uint8)

    rgba[:, :, 3] = np.clip(alpha, 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA")


def _keep_largest_component(img: Image.Image) -> Image.Image:
    arr = np.array(img)
    fg = arr[:, :, 3] > 24
    h, w = fg.shape
    visited = np.zeros((h, w), dtype=bool)
    best: list[tuple[int, int]] = []

    ys, xs = np.where(fg)
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if visited[sy, sx]:
            continue
        comp: list[tuple[int, int]] = []
        q: deque[tuple[int, int]] = deque([(sy, sx)])
        visited[sy, sx] = True
        while q:
            y, x = q.popleft()
            comp.append((y, x))
            if y > 0 and fg[y - 1, x] and not visited[y - 1, x]:
                visited[y - 1, x] = True
                q.append((y - 1, x))
            if y + 1 < h and fg[y + 1, x] and not visited[y + 1, x]:
                visited[y + 1, x] = True
                q.append((y + 1, x))
            if x > 0 and fg[y, x - 1] and not visited[y, x - 1]:
                visited[y, x - 1] = True
                q.append((y, x - 1))
            if x + 1 < w and fg[y, x + 1] and not visited[y, x + 1]:
                visited[y, x + 1] = True
                q.append((y, x + 1))
        if len(comp) > len(best):
            best = comp

    keep = np.zeros((h, w), dtype=bool)
    for y, x in best:
        keep[y, x] = True
    arr[~keep, 3] = 0
    return Image.fromarray(arr, mode="RGBA")


def _compute_spine_axis_ratio(img: Image.Image) -> float:
    """Compute true horizontal spine axis (head + feet median X, immune to tails/sleeves)."""
    arr = np.array(img)
    h, w = arr.shape[:2]
    fg = arr[:, :, 3] > 40

    # Upper head/neck band (15%..32% height) and lower feet/ankle band (78%..96% height)
    head_band = fg[int(h * 0.15) : int(h * 0.32), :]
    feet_band = fg[int(h * 0.78) : int(h * 0.96), :]

    _, hx = np.where(head_band)
    _, fx = np.where(feet_band)

    if len(hx) > 20 and len(fx) > 20:
        cx = 0.55 * float(np.median(hx)) + 0.45 * float(np.median(fx))
    elif len(hx) > 20:
        cx = float(np.median(hx))
    else:
        _, all_x = np.where(fg)
        cx = float(np.median(all_x)) if len(all_x) else w * 0.5

    return round(cx / max(1.0, float(w)), 4)


def _trim_and_resize(
    img: Image.Image,
    target_height: int = 680,
    pad: int = 8,
    flush_right: bool = False,
    force_size: tuple[int, int] | None = None,
) -> Image.Image:
    arr = np.array(img)
    ys, xs = np.where(arr[:, :, 3] > 16)
    if len(ys) == 0:
        return img
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    if flush_right:
        x1 = arr.shape[1]
    cropped = img.crop((x0, y0, x1, y1))

    if force_size is not None:
        tw, th = force_size
        resized = cropped.resize((tw - pad * 2, th - pad * 2), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        canvas.paste(resized, (pad, pad))
        return canvas

    cw, ch = cropped.size
    scale = target_height / float(ch)
    nw = max(1, int(round(cw * scale)))
    nh = target_height
    resized = cropped.resize((nw, nh), Image.Resampling.LANCZOS)

    right_pad = 0 if flush_right else pad
    canvas = Image.new("RGBA", (nw + pad + right_pad, nh + pad * 2), (0, 0, 0, 0))
    canvas.paste(resized, (pad, pad))
    return canvas


def process_full_sprite(
    src: Path,
    dst: Path,
    target_height: int = 680,
    remove_pockets: bool = True,
    force_size: tuple[int, int] | None = None,
) -> dict:
    im = Image.open(src).convert("RGB")
    rgb = np.array(im)
    bg = _bfs_border_bg(rgb)
    if remove_pockets:
        bg = _remove_pure_white_pockets(rgb, bg, min_area=200, strict_white=251, max_y_ratio=0.68)
    rgba = _decontaminate_and_build_rgba(rgb, bg)
    out = _trim_and_resize(rgba, target_height=target_height, force_size=force_size)
    out.save(dst, "PNG")
    return {
        "file": dst.name,
        "width": out.width,
        "height": out.height,
        "axis_x_ratio": _compute_spine_axis_ratio(out),
    }


def process_peek_sprite(src: Path, dst: Path, target_height: int = 520) -> dict:
    im = Image.open(src).convert("RGB")
    rgb = np.array(im)
    h, w, _ = rgb.shape

    search_start = int(w * 0.80)
    gray = rgb.mean(axis=2)
    best_x = w
    for x in range(w - 1, search_start, -1):
        col = gray[int(h * 0.45) : int(h * 0.98), x]
        right_mean = (
            float(gray[int(h * 0.65) : int(h * 0.95), min(w - 1, x + 4) :].mean())
            if x + 4 < w
            else 255.0
        )
        non_white_frac = float((col < 235).mean())
        if non_white_frac > 0.45 and right_mean > 248.0:
            best_x = x
            break

    crop_x = max(int(w * 0.75), best_x - 2)
    sub_rgb = rgb[:, :crop_x, :]

    bg = _bfs_border_bg(sub_rgb, seed_edges=("top", "bottom", "left"))
    bg = _remove_pure_white_pockets(sub_rgb, bg, min_area=200, strict_white=251, max_y_ratio=0.95)
    rgba = _decontaminate_and_build_rgba(sub_rgb, bg)
    out = _trim_and_resize(rgba, target_height=target_height, pad=6, flush_right=True)
    out.save(dst, "PNG")
    return {
        "file": dst.name,
        "width": out.width,
        "height": out.height,
        "flush_right": True,
        "axis_x_ratio": 0.5,
    }


def process_threeview_extras(src: Path, out_dir: Path, target_height: int = 680) -> dict[str, dict]:
    im = Image.open(src).convert("RGB")
    w, h = im.size
    crops = {
        "kitten": (0, 0, int(w * 0.395), h),
        "walk_side": (int(w * 0.405), 0, int(w * 0.645), h),
        "sulking": (int(w * 0.655), 0, w, h),
    }
    meta: dict[str, dict] = {}
    for name, box in crops.items():
        sub = im.crop(box)
        rgb = np.array(sub)
        bg = _bfs_pastel_bg(rgb, bg_dist_thresh=30.0)
        if name != "kitten":
            bg = _remove_pure_white_pockets(rgb, bg, min_area=240, strict_white=244, max_y_ratio=0.72)
        rgba = _decontaminate_and_build_rgba(rgb, bg)
        rgba = _keep_largest_component(rgba)
        out = _trim_and_resize(rgba, target_height=target_height)
        dst = out_dir / f"{name}.png"
        out.save(dst, "PNG")
        meta[name] = {
            "file": dst.name,
            "width": out.width,
            "height": out.height,
            "axis_x_ratio": _compute_spine_axis_ratio(out),
        }
    return meta


def process_avatar(src: Path, dst: Path, size: int = 256) -> dict:
    im = Image.open(src).convert("RGB")
    arr = np.array(im)
    row_means = arr.mean(axis=(1, 2))
    bright_rows = np.where(row_means > 120)[0]
    y0 = int(bright_rows[0]) + 4 if len(bright_rows) else 0
    y1 = int(bright_rows[-1]) - 4 if len(bright_rows) else im.height
    art = im.crop((0, y0, im.width, y1))

    aw, ah = art.size
    sq = int(min(aw * 0.76, ah * 0.66))
    cx = int(aw * 0.46)
    cy = int(ah * 0.25)
    left = max(0, min(aw - sq, cx - sq // 2))
    top = max(0, min(ah - sq, cy - sq // 2))
    face = art.crop((left, top, left + sq, top + sq)).resize((size, size), Image.Resampling.LANCZOS)
    face.save(dst, "PNG")
    return {"file": dst.name, "width": size, "height": size}


def build_contact_sheet(sprites_dir: Path, names: list[str], out_path: Path) -> None:
    cols = 5
    cell_w, cell_h = 260, 320
    rows = (len(names) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (28, 24, 48))

    arr = np.array(sheet)
    yy, xx = np.indices((arr.shape[0], arr.shape[1]))
    checker = ((xx // 16) + (yy // 16)) % 2 == 0
    arr[checker] = (38, 33, 62)
    sheet = Image.fromarray(arr, mode="RGB")

    for idx, name in enumerate(names):
        p = sprites_dir / f"{name}.png"
        if not p.exists():
            continue
        im = Image.open(p).convert("RGBA")
        scale = min((cell_w - 20) / im.width, (cell_h - 26) / im.height)
        nw = max(1, int(im.width * scale))
        nh = max(1, int(im.height * scale))
        im_r = im.resize((nw, nh), Image.Resampling.LANCZOS)
        r_i, c_i = divmod(idx, cols)
        ox = c_i * cell_w + (cell_w - nw) // 2
        oy = r_i * cell_h + (cell_h - nh) // 2
        sheet.paste(im_r, (ox, oy), im_r)

    sheet.save(out_path, "PNG")


def needs_rebuild() -> bool:
    manifest_path = OUT_DIR / "manifest.json"
    if not manifest_path.exists():
        return True
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if int(data.get("_version", 0)) < SPRITE_MANIFEST_VERSION:
            return True
        # Also check if any new artifact image is ready to import
        for name, src_str in _ARTIFACT_IMPORT_MAP.items():
            if not (OUT_DIR / f"{name}.png").exists() and (
                (RAW_DIR / f"{name}.jpg").exists() or Path(src_str).exists()
            ):
                return True
        return False
    except Exception:
        return True


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sync_generated_raw_assets()

    manifest: dict = {"_version": SPRITE_MANIFEST_VERSION}

    # Process idle first so idle_blink matches its exact pixel dimensions & spine axis!
    idle_size: tuple[int, int] | None = None
    idle_axis: float | None = None
    if (RAW_DIR / "idle.jpg").exists():
        manifest["idle"] = process_full_sprite(
            RAW_DIR / "idle.jpg",
            OUT_DIR / "idle.png",
            target_height=680,
            remove_pockets=True,
        )
        idle_size = (manifest["idle"]["width"], manifest["idle"]["height"])
        idle_axis = manifest["idle"]["axis_x_ratio"]

    if (RAW_DIR / "idle_blink.jpg").exists():
        manifest["idle_blink"] = process_full_sprite(
            RAW_DIR / "idle_blink.jpg",
            OUT_DIR / "idle_blink.png",
            target_height=680,
            remove_pockets=True,
            force_size=idle_size,
        )
        if idle_axis is not None:
            manifest["idle_blink"]["axis_x_ratio"] = idle_axis

    full_specs = [
        ("happy", True, 680),
        ("proud", True, 680),
        ("curious", True, 680),
        ("drag", True, 680),
        ("perch", True, 680),
        ("thinking", True, 680),
        ("shy_sad", True, 680),
        ("wink_peace", True, 680),
        ("eat_fish", True, 680),
        ("music_vibe", True, 680),
        # Arms raised overhead -> give slightly taller canvas so head/body scale matches idle!
        ("stretch_yawn", True, 735),
        ("walk_1", True, 680),
        ("walk_2", True, 680),
        ("sleepy", False, 560),
    ]
    for name, rm_pockets, h_target in full_specs:
        src = RAW_DIR / f"{name}.jpg"
        if src.exists():
            manifest[name] = process_full_sprite(
                src,
                OUT_DIR / f"{name}.png",
                target_height=h_target,
                remove_pockets=rm_pockets,
            )

    if (RAW_DIR / "peek.jpg").exists():
        manifest["peek"] = process_peek_sprite(RAW_DIR / "peek.jpg", OUT_DIR / "peek.png")

    if (REF_DIR / "ref_threeview.jpg").exists():
        manifest.update(process_threeview_extras(REF_DIR / "ref_threeview.jpg", OUT_DIR))

    if (REF_DIR / "ref_closeup.jpg").exists():
        manifest["avatar"] = process_avatar(REF_DIR / "ref_closeup.jpg", OUT_DIR / "avatar.png")

    if "perch" in manifest:
        manifest["perch"]["perch_y_ratio"] = 0.57
    if "stretch_yawn" in manifest:
        # Scale factor hint so body height matches standing sprites despite raised arms
        manifest["stretch_yawn"]["height_scale"] = 1.08

    (OUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    preview_order = [
        k
        for k in (
            "idle",
            "idle_blink",
            "happy",
            "proud",
            "curious",
            "wink_peace",
            "eat_fish",
            "thinking",
            "shy_sad",
            "music_vibe",
            "stretch_yawn",
            "drag",
            "perch",
            "peek",
            "sleepy",
            "walk_1",
            "walk_2",
            "kitten",
            "walk_side",
            "sulking",
        )
        if k in manifest
    ]
    build_contact_sheet(OUT_DIR, preview_order, OUT_DIR / "_preview_sheet.png")
    print(f"Processed {len(preview_order)} sprites + avatar (v{SPRITE_MANIFEST_VERSION}).")


if __name__ == "__main__":
    main()
