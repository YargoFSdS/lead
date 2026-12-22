"""Hash de valores normalizados (R7) e SHA-256 genérico."""

import hashlib
import hmac


def value_hash(normalized_value: str, pepper: bytes) -> str:
    """HMAC-SHA256 do valor já normalizado, em 64 hexadecimais minúsculos."""
    if not pepper:
        raise ValueError("pepper vazio")
    try:
        data = normalized_value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("valor não codificável em UTF-8 (surrogate solto)") from None
    return hmac.new(pepper, data, hashlib.sha256).hexdigest()


def sha256_hex(data: bytes | str) -> str:
    """SHA-256 em hexadecimal; `str` é codificada em UTF-8."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()
