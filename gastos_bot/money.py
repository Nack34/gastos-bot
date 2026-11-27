from __future__ import annotations

import re


def pesos(cents: int) -> str:
    """12345678 → "$123.456,78" (Argentine format)."""
    whole, frac = divmod(abs(cents), 100)
    text = f"{whole:,}".replace(",", ".")
    sign = "-" if cents < 0 else ""
    return f"{sign}${text}" + (f",{frac:02d}" if frac else "")


def parse_amount(text: str) -> int | None:
    """Reads amounts the way people type them in Argentina: "3500", "3.500", "3.500,50", "$ 12k", "1,5 lucas"."""
    match = re.search(r"\$?\s*(\d[\d.,]*)\s*(k|mil|lucas?|luca)?\b", text.lower())
    if not match:
        return None
    number, suffix = match.group(1), match.group(2)
    if "," in number:  # comma = decimal separator; dots = thousands
        whole, _, frac = number.partition(",")
        value = float(whole.replace(".", "") + "." + (frac or "0"))
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", number):  # 3.500 / 1.250.000
        value = float(number.replace(".", ""))
    else:
        value = float(number.rstrip("."))
    if suffix:
        value *= 1000
    cents = round(value * 100)
    return cents if cents > 0 else None
