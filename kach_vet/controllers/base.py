"""Shared plumbing for /api/v1.

@api_route gives every endpoint: the response envelope, authentication (Odoo session cookie for the
web app, an API key for the mobile app), CSRF protection, rate limiting, idempotent retries and error
mapping. Handlers run as the signed-in user, so record rules decide what is visible.
"""
import contextlib
import functools
import json
import logging
import uuid

import psycopg2

from odoo import fields, http
from odoo.exceptions import AccessDenied, AccessError, MissingError, UserError, ValidationError
from odoo.http import request
from odoo.service.model import PG_CONCURRENCY_ERRORS_TO_RETRY

_logger = logging.getLogger(__name__)

BASE = "/api/v1"
MAX_LIMIT = 100
MAX_BODY = 1024 * 1024
MUTATING = ("POST", "PUT", "PATCH", "DELETE")


class ApiError(Exception):
    def __init__(self, status, code, message, errors=None, retry_after=None):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.errors, self.retry_after = errors, retry_after


def invalid(errors, message="Please check the highlighted fields."):
    return ApiError(400, "validation_error", message, errors)


def not_found():
    return ApiError(404, "not_found", "This item was removed or doesn't exist.")


def reply(data=None, status=200, error=None, request_id=None, headers=None, meta=None):
    if error:
        body = {"error": dict(error, request_id=request_id)}
    else:
        body = {"data": data, "meta": dict(meta or {}, request_id=request_id)}
    head = [("Content-Type", "application/json; charset=utf-8"), ("Cache-Control", "no-store")] + (headers or [])
    return request.make_response(json.dumps(body, default=_json_default), status=status, headers=head)


def _json_default(value):
    if hasattr(value, "isoformat"):
        text = value.isoformat()
        return text + "Z" if len(text) > 10 else text  # Odoo stores naive UTC
    return str(value)


def client_ip():
    return request.httprequest.remote_addr or "unknown"


def check_rate(bucket, limit, seconds):
    """Count one hit; raise 429 when `bucket` passes `limit` within `seconds`."""
    retry = request.env["kach_vet.rate"].hit(bucket, limit, seconds)
    if retry:
        raise ApiError(429, "rate_limited", "Too many requests. Try again in %s." % _duration(retry), retry_after=retry)


