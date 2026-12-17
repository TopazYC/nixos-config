# Temporary workaround for a stale fetchpatch hash in nixpkgs' qtutilities
# 6.24.0 package (the GitHub commit diff no longer normalizes to the pinned
# hash, breaking syncthingtray/qtutilities builds). Remove this overlay once
# the hash is fixed upstream in nixpkgs.
_:
_final:
prev:
let
  qtutilities = prev.qt6Packages.qtutilities.overrideAttrs (_old: {
    patches = [
      (prev.fetchpatch {
        name = "fix-quick-controls-style-module-name.patch";
        url = "https://github.com/Martchus/qtutilities/commit/4ab34adf6d8ab95cce2c49bf4ee3478eb9981fae.diff";
        hash = "sha256-Sk1ecwlQ69jtEO1rU3oUD9qK2YQ/rPCKzpUg7iROrsk=";
      })
    ];
  });
in
{
  qt6Packages = prev.qt6Packages.overrideScope (_self: _super: {
    inherit qtutilities;
  });
  kdePackages = prev.kdePackages.overrideScope (_self: _super: {
    inherit qtutilities;
  });
}
