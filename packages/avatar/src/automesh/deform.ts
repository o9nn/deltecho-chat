/**
 * After Cubism's deformers and physics run, reshape vertices toward a
 * target character silhouette. Official `.moc3` topology stays; this is a
 * runtime morph on the shared mesh.
 *
 * Native Cubism vertex Y is up. `figure` is the same Y-up box used by
 * `figureFromDrawables`.
 */

export type FigureBounds = {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
};

export type MeshDeformBand = {
  readonly id: string;
  /** Figure-space Y, 0 = feet, 1 = head. */
  readonly y0: number;
  readonly y1: number;
  readonly x0?: number;
  readonly x1?: number;
  /** Only vertices with `|nx - 0.5| >= outsideX` (wings, side hair). */
  readonly outsideX?: number;
  readonly scaleX?: number;
  readonly scaleY?: number;
  /** Extra radial bulge from the band center (headset / headphones). */
  readonly bulge?: number;
  /**
   * Pull vertices toward `hemY` (figure 0–1). Shortens a long fairy hem
   * toward a miniskirt without collapsing the legs.
   */
  readonly hemY?: number;
  readonly hemPull?: number;
};

export type MeshDeformProfile = {
  readonly id: string;
  readonly bands: readonly MeshDeformBand[];
};

/**
 * Thin-plate spline in Cubism model units (Y up), fitted from Miara rest-pose
 * landmarks to a reference character by `scripts/bake-likeness.py`:
 *   x' = ax0 + ax1*x + ax2*y + sum_i wx_i * U(|p - c_i|),  U(r) = r^2 log r
 */
export type LikenessWarp = {
  readonly centers: readonly (readonly [number, number])[];
  readonly wx: readonly number[];
  readonly wy: readonly number[];
  readonly ax: readonly [number, number, number];
  readonly ay: readonly [number, number, number];
};

/** A baked photo likeness: the pose its atlas was projected at, and the warp. */
export type LikenessProfile = {
  readonly id: string;
  /**
   * Parameter values the atlas was projected at. The runtime saves them as
   * the parameter baseline that motions animate from and settle back to.
   */
  readonly pose: Readonly<Record<string, number>>;
  /** The reference silhouette in Cubism canvas pixels (Y down), for framing. */
  readonly figure: {
    readonly x: number;
    readonly y: number;
    readonly width: number;
    readonly height: number;
  };
  readonly warp: LikenessWarp;
  /**
   * The warp is already built into the model's mesh keyforms (her own
   * .moc3, scripts/bake-moc-likeness.cjs), so the runtime must not apply it
   * again; the rig's deformers move her real shape directly.
   */
  readonly bakedIntoModel?: boolean;
};

/** Melody: crop-top + miniskirt + ponytail volume + headset + musical wings. */
export const MELODY_MESH_DEFORM: MeshDeformProfile = {
  id: "melody",
  bands: [
    {
      id: "hair-volume",
      y0: 0.84,
      y1: 1.04,
      scaleX: 1.22,
      scaleY: 1.08,
    },
    {
      id: "hair-sides",
      y0: 0.68,
      y1: 0.92,
      outsideX: 0.16,
      scaleX: 1.16,
    },
    {
      id: "headset",
      y0: 0.76,
      y1: 0.94,
      x0: 0.12,
      x1: 0.88,
      bulge: 0.045,
    },
    {
      id: "waist-crop",
      y0: 0.4,
      y1: 0.58,
      x0: 0.28,
      x1: 0.72,
      scaleX: 0.84,
    },
    {
      id: "skirt-hem",
      y0: 0.16,
      y1: 0.42,
      x0: 0.26,
      x1: 0.74,
      scaleY: 0.86,
      hemY: 0.36,
      hemPull: 0.16,
    },
    {
      id: "wings",
      y0: 0.32,
      y1: 0.78,
      outsideX: 0.22,
      scaleX: 1.16,
      scaleY: 0.94,
    },
    {
      id: "boots",
      y0: 0,
      y1: 0.22,
      x0: 0.3,
      x1: 0.7,
      scaleX: 0.92,
    },
  ],
};

