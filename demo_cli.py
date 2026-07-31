"""
CLI for the reference agent. Establishes a ticket (customer_id) once at
startup — that's the permission-scoping boundary MCP tool calls get
checked against for the rest of the session — then holds a genuinely
multi-turn conversation against that ticket: real tools via MCP,
RAG-grounded policy answers, and memory across turns.

    python demo_cli.py
    python demo_cli.py --provider groq

No naive/unscoped mode here on purpose: this repo (Codebase 1, the
reference agent) never contains an unharnessed variant. That comparison
lives in the separate lecture-demos repo (c4-codebase).
"""

import argparse

import mock_data
from harnessed_agent import TicketSession
from llm_provider import get_provider


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["anthropic", "groq"], default="anthropic")
    args = parser.parse_args()

    mock_data.reset()

    print("Known customers:", ", ".join(mock_data.ACCOUNTS.keys()))
    customer_id = input("Which customer is this ticket for? > ").strip()
    if customer_id not in mock_data.ACCOUNTS:
        print(f"No such customer '{customer_id}', defaulting to cust_1001.")
        customer_id = "cust_1001"

    provider = get_provider(args.provider)
    session = TicketSession(customer_id, provider, args.provider)

    print(f"\n[TICKET | customer={customer_id} | provider={args.provider}] Type a message. Ctrl+C to quit.\n")
    try:
        while True:
            user_input = input("> ")
            reply = session.handle_message(user_input)
            print(reply)
            print()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        session.close()


if __name__ == "__main__":
    main()
