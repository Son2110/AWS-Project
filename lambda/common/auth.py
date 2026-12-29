"""Cognito JWT claims extraction, RBAC, and fail-closed multi-tenant isolation."""

from __future__ import annotations

from typing import Any


def extract_claims(event: dict[str, Any]) -> dict[str, Any]:
    """Read verified Cognito Authorizer claims from API Gateway event."""
    return (
        event.get("requestContext", {})
        .get("authorizer", {})
        .get("claims", {})
        or {}
    )


def get_user_groups(claims: dict[str, Any]) -> set[str]:
    raw = claims.get("cognito:groups", "")
    if isinstance(raw, list):
        return {str(g).strip() for g in raw if str(g).strip()}
    if isinstance(raw, str):
        cleaned = raw.strip().strip("[]")
        return {g.strip().strip("'\"") for g in cleaned.split(",") if g.strip()}
    return set()


def get_org_alias(claims: dict[str, Any]) -> str | None:
    value = claims.get("custom:orgAlias") or claims.get("orgAlias")
    return str(value).strip() if value else None


def authorize_request(
    event: dict[str, Any],
    allowed_groups: set[str],
    requested_org_alias: str | None = None,
    *,
    require_org: bool = True,
) -> tuple[bool, int, str, dict[str, Any]]:
    """Validate Cognito JWT claims, group membership, and fail-closed tenant isolation.

    Returns ``(ok, status_code, error_message, claims)``.
    """
    claims = extract_claims(event)
    if not claims:
        return False, 401, "Unauthorized: missing authentication claims", {}

    user_groups = get_user_groups(claims)
    if allowed_groups and not (user_groups & allowed_groups):
        return False, 403, "Forbidden: insufficient role permissions", claims

    token_org = get_org_alias(claims)
    if require_org and not token_org:
        return False, 403, "Forbidden: missing tenant claim", claims

    if requested_org_alias and token_org and token_org != requested_org_alias:
        return False, 403, "Forbidden: cross-tenant access denied", claims

    return True, 200, "", claims
