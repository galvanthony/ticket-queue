"""
Media generation module: Render 1080x1920 vertical "Tweet-overlay" Reels using MoviePy 2.x + Pillow.

Design defaults (per pivot decisions):
- Purely text-on-screen + looping vertical B-roll + optional Lo-Fi background audio (no TTS).
- High-contrast rounded white card positioned inside Instagram Reels' safe zone (clear of bottom
  captions and right-side icons).
- Cross-platform font lookup (macOS Helvetica Neue / SF, Linux DejaVu / Liberation).
- Automatic procedural dark animated fallback background when B-roll .mp4 files are absent
  (e.g. on fresh GitHub Actions runners).
"""

import argparse
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from loguru import logger
from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:
    from moviepy import (
        AudioFileClip,
        CompositeVideoClip,
        ImageClip,
        VideoClip,
        VideoFileClip,
        vfx,
    )
    from moviepy.audio.fx import AudioLoop, MultiplyVolume
except ImportError:
    VideoFileClip = None
    logger.warning("moviepy not installed. Install with: pip install moviepy")


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_B_ROLL_DIR = REPO_ROOT / "assets" / "b_roll"
DEFAULT_AUDIO_DIR = REPO_ROOT / "assets" / "audio"

WIDTH = 1080
HEIGHT = 1920
FPS = 30


def _hex_to_rgb(hex_color: str, fallback: Tuple[int, int, int] = (220, 38, 38)) -> Tuple[int, int, int]:
    """Convert #RRGGBB hex string to an (R, G, B) tuple."""
    clean = (hex_color or "").lstrip("#")
    if len(clean) != 6:
        return fallback
    try:
        return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))
    except ValueError:
        return fallback


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """Load a clean sans-serif font across macOS and Linux."""
    if bold:
        candidates = [
            ("/System/Library/Fonts/HelveticaNeue.ttc", 1),
            ("/System/Library/Fonts/Avenir Next.ttc", 0),
            ("/System/Library/Fonts/Helvetica.ttc", 1),
            ("/System/Library/Fonts/SFNS.ttf", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
            ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
        ]
    else:
        candidates = [
            ("/System/Library/Fonts/HelveticaNeue.ttc", 0),
            ("/System/Library/Fonts/Avenir Next.ttc", 2),
            ("/System/Library/Fonts/Helvetica.ttc", 0),
            ("/System/Library/Fonts/SFNS.ttf", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
            ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 0),
        ]

    for path, idx in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size, index=idx)
            except Exception:
                try:
                    return ImageFont.truetype(path, size=size)
                except Exception:
                    continue

    logger.warning("No system TrueType font found; falling back to PIL default bitmap font.")
    return ImageFont.load_default()


