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

export type IdentityRigId = "melody" | "deep-tree-echo";

/**
 * Remap a live parameter before Cubism computes vertices:
 * `value' = to + (value - from) * scale`.
 */
export type ParameterRemap = {
  readonly id: string;
  readonly from: number;
  readonly to: number;
  readonly scale: number;
};

export type IdentityRig = {
  readonly id: IdentityRigId;
  readonly deform: MeshDeformProfile;
  /** Photo likeness: held projection pose plus a model-space vertex warp. */
  readonly likeness?: LikenessProfile;
  /** Applied after motions and physics, before vertices are computed. */
  readonly parameterRemaps?: readonly ParameterRemap[];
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
 * Deep Tree Echo: Miara's rig carrying a photo likeness. The atlas is the
 * reference photo projected through the warped rest mesh, so head turns are
 * damped: large angles would slide face meshes over fixed photo pixels.
 */
export const DEEP_TREE_ECHO_IDENTITY_RIG: IdentityRig = {
  id: "deep-tree-echo",
  deform: { id: "deep-tree-echo", bands: [] },
  likeness: DEEP_TREE_ECHO_LIKENESS,
  // Centered on the idle motion's time-averaged pose (Scene1), so idle maps
  // to the projected rest pose and only its variation, damped, comes through.
  parameterRemaps: [
    { id: "ParamAngleX", from: -23.1, to: 0, scale: 0.3 },
    { id: "ParamAngleY", from: -20.7, to: 0, scale: 0.3 },
    { id: "ParamAngleZ", from: -18.6, to: 0, scale: 0.3 },
    { id: "ParamBodyAngleX", from: 1.9, to: 0, scale: 0.5 },
    { id: "ParamBodyAngleZ", from: -0.5, to: 0, scale: 0.5 },
    { id: "ParamBodyAngleX2", from: -27.1, to: 0, scale: 0.3 },
    { id: "ParamBodyAngleZ2", from: -2.0, to: 0, scale: 0.5 },
  ],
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
