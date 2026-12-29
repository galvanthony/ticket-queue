"""
Shared loader for config/accounts.json.
"""

import json
from pathlib import Path
from typing import Dict, Any, List


REPO_ROOT = Path(__file__).resolve().parent.parent
ACCOUNTS_CONFIG_PATH = REPO_ROOT / "config" / "accounts.json"


def load_network_config(config_path: Path = ACCOUNTS_CONFIG_PATH) -> Dict[str, Any]:
    """Load the full network configuration dictionary."""
    if not config_path.exists():
        raise FileNotFoundError(f"Accounts config not found: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def list_account_ids(config_path: Path = ACCOUNTS_CONFIG_PATH) -> List[str]:
    """Return all configured account IDs."""
    return list(load_network_config(config_path).get("accounts", {}).keys())


def get_account_config(account_id: str, config_path: Path = ACCOUNTS_CONFIG_PATH) -> Dict[str, Any]:
    """Load configuration for a specific account_id."""
    data = load_network_config(config_path)
    accounts = data.get("accounts", {})
    if account_id not in accounts:
        valid = ", ".join(accounts.keys())
        raise KeyError(f"Unknown account_id '{account_id}'. Valid options: {valid}")
    account = dict(accounts[account_id])
    account["_defaults"] = data.get("defaults", {})
    account["_strategic_context"] = data.get("strategic_context", {})
    return account
