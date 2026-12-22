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
from PIL import Image, ImageDraw, ImageFilter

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



def paint_closed_eyes(result, photo, closed, texel_ids, texel_parts, clear, fx, fy, ys, xs, warped, tri_ids, to_photo, pw, ph):
    """Paint the skin a blink uncovers with her own closed eyes.

    The photo has no closed-eye skin, so it comes from a reference frame of
    her with closed eyes. Each eye is mapped by a similarity transform from
    its corners in the photo to its lash line in the frame, composited into
    the photo and blended seamlessly into the surrounding skin (the colour
    difference along the edge is spread smoothly inward). Only skin the opaque
    eye meshes cover at rest takes it, so her open eyes stay exactly the
    photo; the renderer fades those eye meshes as she blinks.
    """
    source = np.asarray(Image.open(PACKAGES / closed["image"]).convert("RGB"), dtype=np.float64)
    offset = np.asarray(closed.get("offset", [0, 0]), dtype=np.float64)
    lid_img = Image.new("L", (pw, ph), 0)
    lid_draw = ImageDraw.Draw(lid_img)
    for t in np.nonzero(np.isin(tri_ids, clear["lids"] + clear["opening"]))[0]:
        lid_draw.polygon([to_photo(q) for q in warped[t]], fill=255)
    # Everything the opaque eye meshes cover at rest; it all shows once
    # they fade, so it all takes closed-eye skin.
    covered = np.asarray(lid_img, dtype=bool)
    # Plus wherever any mesh that fades with a blink (lashes, irises) is
    # opaque at rest.
    fading = np.isin(texel_ids, closed.get("fading", []))
    opaque = fading & (result[ys, xs, 3] > 200)
    if opaque.any():
        splat = np.zeros((ph, pw), dtype=np.uint8)
        splat[fy[opaque], fx[opaque]] = 255
        covered |= np.asarray(Image.fromarray(splat).filter(ImageFilter.MaxFilter(3)), dtype=bool)
    region = np.asarray(lid_img.filter(ImageFilter.MaxFilter(5)), dtype=bool)
    closed_photo = photo[..., :3].copy()
    eyes = np.zeros((ph, pw), dtype=bool)
    for eye in closed["eyes"]:
        p0, p1 = (np.asarray(q, dtype=np.float64) for q in eye["photo"])
        s0, s1 = (np.asarray(q, dtype=np.float64) - offset for q in eye["source"])
        m = complex(*(s1 - s0)) / complex(*(p1 - p0))  # rotation and scale
        span = np.hypot(*(p1 - p0))
        centre = (p0 + p1) / 2
        pad = int(span)
        y0, y1 = max(int(centre[1]) - pad, 0), min(int(centre[1]) + pad, ph)
        x0, x1 = max(int(centre[0]) - pad, 0), min(int(centre[0]) + pad, pw)
        gy, gx = np.mgrid[y0:y1, x0:x1]
        z = ((gx - p0[0]) + 1j * (gy - p0[1])) * m
        frame = bilinear(source, (s0[0] + z.real).ravel(), (s0[1] + z.imag).ravel())[:, :3].reshape(y1 - y0, x1 - x0, 3)
        # Her face tattoo and hair in the frame are bluer than skin: fill
        # them from the frame's own skin.
        skin = frame[..., 0] > frame[..., 2] + 8
        frame = push_pull_fill(frame, skin)
        # Just the eye: an ellipse along the corners, so the frame's cheek
        # (its own tattoo, freckles and hair edge) stays out.
        u = (gx - centre[0]) + 1j * (gy - centre[1])
        u = u / complex(*(p1 - p0)) * span  # rotate onto the eye axis
        ellipse = (u.real / (0.62 * span)) ** 2 + (u.imag / (0.36 * span)) ** 2 <= 1
        inner = region[y0:y1, x0:x1] & ellipse
        grown = np.asarray(Image.fromarray(inner.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(5)), dtype=bool)
        edge = grown & ~inner
        diff = push_pull_fill(photo[y0:y1, x0:x1, :3] - frame, edge)
        blended = np.clip(frame + diff, 0, 255)
        closed_photo[y0:y1, x0:x1][inner] = blended[inner]
        eyes[y0:y1, x0:x1] |= inner
    # Around the eyes, the rest of the covered skin is filled smoothly from
    # the photo's skin outside it.
    rows, cols = np.nonzero(covered)
    if rows.size:
        pad = 12
        y0, y1 = max(rows.min() - pad, 0), min(rows.max() + pad + 1, ph)
        x0, x1 = max(cols.min() - pad, 0), min(cols.max() + pad + 1, pw)
        known = ~covered[y0:y1, x0:x1] | eyes[y0:y1, x0:x1]
        filled = push_pull_fill(closed_photo[y0:y1, x0:x1], known)
        rest = covered[y0:y1, x0:x1] & ~eyes[y0:y1, x0:x1]
        closed_photo[y0:y1, x0:x1][rest] = filled[rest]
    eye_part = texel_parts[np.isin(texel_ids, clear["opening"])]
    # Keep a thin rim of the photo under the eye meshes' edges, where their
    # anti-aliased border blends with what lies beneath.
    inner = np.asarray(Image.fromarray(covered.astype(np.uint8) * 255).filter(ImageFilter.MinFilter(5)), dtype=bool)
    # Only the eyes themselves change; around them the photo is the right
    # skin (and matches what a turned head reveals at the eye meshes' edges).
    take = ~np.isin(texel_parts, np.unique(eye_part)) & inner[fy, fx] & eyes[fy, fx]
    result[ys[take], xs[take], :3] = closed_photo[fy[take], fx[take]]
    # Overlay meshes (shading on the face) move a little differently from
    # the face skin, so a second copy of the closed eye on them drifts off
    # the first. Clear them over the eyes; the face skin carries the eyes.
    overlay = np.isin(texel_ids, closed.get("clearOverlays", [])) & covered[fy, fx]
    result[ys[overlay], xs[overlay], 3] = 0


