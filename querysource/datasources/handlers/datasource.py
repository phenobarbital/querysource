import inspect
import json
import logging
import re
import uuid
from collections.abc import Collection
from functools import partial
from importlib import import_module
from urllib.parse import quote, quote_plus, unquote

from aiohttp import web
from asyncdb import AsyncDB
from asyncdb.exceptions import DriverError, NoDataFound, ProviderError, StatementError
from datamodel.exceptions import ValidationError
from navigator.views import BaseView
from navigator_auth.decorators import user_session
from navigator_session import get_session

from ...auth import ResourceType
from ...auth.group_gate import allow_groups
from ...db_roles import DBRole, role_dsn
from ...exceptions import ParserError
from ...interfaces.connections import DATASOURCES
from ...utils.functions import anonymize
from ...utils.parseqs import ParseDict
from ..drivers import SUPPORTED
from ..models import DataSource

# Groups allowed to create, update or delete datasources (FEAT-185).
DATASOURCE_WRITE_GROUPS: tuple[str, ...] = ("superuser", "admin", "dba")

# Module-level fallback logger for paths that may run before BaseView's
# ``_logger`` attribute is initialised (e.g. during unit tests that construct
# the view without going through the full request lifecycle).
_PBAC_LOGGER = logging.getLogger("querysource.datasources.handlers.datasource")

# Secret-bearing credential keys that must be redacted in API responses.
_SECRET_KEYS: frozenset[str] = frozenset({
    "password", "pwd", "secret", "token", "api_key", "apikey", "key",
    "access_token", "refresh_token", "client_secret", "private_key",
    "passphrase", "auth_token", "bearer", "credential", "credentials",
    "access_key", "secret_key", "access_token_secret", "key_cert", "key_cert_data",
    "basic_auth", "aws_secret_access_key", "consumer_secret", "sas_token",
})

# "://user:secret@" up to the LAST "@": raw passwords may contain "@", "/" or "?".
_DSN_USERINFO_RE = re.compile(r"(://)([^:@/]*):(.*)@", re.DOTALL)
_DSN_SECRET_NAMES = (
    r"(password|passwd|pwd|secret|token|api_key|access_token|client_secret|secret_key|access_key)"
)
# "password=secret" in libpq, ODBC and URL query strings.
_DSN_SECRET_PARAM_RE = re.compile(
    r"\b" + _DSN_SECRET_NAMES + r"(\s*=\s*)('[^']*'|\{[^}]*\}|[^&;\s]+)",
    re.IGNORECASE,
)
# "://TOKEN@host": a bare token used as the whole userinfo.
_DSN_TOKEN_USERINFO_RE = re.compile(r"(://)([^:@/\s?#]+)@")
# Oracle EZ Connect "user/password@//host" or "user/password@host:port".
# The password is lazily matched up to the first "@" that starts the connect
# string, so a password that itself contains "@" is fully masked. The bounded
# lengths and the lookbehind keep the match time linear on long input.
_ORACLE_USERPASS_RE = re.compile(r"(?<![\w$#.-])([\w$#.-]{1,128})/(\S{1,256}?)@(?=//|[\w.-]{1,253}:\d)")
# Python or JSON mappings with a quoted key: {'password': 'x'} or {"password": "x"}.
# The value may hold escaped quotes and may be a bytes literal.
_DSN_QUOTED_MAPPING_RE = re.compile(
    r"(['\"])(" + "|".join(sorted(map(re.escape, _SECRET_KEYS | {"passwd"}))) + r")\1"
    r"(\s*:\s*b?)(['\"])((?:\\.|(?!\4)[^\\])*)\4",
    re.IGNORECASE,
)


