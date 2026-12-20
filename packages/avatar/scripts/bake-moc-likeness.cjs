#!/usr/bin/env node
/**
 * Build a likeness's geometry into its own .moc3.
 *
 *   bake-moc-likeness.cjs <core.js> <src.moc3> <warp.json> <out.moc3> [margins.json]
 *
 * warp.json is written by bake-likeness.py: { pose, warp } where warp is the
 * thin-plate spline from the source model's rest pose to the photo. Each
 * ArtMesh vertex lives in its parent deformer's space, so the model-space
 * offset is carried into that space through the vertex's Jacobian, measured
 * by nudging every keyform's stored positions and reloading. The same local
 * offset goes on every keyform, so deformers then move her real shape
 * exactly (no runtime warp). Repeated correction passes absorb the
 * deformers' nonlinearity and the blending of glued meshes.
 *
 * With warp.json's "margins" ({ width, exclude }), every ArtMesh's outline
 * is widened by `width` model units along its outward edge normals, so
 * neighbouring layers overlap instead of meeting edge to edge; the
 * per-vertex widening (model space, at rest) is written to margins.json for
 * the texture bake, which feathers the widened edges over the photo.
 *
 * MOC3 layout (section order, counts) follows Purism Core's moc3.h:
 * https://github.com/sakura2d/PurismCore (MIT). Only MOC3 v3.x without
 * blend shapes is handled, which is what the Miara model uses.
 */
const fs = require("node:fs");
const vm = require("node:vm");

const [corePath, srcPath, warpPath, outPath, marginsPath] =
  process.argv.slice(2);
if (!corePath || !srcPath || !warpPath || !outPath) {
  throw new Error(
    "usage: bake-moc-likeness.cjs <core.js> <src.moc3> <warp.json> <out.moc3>",
  );
}

// Section indices in the MOC3 offset table (Purism Core PSM__SECTIONS_V30).
const SEC = {
  countInfo: 0,
  artMeshKeyformOff: 35,
  artMeshKeyLen: 36,
  artMeshVertexCount: 43,
  artMeshKeyPosOff: 70,
  keyPos: 71,
  glueIntensity: 100,
};
const COUNT = {
  artMeshes: 4,
  artMeshKeyforms: 9,
  keyformPos: 10,
  glueKeyforms: 22,
};

function parse(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const magic = String.fromCharCode(...bytes.subarray(0, 4));
  if (magic !== "MOC3") throw new Error("not a MOC3 file");
  const version = bytes[4];
  if (bytes[5] !== 0) throw new Error("big-endian MOC3 is not supported");
  if (version >= 4) {
    throw new Error(`MOC3 version ${version} is not supported (v3.x only)`);
  }
  const offsets = (i) => view.getUint32(64 + 4 * i, true);
  const counts = (i) => view.getInt32(offsets(SEC.countInfo) + 4 * i, true);
  const ints = (sec, n) =>
    Array.from({ length: n }, (_, k) =>
      view.getInt32(offsets(sec) + 4 * k, true),
    );
  const meshes = counts(COUNT.artMeshes);
  if (counts(28) !== 0) throw new Error("blend-shape meshes are not supported");
  return {
    view,
    meshes,
    keyformOff: ints(SEC.artMeshKeyformOff, meshes),
    keyLen: ints(SEC.artMeshKeyLen, meshes),
    vertexCount: ints(SEC.artMeshVertexCount, meshes),
    keyPosOff: ints(SEC.artMeshKeyPosOff, counts(COUNT.artMeshKeyforms)),
    keyPosBase: offsets(SEC.keyPos),
    keyPosCount: counts(COUNT.keyformPos),
    glueIntensityBase: offsets(SEC.glueIntensity),
    glueKeyforms: counts(COUNT.glueKeyforms),
  };
}

/** Byte offset of vertex v's x in keyform k of mesh m. */
function slot(info, m, k, v) {
  const keyform = info.keyformOff[m] + k;
  return info.keyPosBase + 4 * (info.keyPosOff[keyform] + 2 * v);
}

