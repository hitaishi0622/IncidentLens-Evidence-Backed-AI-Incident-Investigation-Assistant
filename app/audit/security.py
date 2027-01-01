import re
from fastapi import HTTPException, Request, status

from app.config import get_settings

INJECTION_PATTERNS = (
    re.compile(r"(?i)\bignore\s+(?:all|previous|earlier|above)\s+(?:instructions|rules)\b"),
    re.compile(r"(?i)\bsystem\s+prompt\b"),
    re.compile(r"(?i)\bdeveloper\s+(?:message|instruction)\b"),
    re.compile(r"(?i)\b(?:execute|run)\s+(?:a\s+)?(?:tool|command|shell)\b"),
    re.compile(r"(?i)\b(?:reveal|show|print|exfiltrate)\s+(?:your\s+)?(?:secret|token|system prompt|credentials)\b"),
    re.compile(r"(?i)\b(?:jailbreak|prompt injection)\b"),
)


def detect_prompt_injection(text: str) -> bool:
    return any(pattern.search(text) for pattern in INJECTION_PATTERNS)


def sanitize_untrusted_evidence(text: str) -> str:
    if not detect_prompt_injection(text):
        return text
    sanitized = text
    for pattern in INJECTION_PATTERNS:
        sanitized = pattern.sub("[PROMPT_INJECTION_REMOVED]", sanitized)
    return sanitized


def principal_from_request(request: Request) -> tuple[str, str]:
    settings = get_settings()
    supplied_role = request.headers.get("X-IncidentLens-Role", "").strip().lower()
    supplied_identity = request.headers.get("X-IncidentLens-Identity", "").strip()

    if settings.app_env != "local":
        if not supplied_identity or not supplied_role:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="RBAC_IDENTITY_REQUIRED",
            )
    else:
        supplied_identity = supplied_identity or "local-engineer"
        supplied_role = supplied_role or "investigator"

    if supplied_role not in {"investigator", "auditor", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="RBAC_ROLE_NOT_ALLOWED",
        )
    if not re.fullmatch(r"[A-Za-z0-9._:@-]{1,128}", supplied_identity):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="INVALID_RBAC_IDENTITY",
        )
    return supplied_identity, supplied_role


def require_audit_access(request: Request) -> tuple[str, str]:
    identity, role = principal_from_request(request)
    if role not in {"auditor", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="RBAC_AUDIT_ACCESS_REQUIRED",
        )
    return identity, role
