# Upstream only ships a .deb / .AppImage / .rpm for Linux. The .deb is tiny
# (~5 MB) and only needs webkit2gtk-4.1 + gtk3, so repackage it here instead of
# wrapping the 84 MB AppImage.
{
  lib,
  stdenv,
  fetchurl,
  dpkg,
  autoPatchelfHook,
  wrapGAppsHook3,
  gtk3,
  webkitgtk_4_1,
  libsoup_3,
  glib,
  gdk-pixbuf,
  cairo,
  pango,
  atk,
  dbus,
  gst_all_1,
}:
let
  pname = "bili-live-hime";
  version = "0.5.5";

  src = fetchurl {
    url = "https://github.com/Rsplwe/bili-live-hime/releases/download/LiveHime-v${version}/Bili.Live.Hime_${version}_amd64.deb";
    # nix hash file --type sha256 --sri Bili.Live.Hime_0.5.5_amd64.deb
    hash = "sha256-n4rZ0g8QrPjXRpmbuaLnuO5Q3h4l61HuMvNwckTWa+A=";
  };
in
stdenv.mkDerivation {
  inherit pname version src;

  nativeBuildInputs = [
    dpkg
    autoPatchelfHook
    wrapGAppsHook3
  ];

  buildInputs = [
    gtk3
    webkitgtk_4_1
    libsoup_3
    glib
    gdk-pixbuf
    cairo
    pango
    atk
    dbus
    gst_all_1.gstreamer
    gst_all_1.gst-plugins-base
  ];

  # Tauri loads some libraries (webkit internals, gstreamer plugin) with dlopen,
  # so keep everything on the runtime search path.
  dontStrip = true;

  preFixup = ''
    # Tauri ships its own gstreamer plugin under lib/<productName>/gstreamer-1.0.
    gappsWrapperArgs+=(
      --prefix GST_PLUGIN_SYSTEM_PATH_1_0 : "$out/lib/Bili Live Hime/gstreamer-1.0"
    )
  '';

  installPhase = ''
    runHook preInstall

    install -Dm755 usr/bin/bili-live-hime $out/bin/bili-live-hime

    # Tauri resolves resources relative to the executable: $out/bin/../lib/<productName>
    mkdir -p "$out/lib/Bili Live Hime"
    cp -r "usr/lib/Bili Live Hime/." "$out/lib/Bili Live Hime/"

    mkdir -p $out/share
    cp -r usr/share/applications usr/share/icons $out/share/
    # upstream desktop file already uses the bare `bili-live-hime` command

    runHook postInstall
  '';

  meta = {
    description = "Lightweight cross-platform replacement for Bilibili LiveHime (fetch RTMP push address/key)";
    homepage = "https://github.com/Rsplwe/bili-live-hime";
    license = lib.licenses.gpl2Only;
    sourceProvenance = with lib.sourceTypes; [ binaryNativeCode ];
    platforms = [ "x86_64-linux" ];
    mainProgram = "bili-live-hime";
  };
}
