"""Общие функции для build_mail.py: папка проекта и шифрование. Клуба у мама-логопеда нет."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def classify(title):
    """Клуба нет — ни один заказ не относится к клубу."""
    return None


def encrypt(data, password):
    """AES-GCM, ключ из пароля через PBKDF2-SHA256 — расшифровывается в браузере (index.html)."""
    import base64
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    salt, iv, iterations = os.urandom(16), os.urandom(12), 250_000
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations).derive(
        password.encode("utf-8"))
    blob = AESGCM(key).encrypt(iv, json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), None)
    b64 = lambda b: base64.b64encode(b).decode("ascii")
    return {"v": 1, "iter": iterations, "salt": b64(salt), "iv": b64(iv), "data": b64(blob)}
