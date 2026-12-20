import { readFileSync } from "fs";
import { join } from "path";
import {
  applyLikenessWarp,
  drawableFadeFactor,
  DEEP_TREE_ECHO_LIKENESS,
  transportLikenessWarp,
} from "../automesh";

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

describe("transportLikenessWarp", () => {
  const rest = [0, 0, 1, 0, 1, 2, 0, 2, 0.5, 1];
  const displacement = [0.1, 0, 0.2, -0.1, 0, 0.3, -0.2, 0.1, 0.05, 0.05];

  it("reproduces the rest-pose warp when nothing moved", () => {
    const positions = [...rest];
    transportLikenessWarp(positions, rest, displacement);
    positions.forEach((value, i) => {
      expect(value).toBeCloseTo(rest[i] + displacement[i], 9);
    });
  });

  it("moves the warped shape rigidly with a rotated, shifted mesh", () => {
    const angle = Math.PI / 3;
    const [cos, sin, tx, ty] = [Math.cos(angle), Math.sin(angle), 2, -1];
    const move = (x: number, y: number) => [
      cos * x - sin * y + tx,
      sin * x + cos * y + ty,
    ];
    const positions: number[] = [];
    for (let i = 0; i < rest.length; i += 2) {
      positions.push(...move(rest[i], rest[i + 1]));
    }
    transportLikenessWarp(positions, rest, displacement);
    for (let i = 0; i < rest.length; i += 2) {
      const [ex, ey] = move(
        rest[i] + displacement[i],
        rest[i + 1] + displacement[i + 1],
      );
      expect(positions[i]).toBeCloseTo(ex, 6);
      expect(positions[i + 1]).toBeCloseTo(ey, 6);
    }
  });
});

describe("drawableFadeFactor", () => {
  const fade = {
    parameter: "ParamEyeLOpen",
    drawables: ["ArtMesh46"],
    visible: 0.8,
    hidden: 0.25,
  };

  it("keeps the lid while the eye is open and hides it when closed", () => {
    expect(drawableFadeFactor(fade, 1)).toBe(1);
    expect(drawableFadeFactor(fade, 0.8)).toBe(1);
    expect(drawableFadeFactor(fade, 0.25)).toBe(0);
    expect(drawableFadeFactor(fade, 0)).toBe(0);
  });

  it("fades smoothly in between", () => {
    const mid = drawableFadeFactor(fade, 0.525);
    expect(mid).toBeCloseTo(0.5, 5);
    expect(drawableFadeFactor(fade, 0.4)).toBeLessThan(mid);
  });
});

describe("Deep Tree Echo's own model", () => {
  it("carries her geometry in her .moc3, so the runtime does not warp again", () => {
    expect(DEEP_TREE_ECHO_LIKENESS.bakedIntoModel).toBe(true);
    const miara = readFileSync(
      join(
        __dirname,
        "../../../frontend/static/models/miara/miara_pro_t03.moc3",
      ),
    );
    const own = readFileSync(
      join(
        __dirname,
        "../../../frontend/static/models/deep-tree-echo/deep-tree-echo_t03.moc3",
      ),
    );
    expect(own.length).toBe(miara.length);
    expect(own.equals(miara)).toBe(false);
  });
});