def _wrap_text_to_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> List[str]:
    """Word-wrap text strictly by rendered pixel width."""
    words = text.split()
    if not words:
        return []

    lines: List[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _line_height(draw: ImageDraw.ImageDraw, font: ImageFont.FreeTypeFont, multiplier: float = 1.28) -> int:
    bbox = draw.textbbox((0, 0), "Ag", font=font)
    return int((bbox[3] - bbox[1]) * multiplier)


def render_tweet_card_rgba(
    content: Dict[str, Any],
    account_config: Dict[str, Any],
    canvas_size: Tuple[int, int] = (WIDTH, HEIGHT),
) -> Image.Image:
    """
    Build a transparent 1080x1920 RGBA layer containing a crisp white rounded
    Tweet-style meme card positioned in the upper-middle Reels safe zone.
    """
    cw, ch = canvas_size
    overlay = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    measure = ImageDraw.Draw(overlay)

    accent_rgb = _hex_to_rgb(account_config.get("accent_color", "#DC2626"))
    display_name = account_config.get("display_name", "Ticket Queue Hell")
    handle = account_config.get("handle", "@TicketQueueHell")
    initials = (account_config.get("initials") or handle.lstrip("@")[:2]).upper()
    tier = account_config.get("tier", 3)
    share_cta = account_config.get("share_cta", "Send to a coworker")

    hook = content.get("hook", "").strip()
    punchline = content.get("punchline", "").strip()

    # Card geometry (leaves clean margins and stays clear of IG right-side icons)
    card_w = 920
    pad_x = 56
    pad_y = 52
    inner_w = card_w - (pad_x * 2)

    font_name = _load_font(38, bold=True)
    font_handle = _load_font(30, bold=False)
    font_initials = _load_font(36, bold=True)
    font_hook = _load_font(46, bold=True)
    font_punch = _load_font(41, bold=False)
    font_footer = _load_font(27, bold=False)
    font_badge = _load_font(23, bold=True)

    hook_lines = _wrap_text_to_width(measure, hook, font_hook, inner_w)
    punch_lines = _wrap_text_to_width(measure, punchline, font_punch, inner_w - 28)

    lh_hook = _line_height(measure, font_hook, 1.32)
    lh_punch = _line_height(measure, font_punch, 1.32)

    avatar_size = 96
    header_h = avatar_size + 36
    hook_h = max(1, len(hook_lines)) * lh_hook
    gap_after_hook = 34
    punch_h = max(1, len(punch_lines)) * lh_punch
    gap_before_footer = 42
    footer_h = 56

    card_h = pad_y + header_h + hook_h + gap_after_hook + punch_h + gap_before_footer + footer_h + pad_y

    # Center horizontally; anchor slightly above vertical center for IG Reels safe zone
    card_x = (cw - card_w) // 2
    card_y = max(210, int((ch - card_h) * 0.40))
    radius = 40

    # Soft drop shadow
    shadow_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow_layer)
    shadow_draw.rounded_rectangle(
        [card_x + 4, card_y + 18, card_x + card_w + 4, card_y + card_h + 18],
        radius=radius,
        fill=(0, 0, 0, 145),
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=24))
    overlay = Image.alpha_composite(overlay, shadow_layer)

    # White rounded card surface
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle(
        [card_x, card_y, card_x + card_w, card_y + card_h],
        radius=radius,
        fill=(255, 255, 255, 250),
        outline=(226, 232, 240, 255),
        width=2,
    )

    # Subtle top accent bar clipped cleanly inside card padding
    bar_margin = 56
    draw.rounded_rectangle(
        [card_x + bar_margin, card_y, card_x + card_w - bar_margin, card_y + 8],
        radius=4,
        fill=(*accent_rgb, 255),
    )

    cursor_x = card_x + pad_x
    cursor_y = card_y + pad_y

    # Avatar circle
    draw.ellipse(
        [cursor_x, cursor_y, cursor_x + avatar_size, cursor_y + avatar_size],
        fill=(*accent_rgb, 255),
    )
    ib = draw.textbbox((0, 0), initials, font=font_initials)
    iw, ih = ib[2] - ib[0], ib[3] - ib[1]
    draw.text(
        (cursor_x + (avatar_size - iw) // 2, cursor_y + (avatar_size - ih) // 2 - ib[1]),
        initials,
        fill=(255, 255, 255, 255),
        font=font_initials,
    )

    # Display name + verified dot + handle
    text_x = cursor_x + avatar_size + 26
    name_y = cursor_y + 8
    draw.text((text_x, name_y), display_name, fill=(15, 23, 42, 255), font=font_name)
    nb = draw.textbbox((text_x, name_y), display_name, font=font_name)

    badge_cx = nb[2] + 24
    badge_cy = (nb[1] + nb[3]) // 2
    badge_r = 14
    draw.ellipse(
        [badge_cx - badge_r, badge_cy - badge_r, badge_cx + badge_r, badge_cy + badge_r],
        fill=(*accent_rgb, 255),
    )
    draw.line(
        [
            (badge_cx - 6, badge_cy + 1),
            (badge_cx - 1, badge_cy + 6),
            (badge_cx + 7, badge_cy - 5),
        ],
        fill=(255, 255, 255, 255),
        width=3,
    )

    draw.text((text_x, name_y + 46), handle, fill=(100, 116, 139, 255), font=font_handle)

    # Hook (setup)
    cursor_y += header_h
    for line in hook_lines:
        draw.text((cursor_x, cursor_y), line, fill=(15, 23, 42, 255), font=font_hook)
        cursor_y += lh_hook

    # Punchline with subtle vertical accent bar
    cursor_y += gap_after_hook
    punch_top = cursor_y + 6
    punch_bottom = cursor_y + punch_h - 6
    draw.rounded_rectangle(
        [cursor_x, punch_top, cursor_x + 7, punch_bottom],
        radius=3,
        fill=(*accent_rgb, 220),
    )
    for line in punch_lines:
        draw.text((cursor_x + 26, cursor_y), line, fill=(51, 65, 85, 255), font=font_punch)
        cursor_y += lh_punch

    # Footer divider + CTA + subtle tier pill
    cursor_y += gap_before_footer
    draw.line(
        [(cursor_x, cursor_y), (card_x + card_w - pad_x, cursor_y)],
        fill=(226, 232, 240, 255),
        width=2,
    )
    footer_y = cursor_y + 20
    draw.text((cursor_x, footer_y), share_cta, fill=(100, 116, 139, 255), font=font_footer)

    tier_label = f"TIER {tier}"
    tb = draw.textbbox((0, 0), tier_label, font=font_badge)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    pill_w = tw + 28
    pill_h = 38
    pill_x = card_x + card_w - pad_x - pill_w
    pill_y = footer_y - 3
    pill_bg = tuple(int(c * 0.12 + 255 * 0.88) for c in accent_rgb)
    draw.rounded_rectangle(
        [pill_x, pill_y, pill_x + pill_w, pill_y + pill_h],
        radius=19,
        fill=(*pill_bg, 255),
    )
    draw.text(
        (pill_x + 14, pill_y + (pill_h - th) // 2 - tb[1]),
        tier_label,
        fill=(*accent_rgb, 255),
        font=font_badge,
    )

    # Save card preview optionally handled by caller
    return overlay


def _make_procedural_background(
    accent_hex: str,
    duration: float,
    tag: str = "tired_desk",
) -> VideoClip:
    """Create a smooth animated vertical gradient background when no B-roll MP4 is available."""
    accent = np.array(_hex_to_rgb(accent_hex), dtype=np.float32)
    base_dark = np.array([10.0, 13.0, 22.0], dtype=np.float32)
    yy = np.linspace(0.0, 1.0, HEIGHT, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, WIDTH, dtype=np.float32)[None, :]

    # Precompute subtle grid mask for tech/office vibe
    grid = ((np.arange(HEIGHT)[:, None] % 90 == 0) | (np.arange(WIDTH)[None, :] % 90 == 0)).astype(np.float32)
    grid_strength = 0.045 if tag == "server_room" else 0.03

    def make_frame(t: float) -> np.ndarray:
        phase = (t / max(duration, 1.0)) * 2.0 * np.pi
        cx = 0.5 + 0.18 * np.sin(phase)
        cy = 0.45 + 0.14 * np.cos(phase)
        dist = np.sqrt((xx - cx) ** 2 + ((yy - cy) * 1.4) ** 2)
        glow = np.clip(1.0 - dist * 1.25, 0.0, 1.0) ** 2.2
        rgb = base_dark[None, None, :] + (glow[:, :, None] * 0.42 + grid[:, :, None] * grid_strength) * accent[None, None, :]
        # Subtle vertical vignette
        vignette = 0.72 + 0.28 * np.sin(np.pi * yy)
        rgb = np.clip(rgb * vignette[:, :, None], 0, 255).astype(np.uint8)
        return rgb

    return VideoClip(make_frame, duration=duration).with_fps(FPS)


def _prepare_b_roll_clip(
    bg_video_tag: str,
    accent_color: str,
    duration: float,
    b_roll_dir: Path = DEFAULT_B_ROLL_DIR,
):
    """Load and loop a vertical B-roll clip cropped to 1080x1920, or use procedural fallback."""
    clip_path = b_roll_dir / f"{bg_video_tag}.mp4"
    if not clip_path.exists():
        logger.warning(f"B-roll clip not found: {clip_path}. Using procedural animated background.")
        return _make_procedural_background(accent_color, duration, tag=bg_video_tag), None

    logger.info(f"Loading looping B-roll: {clip_path}")
    src = VideoFileClip(str(clip_path)).without_audio()
    # Cover-scale to fill 1080x1920 without distortion
    scale = max(WIDTH / src.w, HEIGHT / src.h)
    resized = src.with_effects([vfx.Resize(scale)])
    x_center = resized.w / 2
    y_center = resized.h / 2
    cropped = resized.cropped(
        x_center=x_center,
        y_center=y_center,
        width=WIDTH,
        height=HEIGHT,
    )
    looped = cropped.with_effects([vfx.Loop(duration=duration)])
    return looped, src


def _find_lofi_audio(audio_dir: Path = DEFAULT_AUDIO_DIR) -> Optional[Path]:
    """Return lofi_bg.mp3 or the first available audio track in assets/audio/."""
    if not audio_dir.exists():
        return None
    preferred = audio_dir / "lofi_bg.mp3"
    if preferred.exists():
        return preferred
    for ext in ("*.mp3", "*.wav", "*.m4a"):
        matches = sorted(audio_dir.glob(ext))
        if matches:
            return matches[0]
    return None


def _build_silent_audio(output_path: Path, duration: float) -> Path:
    """Generate a clean silent AAC/MP3 track so Instagram Reels always has an audio stream."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-f", "lavfi",
        "-i", "anullsrc=r=44100:cl=stereo",
        "-t", f"{duration:.2f}",
        "-c:a", "aac",
        "-b:a", "128k",
        str(output_path),
        "-y",
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return output_path


def generate_placeholder_b_roll(output_dir: Path = DEFAULT_B_ROLL_DIR, duration: float = 4.0) -> List[Path]:
    """Generate 3 lightweight animated looping vertical B-roll clips for local testing."""
    output_dir.mkdir(parents=True, exist_ok=True)
    specs = [
        ("server_room", "#38BDF8"),   # cool cyan server-room glow
        ("office_chaos", "#F59E0B"),  # warm amber busy-office pulse
        ("tired_desk", "#EF4444"),    # late-night red monitor alert mood
    ]
    created: List[Path] = []
    for tag, color in specs:
        out_path = output_dir / f"{tag}.mp4"
        logger.info(f"Generating placeholder B-roll clip: {out_path}")
        clip = _make_procedural_background(color, duration=duration, tag=tag)
        try:
            clip.write_videofile(
                str(out_path),
                fps=FPS,
                codec="libx264",
                audio=False,
                preset="ultrafast",
                ffmpeg_params=["-pix_fmt", "yuv420p"],
                logger=None,
            )
            created.append(out_path)
        finally:
            clip.close()
    return created


def render_tweet_reel(
    content: Dict[str, Any],
    account_config: Dict[str, Any],
    output_dir: Path,
    duration: float = 8.0,
    b_roll_dir: Path = DEFAULT_B_ROLL_DIR,
    audio_dir: Path = DEFAULT_AUDIO_DIR,
) -> Path:
    """
    Render a 1080x1920 vertical Instagram Reel (.mp4) with looping B-roll,
    a subtle dark scrim, a high-contrast white Tweet-style meme card, and
    optional Lo-Fi background audio (silent AAC fallback if absent).
    """
    if VideoFileClip is None:
        raise RuntimeError("moviepy is required to render Reels. Install with: pip install moviepy")

    account_id = account_config["account_id"]
    bg_tag = content.get("bg_video_tag") or account_config.get("default_b_roll", "tired_desk")
    accent_color = account_config.get("accent_color", "#DC2626")

    video_dir = output_dir / "video"
    video_dir.mkdir(parents=True, exist_ok=True)
    output_path = video_dir / f"{account_id}_reel.mp4"
    preview_path = video_dir / f"{account_id}_preview.png"

    bg_clip = None
    src_b_roll = None
    scrim_clip = None
    card_clip = None
    audio_clip = None
    raw_audio_clip = None
    composed = None
    temp_silent: Optional[Path] = None

    try:
        # 1. Looping vertical background
        bg_clip, src_b_roll = _prepare_b_roll_clip(bg_tag, accent_color, duration, b_roll_dir)

        # 2. Dark translucent scrim for contrast
        scrim_arr = np.zeros((HEIGHT, WIDTH, 4), dtype=np.uint8)
        scrim_arr[:, :, 3] = 95
        scrim_clip = ImageClip(scrim_arr).with_duration(duration)

        # 3. Tweet-style rounded card overlay (with subtle fade-in)
        card_rgba = render_tweet_card_rgba(content, account_config, canvas_size=(WIDTH, HEIGHT))
        card_clip = (
            ImageClip(np.array(card_rgba))
            .with_duration(duration)
            .with_effects([vfx.CrossFadeIn(0.35)])
        )

        # 4. Audio: optional Lo-Fi background music, else silent AAC stream
        lofi_path = _find_lofi_audio(audio_dir)
        if lofi_path is not None:
            logger.info(f"Scoring Reel with Lo-Fi track: {lofi_path}")
            raw_audio_clip = AudioFileClip(str(lofi_path))
            audio_clip = raw_audio_clip.with_effects(
                [AudioLoop(duration=duration), MultiplyVolume(0.28)]
            )
        else:
            temp_silent = output_dir / "audio" / f"{account_id}_silent.m4a"
            _build_silent_audio(temp_silent, duration)
            raw_audio_clip = AudioFileClip(str(temp_silent))
            audio_clip = raw_audio_clip.subclipped(0, duration)

        # 5. Composite and export Instagram-Reels-ready H.264 + AAC MP4
        composed = CompositeVideoClip([bg_clip, scrim_clip, card_clip], size=(WIDTH, HEIGHT))
        composed = composed.with_duration(duration).with_audio(audio_clip)

        # Save a crisp PNG preview frame for quick visual QA
        composed.save_frame(str(preview_path), t=min(1.0, duration / 2))
        logger.info(f"Saved preview frame: {preview_path}")

        logger.info(f"Rendering 1080x1920 Reel to {output_path} ({duration:.1f}s @ {FPS}fps)...")
        composed.write_videofile(
            str(output_path),
            fps=FPS,
            codec="libx264",
            audio_codec="aac",
            audio_bitrate="128k",
            preset="medium",
            ffmpeg_params=["-pix_fmt", "yuv420p", "-movflags", "+faststart"],
            logger=None,
        )
        logger.info(f"Reel rendered successfully: {output_path}")
        return output_path
    finally:
        for clip in (composed, audio_clip, raw_audio_clip, card_clip, scrim_clip, bg_clip, src_b_roll):
            if clip is not None:
                try:
                    clip.close()
                except Exception:
                    pass


def _cli() -> None:
    parser = argparse.ArgumentParser(description="Render Tweet-overlay vertical Reels.")
    parser.add_argument(
        "--generate-placeholders",
        action="store_true",
        help="Generate 3 animated looping vertical B-roll placeholder clips in assets/b_roll/.",
    )
    parser.add_argument(
        "--account",
        default="tier3_it",
        help="Account ID from config/accounts.json to render a test Reel for.",
    )
    parser.add_argument("--duration", type=float, default=8.0, help="Reel duration in seconds.")
    parser.add_argument("--output-dir", default="./output", help="Output directory.")
    args = parser.parse_args()

    if args.generate_placeholders:
        paths = generate_placeholder_b_roll()
        for p in paths:
            print(f"Created {p}")
        return

    sys.path.insert(0, str(REPO_ROOT))
    from config.account_loader import get_account_config
    from data_fetcher import fetch_network_pain_points
    from llm_formatter import generate_post_content

    account_cfg = get_account_config(args.account)
    data = fetch_network_pain_points(account_cfg, offline=True)
    content = generate_post_content(data, account_cfg, backend="mock")
    out = render_tweet_reel(content, account_cfg, Path(args.output_dir), duration=args.duration)
    print(f"Rendered sample Reel: {out}")


if __name__ == "__main__":
    _cli()
