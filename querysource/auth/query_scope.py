"""Bind ABAC attributes to the exact stored query selected for execution."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from aiohttp import web

from ..tenant_errors import TenantError
from ..tenants import LoadedDefinition, QueryIdentity

QUERY_CONDITIONS = frozenset({"query_program_id", "query_program_slug", "query_tenant"})


def uses_query_scope(evaluator: Any) -> bool:
    """Keep legacy deployments on the original authorization and loading paths."""
    keys = getattr(evaluator, "condition_keys", None)
    return isinstance(keys, (set, frozenset)) and bool(QUERY_CONDITIONS.intersection(keys))


def scoped_request(request: web.Request) -> bool:
    """Return whether the application's active evaluator needs definition data."""
    return request.app.get("security") is not None and uses_query_scope(request.app.get("policy_evaluator"))


@dataclass(frozen=True)
class QueryScope:
    """Owner and program evidence from a resolved store and its persisted definition."""

    tenant: str
    program_id: int | None
    program_slug: str | None

    @classmethod
    def from_model(cls, store: Any, model: Any) -> QueryScope:
        """Read a runtime model or a catalog row, deriving only schema-owned slugs."""

        def field(name: str) -> Any:
            """Read the same column from either projection."""
            return model.get(name) if isinstance(model, Mapping) else getattr(model, name, None)

        program_id = field("program_id")
        slug = field("program_slug") if store.has_program_slug else store.schema
        return cls(
            store.schema,
            program_id if type(program_id) is int else None,
            slug if isinstance(slug, str) and slug.strip() else None,
        )

    @classmethod
    def from_definition(cls, definition: LoadedDefinition) -> QueryScope:
        """Use the physical owner even for an implicit default store."""
        return cls.from_model(definition.identity.store, definition.runtime)

    def bind(self, ctx: Any) -> None:
        """Replace every field so an incomplete definition cannot inherit evidence."""
        ctx.set("query_tenant", self.tenant)
        ctx.set("query_program_id", self.program_id)
        ctx.set("query_program_slug", self.program_slug)

    def matches(self, values: Mapping[str, Any]) -> bool:
        """Selectors may narrow access only. Check duplicate URL parameters too."""
        for key in ("tenant", "program_slug", "program_id"):
            if key not in values:
                continue
            items = values.getall(key) if hasattr(values, "getall") else [values[key]]
            expected = getattr(self, key)
            for value in items:
                if key == "program_id" and type(value) is int:
                    value = str(value)
                if expected is None or not isinstance(value, str) or value != str(expected):
                    return False
        return True


async def request_definition(request: web.Request, identity: QueryIdentity) -> LoadedDefinition:
    """Pin one resolved root definition to the request before authorizing it."""
    loaded = request.get("qs_definition")
    if loaded is None:
        repo = request.app.get("qs_definition_repository")
        if repo is None:
            raise web.HTTPNotFound()
        try:
            loaded = await repo.get(identity)
        except TenantError as exc:
            if exc.code == 503:
                raise web.HTTPServiceUnavailable() from exc
            raise web.HTTPNotFound() from exc
    if loaded.identity != identity:
        raise web.HTTPNotFound()
    request["qs_definition"] = loaded
    return loaded


def validate_selectors(request: web.Request, payload: Any) -> None:
    """Reject URL or JSON assertions inconsistent with a stored root."""
    if not scoped_request(request):
        return
    definition = request.get("qs_definition")
    if definition is None:
        raise web.HTTPNotFound()
    scope = QueryScope.from_definition(definition)
    if not scope.matches(request.query) or (isinstance(payload, Mapping) and not scope.matches(payload)):
        raise web.HTTPNotFound()
