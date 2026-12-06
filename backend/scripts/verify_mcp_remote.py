"""Quick smoke-test script to verify the deployed Remote Streamable HTTP /mcp endpoint.

Usage:
  python backend/scripts/verify_mcp_remote.py --url https://your-backend.vercel.app/mcp --key YOUR_MCP_API_KEY
"""

from __future__ import annotations

import argparse
import json
import sys

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test remote /mcp Streamable HTTP endpoint.")
    parser.add_argument("--url", required=True, help="Full URL to /mcp endpoint (e.g. https://.../mcp)")
    parser.add_argument("--key", required=True, help="User-scoped MCP_API_KEY bearer token")
    args = parser.parse_args()

    headers = {
        "Authorization": f"Bearer {args.key}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    with httpx.Client(timeout=20.0) as client:
        print("1. Testing initialize...")
        r_init = client.post(
            args.url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26"},
            },
        )
        print("   Status:", r_init.status_code, r_init.text)
        if r_init.status_code != 200:
            return 1

        print("2. Testing tools/list...")
        r_list = client.post(
            args.url,
            headers=headers,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        tools = [t["name"] for t in r_list.json().get("result", {}).get("tools", [])]
        print("   Tools:", tools)

        print("3. Testing tools/call (get_current_time)...")
        r_time = client.post(
            args.url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "get_current_time", "arguments": {"timezone": "Asia/Kolkata"}},
            },
        )
        print("   Response:", json.dumps(r_time.json(), indent=2))
        return 0 if r_time.status_code == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