/** Add (dx[m][v], dy[m][v]) to every keyform of every mesh. */
function shifted(bytes, info, dx, dy) {
  const out = Buffer.from(bytes);
  const view = new DataView(out.buffer, out.byteOffset, out.byteLength);
  // Keyforms can share stored positions; shift each slot once.
  const done = new Set();
  for (let m = 0; m < info.meshes; m++) {
    for (let k = 0; k < info.keyLen[m]; k++) {
      for (let v = 0; v < info.vertexCount[m]; v++) {
        const at = slot(info, m, k, v);
        if (done.has(at)) continue;
        done.add(at);
        view.setFloat32(at, view.getFloat32(at, true) + dx[m][v], true);
        view.setFloat32(at + 4, view.getFloat32(at + 4, true) + dy[m][v], true);
      }
    }
  }
  return out;
}

function tps(warp, x, y) {
  let ox = warp.ax[0] + warp.ax[1] * x + warp.ax[2] * y;
  let oy = warp.ay[0] + warp.ay[1] * x + warp.ay[2] * y;
  for (let i = 0; i < warp.centers.length; i++) {
    const dx = x - warp.centers[i][0];
    const dy = y - warp.centers[i][1];
    const r2 = dx * dx + dy * dy;
    if (r2 > 0) {
      const u = 0.5 * r2 * Math.log(r2);
      ox += warp.wx[i] * u;
      oy += warp.wy[i] * u;
    }
  }
  return [ox, oy];
}

/**
 * Push each mesh's outline vertices outward along the averaged normals of
 * their boundary edges (edges used by a single triangle), in place.
 */
function widenOutlines(target, indices, ids, { width, exclude = [] }) {
  const skip = new Set(exclude);
  const record = {};
  let meshes = 0;
  // Vertices that sit on another mesh's vertex are stitched (glued or
  // shared seams); widening them would pull the two meshes apart.
  const cell = 1e-4;
  const occupied = new Map();
  for (let m = 0; m < target.length; m++) {
    for (let v = 0; v < target[m].length; v += 2) {
      const key = `${Math.round(target[m][v] / cell)},${Math.round(
        target[m][v + 1] / cell,
      )}`;
      const owners = occupied.get(key) ?? new Set();
      owners.add(m);
      occupied.set(key, owners);
    }
  }
  const stitched = (m, x, y) => {
    const cx = Math.round(x / cell);
    const cy = Math.round(y / cell);
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        const owners = occupied.get(`${cx + dx},${cy + dy}`);
        if (owners && (owners.size > 1 || !owners.has(m))) return true;
      }
    }
    return false;
  };
  for (let m = 0; m < target.length; m++) {
    if (skip.has(ids[m])) continue;
    const idx = indices[m];
    const p = target[m];
    const count = new Map();
    const third = new Map();
    for (let t = 0; t < idx.length; t += 3) {
      for (let e = 0; e < 3; e++) {
        const a = idx[t + e];
        const b = idx[t + ((e + 1) % 3)];
        const key = a < b ? `${a},${b}` : `${b},${a}`;
        count.set(key, (count.get(key) ?? 0) + 1);
        third.set(key, idx[t + ((e + 2) % 3)]);
      }
    }
    const n = new Float64Array(p.length);
    for (const [key, c] of count) {
      if (c !== 1) continue;
      const [a, b] = key.split(",").map(Number);
      const o = third.get(key);
      const ex = p[2 * b] - p[2 * a];
      const ey = p[2 * b + 1] - p[2 * a + 1];
      const len = Math.hypot(ex, ey) || 1;
      let nx = ey / len;
      let ny = -ex / len;
      // Point away from the triangle's third vertex.
      const mx = (p[2 * a] + p[2 * b]) / 2 - p[2 * o];
      const my = (p[2 * a + 1] + p[2 * b + 1]) / 2 - p[2 * o + 1];
      if (nx * mx + ny * my < 0) {
        nx = -nx;
        ny = -ny;
      }
      for (const v of [a, b]) {
        n[2 * v] += nx;
        n[2 * v + 1] += ny;
      }
    }
    const offsets = new Array(p.length).fill(0);
    let moved = false;
    for (let v = 0; v < p.length; v += 2) {
      const len = Math.hypot(n[v], n[v + 1]);
      if (len < 1e-9 || stitched(m, p[v], p[v + 1])) continue;
      const dx = (n[v] / len) * width;
      const dy = (n[v + 1] / len) * width;
      p[v] += dx;
      p[v + 1] += dy;
      offsets[v] = Math.round(dx * 1e6) / 1e6;
      offsets[v + 1] = Math.round(dy * 1e6) / 1e6;
      moved = true;
    }
    if (moved) {
      record[ids[m]] = offsets;
      meshes++;
    }
  }
  return { record, meshes };
}

