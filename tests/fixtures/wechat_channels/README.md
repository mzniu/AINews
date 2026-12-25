# wechat_channels fixtures

- `wx_encrypted_prefix.bin` — first 131,072 bytes of `wx_encrypted.mp4` from
  Evil0ctal/WeChat-Channels-Video-File-Decryption (sample used with
  `decode_key=2136343393`). Only the first 128KB of a WeChat Channels MP4 is
  XOR-encrypted; decrypting this prefix must yield a valid `ftyp` box at offset 4.
  sha256: `28a9e24ca093ac282fb7d8641d92d14a686bde42f00801f2dd1b4c6cee1e0570`
