import { readFileSync } from "fs";
import { join } from "path";
import { applyLikenessWarp, DEEP_TREE_ECHO_LIKENESS } from "../automesh";

type LikenessSource = {
  restPose: Record<string, number>;
  photoPlacement: { originX: number; originY: number; unitsPerPx: number };
  landmarks: { id: string; miara: [number, number]; photo: [number, number] }[];
};

const source: LikenessSource = JSON.parse(
  readFileSync(
    join(__dirname, "../../scripts/likeness/deep-tree-echo.json"),
    "utf8",
  ),
);

describe("Deep Tree Echo likeness warp", () => {
  it("moves every Miara landmark onto its photo point", () => {
    const { originX, originY, unitsPerPx } = source.photoPlacement;
    for (const landmark of source.landmarks) {
      const positions = [...landmark.miara];
      applyLikenessWarp(positions, DEEP_TREE_ECHO_LIKENESS.warp);
      const [px, py] = landmark.photo;
      expect(positions[0]).toBeCloseTo(originX + px * unitsPerPx, 3);
      expect(positions[1]).toBeCloseTo(originY - py * unitsPerPx, 3);
    }
  });

  it("matches the pose the atlas was baked at", () => {
    expect(DEEP_TREE_ECHO_LIKENESS.pose).toEqual(source.restPose);
  });
});
