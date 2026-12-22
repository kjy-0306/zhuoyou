"""Local receipt text recognition and conservative comparison of labeled fields."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unicodedata


@dataclass(frozen=True)
class ReceiptReview:
    booking_id: str
    proof: bytes
    proof_type: str
    expected_amount: int
    guests: int
    reported_amount: int
    last_five: str
    bank_account: str


def recognize(proof, proof_type):
    if os.name != "nt":
        raise ValueError("目前此環境未提供 Windows 本機文字辨識，請直接查看原匯款截圖。")
    suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(proof_type)
    if not suffix or not proof or len(proof) > 5 * 1024 * 1024:
        raise ValueError("無法辨識此匯款圖片。")
    script = Path(__file__).with_name("receipt_ocr.ps1")
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        with tempfile.TemporaryDirectory(prefix="zhuoyou-receipt-") as directory:
            image = Path(directory) / ("receipt" + suffix)
            image.write_bytes(proof)
            completed = subprocess.run([str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-File", str(script), "-ImagePath", str(image)],
                capture_output=True, encoding="utf-8", errors="replace", check=True, timeout=20,
                creationflags=subprocess.CREATE_NO_WINDOW)
        lines = json.loads(completed.stdout)
        if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
            raise ValueError("Invalid OCR output")
        return lines
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ValueError("本機文字辨識未完成。請確認已安裝辨識語言、圖片清晰且尺寸符合限制，並查看原始匯款截圖。") from exc


def normalize(line):
    text = unicodedata.normalize("NFKC", line).strip()
    return re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)


def parse_amount(value):
    match = re.fullmatch(r"(?:(?:NT\s*\$|NTD|TWD|新臺幣|新台幣|\$)\s*)?"
                         r"([0-9]{1,3}(?:[, ]\d{3})+|[0-9]+)(?:\.00)?\s*(?:元)?", value, re.I)
    if not match:
        return None
    amount = int(re.sub(r"[, ]", "", match[1]))
    return amount if 1 <= amount <= 10000000 else None


def parse_account(value):
    account = re.sub(r"[\s-]", "", value)
    if not re.fullmatch(r"[0-9*Xx●•]{4,30}", account):
        return None
    account = re.sub(r"[Xx●•]", "*", account)
    return account if re.search(r"\d{4,}$", account) else None


def labeled_values(lines, labels, parser):
    values = set()
    uncertain = False
    pattern = re.compile(r"^(?:" + "|".join(labels) + r")\s*(?:\((?:新臺幣|新台幣|NTD|TWD|元)\))?\s*:?\s*(.*)$")
    for index, line in enumerate(lines):
        match = pattern.fullmatch(line)
        if not match:
            continue
        value = match[1].strip()
        if not value and index + 1 < len(lines):
            value = lines[index + 1]
        parsed = parser(value)
        if parsed is not None:
            values.add(parsed)
        else:
            uncertain = True
    return next(iter(values)) if len(values) == 1 and not uncertain else None


def masked(account):
    return "****" + account[-5:]


def compare_receipt(lines, expected_amount, reported_amount, last_five, bank_account):
    lines = [normalize(line) for line in lines if line.strip()]
    amount = labeled_values(lines, ("轉帳金額", "交易金額", "匯款金額", "轉出金額", "金額"), parse_amount)
    receiver = labeled_values(lines, ("轉入帳號", "收款帳號", "匯入帳號", "入款帳號", "轉入帳戶", "收款帳戶",
                                      "轉入銀行帳號", "收款銀行帳號", "收款人帳號"), parse_account)
    sender = labeled_values(lines, ("轉出帳號", "扣款帳號", "付款帳號", "匯款帳號", "轉出帳戶", "轉出銀行帳號"), parse_account)
    comparison = []
    if amount is None:
        comparison.append(("交易金額", "unknown", "未能唯一辨識交易金額，請查看原圖。"))
    else:
        state = "match" if amount == expected_amount == reported_amount else "mismatch"
        comparison.append(("交易金額", state, f"辨識 NT$ {amount:,}；應收 NT$ {expected_amount:,}；顧客回報 NT$ {reported_amount:,}。"))
    if not bank_account:
        comparison.append(("收款帳號", "unknown", "此訂單未設定可比對的實際收款帳號。"))
    elif receiver is None:
        comparison.append(("收款帳號", "unknown", "未能唯一辨識收款帳號。"))
    elif "*" in receiver or len(receiver) < len(bank_account):
        suffix = re.search(r"\d+$", receiver)[0]
        state = "unknown" if bank_account.endswith(suffix) else "mismatch"
        comparison.append(("收款帳號", state, f"僅辨識部分帳號 {masked(suffix)}，請核對完整帳號。"))
    else:
        state = "match" if receiver == bank_account else "mismatch"
        comparison.append(("收款帳號", state, f"辨識 {masked(receiver)}，訂單 {masked(bank_account)}。"))
    if sender is None or not re.fullmatch(r"\d{5}", sender[-5:]):
        comparison.append(("轉出末五碼", "unknown", "未能辨識轉出帳號末五碼。"))
    else:
        suffix = sender[-5:]
        state = "match" if suffix == last_five else "mismatch"
        comparison.append(("轉出末五碼", state, f"辨識 {suffix}；顧客回報 {last_five}。"))
    return comparison