def _duration(seconds):
    return "%s seconds" % seconds if seconds < 90 else "%s minutes" % ((seconds + 59) // 60)


def _bearer():
    header = request.httprequest.headers.get("Authorization", "")
    return header[7:].strip() if header.startswith("Bearer ") else None


def _authenticate(mode):
    token = _bearer()
    if token:
        uid = request.env["kach_vet.device"].authenticate(token)
        if not uid:
            raise ApiError(401, "token_expired", "Please sign in again.")
        request.update_env(user=uid)
        return
    if mode == "user" and (not request.session.uid or request.env.user._is_public()):
        raise ApiError(401, "unauthenticated", "Please sign in to continue.")


def _check_csrf():
    """Browsers send cookies on their own, so a cookie-authenticated write needs the page's token.

    Calls with a bearer token carry their own proof. Anonymous calls from the mobile app must send
    X-KachVet-Client: a custom header another website cannot add without a CORS preflight we refuse.
    """
    headers = request.httprequest.headers
    if _bearer() or (not request.session.uid and headers.get("X-KachVet-Client")):
        return
    token = headers.get("X-CSRF-Token")
    if not token or not request.validate_csrf(token):
        raise ApiError(403, "forbidden", "Your session has expired. Reload the page and try again.")


def _body():
    req = request.httprequest
    if req.mimetype.startswith("multipart/"):
        return request.params
    raw = req.get_data(cache=True)
    if not raw:
        return {}
    if req.mimetype != "application/json":
        raise ApiError(415, "validation_error", "Send the body as JSON.")
    if len(raw) > MAX_BODY:
        raise ApiError(413, "file_too_large", "The request is too large.")
    try:
        body = json.loads(raw)
    except ValueError:
        raise ApiError(400, "validation_error", "The request is not valid JSON.")
    if not isinstance(body, dict):
        raise ApiError(400, "validation_error", "The request must be a JSON object.")
    return body


def api_route(path, methods=("GET",), auth="user", rate=(120, 60), idempotent=False, atomic=True):
    """auth: 'user' (signed in), 'optional' or 'public'. rate: (requests, seconds) per user or IP.

    atomic=False is for handlers Odoo commits inside (password sign-in): a commit destroys the
    savepoint, and releasing it afterwards fails.

    The handler receives (self, body, **url_params) and returns data, or (data, status),
    or (data, status, meta).
    """
    def decorate(func):
        @http.route(BASE + path, type="http", auth="public", methods=list(methods), csrf=False,
                    save_session=True)
        @functools.wraps(func)
        def wrapper(self, **params):
            request_id = uuid.uuid4().hex[:12]
            try:
                _authenticate(auth)
                # "today" is the day in Nigeria for every app user, whose accounts carry no time zone
                request.update_context(tz="Africa/Lagos")
                who = request.env.uid if not request.env.user._is_public() else client_ip()
                check_rate("%s:%s:%s" % (path, request.httprequest.method, who), *rate)
                method = request.httprequest.method
                if method in MUTATING:
                    _check_csrf()
                body = _body() if method in MUTATING else {}

                key = request.httprequest.headers.get("Idempotency-Key")
                store = request.env["kach_vet.idempotency"]
                if idempotent and method == "POST" and key:
                    previous = store.find(key, path)
                    if previous:
                        return reply(json.loads(previous.response), previous.status, request_id=request_id)

                # a failed call leaves no half-written data
                with request.env.cr.savepoint() if atomic else contextlib.nullcontext():
                    result = func(self, body, **params)
                    if not isinstance(result, tuple):
                        result = (result,)
                    data, status, meta = (result + (200, None))[:3] if len(result) == 1 else (result + (None,))[:3]
                    if idempotent and method == "POST" and key:
                        store.remember(key, path, json.dumps(data, default=_json_default), status)
                return reply(data, status, request_id=request_id, meta=meta)
            except ApiError as error:
                payload = {"code": error.code, "message": error.message}
                if error.errors:
                    payload["fields"] = error.errors
                headers = [("Retry-After", str(error.retry_after))] if error.retry_after else None
                return reply(status=error.status, error=payload, request_id=request_id, headers=headers)
            except AccessDenied:
                return reply(status=401, request_id=request_id,
                             error={"code": "unauthenticated", "message": "Wrong email or password."})
            except (AccessError, MissingError):
                # 404, not 403: never confirm that someone else's record exists.
                return reply(status=404, request_id=request_id,
                             error={"code": "not_found", "message": "This item was removed or doesn't exist."})
            except (UserError, ValidationError) as error:
                return reply(status=422, request_id=request_id,
                             error={"code": "business_rule", "message": str(error.args[0] if error.args else error)})
            except Exception as error:
                if isinstance(error, psycopg2.OperationalError) and error.pgcode in PG_CONCURRENCY_ERRORS_TO_RETRY:
                    raise  # two requests met on one row: Odoo runs this one again
                _logger.exception("KachCare API error %s on %s", request_id, path)
                return reply(status=500, request_id=request_id,
                             error={"code": "server_error", "message": "Something went wrong."})
        return wrapper
    return decorate


def signed_in_file(func):
    """For file routes (declared auth="public"): the web app's session or the mobile app's token."""
    @functools.wraps(func)
    def wrapper(self, *args, **params):
        try:
            _authenticate("user")
        except ApiError:
            raise request.not_found()
        return func(self, *args, **params)
    return wrapper


def paging(params):
    """Cursor pagination: the cursor is opaque to clients."""
    try:
        limit = min(max(int(params.get("limit", 20)), 1), MAX_LIMIT)
        offset = max(int(params.get("cursor") or 0), 0)
    except ValueError:
        raise ApiError(400, "validation_error", "limit and cursor must be numbers.")
    return limit, offset


def page(records_plus_one, limit, offset, serialize):
    """Pass search(limit=limit + 1): tells whether there is a next page without counting."""
    more = len(records_plus_one) > limit
    items = [serialize(record) for record in records_plus_one[:limit]]
    return {"items": items, "next_cursor": str(offset + limit) if more else None, "has_more": more}


def now():
    return fields.Datetime.now()
