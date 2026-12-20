import {
  AVATAR_STRIP_AUTO_MIN_WIDTH,
  AVATAR_STRIP_MIN_WIDTH,
  clampAvatarStripWidth,
  DEFAULT_AVATAR_ASPECT,
  optimalAvatarStripWidth,
} from "../avatarStripWidth";

describe("optimalAvatarStripWidth", () => {
  it("sizes the strip so height is the limiting contain-fit axis", () => {
    expect(optimalAvatarStripWidth(1000, 1600, 0.5)).toBe(500);
  });

  it("uses the standing-figure fallback aspect", () => {
    expect(optimalAvatarStripWidth(1000, 1600)).toBe(
      Math.round(1000 * DEFAULT_AVATAR_ASPECT),
    );
  });

  it("does not steal more than half the pane", () => {
    expect(optimalAvatarStripWidth(1000, 600, 0.9)).toBe(
      Math.round(600 * 0.55),
    );
  });

  it("never auto-sizes below the look-controls width", () => {
    expect(optimalAvatarStripWidth(100, 1600, 0.3)).toBe(
      AVATAR_STRIP_AUTO_MIN_WIDTH,
    );
    // A slender full-height figure (aspect ~0.35) still gets one-row controls.
    expect(optimalAvatarStripWidth(763, 1600, 0.35)).toBe(
      AVATAR_STRIP_AUTO_MIN_WIDTH,
    );
  });

  it("caps the auto width by the pane before the look-controls floor", () => {
    expect(optimalAvatarStripWidth(1000, 400, 0.3)).toBe(
      Math.round(400 * 0.55),
    );
  });
});

describe("clampAvatarStripWidth", () => {
  it("clamps a dragged width into the allowed range", () => {
    expect(clampAvatarStripWidth(40, 1000)).toBe(AVATAR_STRIP_MIN_WIDTH);
    expect(clampAvatarStripWidth(900, 1000)).toBe(550);
    expect(clampAvatarStripWidth(320, 1000)).toBe(320);
  });
});
