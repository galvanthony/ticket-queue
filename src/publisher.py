"""
Meta Graph API publisher for the Higher Ed & IT Vertical Meme Network.

Uses standalone long-lived tokens per account configured via `env_prefix` in
config/accounts.json:
- tier1_edtech   -> IG_TIER1_TOKEN,  IG_TIER1_ACCOUNT_ID
- tier2_highered -> IG_TIER2A_TOKEN, IG_TIER2A_ACCOUNT_ID
- tier3_it       -> IG_TIER3_TOKEN,  IG_TIER3_ACCOUNT_ID

Meta Graph API Reels publishing requires a publicly reachable HTTPS `video_url`
(for example S3, Cloudflare R2, or GitHub Releases). When `DRY_RUN=true`, tokens
are unset, or `PUBLIC_VIDEO_BASE_URL` is missing, publishing is cleanly skipped
and logged without failing video rendering.
"""

import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from loguru import logger


GRAPH_API_VERSION = os.getenv("META_GRAPH_API_VERSION", "v21.0")
GRAPH_BASE_URL = f"https://graph.facebook.com/{GRAPH_API_VERSION}"


def resolve_account_credentials(account_config: Dict[str, Any]) -> Dict[str, str]:
    """Read account-specific Meta Graph API credentials from environment variables."""
    env_prefix = account_config["env_prefix"]
    token_var = f"{env_prefix}_TOKEN"
    account_id_var = f"{env_prefix}_ACCOUNT_ID"
    return {
        "env_prefix": env_prefix,
        "token_var": token_var,
        "account_id_var": account_id_var,
        "access_token": os.getenv(token_var, "").strip(),
        "ig_account_id": os.getenv(account_id_var, "").strip(),
    }


def _wait_for_container(
    creation_id: str,
    access_token: str,
    timeout_seconds: int = 120,
    poll_interval: int = 5,
) -> bool:
    """Poll Meta Graph API until the Reels media container reaches FINISHED."""
    deadline = time.time() + timeout_seconds
    url = f"{GRAPH_BASE_URL}/{creation_id}"
    while time.time() < deadline:
        resp = requests.get(
            url,
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=15,
        )
        resp.raise_for_status()
        payload = resp.json()
        status_code = payload.get("status_code")
        logger.info(f"Container {creation_id} status: {status_code}")
        if status_code == "FINISHED":
            return True
        if status_code in ("ERROR", "EXPIRED"):
            logger.error(f"Container failed: {payload}")
            return False
        time.sleep(poll_interval)
    logger.error(f"Timed out waiting for container {creation_id}")
    return False


def publish_reel(
    video_path: Path,
    caption: str,
    account_config: Dict[str, Any],
    video_url: Optional[str] = None,
    collaborators: Optional[List[str]] = None,
    dry_run: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Publish a rendered Reel to Instagram via the official Meta Graph API.

    Returns a structured status dictionary (`published`, `skipped`, or `failed`).
    """
    handle = account_config.get("handle", account_config.get("account_id"))
    if dry_run is None:
        dry_run = os.getenv("DRY_RUN", "true").lower() in ("1", "true", "yes")

    if not Path(video_path).exists():
        return {"status": "failed", "reason": f"Video file not found: {video_path}"}

    if dry_run:
        logger.info(f"[DRY RUN] Would publish {video_path} to {handle}")
        return {"status": "skipped", "reason": "dry_run", "handle": handle}

    creds = resolve_account_credentials(account_config)
    if not creds["access_token"] or not creds["ig_account_id"]:
        logger.warning(
            f"Skipping publish for {handle}: missing {creds['token_var']} or {creds['account_id_var']}"
        )
        return {
            "status": "skipped",
            "reason": f"missing_credentials ({creds['token_var']}, {creds['account_id_var']})",
            "handle": handle,
        }

    resolved_url = video_url
    if not resolved_url:
        base_url = os.getenv("PUBLIC_VIDEO_BASE_URL", "").rstrip("/")
        if base_url:
            resolved_url = f"{base_url}/{Path(video_path).name}"

    if not resolved_url:
        logger.warning(
            f"Skipping publish for {handle}: Meta Graph API requires a public HTTPS video_url "
            "(set PUBLIC_VIDEO_BASE_URL or pass video_url)."
        )
        return {"status": "skipped", "reason": "missing_public_video_url", "handle": handle}

    try:
        create_payload: Dict[str, Any] = {
            "media_type": "REELS",
            "video_url": resolved_url,
            "caption": caption,
            "share_to_feed": "true",
            "access_token": creds["access_token"],
        }
        if collaborators:
            # Strip leading '@' per Meta Graph API convention (up to 3 usernames)
            create_payload["collaborators"] = [c.lstrip("@") for c in collaborators[:3]]

        logger.info(f"Creating Reels container for {handle} from {resolved_url}...")
        create_resp = requests.post(
            f"{GRAPH_BASE_URL}/{creds['ig_account_id']}/media",
            data=create_payload,
            timeout=30,
        )
        if create_resp.status_code != 200:
            logger.error(f"Container creation failed ({create_resp.status_code}): {create_resp.text}")
            return {"status": "failed", "reason": create_resp.text, "handle": handle}

        creation_id = create_resp.json()["id"]
        if not _wait_for_container(creation_id, creds["access_token"]):
            return {"status": "failed", "reason": "container_processing_failed", "handle": handle}

        logger.info(f"Publishing container {creation_id} to {handle}...")
        publish_resp = requests.post(
            f"{GRAPH_BASE_URL}/{creds['ig_account_id']}/media_publish",
            data={"creation_id": creation_id, "access_token": creds["access_token"]},
            timeout=30,
        )
        if publish_resp.status_code != 200:
            logger.error(f"Media publish failed ({publish_resp.status_code}): {publish_resp.text}")
            return {"status": "failed", "reason": publish_resp.text, "handle": handle}

        media_id = publish_resp.json().get("id")
        logger.info(f"Published Reel to {handle}! Media ID: {media_id}")
        return {"status": "published", "media_id": media_id, "handle": handle}
    except Exception as exc:
        logger.error(f"Meta Graph API publish failed for {handle}: {exc}")
        return {"status": "failed", "reason": str(exc), "handle": handle}
