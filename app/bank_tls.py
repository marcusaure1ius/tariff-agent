"""Optional bank-only TLS roots. Does not alter OS or global library defaults."""

import hashlib
import os
import ssl
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import truststore

ROOT = Path(__file__).with_name("bank-root.crt")
EXPECTED = "d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31"
# Explicit institutional domains. A custom source, redirect or LLM endpoint
# cannot opt an unrelated domain into this trust profile.
INSTITUTIONS = frozenset(
    (
        "alfabank.ru",
        "alfabank.st",
        "sberbank.ru",
        "sberbank.com",
        "sber.ru",
        "tbank.ru",
        "tochka.com",
        "vtb.ru",
        "psb.ru",
        "psbank.ru",
        "modulbank.ru",
        "raiffeisen.ru",
        "wb-bank.ru",
        "finance.ozon.ru",
        "sovcombank.ru",
        "gazprombank.ru",
        "delo.ru",
        "cdn.sinara.ru",
        "mkb.ru",
        "uralsib.ru",
        "rshb.ru",
        "ubrr.ru",
        "bspb.ru",
        "forabank.ru",
        "bank-hlynov.ru",
    )
)


def enabled_for(url):
    if os.getenv("RADAR_BANK_TLS") != "1":
        return False
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return (
            parsed.scheme == "https"
            and parsed.port in (443, None)
            and not parsed.username
            and not parsed.password
            and not any(c in parsed.netloc for c in "\\% \t")
            and any(host == d or host.endswith("." + d) for d in INSTITUTIONS)
        )
    except ValueError:
        return False


def checked_root():
    data = ROOT.read_text(encoding="ascii")
    if (
        data.count("BEGIN CERTIFICATE") != 1
        or hashlib.sha256(ssl.PEM_cert_to_DER_cert(data)).hexdigest() != EXPECTED
    ):
        raise ValueError("Контрольная сумма сертификата НУЦ не совпала")
    return data


@lru_cache(maxsize=2)
def context(bank):
    if bank:
        ctx = ssl.create_default_context()
        ctx.load_verify_locations(cadata=checked_root())
    else:
        ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return ctx
