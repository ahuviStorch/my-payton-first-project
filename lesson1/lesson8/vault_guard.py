#!/usr/bin/env python3
"""
vault_guard.py — נעילה ופתיחה של קובץ סודות מקומי.

הצפנה: AES-256-GCM (סימטרית ומאומתת).
גזירת מפתח: PBKDF2-HMAC-SHA256 עם salt אקראי ו-600,000 סבבים.

מבנה הקובץ המוצפן (prod_secrets.vault):
    [ salt: 16 בתים ][ nonce: 12 בתים ][ blob: ciphertext || tag ]
"""
import os
import sys
import argparse
import getpass

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from cryptography.exceptions import InvalidTag

# ---- קבועים ----
SALT_SIZE = 16        # בייטים
NONCE_SIZE = 12       # בייטים — האורך המומלץ ל-GCM
KEY_SIZE = 32         # 32 בייטים = AES-256
ITERATIONS = 600_000  # סבבי KDF — מייקר ניחוש סיסמה
VAULT_SUFFIX = ".vault"


def derive_key(passphrase: str, salt: bytes) -> bytes:
    """גוזר מפתח 32 בייטים מהסיסמה ומהמלח."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_SIZE,
        salt=salt,
        iterations=ITERATIONS,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def secure_delete(path: str, passes: int = 3) -> None:
    """
    דורס את הקובץ בתווים אקראיים לפני מחיקה.
    הערה: אינו מבטיח מחיקה מלאה (SSD, snapshots, גיבויים),
    אך מפחית את הסיכון לשחזור מהדיסק.
    """
    size = os.path.getsize(path)
    with open(path, "r+b") as f:
        for _ in range(passes):
            f.seek(0)
            f.write(os.urandom(size))
            f.flush()
            os.fsync(f.fileno())
    os.remove(path)


def lock(input_path: str, passphrase: str) -> str:
    """מצפין את הקובץ, כותב .vault, ומוחק את המקור."""
    with open(input_path, "rb") as f:
        plaintext = f.read()

    salt = os.urandom(SALT_SIZE)
    nonce = os.urandom(NONCE_SIZE)
    key = derive_key(passphrase, salt)

    # encrypt מחזיר ciphertext || tag יחדיו
    blob = AESGCM(key).encrypt(nonce, plaintext, None)

    vault_path = input_path + VAULT_SUFFIX
    with open(vault_path, "wb") as f:
        f.write(salt + nonce + blob)

    secure_delete(input_path)
    return vault_path


def unlock(vault_path: str, passphrase: str) -> bytes:
    """מאמת ומפענח. זורק InvalidTag אם הסיסמה שגויה או הקובץ שונה."""
    with open(vault_path, "rb") as f:
        raw = f.read()

    if len(raw) < SALT_SIZE + NONCE_SIZE:
        raise ValueError("קובץ ה-vault פגום: קצר מדי.")

    salt = raw[:SALT_SIZE]
    nonce = raw[SALT_SIZE:SALT_SIZE + NONCE_SIZE]
    blob = raw[SALT_SIZE + NONCE_SIZE:]

    key = derive_key(passphrase, salt)
    # decrypt מאמת את ה-tag; נכשל אם אינו תואם
    return AESGCM(key).decrypt(nonce, blob, None)


def main() -> None:
    parser = argparse.ArgumentParser(description="נעילה ופתיחה של קובץ סודות.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_lock = sub.add_parser("lock", help="הצפנת קובץ ומחיקת המקור")
    p_lock.add_argument("path", help="הנתיב לקובץ הסודות הגלוי")

    p_unlock = sub.add_parser("unlock", help="פענוח והדפסת התוכן")
    p_unlock.add_argument("path", help="הנתיב לקובץ ה-.vault")

    args = parser.parse_args()
    passphrase = getpass.getpass("סיסמה: ")  # לא מוצגת על המסך

    try:
        if args.command == "lock":
            out = lock(args.path, passphrase)
            print(f"נשמר: {out} (המקור נמחק)")
        else:
            plaintext = unlock(args.path, passphrase)
            sys.stdout.write(plaintext.decode("utf-8"))
    except InvalidTag:
        # אותה הודעה לשני המקרים — אימות או סיסמה שגויה
        print("שגיאה: הסיסמה שגויה או שהקובץ שונה.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()