function bandWeight(nx: number, ny: number, band: MeshDeformBand): number {
  if (ny < band.y0 || ny > band.y1) return 0;
  const x0 = band.x0 ?? 0;
  const x1 = band.x1 ?? 1;
  if (nx < x0 || nx > x1) return 0;
  if (band.outsideX != null && Math.abs(nx - 0.5) < band.outsideX) return 0;
  const ty = (ny - band.y0) / Math.max(1e-6, band.y1 - band.y0);
  const tx = (nx - x0) / Math.max(1e-6, x1 - x0);
  const wy = 1 - Math.abs(ty * 2 - 1);
  const wx = 1 - Math.abs(tx * 2 - 1);
  return Math.max(0, Math.min(1, wy * wx));
}

export type MutablePositions = {
  [index: number]: number;
  readonly length: number;
};

/**
 * Mutate Cubism vertex positions in place toward `profile`.
 * Call after `internalModel.update()` so physics still runs first.
 */
export function applyMeshDeform(
  positions: MutablePositions,
  figure: FigureBounds,
  profile: MeshDeformProfile,
): void {
  if (figure.width <= 0 || figure.height <= 0) return;
  const cx = figure.x + figure.width * 0.5;
  for (let i = 0; i + 1 < positions.length; i += 2) {
    const x = positions[i];
    const y = positions[i + 1];
    const nx = (x - figure.x) / figure.width;
    const ny = (y - figure.y) / figure.height;
    let ox = x;
    let oy = y;
    for (const band of profile.bands) {
      const w = bandWeight(nx, ny, band);
      if (w <= 0) continue;
      if (band.scaleX != null && band.scaleX !== 1) {
        ox = cx + (ox - cx) * (1 + (band.scaleX - 1) * w);
      }
      if (band.scaleY != null && band.scaleY !== 1) {
        const midY = figure.y + figure.height * ((band.y0 + band.y1) / 2);
        oy = midY + (oy - midY) * (1 + (band.scaleY - 1) * w);
      }
      if (band.bulge) {
        const bcx =
          figure.x + figure.width * ((band.x0 ?? 0) + (band.x1 ?? 1)) * 0.5;
        const bcy = figure.y + figure.height * ((band.y0 + band.y1) / 2);
        const dx = ox - bcx;
        const dy = oy - bcy;
        const len = Math.hypot(dx, dy) || 1;
        const push = band.bulge * figure.width * w;
        ox += (dx / len) * push;
        oy += (dy / len) * push;
      }
      if (band.hemY != null && band.hemPull) {
        const hem = figure.y + figure.height * band.hemY;
        if (oy < hem) {
          oy += (hem - oy) * band.hemPull * w;
        }
      }
    }
    positions[i] = ox;
    positions[i + 1] = oy;
  }
}

/**
 * Move Cubism vertex positions (model units) through a likeness warp in place.
 * Exact at the rest pose; for live frames use `transportLikenessWarp`, which
 * carries the rest-pose warp along with each mesh's motion.
 */
export function applyLikenessWarp(
  positions: MutablePositions,
  warp: LikenessWarp,
): void {
  const { centers, wx, wy, ax, ay } = warp;
  for (let i = 0; i + 1 < positions.length; i += 2) {
    const x = positions[i];
    const y = positions[i + 1];
    let ox = ax[0] + ax[1] * x + ax[2] * y;
    let oy = ay[0] + ay[1] * x + ay[2] * y;
    for (let k = 0; k < centers.length; k++) {
      const dx = x - centers[k][0];
      const dy = y - centers[k][1];
      const r2 = dx * dx + dy * dy;
      if (r2 <= 0) continue;
      const u = 0.5 * r2 * Math.log(r2);
      ox += wx[k] * u;
      oy += wy[k] * u;
    }
    positions[i] = ox;
    positions[i + 1] = oy;
  }
}

export function applyMeshDeformToDrawables(
  getDrawableCount: () => number,
  getDrawableVertexPositions: (
    index: number,
  ) => MutablePositions | null | undefined,
  figure: FigureBounds,
  profile: MeshDeformProfile,
  skipIndex?: (index: number) => boolean,
): void {
  const n = getDrawableCount();
  for (let i = 0; i < n; i++) {
    if (skipIndex?.(i)) continue;
    const positions = getDrawableVertexPositions(i);
    if (!positions || positions.length < 2) continue;
    applyMeshDeform(positions, figure, profile);
  }
}

