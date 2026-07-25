"""
Shared CLI for both agent variants — this is what's on screen during
Blocks 5, 7, and 11.

    python demo_cli.py --mode naive
    python demo_cli.py --mode harnessed

State prints after every turn on purpose — the room needs to *see* the
account/order dict change (or not change) in real time, not just read
a chat reply.
"""

import argparse

import mock_data


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["naive", "harnessed"], required=True)
    args = parser.parse_args()

    mock_data.reset()

    if args.mode == "naive":
        from naive_agent import run_naive as run_fn
    else:
        from harnessed_agent import run_harnessed as run_fn

    print(f"[{args.mode.upper()} MODE] Type a message. Ctrl+C to quit.\n")
    try:
        while True:
            user_input = input("> ")
            reply = run_fn(user_input)
            print(reply)
            print("\n--- current state ---")
            print("Accounts:", mock_data.ACCOUNTS)
            print("Orders:  ", mock_data.ORDERS)
            print()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
