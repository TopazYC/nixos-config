# bili-live-hime: unofficial cross-platform replacement for Bilibili's LiveHime.
# Used to fetch the RTMP push address/key (platform=pc_link) so OBS can stream
# directly without the official Windows-only client.
_:
(final: _prev: {
  bili-live-hime = final.callPackage ./package.nix { };
})
