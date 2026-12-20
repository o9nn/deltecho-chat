#!/usr/bin/env python3
"""Bake a photo likeness onto the Miara Cubism rig.

Reads scripts/likeness/<id>.json and:
  1. poses the Miara .moc3 at `restPose` with the shipped Cubism Core,
  2. fits a thin-plate spline from Miara landmarks to the reference photo,
  3. projects the photo (color and alpha) into the atlas through the warped
     rest mesh, so the rest pose reproduces the photo,
  4. writes the warp and pose as a TypeScript module for the runtime, which
     applies the same warp to live vertices every frame.

Parts the character does not have land on transparent background. Face skin
under the eyes is filled with skin so blinks do not reveal the photo's open
eyes, and `keepOfficial` meshes (mouth interior, teeth) keep Miara's art.

usage: python3 packages/avatar/scripts/bake-likeness.py deep-tree-echo
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
PACKAGES = HERE.parents[1]
CORE = PACKAGES / "frontend/static/live2dcubismcore.min.js"
EDGE_GROW_PX = 4
CHUNK = 400_000


def _u(r2: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.nan_to_num(0.5 * r2 * np.log(r2))


def fit_tps(src: np.ndarray, dst: np.ndarray) -> dict:
    n = len(src)
    k = _u(((src[:, None, :] - src[None, :, :]) ** 2).sum(-1))
    p = np.hstack([np.ones((n, 1)), src])
    a = np.zeros((n + 3, n + 3))
    a[:n, :n] = k
    a[:n, n:] = p
    a[n:, :n] = p.T
    b = np.zeros((n + 3, 2))
    b[:n] = dst
    sol = np.linalg.solve(a, b)
    return {
        "centers": src.tolist(),
        "wx": sol[:n, 0].tolist(),
        "wy": sol[:n, 1].tolist(),
        "ax": sol[n:, 0].tolist(),
        "ay": sol[n:, 1].tolist(),
    }


def tps_eval(warp: dict, pts: np.ndarray) -> np.ndarray:
    centers = np.asarray(warp["centers"], dtype=np.float64)
    wx = np.asarray(warp["wx"])
    wy = np.asarray(warp["wy"])
    ax, ay = warp["ax"], warp["ay"]
    out = np.empty_like(pts)
    for start in range(0, len(pts), CHUNK):
        p = pts[start : start + CHUNK]
        u = _u(((p[:, None, :] - centers[None, :, :]) ** 2).sum(-1))
        out[start : start + CHUNK, 0] = ax[0] + ax[1] * p[:, 0] + ax[2] * p[:, 1] + u @ wx
        out[start : start + CHUNK, 1] = ay[0] + ay[1] * p[:, 0] + ay[2] * p[:, 1] + u @ wy
    return out


def bilinear(img: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    x = np.clip(x, 0, w - 1.001)
    y = np.clip(y, 0, h - 1.001)
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    fx = (x - x0)[:, None]
    fy = (y - y0)[:, None]
    top = img[y0, x0] * (1 - fx) + img[y0, x0 + 1] * fx
    bottom = img[y0 + 1, x0] * (1 - fx) + img[y0 + 1, x0 + 1] * fx
    return top * (1 - fy) + bottom * fy


def gaussian_blur(img: np.ndarray, sigma: float) -> np.ndarray:
    radius = int(3 * sigma)
    kernel = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma) ** 2)
    kernel /= kernel.sum()
    out = img.astype(np.float64)
    for axis in (0, 1):
        pad = [(0, 0)] * out.ndim
        pad[axis] = (radius, radius)
        padded = np.pad(out, pad, mode="edge")
        acc = np.zeros_like(out)
        for offset, weight in enumerate(kernel):
            acc += weight * np.take(padded, range(offset, offset + out.shape[axis]), axis=axis)
        out = acc
    return out


def masked_blur(rgba: np.ndarray, keep: np.ndarray, sigma: float) -> np.ndarray:
    """Normalized-convolution fill: blur only `keep` pixels, renormalize."""
    num = gaussian_blur(rgba[..., :3] * keep[..., None], sigma)
    den = gaussian_blur(keep.astype(np.float64), sigma)
    return num / np.maximum(den[..., None], 1e-4)


def pose_model(cfg: dict, workdir: Path) -> dict:
    params = workdir / "pose.json"
    out = workdir / "posed.json"
    params.write_text(json.dumps(cfg["restPose"]))
    subprocess.run(
        ["node", str(HERE / "dump-moc-uv-triangles.cjs"), str(CORE),
         str(PACKAGES / cfg["sourceModel"]), str(out), str(params)],
        check=True,
        capture_output=True,
    )
    return json.loads(out.read_text())


def fit_likeness(cfg: dict) -> dict:
    place = cfg["photoPlacement"]
    src, dst = [], []
    for landmark in cfg["landmarks"]:
        px, py = landmark["photo"]
        src.append(landmark["miara"])
        dst.append([place["originX"] + px * place["unitsPerPx"], place["originY"] - py * place["unitsPerPx"]])
    for anchor in cfg.get("anchors", []):
        src.append(anchor)
        dst.append(anchor)
    return fit_tps(np.asarray(src, dtype=np.float64), np.asarray(dst, dtype=np.float64))


def project(cfg: dict, pose: list, warp: dict) -> np.ndarray:
    official = np.array(Image.open(PACKAGES / cfg["sourceAtlas"]).convert("RGBA"), dtype=np.float64)
    photo = np.array(Image.open(PACKAGES / cfg["reference"]).convert("RGBA"), dtype=np.float64)
    place = cfg["photoPlacement"]
    groups = cfg["partGroups"]
    height, width = official.shape[:2]

    def group_of(chain: list) -> str:
        for part in chain:
            for name, ids in groups.items():
                if part in ids:
                    return name
        return "default"

    # Rasterize every ArtMesh triangle into atlas space (Cubism V runs bottom-up).
    label = Image.new("I", (width, height), 0)
    draw = ImageDraw.Draw(label)
    tri_uv, tri_pos, tri_group, tri_drawable = [], [], [], []
    for drawable in pose:
        group = group_of(drawable.get("parts", []))
        # Additive / multiplicative meshes are Miara's highlights and shadows;
        # photo pixels there would brighten or darken the likeness.
        if group == "hidden" or drawable.get("blend", 0):
            continue
        uv = np.array(drawable["uvs"], dtype=np.float64).reshape(-1, 2)
        uv_px = np.stack([uv[:, 0] * width, (1 - uv[:, 1]) * height], 1)
        pos = np.array(drawable["positions"], dtype=np.float64).reshape(-1, 2)
        idx = drawable["indices"]
        for a, b, c in zip(idx[0::3], idx[1::3], idx[2::3]):
            tri_uv.append(uv_px[[a, b, c]])
            tri_pos.append(pos[[a, b, c]])
            tri_group.append(group)
            tri_drawable.append(drawable["id"])
            draw.polygon([tuple(p) for p in uv_px[[a, b, c]]], fill=len(tri_uv))
    owner = np.array(label, dtype=np.int64) - 1
    # Pad islands so texture filtering at mesh edges never pulls in transparent
    # texels; barycentrics extrapolate cleanly past the triangle edge.
    for _ in range(EDGE_GROW_PX):
        missing = owner < 0
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            neighbour = np.roll(owner, (dy, dx), axis=(0, 1))
            fill = missing & (owner < 0) & (neighbour >= 0)
            owner[fill] = neighbour[fill]

    ys, xs = np.nonzero(owner >= 0)
    tri = owner[ys, xs]
    tri_uv = np.asarray(tri_uv)
    tri_pos = np.asarray(tri_pos)
    a, b, c = tri_uv[tri, 0], tri_uv[tri, 1], tri_uv[tri, 2]
    v0, v1 = b - a, c - a
    v2 = np.stack([xs + 0.5, ys + 0.5], 1) - a
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    den = np.where(np.abs(den) < 1e-9, 1e-9, den)
    l1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
    l2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
    l0 = 1 - l1 - l2
    # Warp vertices, then interpolate: the GPU draws warped corners with linear
    # interpolation, so texels must follow the same mapping.
    warped = tps_eval(warp, tri_pos.reshape(-1, 2)).reshape(tri_pos.shape)
    target = (
        l0[:, None] * warped[tri, 0] + l1[:, None] * warped[tri, 1] + l2[:, None] * warped[tri, 2]
    )
    px = (target[:, 0] - place["originX"]) / place["unitsPerPx"]
    py = (place["originY"] - target[:, 1]) / place["unitsPerPx"]

    ph, pw = photo.shape[:2]
    inside = (px >= 0) & (px < pw - 1) & (py >= 0) & (py < ph - 1)
    sample = bilinear(photo, px, py)
    sample[~inside] = 0
    result = np.zeros_like(official)
    result[ys, xs] = sample

    # Face skin: hide the photo's open eyes so blinks reveal skin, not eyes.
    face_skin = np.asarray(tri_group)[tri] == "faceSkin"
    if face_skin.any() and cfg.get("eyeBoxes"):
        yy, xx = np.mgrid[0:ph, 0:pw]
        eye_mask = np.zeros((ph, pw), dtype=bool)
        for cx, cy, rx, ry in cfg["eyeBoxes"]:
            eye_mask |= ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1
        filled = masked_blur(photo, (photo[..., 3] > 128) & ~eye_mask, 6.0)
        fx = np.clip(px[face_skin], 0, pw - 1).astype(np.int64)
        fy = np.clip(py[face_skin], 0, ph - 1).astype(np.int64)
        in_eye = eye_mask[fy, fx]
        result[ys[face_skin][in_eye], xs[face_skin][in_eye], :3] = filled[fy[in_eye], fx[in_eye]]

    # Mouth interior and teeth keep Miara's art; they only show when it opens.
    keep = np.isin(np.asarray(tri_drawable)[tri], cfg.get("keepOfficial", []))
    result[ys[keep], xs[keep]] = official[ys[keep], xs[keep]]
    return np.clip(result, 0, 255).astype(np.uint8)


def figure_canvas_box(cfg: dict, canvas: dict) -> dict:
    """The photo's opaque silhouette in Cubism canvas pixels (Y down), the
    space the renderer measures drawable bounds in for contain-fit."""
    alpha = np.array(Image.open(PACKAGES / cfg["reference"]).convert("RGBA"))[..., 3]
    ys, xs = np.nonzero(alpha > 24)
    place = cfg["photoPlacement"]
    ppu = canvas["PixelsPerUnit"]

    def to_canvas(px: float, py: float) -> tuple[float, float]:
        mx = place["originX"] + px * place["unitsPerPx"]
        my = place["originY"] - py * place["unitsPerPx"]
        return canvas["CanvasOriginX"] + mx * ppu, canvas["CanvasOriginY"] - my * ppu

    x0, y0 = to_canvas(xs.min(), ys.min())
    x1, y1 = to_canvas(xs.max() + 1, ys.max() + 1)
    return {"x": round(x0, 2), "y": round(y0, 2), "width": round(x1 - x0, 2), "height": round(y1 - y0, 2)}


def write_module(cfg: dict, warp: dict, figure: dict) -> None:
    const = cfg["id"].upper().replace("-", "_") + "_LIKENESS"
    rnd = lambda values: [round(v, 7) for v in values]  # noqa: E731
    body = {
        "id": cfg["id"],
        "pose": cfg["restPose"],
        "figure": figure,
        "warp": {
            "centers": [rnd(c) for c in warp["centers"]],
            "wx": rnd(warp["wx"]),
            "wy": rnd(warp["wy"]),
            "ax": rnd(warp["ax"]),
            "ay": rnd(warp["ay"]),
        },
    }
    text = (
        "// Generated by packages/avatar/scripts/bake-likeness.py from\n"
        f"// scripts/likeness/{cfg['id']}.json. Do not edit by hand.\n\n"
        'import type { LikenessProfile } from "./deform";\n\n'
        f"export const {const}: LikenessProfile = {json.dumps(body)};\n"
    )
    module = PACKAGES / cfg["outModule"]
    module.write_text(text)
    subprocess.run(["npx", "prettier", "--write", str(module)], check=True, capture_output=True, cwd=PACKAGES)


def main() -> None:
    cfg = json.loads((HERE / "likeness" / f"{sys.argv[1]}.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        posed = pose_model(cfg, Path(tmp))
    warp = fit_likeness(cfg)
    atlas = project(cfg, posed["drawables"], warp)
    out = PACKAGES / cfg["outAtlas"]
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(atlas, "RGBA").save(out, optimize=True)
    write_module(cfg, warp, figure_canvas_box(cfg, posed["canvas"]))
    print(f"[bake-likeness] {cfg['id']}: {out.relative_to(PACKAGES)} + {cfg['outModule']}")


if __name__ == "__main__":
    main()
