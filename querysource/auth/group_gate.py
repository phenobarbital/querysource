"""Group authorization for class-based aiohttp view methods (FEAT-185)."""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from functools import wraps
from typing import Any

from aiohttp import web
from navigator_session import AUTH_SESSION_OBJECT

from .request_gate import get_request_session

logger = logging.getLogger(__name__)

ViewMethod = Callable[..., Awaitable[web.StreamResponse]]
_SUPERUSER = "superuser"


def _group_names(raw: Any) -> frozenset[str]:
    """Return the lowercase group names in ``raw``; empty for any unsupported shape."""
    if isinstance(raw, str):
        values = (raw,)
    elif isinstance(raw, (list, tuple, set, frozenset)):
        values = raw
    else:
        return frozenset()

    names: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            group_object = value
            try:
                value = group_object.group
            except Exception:
                value = None
            if not isinstance(value, str):
                try:
                    value = group_object.group_name
                except Exception:
                    value = None
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized:
                names.add(normalized)
    return frozenset(names)


def _resolve_identity(session: Any) -> tuple[bool, dict, frozenset[str], str]:
    """Return ``(has_identity, userinfo, groups, username)`` for a session that may be None."""
    userinfo = session.get(AUTH_SESSION_OBJECT, {}) if isinstance(session, Mapping) else {}
    if not isinstance(userinfo, dict):
        userinfo = {}

    try:
        user = session.decode("user") if session is not None else None
    except Exception:
        user = None

    has_identity = bool(userinfo) or user is not None
    if "groups" in userinfo:
        user_groups = _group_names(userinfo["groups"])
    else:
        try:
            user_groups = _group_names(user.groups) if user is not None else frozenset()
        except Exception:
            user_groups = frozenset()

    username = userinfo.get("username") or userinfo.get("user_id")
    if username is None and user is not None:
        try:
            username = user.username
        except Exception:
            username = None
        if username is None:
            try:
                username = user.user_id
            except Exception:
                username = None
    return has_identity, userinfo, user_groups, username if username is not None else "anonymous"


def allow_groups(*groups: str) -> Callable[[ViewMethod], ViewMethod]:
    """Restrict a class-based view method to members of any of the given groups.

    Matching is case-insensitive on whole names. The "superuser" group is also satisfied by a
    userinfo superuser/is_superuser value that is exactly True. Denials log one WARNING.

    Raises:
        ValueError: At decoration time, when no non-blank group is given.
        web.HTTPUnauthorized: The request carries no user identity.
        web.HTTPForbidden: The user belongs to none of the groups.
    """
    allowed = _group_names(groups)
    if not allowed:
        raise ValueError("allow_groups requires at least one group name")

    def decorator(method: ViewMethod) -> ViewMethod:
        @wraps(method)
        async def wrapper(self: Any, *args: Any, **kwargs: Any) -> web.StreamResponse:
            request = self.request
            session = await get_request_session(request, logger=logger)
            has_identity, userinfo, user_groups, username = _resolve_identity(session)
            is_superuser = _SUPERUSER in allowed and (
                userinfo.get("superuser") is True or userinfo.get("is_superuser") is True
            )
            if has_identity and (is_superuser or user_groups & allowed):
                return await method(self, *args, **kwargs)
            logger.warning(
                "Unauthorized access attempt: method=%r path=%r remote=%r user=%r groups=%r required=%r",
                request.method, request.path, request.remote, username,
                sorted(user_groups), sorted(allowed),
            )
            if not has_identity:
                raise web.HTTPUnauthorized()
            raise web.HTTPForbidden()

        return wrapper

    return decorator
