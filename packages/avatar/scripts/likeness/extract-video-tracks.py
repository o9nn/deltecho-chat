"""Extract Cubism parameter tracks from a video of Deep Tree Echo.

usage: python extract-video-tracks.py <video> <out.json> [models_dir]

Needs mediapipe and opencv-python-headless, plus MediaPipe's
face_landmarker.task and pose_landmarker_heavy.task in models_dir.

Face: MediaPipe FaceLandmarker blendshapes + facial transformation matrix.
Body: MediaPipe PoseLandmarker world landmarks.
Writes {fps, duration, tracks: {ParamId: [values...]}} at 30 fps.
"""
import json
import math
import sys

import cv2
import mediapipe as mp
import numpy as np

src, out = sys.argv[1], sys.argv[2]
M = (sys.argv[3].rstrip("/") + "/") if len(sys.argv) > 3 else "./"
FPS = 30

vision = mp.tasks.vision
face = vision.FaceLandmarker.create_from_options(
    vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=M + "face_landmarker.task"),
        running_mode=vision.RunningMode.VIDEO,
        output_face_blendshapes=True,
        output_facial_transformation_matrixes=True,
        num_faces=1,
    )
)
pose = vision.PoseLandmarker.create_from_options(
    vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=M + "pose_landmarker_heavy.task"),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=1,
    )
)

cap = cv2.VideoCapture(src)
src_fps = cap.get(cv2.CAP_PROP_FPS) or 30
n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
duration = n / src_fps
frames = []
i = 0
while True:
    ok, bgr = cap.read()
    if not ok:
        break
    t_ms = int(i * 1000 / src_fps)
    img = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    f = face.detect_for_video(img, t_ms)
    p = pose.detect_for_video(img, t_ms)
    rec = {"t": i / src_fps}
    if f.face_blendshapes:
        bs = {c.category_name: c.score for c in f.face_blendshapes[0]}
        R = np.array(f.facial_transformation_matrixes[0])[:3, :3]
        # Head rotation: yaw (y), pitch (x), roll (z), degrees.
        yaw = math.degrees(math.atan2(-R[2, 0], math.hypot(R[2, 1], R[2, 2])))
        pitch = math.degrees(math.atan2(R[2, 1], R[2, 2]))
        roll = math.degrees(math.atan2(R[1, 0], R[0, 0]))
        rec["face"] = {"bs": bs, "yaw": yaw, "pitch": pitch, "roll": roll}
    if p.pose_world_landmarks:
        w = p.pose_world_landmarks[0]
        ls, rs, lh, rh = w[11], w[12], w[23], w[24]
        rec["pose"] = {
            "shoulder_tilt": math.degrees(math.atan2(ls.y - rs.y, ls.x - rs.x)),
            "shoulder_yaw": math.degrees(math.atan2(ls.z - rs.z, ls.x - rs.x)),
            "lean": math.degrees(math.atan2(((ls.x + rs.x) - (lh.x + rh.x)) / 2, -((ls.y + rs.y) - (lh.y + rh.y)) / 2)),
        }
    frames.append(rec)
    i += 1

def series(get, default=0.0):
    vals = []
    last = default
    for r in frames:
        v = get(r)
        if v is None:
            v = last
        vals.append(v)
        last = v
    return np.array(vals, dtype=float)

def resample(v):
    if len(v) == 0:
        return []
    ts = np.array([r["t"] for r in frames])
    grid = np.arange(0, duration, 1 / FPS)
    out = np.interp(grid, ts, v)
    # Light smoothing (5-frame window) against tracker jitter.
    k = np.ones(5) / 5
    out = np.convolve(np.pad(out, 2, mode="edge"), k, mode="valid")
    return [round(float(x), 4) for x in out]

def bs(name):
    return lambda r: r["face"]["bs"].get(name) if "face" in r else None

has_face = sum("face" in r for r in frames)
has_pose = sum("pose" in r for r in frames)
tracks = {}
if has_face > len(frames) * 0.5:
    yaw = series(lambda r: r["face"]["yaw"] if "face" in r else None)
    pitch = series(lambda r: r["face"]["pitch"] if "face" in r else None)
    roll = series(lambda r: r["face"]["roll"] if "face" in r else None)
    # Relative to the clip's own neutral (median) so camera framing cancels.
    tracks["ParamAngleX"] = resample(yaw - np.median(yaw))
    tracks["ParamAngleY"] = resample(-(pitch - np.median(pitch)))
    tracks["ParamAngleZ"] = resample(roll - np.median(roll))
    # MediaPipe "Left" is the subject's left eye; Cubism ParamEyeLOpen is the character's left.
    for side, param in (("Left", "ParamEyeLOpen"), ("Right", "ParamEyeROpen")):
        blink = series(bs(f"eyeBlink{side}"))
        tracks[param] = resample(np.clip(1.15 - 1.3 * blink, 0, 1))
    jaw = series(bs("jawOpen"))
    tracks["ParamMouthOpenY"] = resample(np.clip(jaw * 1.6, 0, 1))
    smile = (series(bs("mouthSmileLeft")) + series(bs("mouthSmileRight"))) / 2
    frown = (series(bs("mouthFrownLeft")) + series(bs("mouthFrownRight"))) / 2
    tracks["ParamMouthForm"] = resample(np.clip(smile * 1.5 - frown * 1.5, -1, 1))
    for side, param in (("Left", "ParamBrowLY"), ("Right", "ParamBrowRY")):
        up = series(bs(f"browOuterUp{side}")) * 0.5 + series(bs("browInnerUp")) * 0.5
        down = series(bs(f"browDown{side}"))
        tracks[param] = resample(np.clip((up - down) * 1.5, -1, 1))
    look_x = (series(bs("eyeLookOutLeft")) - series(bs("eyeLookInLeft")) + series(bs("eyeLookInRight")) - series(bs("eyeLookOutRight"))) / 2
    look_y = (series(bs("eyeLookUpLeft")) + series(bs("eyeLookUpRight")) - series(bs("eyeLookDownLeft")) - series(bs("eyeLookDownRight"))) / 2
    tracks["ParamEyeBallX"] = resample(np.clip(look_x * 1.5, -1, 1))
    tracks["ParamEyeBallY"] = resample(np.clip(look_y * 1.5, -1, 1))
if has_pose > len(frames) * 0.5:
    tilt = series(lambda r: r["pose"]["shoulder_tilt"] if "pose" in r else None)
    yawb = series(lambda r: r["pose"]["shoulder_yaw"] if "pose" in r else None)
    lean = series(lambda r: r["pose"]["lean"] if "pose" in r else None)
    tracks["ParamBodyAngleZ"] = resample(-(tilt - np.median(tilt)))
    tracks["ParamBodyAngleX"] = resample(yawb - np.median(yawb))
    tracks["ParamBodyAngleY"] = resample(lean - np.median(lean))

json.dump({"source": src.split("/")[-1], "fps": FPS, "duration": round(duration, 3),
           "faceFrames": has_face, "poseFrames": has_pose, "frames": len(frames), "tracks": tracks},
          open(out, "w"))
print(src.split("/")[-1], "frames", len(frames), "face", has_face, "pose", has_pose,
      {k: (round(min(v), 2), round(max(v), 2)) for k, v in tracks.items()})
