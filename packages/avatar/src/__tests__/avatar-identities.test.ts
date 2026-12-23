import {
  AVATAR_IDENTITIES,
  DEFAULT_AVATAR_IDENTITY_ID,
  IDENTITY_MODEL3_PATHS,
  SHIPPED_MELODY_ATLAS,
  model3PathForAvatarIdentity,
  applyAvatarIdentity,
  applyIdentityLook,
  defaultAtlasForIdentity,
  lookForAvatarIdentity,
  resolveAvatarIdentity,
  resolveIdentityOverlay,
  resolveIdentityParameters,
  resolveIdentityRig,
} from "../avatar-identities";

describe("avatar identities", () => {
  it("defaults unknown identities to Miara", () => {
    expect(resolveAvatarIdentity(undefined)).toBe(DEFAULT_AVATAR_IDENTITY_ID);
    expect(resolveAvatarIdentity("not-real")).toBe(DEFAULT_AVATAR_IDENTITY_ID);
  });

  it("gives each identity its own Cubism model package", () => {
    expect(AVATAR_IDENTITIES).toHaveLength(3);
    expect(AVATAR_IDENTITIES.map((identity) => identity.model)).toEqual([
      "miara",
      "deep-tree-echo",
      "melody",
    ]);
    expect(AVATAR_IDENTITIES.map((identity) => identity.model3Path)).toEqual([
      IDENTITY_MODEL3_PATHS.miara,
      IDENTITY_MODEL3_PATHS["deep-tree-echo"],
      IDENTITY_MODEL3_PATHS.melody,
    ]);
    expect(model3PathForAvatarIdentity("melody")).toBe(
      "models/melody/melody_t03.model3.json",
    );
  });

  it("applies the baked likeness look for Deep Tree Echo", () => {
    const applied = applyAvatarIdentity("deep-tree-echo");
    expect(applied.identity).toBe("deep-tree-echo");
    expect(applied.model).toBe("deep-tree-echo");
    expect(applied.outfit.id).toBe("grove");
    expect(applied.outfit.hueShift).toBe(0);
    // Her atlas is a photo projection; Miara's lagoon and sparkle are not hers.
    expect(applied.outfit.hiddenGroups).toEqual(
      expect.arrayContaining(["water", "background", "sparkle"]),
    );
    expect(lookForAvatarIdentity("deep-tree-echo").id).toBe("grove");
  });

  it("applies aria look for Melody", () => {
    const applied = applyAvatarIdentity("melody");
    expect(applied.identity).toBe("melody");
    expect(applied.model).toBe("melody");
    expect(applied.outfit.id).toBe("aria");
    expect(applied.outfit.hueShift).toBe(0);
    expect(applied.overlay).toBe(SHIPPED_MELODY_ATLAS);
    expect(applied.outfit.hiddenGroups).toEqual(
      expect.arrayContaining([
        "water",
        "background",
        "chestCloth",
        "sparkle",
        "hairAccessory",
      ]),
    );
    expect(applied.rig?.id).toBe("melody");
    expect(lookForAvatarIdentity("melody").hueShift).toBe(325);
  });

  it("resolves a photo-likeness rig for Deep Tree Echo", () => {
    const applied = applyAvatarIdentity("deep-tree-echo");
    const rig = applied.rig;
    expect(rig?.id).toBe("deep-tree-echo");
    expect(rig?.deform.bands).toEqual([]);
    expect(rig?.likeness?.warp.centers.length).toBeGreaterThan(20);
    // The projection pose becomes the parameter baseline.
    expect(rig?.likeness?.pose.ParamArmL2).toBe(-30);
    expect(rig?.likeness?.pose.ParamLegL1X).toBe(0);
    // Limits only keep motion within what the photo shows: each still
    // reaches its rest value (eyes rest open) and leaves room to move.
    const rest = (id: string) => (/^ParamEye[LR]Open$/.test(id) ? 1 : 0);
    expect(
      rig?.parameterLimits?.every(
        (limit) =>
          limit.min < limit.max &&
          limit.min <= rest(limit.id) &&
          limit.max >= rest(limit.id),
      ),
    ).toBe(true);
    // Her photo irises stay inside the eye opening, and her eyes open no
    // wider than the photo (blinks still close fully).
    const limit = (id: string) =>
      rig?.parameterLimits?.find((entry) => entry.id === id);
    expect(limit("ParamEyeBallX")).toEqual({
      id: "ParamEyeBallX",
      min: -0.5,
      max: 0.5,
    });
    expect(limit("ParamEyeLOpen")).toEqual({
      id: "ParamEyeLOpen",
      min: 0,
      max: 1,
    });
    expect(rig?.likeness?.figure.height).toBeGreaterThan(
      rig?.likeness?.figure.width ?? Infinity,
    );
    expect(resolveIdentityRig("miara")).toBeNull();
    expect(resolveIdentityRig("melody")?.physics.id).toBe("melody");
  });

  it("binds the shipped Melody atlas unless a custom overlay is set", () => {
    expect(defaultAtlasForIdentity("miara")).toBeNull();
    expect(defaultAtlasForIdentity("deep-tree-echo")).toBeNull();
    expect(defaultAtlasForIdentity("melody")).toBe(SHIPPED_MELODY_ATLAS);
    expect(resolveIdentityOverlay("melody", null)).toBeNull();
    expect(resolveIdentityOverlay("melody", "data:image/png;base64,abc")).toBe(
      "data:image/png;base64,abc",
    );
    expect(resolveIdentityOverlay("miara", SHIPPED_MELODY_ATLAS)).toBeNull();
    expect(resolveIdentityParameters("melody")?.ParamMouthForm).toBe(0.45);
    expect(resolveIdentityParameters("melody")?.ParamArmL1).toBeGreaterThan(
      0.3,
    );
    expect(resolveIdentityParameters("miara")).toBeNull();
  });

  it("binds overlay, parameters, and rig together when applying a look", () => {
    const controller = {
      applyTextureOverlay: jest.fn().mockResolvedValue(true),
      clearTextureOverlay: jest.fn().mockResolvedValue(true),
      applyParameterProfile: jest.fn(),
      applyIdentityRig: jest.fn(),
    };
    applyIdentityLook(controller, "melody");
    expect(controller.applyIdentityRig).toHaveBeenCalledWith(
      expect.objectContaining({ id: "melody" }),
    );
    expect(controller.applyTextureOverlay).not.toHaveBeenCalled();
    expect(controller.clearTextureOverlay).toHaveBeenCalled();
    expect(controller.applyParameterProfile).toHaveBeenCalled();

    applyIdentityLook(controller, "melody", "data:image/png;base64,abc");
    expect(controller.applyTextureOverlay).toHaveBeenCalledWith(
      "data:image/png;base64,abc",
    );

    applyIdentityLook(controller, "miara");
    expect(controller.applyIdentityRig).toHaveBeenCalledWith(null);
  });
});
