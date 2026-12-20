#!/usr/bin/env node
/**
 * Write every ArtMesh's UV triangles from a .moc3 as JSON, using the shipped
 * Cubism Core. Usage:
 *   dump-moc-uv-triangles.cjs <core.js> <model.moc3> <out.json> [params.json]
 * With a params file ({ "ParamId": value }), the model is posed and the output
 * becomes { canvas, drawables }: each drawable also carries model-space vertex
 * positions, draw order, opacity, blend mode, clipping masks and its part
 * chain (innermost first); canvas is the moc's canvas info (pixels per unit, origin).
 */
const fs = require("node:fs");
const vm = require("node:vm");

const [corePath, mocPath, outPath, paramsPath] = process.argv.slice(2);
if (!corePath || !mocPath || !outPath) {
  throw new Error(
    "usage: dump-moc-uv-triangles.cjs <core.js> <model.moc3> <out.json>",
  );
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

(async () => {
  const bytes = fs.readFileSync(mocPath);
  const buffer = bytes.buffer.slice(
    bytes.byteOffset,
    bytes.byteOffset + bytes.byteLength,
  );
  // Core compiles its WASM asynchronously; allocating a moc fails until it is ready.
  let moc = null;
  for (let attempt = 0; attempt < 100 && !moc; attempt++) {
    try {
      moc = Core.Moc.fromArrayBuffer(buffer);
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
  }
  if (!moc) throw new Error(`Cubism Core could not load ${mocPath}`);
  const model = Core.Model.fromMoc(moc);
  const { drawables } = model;
  const posed = paramsPath
    ? JSON.parse(fs.readFileSync(paramsPath, "utf8"))
    : null;
  if (posed) {
    const { parameters } = model;
    for (let i = 0; i < parameters.count; i++) {
      const value = posed[parameters.ids[i]];
      if (typeof value === "number") parameters.values[i] = value;
    }
    model.update();
  }
  const out = [];
  for (let i = 0; i < drawables.count; i++) {
    const entry = {
      id: drawables.ids[i],
      texture: drawables.textureIndices[i],
      uvs: Array.from(drawables.vertexUvs[i]),
      indices: Array.from(drawables.indices[i]),
    };
    if (posed) {
      entry.positions = Array.from(drawables.vertexPositions[i]);
      entry.renderOrder = drawables.renderOrders[i];
      entry.opacity = drawables.opacities[i];
      entry.visible = (drawables.dynamicFlags[i] & 1) === 1;
      const chain = [];
      for (let k = drawables.parentPartIndices[i]; k >= 0; ) {
        chain.push(model.parts.ids[k]);
        k = model.parts.parentIndices[k];
      }
      entry.parts = chain;
      // 0 normal, 1 additive, 2 multiplicative
      entry.blend = drawables.constantFlags[i] & 3;
      entry.masks = Array.from(drawables.masks[i] ?? []);
    }
    out.push(entry);
  }
  fs.writeFileSync(
    outPath,
    JSON.stringify(posed ? { canvas: model.canvasinfo, drawables: out } : out),
  );
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
