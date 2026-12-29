"""
Data fetching module for the Higher Ed & IT Vertical Meme Network.

Sources ("Media Diet"):
1. Strategic Reports (Top-Down Trends): EDUCAUSE Top 10 (2026) & Gartner Higher Ed (2026)
   loaded from config/accounts.json.
2. Daily Trenches (Bottom-Up Complaints):
   - Reddit subreddits (PRAW when credentials exist, otherwise public .json endpoint)
   - Industry News RSS (Inside Higher Ed, Chronicle of Higher Education)
   - Vendor Status Pages (Statuspage JSON API for Canvas/Instructure, Zoom, Atlassian)
3. Curated offline fallback items per account so local renders never stall when offline.
"""

import os
import random
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests
from loguru import logger

try:
    import feedparser
except ImportError:
    feedparser = None
    logger.warning("feedparser not installed. RSS feeds will be skipped.")

try:
    import praw
except ImportError:
    praw = None
    logger.warning("praw not installed. Falling back to public Reddit JSON endpoint.")


USER_AGENT = "HigherEdITMemeNetwork/1.0 (automated research aggregator)"

CURATED_FALLBACKS: Dict[str, List[Dict[str, str]]] = {
    "tier1_edtech": [
        {
            "source": "curated_fallback",
            "title": "Faculty member emails IT at 11:48 PM asking why the gradebook weighted column adds up to 147%",
            "detail": "Also mentions they deleted the syllabus quiz in week 2 and expects Canvas to remember the old rubric.",
        },
        {
            "source": "curated_fallback",
            "title": "Vendor demo promises 'zero-friction LTI 1.3 integration'",
            "detail": "Cut to week 3: three SSO redirects, a blank iframe, and a PDF guide from 2019.",
        },
        {
            "source": "curated_fallback",
            "title": "Provost announces an 'AI Innovation Sandbox' with no budget, no pilot faculty, and a keynote slide deck",
            "detail": "Instructional design team silently opens a shared spreadsheet.",
        },
        {
            "source": "curated_fallback",
            "title": "Accessibility team requires all course PDFs to be OCR-tagged instead of crooked 1998 photocopies",
            "detail": "Faculty responds by uploading a PNG screenshot of the PDF.",
        },
        {
            "source": "curated_fallback",
            "title": "Instructor publishes the quiz, unpublishes the module, and sets the unlock date to 2029",
            "detail": "Then asks why zero students attempted the midterm.",
        },
        {
            "source": "curated_fallback",
            "title": "Department spends $85k on a student engagement analytics tool",
            "detail": "Total faculty logins all semester: 4 (three were instructional designers testing SSO).",
        },
        {
            "source": "curated_fallback",
            "title": "Faculty asks to copy their 2016 course shell untouched",
            "detail": "Contains 19 dead Flash embeds, broken YouTube links, and a syllabus mentioning Skype.",
        },
        {
            "source": "curated_fallback",
            "title": "LMS maintenance window scheduled at 3:00 AM Sunday",
            "detail": "Three urgent tickets arrive at 3:04 AM from someone grading in another time zone.",
        },
    ],
    "tier2_highered": [
        {
            "source": "curated_fallback",
            "title": "Someone hit Reply All to a campus-wide parking alert asking to be removed from the mailing list",
            "detail": "47 more people hit Reply All to tell everyone to stop hitting Reply All.",
        },
        {
            "source": "curated_fallback",
            "title": "Calendar invite: 'Pre-Meeting to Align on Agenda for Friday's Governance Committee Meeting'",
            "detail": "Duration: 60 minutes. Action items: schedule a follow-up.",
        },
        {
            "source": "curated_fallback",
            "title": "University spent $400k on an executive retention dashboard",
            "detail": "Leadership still makes decisions based on one anecdote from a donor dinner.",
        },
        {
            "source": "curated_fallback",
            "title": "Mandatory policy rollout emailed at 4:58 PM on Friday",
            "detail": "Effective Monday 8:00 AM. Office closed until Tuesday.",
        },
        {
            "source": "curated_fallback",
            "title": "Fiscal year-end budget memo: 'Spend every remaining dollar by Thursday or lose it'",
            "detail": "Followed by surprise that every department ordered ergonomic chairs.",
        },
        {
            "source": "curated_fallback",
            "title": "HR sends a 14-paragraph email about preventing campus burnout",
            "detail": "Immediately followed by three mandatory compliance trainings due Friday.",
        },
        {
            "source": "curated_fallback",
            "title": "Data governance committee spends 4 hours debating 'enrolled' vs 'active'",
            "detail": "Outcome: form a subcommittee to define 'student.'",
        },
        {
            "source": "curated_fallback",
            "title": "Spent 45 minutes writing a bulleted email with 3 clear questions",
            "detail": "Reply 6 hours later: 'Sounds good!'",
        },
    ],
    "tier3_it": [
        {
            "source": "curated_fallback",
            "title": "User swears they restarted their laptop three times before submitting the ticket",
            "detail": "Task Manager uptime: 47 days, 14 hours, 22 minutes.",
        },
        {
            "source": "curated_fallback",
            "title": "Ticket marked CRITICAL / P1 / SYSTEM DOWN",
            "detail": "Resolution notes: plugged wireless mouse USB receiver back in.",
        },
        {
            "source": "curated_fallback",
            "title": "Company rolls out mandatory hardware MFA to eliminate weak passwords",
            "detail": "Spotted a Post-it note taped to the monitor in Accounting with the PIN.",
        },
        {
            "source": "curated_fallback",
            "title": "Core payroll runs on a 2004 Windows server under a desk in Facilities",
            "detail": "Laminated sign: 'DO NOT UNPLUG — NOBODY KNOWS THE PASSWORD.'",
        },
        {
            "source": "curated_fallback",
            "title": "New hire onboarding ticket submitted at 8:55 AM for a 9:00 AM start",
            "detail": "Needs laptop, 4 SaaS licenses, VPN, and badge access with zero approvals.",
        },
        {
            "source": "curated_fallback",
            "title": "User closes the exact error popup before calling helpdesk",
            "detail": "Says 'it looked unimportant' while asking why the app won't open.",
        },
        {
            "source": "curated_fallback",
            "title": "Developer pushes 'one tiny DNS change' at 4:47 PM Friday before holiday change freeze",
            "detail": "Immediately logs off for the weekend.",
        },
        {
            "source": "curated_fallback",
            "title": "Legacy sysadmin documentation left behind in 2018",
            "detail": "A single file named README_FINAL_v2.txt that says 'ask Dave.'",
        },
    ],
}


