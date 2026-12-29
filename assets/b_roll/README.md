# Looping Vertical B-Roll Assets

Place royalty-free, looping vertical (`1080x1920`, H.264 `.mp4`) background clips here matching the `bg_video_tag` returned by `src/llm_formatter.py`:

| Tag | Filename | Vibe |
| --- | --- | --- |
| `server_room` | `server_room.mp4` | Dark server racks, blinking LEDs, fiber patch panels |
| `office_chaos` | `office_chaos.mp4` | Busy office, endless emails, inbox counters, glowing conference rooms |
| `tired_desk` | `tired_desk.mp4` | Late-night desk lamp, glowing monitor, cold coffee mug |

If a matching file is missing (for example on a fresh GitHub Actions runner where `*.mp4` files are gitignored), `src/media_generator.py` automatically falls back to a smooth procedural dark animated background matching the account's `accent_color`.

For local development, you can generate stylized placeholder clips anytime with:

```bash
./venv/bin/python src/media_generator.py --generate-placeholders
```
