"""One-time local helper to login to Instagram and generate IG_SESSION_JSON."""

from __future__ import annotations

import getpass
import json

from instagrapi import Client


def main() -> None:
    username = input("Instagram username: ").strip()
    password = getpass.getpass("Instagram password: ").strip()
    verification_code = input("2FA code (leave blank if disabled): ").strip()

    cl = Client()
    cl.delay_range = [1, 3]
    if verification_code:
        cl.login(username, password, verification_code=verification_code)
    else:
        cl.login(username, password)

    session_json = json.dumps(cl.get_settings(), separators=(",", ":"))
    print("\n=== Copy this into Railway Variables as IG_SESSION_JSON ===")
    print(session_json)


if __name__ == "__main__":
    main()