def _secret_values(value: object) -> set[str]:
    """Return the values stored under secret keys, at any depth, as strings.

    The password embedded in a submitted ``dsn`` is collected too. Values shorter than 4 characters are skipped: removing them literally would
    mangle unrelated text, and the patterns of ``_mask_text`` still apply to them.
    """
    found: set[str] = set()

    def _collect(item: object) -> None:
        if isinstance(item, (str, int, float)) and not isinstance(item, bool):
            if len(str(item)) >= 4:
                found.add(str(item))
        elif isinstance(item, dict):
            for nested in item.values():
                _collect(nested)
        elif isinstance(item, (list, tuple)):
            for nested in item:
                _collect(nested)

    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key).lower() in _SECRET_KEYS:
                _collect(nested)
            elif str(key).lower() == "dsn" and isinstance(nested, str):
                userinfo = _DSN_USERINFO_RE.search(nested)
                if userinfo:
                    _collect(userinfo.group(3))
                    _collect(unquote(userinfo.group(3)))
                for param in _DSN_SECRET_PARAM_RE.finditer(nested):
                    _collect(param.group(3).strip("'{}"))
            else:
                found |= _secret_values(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            found |= _secret_values(item)
    return found


def _secret_forms(secret: str) -> set[str]:
    """Return the spellings under which ``secret`` may appear in an error text."""
    encoded = {quote(secret), quote(secret, safe=""), quote_plus(secret)}
    encoded |= {re.sub(r"%[0-9A-F]{2}", lambda match: match.group(0).lower(), form) for form in encoded}
    return encoded | {secret, repr(secret)[1:-1], json.dumps(secret)[1:-1]}


def _mask_text(text: str, secrets: Collection[str] = ()) -> str:
    """Mask passwords embedded in a DSN, URL, connection string or printed mapping.

    Args:
        text: Text that may reach a response.
        secrets: Values known to be secret; removed literally, also in URL-encoded and escaped forms.
    """
    forms = {form for secret in secrets for form in _secret_forms(secret)}
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, "****")
    masked = _DSN_USERINFO_RE.sub(r"\1\2:****@", text)
    masked = _DSN_TOKEN_USERINFO_RE.sub(r"\1****@", masked)
    masked = _ORACLE_USERPASS_RE.sub(r"\1/****@", masked)
    masked = _DSN_QUOTED_MAPPING_RE.sub(r"\1\2\1\3\4****\4", masked)
    return _DSN_SECRET_PARAM_RE.sub(r"\1\2****", masked)


def _redact_value(value):
    """Return a redacted copy of a nested value; dict keys are matched case-insensitively."""
    if isinstance(value, dict):
        return {
            key: "(hidden)" if str(key).lower() in _SECRET_KEYS else _redact_value(nested_value)
            for key, nested_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact_value(item) for item in value]
    return _mask_text(value) if isinstance(value, str) else value


def _redact_datasource(record: dict) -> dict:
    """Return a copied datasource record with nested secret values masked."""
    out = dict(record)
    for field in ("credentials", "params", "dsn"):
        if field in out:
            out[field] = _redact_value(out[field])
    return out


def _redact_result(result):
    """Redact a model or dict returned by a write; other results pass through."""
    if hasattr(result, "to_dict"):
        result = result.to_dict()
    return _redact_datasource(result) if isinstance(result, dict) else result


def _invalid_fields(error: Exception) -> list[str]:
    """Return only the names of the fields rejected by a ValidationError."""
    payload = getattr(error, "payload", None)
    return sorted(str(key) for key in payload) if isinstance(payload, dict) else []


