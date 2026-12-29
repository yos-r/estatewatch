import json
import math
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urljoin, urlsplit, urlunsplit

from estatewatch.config import SHARED

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


def text(value: str | None) -> str | None:
    if value is None:
        return None
    spaced = "".join(" " if unicodedata.category(char) == "Zs" else char for char in value)
    return spaced.strip() or None


def key(value: str) -> str:
    return unicodedata.normalize("NFC", text(value) or "").lower()


class Terms:
    def __init__(self) -> None:
        dictionary = json.loads((SHARED / "dictionaries/normalization.json").read_text(encoding="utf-8"))
        self.on_request = {key(label) for label in dictionary.pop("price_on_request")}
        self.groups = {
            group: {key(label): code for code, labels in values.items() for label in labels}
            for group, values in dictionary.items()
        }

    def lookup(self, group: str, label: str | None) -> str | None:
        return self.groups[group].get(key(label)) if label else None


def plain_money(value: str) -> Decimal | None:
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,3})?", value):
        return None
    whole = value.split(".")[0].lstrip("0")
    if len(whole) > 13:
        return None
    return Decimal(value).quantize(Decimal("0.001"))


def money(value: str | None) -> Decimal | None:
    label = re.sub(r"\s*(?:TND|DT|dinars?|د\.?\s*ت|دينار)$", "", text(value) or "", flags=re.I)
    label = label.strip().translate(_ARABIC_DIGITS)
    if re.fullmatch(r"[0-9]{1,3}(?: [0-9]{3})+(?:[.,][0-9]{1,3})?", label):
        label = label.replace(" ", "")
    elif re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]{1,3}", label):
        label = label.replace(",", "")
    elif re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{1,3}", label):
        label = label.replace(".", "")
    elif re.fullmatch(r"[0-9]{1,3}[.,][0-9]{3}", label):
        return None
    return plain_money(label.replace(",", "."))


def area(value: str | None) -> float | None:
    label = re.sub(r"\s*(?:m²|m2|m\^2|م²|م2)$", "", text(value) or "", flags=re.I)
    label = label.replace(",", ".")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", label):
        return None
    result = float(label)
    if not math.isfinite(result) or result <= 0:
        return None
    if result < 1e16:
        result = float(Decimal(label).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
    return result or None


def typology(value: str | None) -> str | None:
    match = re.search(r"\bS\s*\+?\s*([0-9]{1,2})\b", text(value) or "", flags=re.I)
    return f"S+{int(match[1])}" if match else None


def absolute_url(base: str, value: str | None) -> str | None:
    if not value or re.search(r"\s|[\\<>]", value.strip()):
        return None
    try:
        parts = urlsplit(urljoin(base, value.strip()))
        host = parts.hostname
        if parts.scheme not in {"http", "https"} or not host or parts.username is not None:
            return None
        if ":" in host:
            host = f"[{host}]"
        else:
            host = host.encode("idna").decode("ascii")
        default_port = 443 if parts.scheme == "https" else 80
        if parts.port is not None and parts.port != default_port:
            host = f"{host}:{parts.port}"
        url = urlunsplit((parts.scheme, host, parts.path or "/", parts.query, ""))
        return url if len(url) <= 2048 else None
    except (ValueError, UnicodeError):
        return None
