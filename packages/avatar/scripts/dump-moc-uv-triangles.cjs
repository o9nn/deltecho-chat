#!/usr/bin/env node
/**
 * Write every ArtMesh's UV triangles from a .moc3 as JSON, using the shipped
 * Cubism Core. Usage: dump-moc-uv-triangles.cjs <core.js> <model.moc3> <out.json>
 */
const fs = require("node:fs");
const vm = require("node:vm");

const [corePath, mocPath, outPath] = process.argv.slice(2);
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
  const { drawables } = Core.Model.fromMoc(moc);
  const out = [];
  for (let i = 0; i < drawables.count; i++) {
    out.push({
      id: drawables.ids[i],
      texture: drawables.textureIndices[i],
      uvs: Array.from(drawables.vertexUvs[i]),
      indices: Array.from(drawables.indices[i]),
    });
  }
  fs.writeFileSync(outPath, JSON.stringify(out));
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
