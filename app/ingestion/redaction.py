import re
from dataclasses import dataclass


class RedactionFailure(RuntimeError):
    """Raised when the redaction step cannot safely process source content."""


@dataclass(frozen=True)
class RedactionResult:
    text: str
    redacted_values: int


_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----.*?"
            r"-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
            re.DOTALL,
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (
        re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"),
        "Bearer [REDACTED_TOKEN]",
    ),
    (
        re.compile(
            r"(?i)\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|"
            r"(?:aws[_-])?secret[_-]?(?:access[_-]?)?key|client[_-]?secret)"
            r"\s*[:=]\s*[\"']?[A-Za-z0-9._~+/-]{4,}={0,2}"
        ),
        "[REDACTED_SECRET]",
    ),
    (
        re.compile(r"(?i)\b(?:password|passwd|pwd)\s*[:=]\s*[\"']?[^\s\"']+"),
        "[REDACTED_PASSWORD]",
    ),
    (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "[REDACTED_TOKEN]"),
    (
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        re.compile(
            r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)"
            r"\d{3}[\s.-]\d{4}(?!\w)"
        ),
        "[REDACTED_PHONE]",
    ),
    (
        re.compile(
            r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|"
            r"172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})\b"
        ),
        "[REDACTED_PRIVATE_IP]",
    ),
    (
        re.compile(
            r"(?i)\b(?:customer|cust|client)[_-]?(?:id)?\s*[:=]\s*"
            r"[\"']?[A-Za-z0-9][A-Za-z0-9._-]{2,}"
        ),
        "[REDACTED_CUSTOMER_ID]",
    ),
)


def redact_text(text: str) -> RedactionResult:
    redacted = text
    count = 0
    for pattern, replacement in _PATTERNS:
        redacted, replaced = pattern.subn(replacement, redacted)
        count += replaced
    return RedactionResult(text=redacted, redacted_values=count)
