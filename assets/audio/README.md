# Optional Lo-Fi Background Audio

Drop royalty-free looping Lo-Fi instrumental tracks (`.mp3` or `.wav`) here to automatically score Reels underneath the text overlay:

- `lofi_bg.mp3` (default track picked up automatically by `src/media_generator.py`)
- Or any `*.mp3` file in this directory (first match is used if `lofi_bg.mp3` is absent)

If no audio file is present, `src/media_generator.py` generates a clean silent AAC stream so Meta Graph API / Instagram Reels always accepts the `.mp4` container.
