#!/usr/bin/env python3
"""Write Deep Tree Echo's own Cubism motions around her likeness rest pose.

Miara's scenes fling her arms and turn her head far away; on a photo
likeness that tears. These motions stay in the range her projected texture
holds together: head turns within about ±12°, gestures on her right arm
(Miara's `Arm R`), small moves only for her left arm, whose hand mesh splits
from the photo when raised. Values are absolute; parameters a motion leaves
out stay at the rest baseline the renderer saves.

Slots are mapped to gestures by DEEP_TREE_ECHO_IDENTITY_RIG.motions:
Idle[0] idle, Idle[1] thinking, Tap[0] talking, Tap[1] nod, Tap[2] wave,
Flic[0] shake, Flic[1] tilt left, Flic[2] tilt right.

usage: python3 packages/avatar/scripts/likeness/deep-tree-echo-motions.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL_DIR = HERE.parents[2] / "frontend/static/models/deep-tree-echo"
REST = json.loads((HERE / "deep-tree-echo.json").read_text())["restPose"]
FPS = 30


def ease(t: float) -> float:
    """Smoothstep 0..1."""
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def envelope(t: float, duration: float, attack: float, release: float) -> float:
    return ease(t / attack) * ease((duration - t) / release)


def rest(param: str) -> float:
    return REST.get(param, 0.0)


def motion(duration: float, loop: bool, curves: dict) -> dict:
    """curves: param id -> f(t) giving an absolute value."""
    steps = max(2, int(round(duration * FPS / 3)))
    out = []
    segments = points = 0
    for param, fn in curves.items():
        times = [duration * i / steps for i in range(steps + 1)]
        seg = [0.0, round(fn(0.0), 4)]
        for t in times[1:]:
            seg += [0, round(t, 4), round(fn(t), 4)]
        out.append({"Target": "Parameter", "Id": param, "Segments": seg})
        segments += steps
        points += steps + 1
    return {
        "Version": 3,
        "Meta": {
            "Duration": duration,
            "Fps": FPS,
            "Loop": loop,
            "AreBeziersRestricted": True,
            "CurveCount": len(out),
            "TotalSegmentCount": segments,
            "TotalPointCount": points,
            "UserDataCount": 0,
            "TotalUserDataSize": 0,
        },
        "Curves": out,
    }


TAU = 2 * math.pi


def idle() -> dict:
    d = 6.0
    s = lambda k, a, ph=0.0: (lambda t: a * math.sin(TAU * k * t / d + ph))  # noqa: E731
    return motion(d, True, {
        "ParamAngleX": s(1, 2.5),
        "ParamAngleY": s(2, 1.2, 0.6),
        "ParamAngleZ": s(1, 2.0, 1.3),
        "ParamBodyAngleX": s(1, 1.5, 0.4),
        "ParamBodyAngleZ": s(1, 1.0, 2.1),
        "ParamBreath": lambda t: 0.5 + 0.5 * math.sin(TAU * 2 * t / d),
        "ParamArmR2": lambda t: rest("ParamArmR2") + 2.5 * math.sin(TAU * t / d + 0.3),
        "ParamArmL2": lambda t: rest("ParamArmL2") + 2.0 * math.sin(TAU * t / d + 2.0),
    })


def thinking() -> dict:
    d = 4.0
    e = lambda t: envelope(t, d, 0.8, 0.9)  # noqa: E731
    return motion(d, False, {
        "ParamAngleX": lambda t: -7 * e(t),
        "ParamAngleY": lambda t: 7 * e(t),
        "ParamAngleZ": lambda t: 8 * e(t),
        "ParamEyeBallX": lambda t: 0.4 * e(t),
        "ParamEyeBallY": lambda t: 0.6 * e(t),
        "ParamBodyAngleX": lambda t: -2 * e(t),
    })


def talking() -> dict:
    d = 3.0
    e = lambda t: envelope(t, d, 0.5, 0.6)  # noqa: E731
    return motion(d, False, {
        "ParamAngleX": lambda t: 4 * math.sin(TAU * t / d) * e(t),
        "ParamAngleY": lambda t: -3 * abs(math.sin(TAU * 2.5 * t / d)) * e(t),
        "ParamBodyAngleX": lambda t: 2 * math.sin(TAU * t / d) * e(t),
        "ParamArmR1": lambda t: rest("ParamArmR1") + 10 * e(t),
        "ParamArmR2": lambda t: rest("ParamArmR2") + 16 * e(t) * (0.85 + 0.15 * math.sin(TAU * 2 * t / d)),
    })


def nod() -> dict:
    d = 1.6
    keys = [(0, 0), (0.35, -10), (0.7, 3), (1.05, -7), (1.6, 0)]
    return motion(d, False, {"ParamAngleY": lambda t: interp(keys, t)})


def wave() -> dict:
    """Arm lifted out to the side, waving from shoulder and wrist. The elbow
    stays nearly straight: Miara's sleeve drape carries her forearm and
    hangs loose once the elbow bends past about -10."""
    d = 3.6
    lift = lambda t: envelope(t, d, 0.6, 0.7)  # noqa: E731
    wag = lambda t: math.sin(TAU * 3 * t / d)  # noqa: E731
    return motion(d, False, {
        "ParamArmR1": lambda t: rest("ParamArmR1") + lift(t) * (22 + 6 * wag(t)),
        "ParamArmR2": lambda t: rest("ParamArmR2") + lift(t) * (15 + 3 * wag(t)),
        "ParamArmR3": lambda t: rest("ParamArmR3") + lift(t) * (2 + 12 * wag(t)),
        "ParamAngleZ": lambda t: 4 * lift(t),
        "ParamAngleX": lambda t: 3 * lift(t),
    })


def shake() -> dict:
    d = 1.6
    keys = [(0, 0), (0.25, -11), (0.6, 11), (0.95, -8), (1.25, 5), (1.6, 0)]
    return motion(d, False, {"ParamAngleX": lambda t: interp(keys, t)})


def tilt(sign: float) -> dict:
    d = 2.2
    e = lambda t: envelope(t, d, 0.5, 0.6)  # noqa: E731
    return motion(d, False, {
        "ParamAngleZ": lambda t: sign * 10 * e(t),
        "ParamAngleX": lambda t: sign * 3 * e(t),
        "ParamBodyAngleZ": lambda t: sign * 2 * e(t),
    })


def interp(keys: list, t: float) -> float:
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t0 <= t <= t1:
            return v0 + (v1 - v0) * ease((t - t0) / (t1 - t0))
    return keys[-1][1]


GROUPS = {
    "Idle": [("idle", idle(), 1.0, 1.0), ("thinking", thinking(), 0.5, 0.6)],
    "Tap": [("talking", talking(), 0.4, 0.5), ("nod", nod(), 0.3, 0.4), ("wave", wave(), 0.4, 0.5)],
    "Flic": [("shake", shake(), 0.3, 0.4), ("tilt-left", tilt(1), 0.3, 0.5), ("tilt-right", tilt(-1), 0.3, 0.5)],
}


def main() -> None:
    motion_dir = MODEL_DIR / "motion"
    for old in motion_dir.glob("*.motion3.json"):
        old.unlink()
    model3_path = MODEL_DIR / "deep-tree-echo_t03.model3.json"
    model3 = json.loads(model3_path.read_text())
    motions = {}
    for group, entries in GROUPS.items():
        motions[group] = []
        for name, body, fade_in, fade_out in entries:
            (motion_dir / f"{name}.motion3.json").write_text(json.dumps(body, indent=1) + "\n")
            motions[group].append(
                {"File": f"motion/{name}.motion3.json", "FadeInTime": fade_in, "FadeOutTime": fade_out}
            )
    model3["FileReferences"]["Motions"] = motions
    model3_path.write_text(json.dumps(model3, indent=2) + "\n")
    print(f"[deep-tree-echo-motions] wrote {sum(len(v) for v in GROUPS.values())} motions")


if __name__ == "__main__":
    main()
