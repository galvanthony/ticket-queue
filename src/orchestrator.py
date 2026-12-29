#!/usr/bin/env python3
"""
Unified orchestration pipeline for the Higher Ed & IT Vertical Meme Network.

Driven entirely by config/accounts.json so a single repo powers every tier:
  python src/orchestrator.py --account tier3_it --backend mock --offline --dry-run
  python src/orchestrator.py --account tier1_edtech --backend together
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv
from loguru import logger

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from config.account_loader import get_account_config, list_account_ids
from data_fetcher import fetch_network_pain_points
from llm_formatter import generate_post_content, record_meme_history
from media_generator import render_tweet_reel
from publisher import publish_reel


def save_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


def run_for_account(
    account_id: str,
    backend: str = None,
    offline: bool = False,
    dry_run: bool = None,
    duration: float = None,
    output_dir: Path = None,
    video_url: str = None,
    publish_only: bool = False,
    render_only: bool = False,
) -> Dict[str, Any]:
    """Execute fetch -> format -> render -> publish for a single configured account."""
    account_config = get_account_config(account_id)
    defaults = account_config.get("_defaults", {})
    out_dir = output_dir or Path(os.getenv("OUTPUT_DIR", "./output"))
    reel_duration = duration if duration is not None else float(defaults.get("duration_seconds", 8.0))
    is_dry = dry_run if dry_run is not None else os.getenv("DRY_RUN", "true").lower() in ("1", "true", "yes")
    selected_backend = backend or os.getenv("LLM_BACKEND") or "auto"

    run_meta_dir = out_dir / "runs" / account_id
    video_path = out_dir / "video" / f"{account_id}_reel.mp4"

    if publish_only:
        meme_file = run_meta_dir / "meme_content.json"
        if not meme_file.exists():
            raise FileNotFoundError(f"Missing meme_content.json for --publish-only: {meme_file}")
        with open(meme_file, "r", encoding="utf-8") as f:
            content = json.load(f)
    else:
        logger.info(
            f"Starting pipeline for {account_id} ({account_config['handle']}, Tier {account_config['tier']})"
        )

        # Stage 1: Fetch pain points + 2026 strategic context
        raw_data = fetch_network_pain_points(account_config, offline=offline)
        save_json(run_meta_dir / "raw_data.json", raw_data)

        # Stage 2: Format into strict meme JSON (only mark queue/history used on live non-dry runs)
        content = generate_post_content(
            raw_data,
            account_config,
            backend=selected_backend,
            mark_queue_used=not is_dry,
        )
        if not is_dry:
            record_meme_history(account_id, content)
        save_json(run_meta_dir / "meme_content.json", content)
        logger.info(f"Hook: {content['hook']}")
        logger.info(f"Punchline: {content['punchline']}")

        # Stage 3: Render 1080x1920 Tweet-overlay Reel
        video_path = render_tweet_reel(
            content=content,
            account_config=account_config,
            output_dir=out_dir,
            duration=reel_duration,
        )

    # Stage 4: Publish via Meta Graph API (cleanly skipped on render-only / dry run / missing secrets)
    if render_only:
        publish_result = {"status": "skipped", "reason": "render_only", "handle": account_config["handle"]}
    else:
        publish_result = publish_reel(
            video_path=video_path,
            caption=content["instagram_caption"],
            account_config=account_config,
            video_url=video_url,
            dry_run=dry_run,
        )

    summary = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "account_id": account_id,
        "handle": account_config["handle"],
        "tier": account_config["tier"],
        "backend": selected_backend,
        "video_path": str(video_path),
        "bg_video_tag": content["bg_video_tag"],
        "slack_shareability_score": content["slack_shareability_score"],
        "publish": publish_result,
    }
    save_json(run_meta_dir / "summary.json", summary)
    logger.info(f"Finished {account_config['handle']} -> {video_path} (publish={publish_result['status']})")
    return summary


def main() -> None:
    load_dotenv(REPO_ROOT / ".env")

    parser = argparse.ArgumentParser(description="Run the Vertical Meme Network pipeline.")
    parser.add_argument(
        "--account",
        default=os.getenv("ACCOUNT_ID", "tier3_it"),
        help=f"Account ID to run ({', '.join(list_account_ids())}, or 'all').",
    )
    parser.add_argument(
        "--backend",
        choices=["auto", "queue", "gemini", "openrouter", "together", "opencode", "mock"],
        default=None,
        help="Content backend override (default: auto = queue -> gemini -> openrouter -> together).",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip live Reddit/RSS/status HTTP calls and use curated pain points.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=None,
        help="Render videos without calling Meta Graph API.",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=None,
        help="Override Reel duration in seconds.",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Override output directory (default: ./output).",
    )
    parser.add_argument(
        "--video-url",
        default=None,
        help="Explicit public HTTPS video URL for Meta Graph API publishing.",
    )
    parser.add_argument(
        "--publish-only",
        action="store_true",
        help="Skip fetch/LLM/render and publish existing output/video/<account>_reel.mp4.",
    )
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="Fetch/LLM/render without calling Meta Graph API (respects DRY_RUN for queue state).",
    )
    args = parser.parse_args()

    out_dir = Path(args.output_dir) if args.output_dir else None
    targets = list_account_ids() if args.account == "all" else [args.account]

    for account_id in targets:
        run_for_account(
            account_id=account_id,
            backend=args.backend,
            offline=args.offline,
            dry_run=args.dry_run,
            duration=args.duration,
            output_dir=out_dir,
            video_url=args.video_url,
            publish_only=args.publish_only,
            render_only=args.render_only,
        )


if __name__ == "__main__":
    main()