async def _check_datasource_read(request: web.Request, logger=None) -> None:
    """Fail-closed PBAC gate for datasource:read.

    Modelled on ``AbstractHandler._enforce_pbac`` (handlers/abstract.py:259).
    ``DatasourceView`` extends ``BaseView`` (not ``AbstractHandler``), so
    ``_enforce_pbac`` is NOT available here — we replicate the logic.

    Fast-path no-op when ``app['security']`` is absent (PBAC disabled).
    When PBAC is enabled but no session can be read, raises 404 (deny).

    Args:
        request: The current aiohttp web request.
        logger: Optional logger; falls back to module-level ``_PBAC_LOGGER``.

    Raises:
        web.HTTPNotFound: When PBAC is enabled but session or evaluator is
            missing (fail-closed).
    """
    _log = logger or _PBAC_LOGGER
    guardian = request.app.get("security")
    if guardian is None:
        return  # PBAC disabled — fast-path no-op

    # Attempt to extract the user session.
    # Use navigator_session.get_session() — the same proven path as
    # AbstractHandler._get_user_session (handlers/abstract.py:301). The
    # session storage object under ``app['session']`` is NOT the right
    # API here and was silently failing, denying valid sessions.
    session = None
    try:
        session = await get_session(request, new=False)
    except RuntimeError:
        _log.error("QS: User Session system is not installed.")

    if session is None:
        _log.info(
            "PBAC denied (no session): datasource/datasource:read"
        )
        raise web.HTTPNotFound()

    evaluator = request.app.get("policy_evaluator")
    if evaluator is None:
        _log.error(
            "PBAC misconfigured: 'security' is set but 'policy_evaluator' is missing"
        )
        raise web.HTTPNotFound()

    # Evaluate access using the same pattern as AbstractHandler._enforce_pbac.
    try:
        from navigator_auth.abac.context import EvalContext
        from navigator_auth.abac.policies.environment import Environment
        from navigator_auth.conf import AUTH_SESSION_OBJECT
    except ImportError:
        # navigator_auth not installed; skip PBAC check
        return

    userinfo = (
        session.get(AUTH_SESSION_OBJECT, {})
        if hasattr(session, "get") else {}
    )
    if not isinstance(userinfo, dict):
        userinfo = {}
    user = userinfo if userinfo else None

    ctx = EvalContext(
        request=request,
        user=user,
        userinfo=userinfo,
        session=session,
    )
    result = evaluator.check_access(
        ctx=ctx,
        resource_type=ResourceType.DATASOURCE,
        resource_name="datasource",
        action="datasource:read",
        env=Environment(),
    )
    if inspect.iscoroutine(result):
        result = await result
    if not result.allowed:
        _log.info(
            "PBAC denied: datasource/datasource:read policy=%s reason=%s",
            getattr(result, "matched_policy", None),
            getattr(result, "reason", None),
        )
        raise web.HTTPForbidden()


def _item_get(item, key, default=None):
    """Read ``key`` from either a dict or an asyncdb Model instance.

    Why: ``DataSource.all()`` returns Model instances whose ``.get`` is the
    classmethod that fetches a row by primary key — calling ``item.get('x')``
    on it raises ``TypeError``. ``default_sources()`` on the other hand
    returns plain dicts, so we need a uniform accessor.
    """
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