def fetch_subreddit_posts(subreddits: List[str], limit_per_sub: int = 5) -> List[Dict[str, str]]:
    """Fetch top/hot posts from subreddits using PRAW or public JSON."""
    if not subreddits:
        return []

    items: List[Dict[str, str]] = []
    client_id = os.getenv("REDDIT_CLIENT_ID")
    client_secret = os.getenv("REDDIT_CLIENT_SECRET")

    if praw and client_id and client_secret:
        try:
            reddit = praw.Reddit(
                client_id=client_id,
                client_secret=client_secret,
                user_agent=os.getenv("REDDIT_USER_AGENT", USER_AGENT),
            )
            for sub in subreddits:
                logger.info(f"Fetching Reddit r/{sub} via PRAW...")
                for post in reddit.subreddit(sub).hot(limit=limit_per_sub):
                    if post.stickied:
                        continue
                    items.append(
                        {
                            "source": f"r/{sub}",
                            "title": post.title.strip(),
                            "detail": (post.selftext or "")[:280].strip(),
                        }
                    )
            if items:
                return items
        except Exception as exc:
            logger.warning(f"PRAW fetch failed, falling back to public JSON: {exc}")

    headers = {"User-Agent": USER_AGENT}
    for sub in subreddits:
        try:
            logger.info(f"Fetching Reddit r/{sub} via public JSON...")
            resp = requests.get(
                f"https://www.reddit.com/r/{sub}/hot.json",
                params={"limit": limit_per_sub},
                headers=headers,
                timeout=10,
            )
            if resp.status_code != 200:
                logger.warning(f"r/{sub} returned HTTP {resp.status_code}")
                continue
            children = resp.json().get("data", {}).get("children", [])
            for child in children:
                data = child.get("data", {})
                if data.get("stickied"):
                    continue
                title = (data.get("title") or "").strip()
                if title:
                    items.append(
                        {
                            "source": f"r/{sub}",
                            "title": title,
                            "detail": (data.get("selftext") or "")[:280].strip(),
                        }
                    )
        except Exception as exc:
            logger.warning(f"Public Reddit JSON fetch failed for r/{sub}: {exc}")

    return items