def push_pull_fill(rgb: np.ndarray, known: np.ndarray) -> np.ndarray:
    """Fill unknown pixels from known ones through an image pyramid, so large
    hidden regions take the colors around them (a part's own surroundings)."""
    levels = [(rgb * known[..., None], known.astype(np.float64))]
    while min(levels[-1][1].shape) > 1:
        color, weight = levels[-1]
        h, w = weight.shape
        ph, pw = h + (h & 1), w + (w & 1)
        color = np.pad(color, ((0, ph - h), (0, pw - w), (0, 0)))
        weight = np.pad(weight, ((0, ph - h), (0, pw - w)))
        levels.append((
            color.reshape(ph // 2, 2, pw // 2, 2, -1).sum((1, 3)),
            weight.reshape(ph // 2, 2, pw // 2, 2).sum((1, 3)),
        ))
    color, weight = levels[-1]
    filled = color / np.maximum(weight, 1e-9)[..., None]
    for color, weight in reversed(levels[:-1]):
        h, w = weight.shape
        up = np.repeat(np.repeat(filled, 2, 0), 2, 1)[:h, :w]
        own = color / np.maximum(weight, 1e-9)[..., None]
        filled = np.where(weight[..., None] > 0, own, up)
    # Relax the fill toward a smooth membrane so it has no pyramid blocks;
    # known pixels stay fixed.
    unknown = ~known
    for _ in range(80):
        padded = np.pad(filled, ((1, 1), (1, 1), (0, 0)), mode="edge")
        mean = (padded[:-2, 1:-1] + padded[2:, 1:-1] + padded[1:-1, :-2] + padded[1:-1, 2:]) / 4
        filled[unknown] = mean[unknown]
    return filled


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
    tri_uv, tri_pos, tri_group, tri_drawable, tri_part = [], [], [], [], []
    tri_widen = []
    margins = cfg.get("margins") or {}
    widen_path = HERE / margins["file"] if margins.get("file") else None
    widen = json.loads(widen_path.read_text()) if widen_path and widen_path.exists() else {}
    part_index: dict[str, int] = {}
    drawn = []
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
        # The innermost Cubism part is what moves a mesh as one piece.
        part = part_index.setdefault((drawable.get("parts") or ["?"])[0], len(part_index))
        first = len(tri_uv)
        grow = np.array(widen.get(drawable["id"], [0.0] * len(pos) * 2), dtype=np.float64).reshape(-1, 2)
        for a, b, c in zip(idx[0::3], idx[1::3], idx[2::3]):
            tri_uv.append(uv_px[[a, b, c]])
            tri_pos.append(pos[[a, b, c]])
            tri_widen.append(grow[[a, b, c]])
            tri_group.append(group)
            tri_drawable.append(drawable["id"])
            tri_part.append(part)
            draw.polygon([tuple(p) for p in uv_px[[a, b, c]]], fill=len(tri_uv))
        if drawable.get("visible", True) and drawable.get("opacity", 1) > 0.01:
            drawn.append((drawable.get("renderOrder", 0), first, len(tri_uv)))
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
    unwidened = tps_eval(warp, tri_pos.reshape(-1, 2)).reshape(tri_pos.shape)
    # Her own model widens mesh outlines into overlap margins
    # (bake-moc-likeness.cjs); the texture follows the widened geometry.
    warped = unwidened + np.asarray(tri_widen)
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

    # Which part is frontmost at each photo pixel at rest (draw order).
    top = Image.new("I", (pw, ph), 0)
    top_draw = ImageDraw.Draw(top)
    to_photo = lambda q: (  # noqa: E731
        (q[0] - place["originX"]) / place["unitsPerPx"],
        (place["originY"] - q[1]) / place["unitsPerPx"],
    )
    tri_part = np.asarray(tri_part)
    tri_ids = np.asarray(tri_drawable)
    # Regions: photo outlines owned by limb parts or by specific meshes
    # (a hand inside its arm). Members keep only pixels inside the outline;
    # inside it, wherever a member lies beneath, the photo shows the member,
    # so it is frontmost and meshes drawn over it go transparent there.
    # Without this, Miara's sleeve cloth (which lay over the hip at rest) or
    # the torso in front of the arm would carry limb pixels and stay behind
    # when the limb moves.
    regions = []
    for region in cfg.get("regions", []):
        parts = [part_index[p] for p in region.get("parts", []) if p in part_index]
        member = np.isin(tri_part, parts) | np.isin(tri_ids, region.get("drawables", []))
        outline = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(outline).polygon([tuple(q) for q in region["polygon"]], fill=1)
        regions.append((member, np.array(outline, dtype=bool)))
    trimmed = np.zeros(len(tri_part), dtype=bool)
    for member, _ in regions:
        trimmed |= member

    # Frontmost triangle at each photo pixel at rest, with and without the
    # trimmed limb meshes (which are transparent outside their outlines).
    top_img = Image.new("I", (pw, ph), 0)
    under_img = Image.new("I", (pw, ph), 0)
    top_draw, under_draw = ImageDraw.Draw(top_img), ImageDraw.Draw(under_img)
    for _, first, last in sorted(drawn):
        for t in range(first, last):
            shape = [to_photo(q) for q in warped[t]]
            top_draw.polygon(shape, fill=t + 1)
            if not trimmed[t]:
                under_draw.polygon(shape, fill=t + 1)
    top = np.array(top_img, dtype=np.int64) - 1
    under = np.array(under_img, dtype=np.int64) - 1
    covers = []
    for member, mask in regions:
        outside = (top >= 0) & member[np.maximum(top, 0)] & ~mask
        top[outside] = under[outside]
        cover_img = Image.new("I", (pw, ph), 0)
        cover_draw = ImageDraw.Draw(cover_img)
        for _, first, last in sorted(drawn):
            for t in range(first, last):
                if member[t]:
                    cover_draw.polygon([to_photo(q) for q in warped[t]], fill=t + 1)
        cover = np.array(cover_img, dtype=np.int64) - 1
        here = mask & (cover >= 0)
        top[here] = cover[here]
        covers.append((member, here))

    texel_tri_member = lambda member: member[tri]  # noqa: E731
    fx = np.clip(np.round(px), 0, pw - 1).astype(np.int64)
    fy = np.clip(np.round(py), 0, ph - 1).astype(np.int64)
    for member, mask in regions:
        trim = texel_tri_member(member) & ~mask[fy, fx]
        result[ys[trim], xs[trim], 3] = 0
    for member, here in covers:
        over = ~texel_tri_member(member) & here[fy, fx]
        result[ys[over], xs[over], 3] = 0
    texel_part = tri_part[tri]
    top = np.where(top >= 0, tri_part[np.maximum(top, 0)], -1)

    # A part's texels that another part covered at rest would copy that
    # cover when it moves (an arm ghost on the torso, a face on the back
    # hair, open eyes under a blink). Fill them from the part's own visible
    # pixels instead.
    front = top[fy, fx]
    occluded = inside & (front >= 0) & (front != texel_part)
    opaque = photo[..., 3] > 128
    for part in np.unique(texel_part[occluded]):
        sel = occluded & (texel_part == part)
        visible = opaque & (top == part)
        # Seed the fill from her skin, not from lashes, brows or lip lines
        # that happen to sit on the same part.
        luma = photo[..., :3] @ np.array([0.299, 0.587, 0.114])
        if visible.sum() >= 16:
            visible &= luma >= 0.45 * np.median(luma[visible])
        if visible.sum() < 16:
            continue  # nothing of its own to fill from; keep the photo
        y0, y1 = int(fy[sel].min()), int(fy[sel].max()) + 1
        x0, x1 = int(fx[sel].min()), int(fx[sel].max()) + 1
        vy, vx = np.nonzero(visible)
        y0, y1 = min(y0, int(vy.min())), max(y1, int(vy.max()) + 1)
        x0, x1 = min(x0, int(vx.min())), max(x1, int(vx.max()) + 1)
        filled = push_pull_fill(photo[y0:y1, x0:x1, :3], visible[y0:y1, x0:x1])
        result[ys[sel], xs[sel], :3] = filled[fy[sel] - y0, fx[sel] - x0]

    # Feather a mesh's lower edge (her face over the neck) so a head turn
    # blends the chin into the neck instead of stepping; the meshes beneath
    # take the photo there, so at rest nothing changes.
    for feather in cfg.get("featherEdges", []):
        edge_img = Image.new("L", (pw, ph), 0)
        edge_draw = ImageDraw.Draw(edge_img)
        for t in np.nonzero(np.isin(tri_ids, [feather["drawable"]]))[0]:
            edge_draw.polygon([to_photo(q) for q in warped[t]], fill=255)
        width = float(feather.get("width", 10))
        inside = np.asarray(edge_img, dtype=bool)
        soft = np.asarray(edge_img.filter(ImageFilter.GaussianBlur(width / 2)), dtype=np.float64) / 255
        weight = np.clip((soft - 0.5) / 0.5, 0, 1)
        band = inside & (weight < 1) & (np.arange(ph)[:, None] >= feather.get("below", 0))
        own = (tri_ids[tri] == feather["drawable"]) & band[fy, fx]
        result[ys[own], xs[own], 3] *= weight[fy[own], fx[own]]
        under = np.isin(tri_ids[tri], feather.get("under", [])) & band[fy, fx]
        result[ys[under], xs[under], :3] = photo[fy[under], fx[under], :3]

    # Overlap margins: each widened mesh fades out across its margin, and
    # whatever lies beneath it there shows the photo. At rest the two blend
    # back to exactly the photo; when they move apart a little, the overlap
    # hides the seam instead of opening a gap.
    if widen:
        width_px = margins["width"] / place["unitsPerPx"]
        bands = np.zeros((ph, pw), dtype=bool)
        texel_ids = tri_ids[tri]
        for mesh in widen:
            mine = np.nonzero(tri_ids == mesh)[0]
            if not mine.size:
                continue
            inner_img = Image.new("L", (pw, ph), 0)
            outer_img = Image.new("L", (pw, ph), 0)
            inner_draw, outer_draw = ImageDraw.Draw(inner_img), ImageDraw.Draw(outer_img)
            for t in mine:
                inner_draw.polygon([to_photo(q) for q in unwidened[t]], fill=255)
                outer_draw.polygon([to_photo(q) for q in warped[t]], fill=255)
            soft = np.asarray(inner_img.filter(ImageFilter.GaussianBlur(width_px / 2)), dtype=np.float64) / 255
            weight = np.clip(soft / 0.5, 0, 1)
            own = texel_ids == mesh
            result[ys[own], xs[own], 3] *= weight[fy[own], fx[own]]
            bands |= np.asarray(outer_img, dtype=bool) & (np.asarray(inner_img) == 0)
        # In every band the colour is the photo's: the fading mesh's own
        # texels already are, and the meshes beneath (hidden there at rest,
        # so filled) get it back.
        # Not over her eyes: the skin there is the closed eye's, and the
        # photo would carry her open eye's lashes into a blink.
        fading = (cfg.get("lidsClearOver") or {}).get("closedEyes", {}).get("fading", [])
        if fading:
            eye_img = Image.new("L", (pw, ph), 0)
            eye_draw = ImageDraw.Draw(eye_img)
            for t in np.nonzero(np.isin(tri_ids, fading))[0]:
                eye_draw.polygon([to_photo(q) for q in warped[t]], fill=255)
            bands &= ~np.asarray(eye_img.filter(ImageFilter.MaxFilter(25)), dtype=bool)
        under = bands[fy, fx]
        result[ys[under], xs[under], :3] = photo[fy[under], fx[under], :3]

    # Eyelids slide down over the eye when it closes. Where a lid lay over
    # her open eye at rest it would drag the eye down with it, so it goes
    # transparent there (the eye meshes beneath show the photo instead); the
    # crease and lashes above the opening slide down over skin as a real lid.
    clear = cfg.get("lidsClearOver")
    if clear:
        opening_img = Image.new("L", (pw, ph), 0)
        opening_draw = ImageDraw.Draw(opening_img)
        for t in np.nonzero(np.isin(tri_ids, clear["opening"]))[0]:
            opening_draw.polygon([to_photo(q) for q in warped[t]], fill=1)
        opening = np.array(opening_img, dtype=bool)
        lid = np.isin(tri_ids[tri], clear["lids"]) & opening[fy, fx]
        result[ys[lid], xs[lid], 3] = 0

        closed = clear.get("closedEyes")
        if closed:
            paint_closed_eyes(result, photo, closed, tri_ids[tri], tri_part[tri], clear, fx, fy, ys, xs, warped, tri_ids, to_photo, pw, ph)

    # Lash meshes slide over the eye when it closes: keep only their
    # dark pixels (the lash line) so a blink moves her lashes over smooth
    # skin instead of dragging a patch of eyelid and eye with them.
    dark_only = np.isin(tri_ids[tri], cfg.get("darkOnly", []))
    if dark_only.any():
        luma = result[ys[dark_only], xs[dark_only], :3] @ np.array([0.299, 0.587, 0.114])
        keep_dark = np.clip((150 - luma) / 60, 0, 1)
        result[ys[dark_only], xs[dark_only], 3] *= keep_dark

    # Irises follow her gaze. Painted from the photo, Miara's tall iris mesh
    # would carry her lashes and under-eye shadow along with it, so it keeps
    # only her iris inside the eye opening. Under it, the eye white takes the
    # sclera where the photo's iris was, so a glance shows no second iris.
    # Highlight meshes go clear: the photo already has her reflections.
    for eye in cfg.get("irises", []):
        opening_img = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(opening_img).polygon([tuple(q) for q in eye["opening"]], fill=255)
        cx, cy, r = eye["circle"]
        disk_img = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(disk_img).ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
        opening = np.asarray(opening_img, dtype=bool)
        disk = np.asarray(disk_img, dtype=bool)
        soft = lambda m: np.asarray(  # noqa: E731
            Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8)),
            dtype=np.float64,
        ) / 255
        texel_ids = tri_ids[tri]
        iris = texel_ids == eye["iris"]
        result[ys[iris], xs[iris], 3] *= soft(disk & opening)[fy[iris], fx[iris]]
        lights = np.isin(texel_ids, eye.get("highlights", []))
        result[ys[lights], xs[lights], 3] = 0
        sclera = opening & ~np.asarray(disk_img.filter(ImageFilter.MaxFilter(3)), dtype=bool)
        ey, ex = np.nonzero(opening)
        y0, y1, x0, x1 = ey.min() - 2, ey.max() + 3, ex.min() - 2, ex.max() + 3
        filled = push_pull_fill(photo[y0:y1, x0:x1, :3], sclera[y0:y1, x0:x1])
        cover = soft(np.asarray(disk_img.filter(ImageFilter.MaxFilter(3)), dtype=bool) & opening)
        white = (texel_ids == eye["white"]) & (cover[fy, fx] > 0)
        wy, wx = fy[white], fx[white]
        w = cover[wy, wx][:, None]
        result[ys[white], xs[white], :3] = (1 - w) * result[ys[white], xs[white], :3] + w * filled[wy - y0, wx - x0]
        # Miara's eye white reaches far below her eye opening; a head turn
        # bends it and smears her under-eye shadow into a streak. Below the
        # opening it keeps only a small rim, and the skin beneath takes the
        # photo.
        rim = int(eye.get("rim", 3))
        near_img = opening_img.filter(ImageFilter.MaxFilter(2 * rim + 1))
        # Above the opening the lids rely on it (they clear over it at rest).
        keep = np.asarray(near_img, dtype=bool) | (np.arange(ph)[:, None] <= cy)
        near = soft(keep)
        # Lash meshes keep their dark pixels, and her under-eye shadow is
        # dark too: below the opening they keep the same rim.
        own = np.isin(texel_ids, [eye["white"], *eye.get("lashes", [])])
        result[ys[own], xs[own], 3] *= near[fy[own], fx[own]]
        footprint_img = Image.new("L", (pw, ph), 0)
        footprint_draw = ImageDraw.Draw(footprint_img)
        for t in np.nonzero(tri_ids == eye["white"])[0]:
            footprint_draw.polygon([to_photo(q) for q in warped[t]], fill=255)
        band = np.asarray(footprint_img, dtype=bool) & (near < 1)
        # Only the skin beneath: eye, lid and lash meshes keep their own art.
        eye_meshes = set((cfg.get("lidsClearOver") or {}).get("closedEyes", {}).get("fading", []))
        eye_meshes |= {eye["white"], eye["iris"], *eye.get("highlights", [])}
        skin = ~np.isin(texel_ids, sorted(eye_meshes)) & band[fy, fx]
        result[ys[skin], xs[skin], :3] = photo[fy[skin], fx[skin], :3]

    # Trims: a mesh that reaches past the feature it moves (her lower lip
    # past the lip into the corner crease) drags what it carries when it
    # moves. It keeps only the feature's outline, and the skin beneath,
    # except the feature's own meshes, takes the photo there.
    for trim in cfg.get("trims", []):
        outline_img = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(outline_img).polygon([tuple(q) for q in trim["polygon"]], fill=255)
        within = np.asarray(outline_img.filter(ImageFilter.GaussianBlur(0.8)), dtype=np.float64) / 255
        texel_ids = tri_ids[tri]
        own = np.isin(texel_ids, trim["drawables"])
        result[ys[own], xs[own], 3] *= within[fy[own], fx[own]]
        footprint_img = Image.new("L", (pw, ph), 0)
        footprint_draw = ImageDraw.Draw(footprint_img)
        for t in np.nonzero(np.isin(tri_ids, trim["drawables"]))[0]:
            footprint_draw.polygon([to_photo(q) for q in warped[t]], fill=255)
        band = np.asarray(footprint_img, dtype=bool) & (within < 1)
        skin = ~np.isin(texel_ids, trim.get("keep", trim["drawables"])) & band[fy, fx]
        result[ys[skin], xs[skin], :3] = photo[fy[skin], fx[skin], :3]

    # Mouth interior and teeth keep Miara's art; they only show when it opens.
    keep = np.isin(np.asarray(tri_drawable)[tri], cfg.get("keepOfficial", []))
    result[ys[keep], xs[keep]] = official[ys[keep], xs[keep]]
    # Miara's anime mouth is a peach tongue and a bright white tooth band;
    # recolour its shading to the photo's own: a deep, dark mouth and
    # off-white teeth.
    for mesh, colour in (cfg.get("mouthColours") or {}).items():
        own = np.asarray(tri_drawable)[tri] == mesh
        shade = official[ys[own], xs[own], :3] @ np.array([0.299, 0.587, 0.114]) / 255
        lo, hi = np.asarray(colour["dark"], float), np.asarray(colour["light"], float)
        result[ys[own], xs[own], :3] = lo + shade[:, None] * (hi - lo)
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
        "bakedIntoModel": bool(cfg.get("bakeIntoModel")),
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
    # The same pose and warp as data, for bake-moc-likeness.cjs to build
    # her geometry into her own .moc3.
    (HERE / "likeness" / f"{cfg['id']}.warp.json").write_text(
        json.dumps({**body, "margins": cfg.get("margins")}) + "\n"
    )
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
