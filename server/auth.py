"""Safora AI access code.

Safora won't start until you type your access code in the terminal.
First run: you create the code. It's stored only as a salted PBKDF2 hash.
After unlocking, the terminal shows a 6-digit pairing code that the browser
dashboard asks for, so nobody else on your Wi-Fi can open Safora.
"""
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
AUTH_FILE = os.path.join(ROOT, "auth.json")
ITER = 300_000

INK = "\033[38;5;216m"
DIM = "\033[2m"
RESET = "\033[0m"

BANNER = r"""
   ____         __                     _    ___
  / ___|  __ _ / _| ___  _ __ __ _    / \  |_ _|
  \___ \ / _` | |_ / _ \| '__/ _` |  / _ \  | |
   ___) | (_| |  _| (_) | | | (_| | / ___ \ | |
  |____/ \__,_|_|  \___/|_|  \__,_|/_/   \_\___|
        .-.
       ( o o )   hi, i'm safora.
        \ ~ /    type your code to wake me up.
"""


def _hash(code, salt):
    return hashlib.pbkdf2_hmac("sha256", code.encode(), bytes.fromhex(salt), ITER).hex()


def _create():
    print(f"{INK}First time here! Create your Safora access code (6+ characters).{RESET}")
    while True:
        a = getpass.getpass("  New access code: ")
        if len(a) < 6:
            print("  Too short, use at least 6 characters.")
            continue
        if a != getpass.getpass("  Type it again:   "):
            print("  Codes didn't match, try again.")
            continue
        salt = secrets.token_hex(16)
        json.dump({"salt": salt, "hash": _hash(a, salt)}, open(AUTH_FILE, "w"))
        print(f"{INK}  Saved. You'll need this code every time you start Safora.{RESET}\n")
        return


def unlock():
    """Blocks until the right code is typed. Returns the browser pairing code."""
    print(INK + BANNER + RESET)
    if not os.path.exists(AUTH_FILE):
        _create()
    data = json.load(open(AUTH_FILE))
    for tries in range(3, 0, -1):
        code = getpass.getpass(f"{INK}  Safora access code:{RESET} ")
        if hmac.compare_digest(_hash(code, data["salt"]), data["hash"]):
            pair = f"{secrets.randbelow(10**6):06d}"
            print(f"\n{INK}  Unlocked. Safora is awake.{RESET}")
            print(f"  Dashboard: http://localhost:8700  (or http://<this-PC-IP>:8700 on your phone)")
            print(f"  Browser pairing code: {INK}{pair}{RESET}  {DIM}(new every start){RESET}\n")
            return pair
        print(f"  Wrong code. {tries - 1} tries left.")
    print("  Locked out. Start Safora again to retry.")
    sys.exit(1)


def reset():
    """python app.py --reset-code : delete the code and create a new one."""
    if os.path.exists(AUTH_FILE):
        os.remove(AUTH_FILE)
    _create()