// Core is a browser script: give it a window-like global and the web APIs it reads.
const ctx = {
  console,
  setTimeout,
  clearTimeout,
  WebAssembly,
  performance,
  atob,
  btoa,
  TextDecoder,
  TextEncoder,
  document: { currentScript: null },
};
ctx.window = ctx;
ctx.self = ctx;
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(
  `${fs.readFileSync(
    corePath,
    "utf8",
  )}\n;globalThis.Live2DCubismCore = Live2DCubismCore;`,
  ctx,
);
const Core = ctx.Live2DCubismCore;

async function positions(bytes, pose) {
  const buffer = bytes.buffer.slice(
    bytes.byteOffset,
    bytes.byteOffset + bytes.byteLength,
  );
  let moc = null;
  for (let attempt = 0; attempt < 100 && !moc; attempt++) {
    try {
      moc = Core.Moc.fromArrayBuffer(buffer);
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
  }
  if (!moc) throw new Error("Cubism Core could not load the moc");
  const model = Core.Model.fromMoc(moc);
  const { parameters, drawables } = model;
  for (let i = 0; i < parameters.count; i++) {
    const value = pose[parameters.ids[i]];
    if (typeof value === "number") parameters.values[i] = value;
  }
  model.update();
  const out = [];
  for (let m = 0; m < drawables.count; m++) {
    out.push(Float32Array.from(drawables.vertexPositions[m]));
  }
  out.ids = Array.from(drawables.ids);
  out.indices = Array.from(drawables.indices, (idx) => Uint16Array.from(idx));
  model.release();
  moc._release?.();
  return out;
}

(async () => {
  const original = fs.readFileSync(srcPath);
  const { pose, warp } = JSON.parse(fs.readFileSync(warpPath, "utf8"));
  const info = parse(original);
  // Solve with glue off: each mesh then moves only by its own vertices and
  // can be matched exactly. Both meshes of a glued pair follow the same
  // smooth warp, so the glue restored afterwards blends matching positions.
  const source = Buffer.from(original);
  for (let g = 0; g < info.glueKeyforms; g++) {
    source.writeFloatLE(0, info.glueIntensityBase + 4 * g);
  }
  const zeros = () => info.vertexCount.map((n) => new Float64Array(n));

  const rest = await positions(source, pose);
  const target = rest.map((p) => {
    const t = new Float64Array(p.length);
    for (let v = 0; v < p.length; v += 2) {
      const [x, y] = tps(warp, p[v], p[v + 1]);
      t[v] = x;
      t[v + 1] = y;
    }
    return t;
  });
  const { margins } = JSON.parse(fs.readFileSync(warpPath, "utf8"));
  const unwidened = target.map((t) => Float64Array.from(t));
  let widened = null;
  if (margins?.width) {
    widened = widenOutlines(target, rest.indices, rest.ids, margins);
    console.log(
      `[bake-moc-likeness] widened ${widened.meshes} outlines by ${margins.width} units`,
    );
  }

  // Local step per mesh: a small fraction of its stored extent.
  const eps = [];
  for (let m = 0; m < info.meshes; m++) {
    let lo = Infinity;
    let hi = -Infinity;
    for (let v = 0; v < info.vertexCount[m]; v++) {
      const at = slot(info, m, 0, v);
      const x = info.view.getFloat32(at, true);
      lo = Math.min(lo, x);
      hi = Math.max(hi, x);
    }
    eps.push(Math.max((hi - lo) * 1e-3, 1e-6));
  }

  let current = source;
  let now = rest;
  for (let pass = 0; pass < 4; pass++) {
    const ex = zeros();
    const ey = zeros();
    for (let m = 0; m < info.meshes; m++) ex[m].fill(eps[m]);
    const atX = await positions(shifted(current, info, ex, zeros()), pose);
    for (let m = 0; m < info.meshes; m++) {
      ex[m].fill(0);
      ey[m].fill(eps[m]);
    }
    const atY = await positions(shifted(current, info, zeros(), ey), pose);

    const dx = zeros();
    const dy = zeros();
    let worst = 0;
    let skipped = 0;
    for (let m = 0; m < info.meshes; m++) {
      for (let v = 0; v < info.vertexCount[m]; v++) {
        const i = 2 * v;
        const a = (atX[m][i] - now[m][i]) / eps[m];
        const c = (atX[m][i + 1] - now[m][i + 1]) / eps[m];
        const b = (atY[m][i] - now[m][i]) / eps[m];
        const d = (atY[m][i + 1] - now[m][i + 1]) / eps[m];
        const ox = target[m][i] - now[m][i];
        const oy = target[m][i + 1] - now[m][i + 1];
        worst = Math.max(worst, Math.hypot(ox, oy));
        const det = a * d - b * c;
        if (!Number.isFinite(det) || Math.abs(det) < 1e-12) {
          skipped++;
          continue;
        }
        dx[m][v] = (d * ox - b * oy) / det;
        dy[m][v] = (-c * ox + a * oy) / det;
      }
    }
    console.log(
      `[bake-moc-likeness] pass ${pass + 1}: largest offset ${worst.toFixed(
        5,
      )} units` + (skipped ? `, ${skipped} vertices without a Jacobian` : ""),
    );
    current = shifted(current, info, dx, dy);
    now = await positions(current, pose);
  }

  let worst = 0;
  for (let m = 0; m < info.meshes; m++) {
    for (let v = 0; v < now[m].length; v++) {
      worst = Math.max(worst, Math.abs(now[m][v] - target[m][v]));
    }
  }
  console.log(
    `[bake-moc-likeness] residual ${worst.toFixed(6)} units (glue off)`,
  );
  // Her positions on the original file (glue back on).
  const out = Buffer.from(original);
  const start = info.keyPosBase;
  current.copy(out, start, start, start + 4 * info.keyPosCount);
  const glued = await positions(out, pose);
  let drift = 0;
  for (let m = 0; m < info.meshes; m++) {
    for (let v = 0; v < glued[m].length; v++) {
      drift = Math.max(drift, Math.abs(glued[m][v] - target[m][v]));
    }
  }
  console.log(
    `[bake-moc-likeness] with glue: largest offset from target ${drift.toFixed(
      6,
    )} units`,
  );
  if (widened && marginsPath) {
    // What the finished model does (glue on), not what was asked: the
    // texture bake projects through these exact positions.
    const record = {};
    for (let m = 0; m < info.meshes; m++) {
      const id = rest.ids[m];
      if (!widened.record[id]) continue;
      record[id] = Array.from(
        glued[m],
        (x, v) => Math.round((x - unwidened[m][v]) * 1e6) / 1e6,
      );
    }
    fs.writeFileSync(marginsPath, `${JSON.stringify(record)}\n`);
  }
  fs.writeFileSync(outPath, out);
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
