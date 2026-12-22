/**
 * Per-identity convergence on the shared Miara `.moc3`:
 * remapped atlas (texture), runtime mesh deform (shape), and physics
 * retarget (motion). Official topology stays; each named look pulls
 * vertices and physics toward its reference character.
 */

import { DEEP_TREE_ECHO_LIKENESS } from "./deep-tree-echo-likeness";
import {
  MELODY_MESH_DEFORM,
  type LikenessProfile,
  type MeshDeformProfile,
} from "./deform";
import {
  GROVE_PHYSICS_RETARGET,
  MELODY_PHYSICS_RETARGET,
  type PhysicsRetargetProfile,
} from "./physics";

import type { AvatarMotion } from "../types";

export type IdentityRigId = "melody" | "deep-tree-echo";

/** Where a gesture lives in an identity's own model3 motion groups. */
export type IdentityMotionSlot = {
  readonly group: string;
  readonly index: number;
};

/** Clamp a live parameter before Cubism computes vertices. */
export type ParameterLimit = {
  readonly id: string;
  readonly min: number;
  readonly max: number;
};

/**
 * Fade drawables as a parameter moves from `visible` toward `hidden`: a
 * photo lid that would drag the open eye down fades as the eye closes,
 * uncovering the baked closed eye beneath.
 */
export type DrawableFade = {
  readonly parameter: string;
  readonly drawables: readonly string[];
  readonly visible: number;
  readonly hidden: number;
};

/** Opacity factor for a parameter value: 1 at `visible`, 0 at `hidden`, smooth between. */
export function drawableFadeFactor(fade: DrawableFade, value: number): number {
  const span = fade.visible - fade.hidden;
  if (span === 0) return 1;
  const t = Math.min(1, Math.max(0, (value - fade.hidden) / span));
  return t * t * (3 - 2 * t);
}

export type IdentityRig = {
  readonly id: IdentityRigId;
  readonly deform: MeshDeformProfile;
  /** Photo likeness: held projection pose plus a model-space vertex warp. */
  readonly likeness?: LikenessProfile;
  /** Applied after motions, focus and physics, before vertices are computed. */
  readonly parameterLimits?: readonly ParameterLimit[];
  /** Drawables faded by a live parameter after vertices are computed. */
  readonly drawableFades?: readonly DrawableFade[];
  /** Gestures this identity's own motion files implement, by slot. */
  readonly motions?: Readonly<
    Partial<Record<AvatarMotion, IdentityMotionSlot>>
  >;
  /** Present for bake/tests. Runtime skips this when the model folder already baked physics. */
  readonly physics: PhysicsRetargetProfile;
  readonly bakedPhysics?: boolean;
};

export const MELODY_IDENTITY_RIG: IdentityRig = {
  id: "melody",
  deform: MELODY_MESH_DEFORM,
  physics: MELODY_PHYSICS_RETARGET,
  bakedPhysics: true,
};

/**
 * Deep Tree Echo: Miara's rig carrying a photo likeness. Her rest pose is the
 * parameter baseline, her own motions animate from it, and the rest-pose warp
 * travels with every mesh. Limits keep look-at and focus within the range a
 * photo-projected face can turn without exposing what it never showed.
 */
