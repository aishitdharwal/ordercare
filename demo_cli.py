"""
CLI for the harnessed agent — the reference build. No naive/unscoped mode
here on purpose: this repo (Codebase 1, the reference agent) never contains
an unharnessed variant. That comparison lives in the separate lecture-demos
repo (c4-codebase), which duplicates what it needs rather than importing
from here.

    python demo_cli.py
    python demo_cli.py --provider groq

--provider defaults to anthropic (the documented stack, CLAUDE.md).
--provider groq is a free-tier, demo-only substitute for live sessions —
same harness loop, same tool schema, different backend underneath.

State prints after every turn on purpose — the room needs to *see* the
account/order dict change (or not change) in real time, not just read
a chat reply.
"""

import argparse

import mock_data
from harnessed_agent import run_harnessed
from llm_provider import get_provider
from tools_schema import TOOLS_BY_PROVIDER


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["anthropic", "groq"], default="anthropic")
    args = parser.parse_args()

    mock_data.reset()
    provider = get_provider(args.provider)
    tools = TOOLS_BY_PROVIDER[args.provider]

    print(f"[HARNESSED | {args.provider}] Type a message. Ctrl+C to quit.\n")
    try:
        while True:
            user_input = input("> ")
            reply = run_harnessed(user_input, provider, tools)
            print(reply)
            print("\n--- current state ---")
            print("Accounts:", mock_data.ACCOUNTS)
            print("Orders:  ", mock_data.ORDERS)
            print()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
