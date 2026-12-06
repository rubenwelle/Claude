"""Vraag een token aan voor HomeWizard API v2.

Gebruik:  python -m app.tools.homewizard_token 192.168.1.50
Druk daarna binnen 30 seconden op de knop van de P1-meter.
"""

from __future__ import annotations

import sys
import time

import httpx


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    host = sys.argv[1]
    print("Druk nu op de knop van je HomeWizard P1-meter...")
    deadline = time.time() + 35
    with httpx.Client(base_url=f"https://{host}", verify=False, timeout=10) as client:
        while time.time() < deadline:
            resp = client.post(
                "/api/user",
                json={"name": "local/thuisstroom"},
                headers={"X-Api-Version": "2"},
            )
            if resp.status_code == 200:
                print(f"Token: {resp.json()['token']}")
                print("Zet dit in .env als TS_P1_TOKEN en zet TS_P1_API_VERSION=2.")
                return 0
            time.sleep(2)
    print("Geen knopdruk gezien. Probeer het opnieuw.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
