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

export type IdentityRig = {
  readonly id: IdentityRigId;
  readonly deform: MeshDeformProfile;
  /** Photo likeness: held projection pose plus a model-space vertex warp. */
  readonly likeness?: LikenessProfile;
  /** Applied after motions, focus and physics, before vertices are computed. */
  readonly parameterLimits?: readonly ParameterLimit[];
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
    { id: "ParamAngleX", min: -14, max: 14 },
    { id: "ParamAngleY", min: -12, max: 12 },
    { id: "ParamAngleZ", min: -12, max: 12 },
    { id: "ParamBodyAngleX", min: -6, max: 6 },
    { id: "ParamBodyAngleZ", min: -5, max: 5 },
    { id: "ParamBodyAngleX2", min: -6, max: 6 },
    { id: "ParamBodyAngleZ2", min: -5, max: 5 },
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
