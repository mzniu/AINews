# WeChat Channels WASM decrypt assets

This directory contains only `worker.html`, a small MIT-licensed page written for
AINews (simplified from `api-service/worker.html` in
[Evil0ctal/WeChat-Channels-Video-File-Decryption](https://github.com/Evil0ctal/WeChat-Channels-Video-File-Decryption)).

## Why the bins are not committed

The official `wasm_video_decode.js` / `wasm_video_decode.wasm` are WeChat
proprietary binaries; the upstream repository's MIT license does not grant
redistribution rights for them. Following the project's "scheme B" policy, they
are **not stored in this repository or the app bundle**. `keystream.py`
downloads them on first local-WASM use and verifies pinned sha256 hashes before
using them:

- Source: `https://aladin.wxqcloud.qq.com/aladin/ffmepeg/video-decode/1.2.46/`
- Local cache: `DATA_DIR/wechat-decrypt/` (override with `WECHAT_CHANNELS_WASM_DIR`)
- The CDN serves gzip-encoded responses; HTTP clients must decompress (e.g.
  Python `requests` does so automatically).

## Pinned sha256 (v1.2.46, decompressed bytes)

| file | bytes | sha256 |
| --- | ---: | --- |
| `wasm_video_decode.js` | 174,692 | `78faf7621959e30ba05c0acf7182dd14bcbd7dfe45529476649f39b20e5dbea3` |
| `wasm_video_decode.wasm` | 3,785,516 | `dca796bacec37d8522c7983b3945e5d579bd74164e3b21f0ebc773be6dfc8b6e` |

`wasm_video_decode.wat`, `wasm_video_decode_fallback.js` and `worker_release.js`
are not needed and are not downloaded.

## Updating the version

1. Bump `CDN_VERSION` and `WASM_ASSETS` hashes in
   `services/wechat_channels_download/keystream.py`.
2. Update this README table.
3. Re-run `tests/test_wechat_channels_keystream.py` (the integration test asserts
   the keystream sha256 baseline for `decode_key=2136343393`:
   `49b96d6fc75ba5215fbb773ce98f6b20f6441a7ac40abc9582b1e42c5f3cd9d8`).

## Verified contract (M0 spike, 2026-12-25)

- Loader exposes `Module.WxIsaac64` through embind after WASM init; wait for
  `typeof Module !== 'undefined' && typeof Module.WxIsaac64 !== 'undefined'`.
- Call: `await new Module.WxIsaac64(String(decodeKey))` ->
  `await decryptor.generate(131072)` -> `delete()`.
- `generate()` synchronously invokes `window.wasm_isaac_generate(ptr, size)`;
  read `Module.HEAPU8[ptr:ptr+size]` and reverse it to get the XOR keystream.