def fetch_rss_items(feed_urls: List[str], limit_per_feed: int = 4) -> List[Dict[str, str]]:
    """Fetch recent headlines from RSS feeds."""
    if not feed_urls or feedparser is None:
        return []

    items: List[Dict[str, str]] = []
    for url in feed_urls:
        try:
            logger.info(f"Fetching RSS feed: {url}")
            parsed = feedparser.parse(url)
            source_title = (parsed.feed.get("title") or url).strip()
            for entry in parsed.entries[:limit_per_feed]:
                title = (entry.get("title") or "").strip()
                summary = (entry.get("summary") or "")[:240].strip()
                if title:
                    items.append(
                        {
                            "source": source_title,
                            "title": title,
                            "detail": summary,
                        }
                    )
        except Exception as exc:
            logger.warning(f"RSS fetch failed for {url}: {exc}")

    return items


def fetch_status_incidents(status_pages: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Check Atlassian Statuspage JSON endpoints for active incidents or degradations."""
    if not status_pages:
        return []

    incidents: List[Dict[str, str]] = []
    for page in status_pages:
        name = page.get("name", "Vendor")
        url = page.get("url")
        if not url:
            continue
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=8)
            if resp.status_code != 200:
                continue
            payload = resp.json()
            indicator = payload.get("status", {}).get("indicator", "none")
            description = payload.get("status", {}).get("description", "")
            active = payload.get("incidents", [])
            if indicator != "none" or active:
                incident_title = active[0].get("name", description) if active else description
                incidents.append(
                    {
                        "source": f"status:{name}",
                        "title": f"{name} outage/incident: {incident_title}",
                        "detail": f"Status indicator: {indicator}. {description}".strip(),
                    }
                )
        except Exception as exc:
            logger.warning(f"Status check failed for {name}: {exc}")

    return incidents


def fetch_network_pain_points(
    account_config: Dict[str, Any],
    offline: bool = False,
) -> Dict[str, Any]:
    """
    Aggregate daily pain points + strategic report context for one account.

    Returns a dictionary ready for src/llm_formatter.py.
    """
    account_id = account_config["account_id"]
    strategic_context = account_config.get("_strategic_context", {})

    reddit_items: List[Dict[str, str]] = []
    rss_items: List[Dict[str, str]] = []
    status_items: List[Dict[str, str]] = []

    if not offline:
        status_items = fetch_status_incidents(account_config.get("status_pages", []))
        reddit_items = fetch_subreddit_posts(account_config.get("subreddits", []))
        rss_items = fetch_rss_items(account_config.get("rss_feeds", []))

    used_fallback = False
    if not (reddit_items or rss_items or status_items):
        used_fallback = True
        candidates = CURATED_FALLBACKS.get(account_id, CURATED_FALLBACKS["tier3_it"])
        reddit_items = [random.choice(candidates)]
        logger.info(f"Using curated offline pain point for {account_id}")

    return {
        "account_id": account_id,
        "handle": account_config.get("handle", ""),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "used_fallback": used_fallback,
        "sources": {
            "status_incidents": status_items,
            "reddit": reddit_items,
            "rss": rss_items,
        },
        "strategic_context": strategic_context,
    }


def select_featured_pain_point(data: Dict[str, Any]) -> Dict[str, str]:
    """Prioritize active outages, then Reddit complaints, then RSS headlines."""
    sources = data.get("sources", {})
    for key in ("status_incidents", "reddit", "rss"):
        bucket = sources.get(key) or []
        if bucket:
            return bucket[0] if key == "status_incidents" else random.choice(bucket)
    return {
        "source": "curated_fallback",
        "title": "IT ticket marked urgent: keyboard stopped working after coffee spill",
        "detail": "",
    }


# Legacy alias kept so older scripts fail loudly with clear migration note if invoked
def fetch_usl_data() -> Dict[str, Any]:
    """Deprecated legacy entry point from UnfranchisedFC."""
    logger.warning("fetch_usl_data() is deprecated; returning tier3_it fallback data.")
    return {
        "account_id": "tier3_it",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "used_fallback": True,
        "sources": {"status_incidents": [], "reddit": CURATED_FALLBACKS["tier3_it"][:1], "rss": []},
        "strategic_context": {},
    }
