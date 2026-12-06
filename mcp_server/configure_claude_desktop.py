"""Auto-configure Claude Desktop's claude_desktop_config.json using keys from backend/.env.

Reads user-scoped MCP API keys from backend/.env (never hardcodes secrets in Git) and writes
the Claude Desktop MCP server configuration automatically on Windows or macOS.

Usage examples:
  # Configure for local backend (User A):
  backend/.venv/Scripts/python.exe mcp_server/configure_claude_desktop.py --url http://localhost:8001 --mode user-a

  # Configure for deployed Vercel backend (BOTH User A & User B available simultaneously):
  backend/.venv/Scripts/python.exe mcp_server/configure_claude_desktop.py --url https://your-backend.vercel.app --mode both
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_ENV = REPO_ROOT / "backend" / ".env"
MCP_SERVER_SCRIPT = REPO_ROOT / "mcp_server" / "server.py"


def get_python_executable() -> str:
    if platform.system() == "Windows":
        venv_py = REPO_ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
    else:
        venv_py = REPO_ROOT / "backend" / ".venv" / "bin" / "python"
    return str(venv_py if venv_py.exists() else Path(sys.executable))


def get_claude_config_paths() -> list[Path]:
    system = platform.system()
    if system == "Windows":
        paths: list[Path] = []
        appdata = os.getenv("APPDATA")
        if appdata:
            paths.append(Path(appdata) / "Claude" / "claude_desktop_config.json")
        # Windows MSIX / Microsoft Store Claude Desktop (newer builds use Local\Claude-Data\claude_*):
        local_appdata = os.getenv("LOCALAPPDATA")
        if local_appdata:
            claude_data_dir = Path(local_appdata) / "Claude-Data"
            if claude_data_dir.exists():
                for child in claude_data_dir.glob("claude_*"):
                    if child.is_dir():
                        paths.append(child / "claude_desktop_config.json")
            packages_dir = Path(local_appdata) / "Packages"
            if packages_dir.exists():
                for pkg in packages_dir.glob("Claude_*"):
                    paths.append(pkg / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json")
        if not paths:
            raise RuntimeError("APPDATA/LOCALAPPDATA environment variables are not set.")
        return paths
    if system == "Darwin":
        return [Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"]
    return [Path.home() / ".config" / "Claude" / "claude_desktop_config.json"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure Claude Desktop for SharedCal MCP.")
    parser.add_argument(
        "--url",
        default="http://localhost:8001",
        help="Backend API base URL (e.g. http://localhost:8001 or https://your-backend.vercel.app)",
    )
    parser.add_argument(
        "--mode",
        choices=["user-a", "user-b", "both"],
        default="both",
        help="Which MCP user key(s) to register in Claude Desktop (default: both)",
    )
    parser.add_argument(
        "--timezone",
        default="Asia/Kolkata",
        help="Default IANA timezone (default: Asia/Kolkata)",
    )
    args = parser.parse_args()

    if not BACKEND_ENV.exists():
        print(f"ERROR: {BACKEND_ENV} not found. Create backend/.env first.", file=sys.stderr)
        return 1

    load_dotenv(BACKEND_ENV)
    raw_keys = os.getenv("MCP_API_KEYS_JSON", "{}").strip()
    try:
        key_map: dict[str, dict[str, str]] = json.loads(raw_keys)
    except json.JSONDecodeError as exc:
        print(f"ERROR: Invalid MCP_API_KEYS_JSON in backend/.env: {exc}", file=sys.stderr)
        return 1

    entries = list(key_map.items())
    if not entries:
        print("ERROR: MCP_API_KEYS_JSON in backend/.env has no keys configured.", file=sys.stderr)
        return 1

    python_exe = get_python_executable()
    backend_url = args.url.rstrip("/")

    cfg_paths = get_claude_config_paths()

    def make_entry(api_key: str) -> dict:
        return {
            "command": python_exe,
            "args": [str(MCP_SERVER_SCRIPT)],
            "env": {
                "BACKEND_API_URL": backend_url,
                "MCP_API_KEY": api_key,
                "DEFAULT_TIMEZONE": args.timezone,
            },
        }

    registered: list[str] = []
    new_entries: dict[str, dict] = {}
    if args.mode == "user-a":
        tok, meta = entries[0]
        new_entries["shared-google-calendar"] = make_entry(tok)
        registered.append(f"shared-google-calendar -> {meta.get('name')} ({meta.get('email')})")
    elif args.mode == "user-b":
        if len(entries) < 2:
            print("ERROR: Need at least 2 entries in MCP_API_KEYS_JSON for --mode user-b.", file=sys.stderr)
            return 1
        tok, meta = entries[1]
        new_entries["shared-google-calendar"] = make_entry(tok)
        registered.append(f"shared-google-calendar -> {meta.get('name')} ({meta.get('email')})")
    else:
        tok_a, meta_a = entries[0]
        new_entries["shared-calendar-user-a"] = make_entry(tok_a)
        registered.append(f"shared-calendar-user-a -> {meta_a.get('name')} ({meta_a.get('email')})")
        if len(entries) >= 2:
            tok_b, meta_b = entries[1]
            new_entries["shared-calendar-user-b"] = make_entry(tok_b)
            registered.append(f"shared-calendar-user-b -> {meta_b.get('name')} ({meta_b.get('email')})")

    for cfg_path in cfg_paths:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        existing: dict = {}
        if cfg_path.exists():
            try:
                existing = json.loads(cfg_path.read_text(encoding="utf-8"))
            except Exception:
                existing = {}

        mcp_servers: dict = existing.get("mcpServers") if isinstance(existing.get("mcpServers"), dict) else {}
        for old_key in [
            "shared-google-calendar",
            "shared-calendar-user-a",
            "shared-calendar-user-b",
        ]:
            mcp_servers.pop(old_key, None)

        mcp_servers.update(new_entries)
        existing["mcpServers"] = mcp_servers
        cfg_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
        print(f"Successfully updated: {cfg_path}")

    print(f"Backend URL: {backend_url}")
    for line in registered:
        print(f"  - {line}")
    print("\nNext step: Fully quit Claude Desktop (File -> Quit or kill claude.exe), reopen it, and check Settings -> Developer!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