@user_session()
class DatasourceView(BaseView):
    """API View for managing datasources.
    """

    async def _pbac_filter(
        self,
        request: web.Request,
        items: list,
        name_key: str,
        resource_type,
        action: str,
    ) -> list:
        """Filter a list of dicts by PBAC; silent no-op when PBAC disabled.

        Returns the filtered list (may be empty). Never raises on empty results.
        Status 200 is the caller's responsibility.

        Args:
            request: The current aiohttp web request.
            items: List of result dicts to filter.
            name_key: Key name to use for extracting resource names.
            resource_type: ResourceType (or string shim) for the check.
            action: PBAC action string (e.g. "datasource:list").

        Returns:
            Filtered list containing only allowed items.
        """
        guardian = request.app.get('security')
        if guardian is None:
            return items  # PBAC disabled — return all
        if not items:
            return items
        names = [_item_get(item, name_key) for item in items if _item_get(item, name_key)]
        if not names:
            return items
        try:
            result = await guardian.filter_resources(
                resources=names,
                request=request,
                resource_type=resource_type,
                action=action,
            )
            allowed = set(result.allowed)
        except Exception as exc:
            # Fail-open for listing endpoints: if guardian errors, return
            # unfiltered. We log a warning so operators can detect a broken
            # guardian — silent fail-open would hide policy-engine outages.
            log = getattr(self, "_logger", None) or _PBAC_LOGGER
            log.warning(
                "PBAC list filtering failed (%s/%s): %s. "
                "Returning unfiltered list (fail-open).",
                resource_type,
                action,
                exc,
            )
            return items
        return [item for item in items if _item_get(item, name_key) in allowed]

    def model(self):
        return DataSource

    def get_connection(self):
        return AsyncDB('pg', dsn=role_dsn(DBRole.DATASOURCES))

    def default_sources(self) -> list:
        drivers = []
        for name, _ in SUPPORTED.items():
            try:
                clspath = f'querysource.datasources.drivers.{name}'
                cls = import_module(clspath)
                clsname = f'{name}_default'
                drv = getattr(cls, clsname)
                if not drv:
                    continue
                credentials = drv.get_credentials()
                if 'password' in credentials:
                    credentials['password'] = anonymize(
                        credentials['password']
                    )
                params = drv.get_parameters()
                if 'password' in params:
                    params['password'] = anonymize(
                        params['password']
                    )
                driver = {
                    "uid": uuid.uuid1(),
                    "driver": drv.driver,
                    "name": name,
                    "description": drv.name,
                    "params": params,
                    "credentials": credentials,
                    "program_slug": "default",
                    "drv": drv.modelName,
                    "default": True
                }
                if hasattr(drv, 'dsn_format'):
                    driver['dsn'] = drv.dsn_format
                if hasattr(drv, 'icon'):
                    driver['icon'] = drv.icon
                drivers.append(driver)
            except (AttributeError, ImportError) as ex:
                print(ex)
                continue
        return drivers

    async def get(self) -> web.Response:
        """
        GET Method.
        description: get all datasources, or a datasource by ID or name
        tags:
        - datasources
        - Database connections
        consumes:
        - application/json
        produces:
        - application/json
        responses:
            "200":
                description: Existing Datasource was retrieved.
            "403":
                description: Forbidden Call
            "404":
                description: No datasource(s) were found
            "406":
                description: Query Error
        """
        # SECURITY (FEAT-103): Fail-closed datasource:read PBAC gate.
        # When PBAC is enabled but no session/evaluator is present, deny.
        # When PBAC is disabled (security absent), this is a fast no-op.
        log = getattr(self, "_logger", None) or _PBAC_LOGGER
        await _check_datasource_read(self.request, logger=log)

        filtering = None
        ds = None
        try:
            arg = self.get_arguments(self.request)
            if 'source' in arg:
                ds = arg['source']
            if 'filter' in arg:
                try:
                    filtering = ParseDict(arg['filter'])
                except ParserError:
                    return self.error(
                        status=401,
                        response={"error": "Wrong Filter QS, please check query-string Filter."}
                    )
        except (KeyError, ValueError):  # pylint: disable=W0703
            ds = None
        # getting all datasources based on ds variable:
        db = self.get_connection()
        fields = ["uid", "driver", "name", "description", "params", "credentials", "dsn", "program_slug"]
        if not ds:
            try:
                async with await db.connection() as conn:
                    if not filtering:
                        fn = partial(DataSource.all, _connection=conn, fields=fields)
                    else:
                        fn = partial(DataSource.filter, _connection=conn, **filtering, fields=fields)
                    try:
                        result = await fn()
                        headers = {
                            'X-STATUS': 'OK',
                            'X-MESSAGE': 'Datasource Information'
                        }
                        default = self.default_sources()
                        if not filtering:
                            result = result + default
                        # PBAC: filter datasources and default drivers silently.
                        # DB-backed datasources filtered by datasource:list.
                        # Default-driver entries (default=True) filtered by driver:list.
                        db_items = [r for r in result if not _item_get(r, 'default')]
                        drv_items = [r for r in result if _item_get(r, 'default')]
                        db_items = await self._pbac_filter(
                            self.request, db_items, "name",
                            ResourceType.DATASOURCE, "datasource:list",
                        )
                        drv_items = await self._pbac_filter(
                            self.request, drv_items, "name",
                            ResourceType.DRIVER, "driver:list",
                        )
                        result = db_items + drv_items
                        # SECURITY (FEAT-103): Redact all secret values before returning.
                        result = [
                            _redact_datasource(
                                item if isinstance(item, dict) else item.to_dict()
                            )
                            for item in result
                        ]
                        return self.json_response(response=result, headers=headers)
                    except (ValidationError) as ex:
                        error = {
                            "message": "Data is bad on origin.",
                            "payload": _invalid_fields(ex),
                            "status": 406
                        }
                        return self.error(
                            **error
                        )
            except (ProviderError, DriverError) as ex:
                return self.error(
                    response={"error": f"Database Connection Error: {_mask_text(str(ex))}"},
                    status=401
                )
            finally:
                db = None
        else:
            # filter by one single driver:
            async with await db.connection() as conn:
                try:
                    result = await DataSource.get(name=ds, _connection=conn)
                    # SECURITY (FEAT-103): Redact ALL credential secrets (not just password).
                    result_dict = (
                        result if isinstance(result, dict) else result.to_dict()
                    )
                    result_dict = _redact_datasource(result_dict)
                    headers = {
                        'X-STATUS': 'OK',
                        'X-MESSAGE': f'Datasource Information: {ds}'
                    }
                    return self.json_response(response=result_dict, headers=headers)
                except (ValidationError) as ex:
                    error = {
                        "message": "Data is bad on origin.",
                        "payload": _invalid_fields(ex),
                        "status": 406
                    }
                    return self.error(
                        **error
                    )
                finally:
                    db = None

    def get_driver(self, data: dict):
        # checking for data:
        removed = ['uid', 'program_slug', 'created_at', 'updated_at', 'drv']
        if 'credentials' in data:
            data = {**data, **data['credentials']}
            del data['credentials']
        if 'params' in data:
            data = {**data, **data['params']}
            del data['params']
        try:
            drvname = data['driver']
            drv = SUPPORTED[drvname]['driver']
            args = {k: v for k, v in data.items() if k not in removed}
            driver = drv(**args)
            return [driver, drvname]
        except ValueError as ex:
            raise ValueError(
                f"Datasource: Value Error on Datasource data: {ex}"
            ) from ex
        except ValidationError:
            raise
        except KeyError as ex:
            raise RuntimeError(
                f"Datasource: error getting Driver definition: {ex}"
            ) from ex

    @allow_groups(*DATASOURCE_WRITE_GROUPS)
    async def put(self):
        """
        PUT Method.
        description: inserting or updating a Datasource (if exists)
        tags:
        - Datasource
        - datasources
        - Database connections
        produces:
        - application/json
        consumes:
        - application/merge-patch+json
        - application/json
        responses:
            "200":
                description: Existing Datasource was updated.
            "201":
                description: New Datasource was inserted
            "400":
                description: Invalid resource according data schema
            "403":
                description: Forbidden Call
            "404":
                description: No Data was found
            "406":
                description: Query Error
            "409":
                description: Conflict, a constraint was violated
        """
        log = getattr(self, "_logger", None) or _PBAC_LOGGER
        await _check_datasource_read(self.request, logger=log)
        data = await self.json_data()
        ## first, getting the driver:
        try:
            driver, drvname = self.get_driver(data)
        except ValueError:
            return self.error(
                response={"error": "Invalid datasource definition."},
                status=400
            )
        except ValidationError as ex:
            return self.error(
                response={"error": "Invalid driver information.", "fields": _invalid_fields(ex)},
                status=400
            )
        except RuntimeError:
            return self.error(
                response={"error": "Invalid datasource definition."},
                status=400
            )
        # getting datasource
        try:
            try:
                program_slug = data['program_slug']
            except KeyError:
                program_slug = 'navigator'
            attributes = {
                "name": data['name'],
                "description": data['description'],
                "credentials": driver.auth,
                "params": driver.get_parameters(),
                "driver": drvname,
                "program_slug": program_slug,
                # "drv": driver # TODO: serialized driver
            }
            datasource = DataSource(**attributes)
        except ValidationError as ex:
            return self.error(
                response={"message": f"Invalid datasource {data.get('name')}", "fields": _invalid_fields(ex)},
                status=406
            )
        except Exception:
            return self.error(
                response={"message": f"Invalid datasource {data.get('name')}"},
                status=400
            )
        try:
            db = self.get_connection()
            async with await db.connection() as conn:
                result = await datasource.insert(_connection=conn)
                if not result:
                    headers = {
                        'X-STATUS': 'ERROR',
                        'X-MESSAGE': f'Error Inserting {drvname} Information'
                    }
                    return self.error(
                        'Empty response on Inserting Datasource',
                        status=409
                    )
                headers = {
                    'X-STATUS': 'OK',
                    'X-MESSAGE': f'{drvname} Information'
                }
                # if was inserted, then datasource will be updated:
                try:
                    DATASOURCES[datasource.name] = driver
                except (ValueError, AttributeError):
                    self._logger.warning(
                        f"We cannot update DATASOURCES list with {datasource.name} datasource."
                    )
                return self.json_response(
                    response=_redact_result(datasource),
                    headers=headers,
                    status=201
                )
        except Exception as err:
            if 'duplicate key' in str(err):
                return self.error(
                    response={"error": f"Duplicate datasource: {datasource.name}"},
                    status=409
                )
            else:
                log.error("Datasource insert failed: %s", type(err).__name__)
                return self.error(
                    response={"error": "Error inserting datasource."},
                    status=400
                )
        finally:
            await db.close()

    @allow_groups(*DATASOURCE_WRITE_GROUPS)
    async def delete(self):
        """
        delete Method.
        description: Deleting a Datasource
        tags:
        - Datasource
        - datasources
        - Database connections
        produces:
        - application/json
        consumes:
        - application/json
        responses:
            "200":
                description: Existing Datasource was Deleted.
            "400":
                description: Invalid resource according data schema
            "403":
                description: Forbidden Call
            "404":
                description: No Data was found
            "406":
                description: Query Error
            "409":
                description: Conflict, a constraint was violated
        """
        log = getattr(self, "_logger", None) or _PBAC_LOGGER
        await _check_datasource_read(self.request, logger=log)
        data = await self.json_data()
        args = self.get_arguments(request=self.request)
        name = None
        uid = None
        try:
            uid = uuid.UUID(args['source'])
        except ValueError:
            name = args['source']
        if not name and not uid:
            try:
                uid = data['uid']
            except (TypeError, KeyError):
                name = data['name']
        if uid is not None:
            ds = {
                "uid": uid
            }
        else:
            ds = {
                "name": name
            }
        try:
            db = self.get_connection()
            async with await db.connection() as conn:
                try:
                    datasource = await DataSource.get(_connection=conn, **ds)
                    headers = {
                        'X-STATUS': 'OK',
                        'X-MESSAGE': f'{datasource.name} Information'
                    }
                    await datasource.delete(_connection=conn)
                    try:
                        del DATASOURCES[datasource.name]
                    except KeyError:
                        pass
                    return self.json_response(
                        response={"message": "Datasource Deleted", "filter": ds},
                        headers=headers,
                        status=203
                    )
                except NoDataFound:
                    return self.error(
                        response={
                            "message": f"Missing Datasource: {ds}"
                        },
                        status=404
                    )
                except (ProviderError, DriverError, StatementError) as ex:
                    return self.error(
                        response={
                            "message": f"Error deleting Datasource: {ds}",
                            "error": _mask_text(str(ex))
                        },
                        status=409
                    )
        finally:
            await db.close()

    @allow_groups(*DATASOURCE_WRITE_GROUPS)
    async def post(self):
        """
        post Method.
        description: updating (or insert) a Datasource
        tags:
        - Datasource
        - datasources
        - Database connections
        produces:
        - application/json
        consumes:
        - application/json
        responses:
            "202":
                description: Existing Datasource was updated.
            "201:
                description: a New datasource was added.
            "400":
                description: Invalid resource according data schema
            "403":
                description: Forbidden Call
            "404":
                description: No Data was found
            "406":
                description: Query Error
            "409":
                description: Conflict, a constraint was violated
        """
        log = getattr(self, "_logger", None) or _PBAC_LOGGER
        await _check_datasource_read(self.request, logger=log)
        data = await self.json_data()
        ## first, getting the driver:
        try:
            driver, drvname = self.get_driver(data)
        except ValueError:
            return self.error(
                response={"error": "Invalid datasource definition."},
                status=400
            )
        except ValidationError as ex:
            return self.error(
                response={"error": "Invalid driver information.", "fields": _invalid_fields(ex)},
                status=400
            )
        except RuntimeError:
            return self.error(
                response={"error": "Invalid datasource definition."},
                status=400
            )
        args = self.get_arguments(request=self.request)
        name = None
        uid = None
        try:
            uid = str(uuid.UUID(args['source']))
        except KeyError:
            uid = None
        except ValueError:
            name = args['source']
        if not name and not uid:
            try:
                uid = data['uid']
            except (TypeError, KeyError):
                name = data['name']
        if uid is not None:
            ds = {
                "uid": uid
            }
        elif name is not None:
            ds = {
                "name": name
            }
        else:
            ds = None
        try:
            found = False
            db = self.get_connection()
            async with await db.connection() as conn:
                if ds is not None:
                    try:
                        dt = await DataSource.get(_connection=conn, **ds)
                        attributes = {**dt.to_dict(), **data}
                        datasource = DataSource(**attributes)
                        found = True
                    except NoDataFound:
                        found = False
                    except (ProviderError, DriverError, StatementError) as ex:
                        log.error("Datasource lookup failed: %s", type(ex).__name__)
                        return self.error(
                            response={"message": f"Error getting Datasource: {ds}"},
                            status=409
                        )
                    except (ValidationError, ValueError) as ex:
                        return self.error(
                            response={"message": "Invalid datasource", "fields": _invalid_fields(ex)},
                            status=406
                        )
                if not found:
                    try:
                        try:
                            program_slug = data['program_slug']
                        except KeyError:
                            program_slug = 'navigator'
                        attributes = {
                            "name": data['name'],
                            "description": data['description'],
                            "credentials": driver.auth,
                            "params": driver.get_parameters(),
                            "driver": drvname,
                            "program_slug": program_slug,
                            # "drv": driver # TODO: serialized driver
                        }
                        datasource = DataSource(**attributes)
                    except ValueError:
                        return self.error(
                            response={"message": f"Invalid datasource {data.get('name')}"},
                            status=406
                        )
                    except ValidationError as ex:
                        return self.error(
                            response={"message": f"Invalid datasource {data.get('name')}", "fields": _invalid_fields(ex)},
                            status=406
                        )
                ### Saving Datasource:
                try:
                    if found:
                        result = await datasource.update(_connection=conn)
                        status = 202
                    else:
                        result = await datasource.insert(_connection=conn)
                        status = 201
                    # if was inserted, then datasource will be updated:
                    try:
                        DATASOURCES[datasource.name] = driver
                    except (ValueError, AttributeError):
                        self._logger.warning(
                            f"We cannot update DATASOURCES list with {datasource.name} datasource."
                        )
                    return self.json_response(
                        response=_redact_result(result),
                        status=status
                    )
                except (ProviderError, DriverError, StatementError) as ex:
                    log.error("Datasource insert/update failed: %s", type(ex).__name__)
                    return self.error(
                        response={"message": "Error insert/updating Datasource"},
                        status=409
                    )
        finally:
            await db.close()

    async def patch(self):
        """
        PATCH Method.
        description: updating partially info about a Datasource
        tags:
        - Datasource
        - datasources
        - Database connections
        consumes:
        - application/merge-patch+json
        produces:
        - application/json
        responses:
            "200":
                description: Existing Datasource was updated.
            "201":
                description: New Datasource was inserted
            "304":
                description: Datasource not modified, its currently the actual version
            "403":
                description: Forbidden Call
            "404":
                description: No Data was found
            "406":
                description: Query Error
            "409":
                description: Conflict, a constraint was violated
        """
        raise NotImplementedError(
            "Datasource patch method is not implemented Yet."
        )
