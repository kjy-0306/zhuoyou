"""Local signed payment-notification simulator. It never processes live orders."""

import hashlib
import hmac
import json

import store


FIELDS = ("payment_id", "virtual_account", "amount", "reference", "status")


def sign(values, key):
    payload = json.dumps({field: values[field] for field in FIELDS}, sort_keys=True,
                         separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def notification(payment, key):
    values = {
        "payment_id": payment["id"],
        "virtual_account": store.test_virtual_account(payment["id"]),
        "amount": str(payment["amount"]),
        "reference": "SIM-" + payment["id"],
        "status": "paid",
    }
    return values | {"signature": sign(values, key)}


def receive(db, values, key, now):
    if not key or set(values) != set(FIELDS) | {"signature"}:
        raise ValueError("無效的測試付款通知")
    expected = sign(values, key)
    if not hmac.compare_digest(expected.encode("ascii"), values["signature"].encode("utf-8")):
        raise ValueError("測試付款通知驗證失敗")
    if values["status"] != "paid":
        raise ValueError("測試付款尚未成功")
    return store.confirm_test_notification(db, values["payment_id"], values["virtual_account"],
                                           values["amount"], values["reference"], now)