/**
 * Carry a rest-pose warp along with one drawable's current motion.
 *
 * `displacement` is `warp(rest) - rest` per vertex. The drawable's motion
 * since rest is fitted as a least-squares affine map (rest -> current) and
 * its linear part rotates/scales the displacement, so a limb swinging through
 * the warp field keeps the warped shape it had at rest instead of being
 * re-warped wherever it lands:
 *   out_i = current_i + A * displacement_i
 * At rest A is the identity and `out` equals the baked warp exactly.
 */
const TRANSPORT_MIN_SCALE = 0.8;
const TRANSPORT_MAX_SCALE = 1.25;

/**
 * Clamp the singular values of the 2x2 matrix [[a, b], [c, d]] to
 * [min, max] (keeping their signs), leaving its rotations unchanged.
 */
export function clampStretch(
  a: number,
  b: number,
  c: number,
  d: number,
  min: number,
  max: number,
): [number, number, number, number] {
  const e = (a + d) / 2;
  const f = (a - d) / 2;
  const g = (c + b) / 2;
  const h = (c - b) / 2;
  const q = Math.hypot(e, h);
  const r = Math.hypot(f, g);
  const clamp = (s: number) =>
    Math.sign(s || 1) * Math.min(max, Math.max(min, Math.abs(s)));
  const s1 = clamp(q + r);
  const s2 = clamp(q - r);
  const a1 = Math.atan2(g, f);
  const a2 = Math.atan2(h, e);
  const theta = (a2 - a1) / 2;
  const phi = (a2 + a1) / 2;
  const cp = Math.cos(phi);
  const sp = Math.sin(phi);
  const ct = Math.cos(theta);
  const st = Math.sin(theta);
  // A = R(phi) * diag(s1, s2) * R(theta)
  return [
    cp * s1 * ct - sp * s2 * st,
    -cp * s1 * st - sp * s2 * ct,
    sp * s1 * ct + cp * s2 * st,
    -sp * s1 * st + cp * s2 * ct,
  ];
}

export function transportLikenessWarp(
  positions: MutablePositions,
  rest: ArrayLike<number>,
  displacement: ArrayLike<number>,
): void {
  const n = Math.min(positions.length, rest.length, displacement.length) >> 1;
  if (n === 0) return;
  let rx = 0;
  let ry = 0;
  let px = 0;
  let py = 0;
  for (let i = 0; i < n; i++) {
    rx += rest[2 * i];
    ry += rest[2 * i + 1];
    px += positions[2 * i];
    py += positions[2 * i + 1];
  }
  rx /= n;
  ry /= n;
  px /= n;
  py /= n;
  // Normal equations for the linear part: A = C * S^-1.
  let sxx = 0;
  let sxy = 0;
  let syy = 0;
  let cxx = 0;
  let cxy = 0;
  let cyx = 0;
  let cyy = 0;
  for (let i = 0; i < n; i++) {
    const ax = rest[2 * i] - rx;
    const ay = rest[2 * i + 1] - ry;
    const bx = positions[2 * i] - px;
    const by = positions[2 * i + 1] - py;
    sxx += ax * ax;
    sxy += ax * ay;
    syy += ay * ay;
    cxx += bx * ax;
    cxy += bx * ay;
    cyx += by * ax;
    cyy += by * ay;
  }
  // Ridge toward the identity keeps thin or tiny meshes stable.
  const ridge = 1e-12 * (sxx + syy) + 1e-18;
  sxx += ridge;
  syy += ridge;
  cxx += ridge;
  cyy += ridge;
  const det = sxx * syy - sxy * sxy;
  let a = 1;
  let b = 0;
  let c = 0;
  let d = 1;
  if (n >= 3 && Math.abs(det) > 1e-18) {
    const i00 = syy / det;
    const i01 = -sxy / det;
    const i11 = sxx / det;
    a = cxx * i00 + cxy * i01;
    b = cxx * i01 + cxy * i11;
    c = cyx * i00 + cyy * i01;
    d = cyx * i01 + cyy * i11;
  }
  // Keep the rotation but limit the stretch: a mouth or lid that opens
  // stretches a lot, and scaling her offset by that flings it across the face.
  [a, b, c, d] = clampStretch(
    a,
    b,
    c,
    d,
    TRANSPORT_MIN_SCALE,
    TRANSPORT_MAX_SCALE,
  );
  for (let i = 0; i < n; i++) {
    const dx = displacement[2 * i];
    const dy = displacement[2 * i + 1];
    positions[2 * i] += a * dx + b * dy;
    positions[2 * i + 1] += c * dx + d * dy;
  }
}
