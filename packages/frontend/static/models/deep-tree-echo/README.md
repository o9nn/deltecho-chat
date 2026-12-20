# Deep Tree Echo Cubism package

Complete Live2D model for the Deep Tree Echo identity.

- `deep-tree-echo_t03.model3.json` — Deep Tree Echo's Cubism entry
- `deep-tree-echo_t03.moc3` — the Miara mesh and rig
- `mesh-map.json` — ArtMesh UV-island index for this model
- `textures/texture_00.png` — her reference photo projected through the
  warped rest mesh (`scripts/likeness/deep-tree-echo.json`)
- `deep-tree-echo_t03.physics3.json` — slower hair

At runtime the same warp reshapes the live mesh toward her proportions, holds
the projection pose and damps head turns
(`src/automesh/deep-tree-echo-likeness.ts`, generated). Re-bake the atlas and
warp with `python3 packages/avatar/scripts/bake-likeness.py deep-tree-echo`.