export const DEEP_TREE_ECHO_IDENTITY_RIG: IdentityRig = {
  id: "deep-tree-echo",
  deform: { id: "deep-tree-echo", bands: [] },
  likeness: DEEP_TREE_ECHO_LIKENESS,
  parameterLimits: [
    { id: "ParamAngleX", min: -8, max: 8 },
    { id: "ParamAngleY", min: -8, max: 8 },
    { id: "ParamAngleZ", min: -8, max: 8 },
    { id: "ParamBodyAngleX", min: -4, max: 4 },
    { id: "ParamBodyAngleZ", min: -4, max: 4 },
    { id: "ParamBodyAngleX2", min: -4, max: 4 },
    { id: "ParamBodyAngleZ2", min: -4, max: 4 },
    // A frown pulls Miara's lip corners off her photo lips; smiles are fine.
    { id: "ParamMouthForm", min: -0.1, max: 1 },
    // Her irises are her photo's: a wide glance slides them out of the eye
    // opening onto lid and skin, so keep her gaze inside it.
    { id: "ParamEyeBallX", min: -0.5, max: 0.5 },
    { id: "ParamEyeBallY", min: -0.3, max: 0.3 },
    // Wider than her photo stretches Miara's tall eye meshes, which drag
    // her lash line down over the cheek; blinks still close fully.
    { id: "ParamEyeLOpen", min: 0, max: 1 },
    { id: "ParamEyeROpen", min: 0, max: 1 },
    // Her hair is part of the photo: Miara's hair physics swings strands
    // off it and opens their edges, so keep the sway small.
    { id: "ParamHairFront", min: -0.05, max: 0.05 },
    { id: "ParamHairFront2", min: -0.05, max: 0.05 },
    { id: "ParamHairSide", min: -0.05, max: 0.05 },
    { id: "ParamHairSide2", min: -0.05, max: 0.05 },
    { id: "ParamHairBack", min: -0.05, max: 0.05 },
    { id: "ParamHairBack2", min: -0.05, max: 0.05 },
    { id: "ParamHairTail", min: -0.05, max: 0.05 },
    { id: "ParamHairTail2", min: -0.05, max: 0.05 },
    { id: "ParamHairAho1", min: -0.05, max: 0.05 },
    { id: "ParamHairAho2", min: -0.05, max: 0.05 },
  ],
  // Her photo lids, lashes and eyes fade as she blinks (Miara's closing
  // lids would drag her open eyes down), uncovering the closed
  // eyes baked beneath (likeness/deep-tree-echo.json, closedEyes). They
  // are gone before Miara's lids have moved far, so a blink crossfades
  // between her open and closed eyes instead of dragging the open ones.
  drawableFades: [
    {
      parameter: "ParamEyeROpen",
      drawables: [
        "ArtMesh36",
        "ArtMesh37",
        "ArtMesh38",
        "ArtMesh39",
        "ArtMesh40",
        "ArtMesh41",
        "ArtMesh42",
        "ArtMesh43",
        "ArtMesh44",
        "ArtMesh45",
        "ArtMesh55",
      ],
      visible: 0.95,
      hidden: 0.7,
    },
    {
      parameter: "ParamEyeLOpen",
      drawables: [
        "ArtMesh46",
        "ArtMesh47",
        "ArtMesh48",
        "ArtMesh49",
        "ArtMesh50",
        "ArtMesh51",
        "ArtMesh52",
        "ArtMesh53",
        "ArtMesh54",
        "ArtMesh56",
        "ArtMesh57",
      ],
      visible: 0.95,
      hidden: 0.7,
    },
  ],
  // Her motions: scripts/likeness/deep-tree-echo-motions.py.
  motions: {
    idle: { group: "Idle", index: 0 },
    breathing: { group: "Idle", index: 0 },
    thinking: { group: "Idle", index: 1 },
    talking: { group: "Tap", index: 0 },
    nodding: { group: "Tap", index: 1 },
    nod: { group: "Tap", index: 1 },
    wave: { group: "Tap", index: 2 },
    shaking_head: { group: "Flic", index: 0 },
    shake: { group: "Flic", index: 0 },
    tilting_head: { group: "Flic", index: 1 },
    tilt_head_left: { group: "Flic", index: 1 },
    tilt_head_right: { group: "Flic", index: 2 },
  },
  physics: GROVE_PHYSICS_RETARGET,
  bakedPhysics: true,
};

const IDENTITY_RIGS: Readonly<Record<IdentityRigId, IdentityRig>> = {
  melody: MELODY_IDENTITY_RIG,
  "deep-tree-echo": DEEP_TREE_ECHO_IDENTITY_RIG,
};

export function resolveIdentityRig(identity: unknown): IdentityRig | null {
  if (identity === "melody" || identity === "deep-tree-echo") {
    return IDENTITY_RIGS[identity];
  }
  return null;
}
