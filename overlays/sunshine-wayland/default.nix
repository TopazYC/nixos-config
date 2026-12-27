# Separate package. The standard Sunshine package and service are unchanged.
_: final: prev: {
  sunshine-wayland = prev.sunshine.overrideAttrs (old: {
    cmakeFlags = old.cmakeFlags ++ [ "-DLIBVIRTUALHID_ENABLE_XTEST=OFF" ];
    patches = (old.patches or [ ]) ++ [ ./wayland-input.patch ];
    postPatch = old.postPatch + ''
      pushd third-party/libvirtualhid/src
      cp ${./wayland-input.inc} platform/linux/wayland-input.inc
      keyboard=${final.wtype.src}/protocol/virtual-keyboard-unstable-v1.xml
      pointer=${final.wlr-protocols}/share/wlr-protocols/unstable/wlr-virtual-pointer-unstable-v1.xml
      for protocol in keyboard pointer; do
        wayland-scanner client-header "''${!protocol}" "platform/linux/$protocol.h"
        wayland-scanner private-code "''${!protocol}" "$protocol.c"
      done
      cat >> CMakeLists.txt <<'CMAKE'
      enable_language(C)
      target_sources(libvirtualhid PRIVATE keyboard.c pointer.c)
      target_link_libraries(libvirtualhid PRIVATE wayland-client xkbcommon)
      CMAKE
      popd
    '';
  });
}
