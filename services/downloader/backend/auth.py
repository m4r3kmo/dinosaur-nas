import os
import time
import secrets
import threading
import ssl
import logging

from dataclasses import dataclass
from html import escape

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse

router = APIRouter()

ORIGIN = "https://download.dinolab.space"
COOKIE = "dinosaur_downloader_session"
SECURE_COOKIE = True

OIDC_ISSUER = "https://auth.dinolab.space"
OIDC_CLIENT_ID = "dinosaur-downloader"
OIDC_CLIENT_SECRET = os.environ.get("OIDC_CLIENT_SECRET", "")
OIDC_SESSION_SECRET = os.environ.get("OIDC_SESSION_SECRET", "")
METRICS_TOKEN = os.environ.get("METRICS_TOKEN", "")

OIDC_ENABLED = bool(
    OIDC_CLIENT_SECRET and OIDC_SESSION_SECRET
)

OIDC_MEDIA_GROUP = "dinolab-media"
OIDC_ADMIN_GROUP = "dinolab-admins"
OIDC_SESSION_TTL = 3600

logger = logging.getLogger("dinolab.auth")

oauth = OAuth()

if OIDC_ENABLED:
    oauth.register(
        name="dinolab",
        client_id=OIDC_CLIENT_ID,
        client_secret=OIDC_CLIENT_SECRET,
        issuer=OIDC_ISSUER,
        authorization_endpoint=(
            OIDC_ISSUER + "/api/oidc/authorization"
        ),
        token_endpoint=OIDC_ISSUER + "/api/oidc/token",
        userinfo_endpoint=OIDC_ISSUER + "/api/oidc/userinfo",
        jwks_uri=OIDC_ISSUER + "/jwks.json",
        id_token_signing_alg_values_supported=["RS256"],
        client_kwargs={
            "scope": "openid profile email groups",
            "code_challenge_method": "S256",
            "token_endpoint_auth_method": "client_secret_basic",
            "timeout": 10.0,
            "trust_env": False,
            "verify": ssl.create_default_context(),
        },
    )

@dataclass(frozen=True)
class Session:
    expires: float
    username: str
    display_name: str
    authentication: str
    role: str = "media"
    subject: str = ""


sessions: dict[str, Session] = {}
lock = threading.Lock()

def get_session(request: Request):
    token = request.cookies.get(COOKIE, "")

    with lock:
        session = sessions.get(token)

        if session is None:
            return None

        if session.expires <= time.monotonic():
            sessions.pop(token, None)
            return None

        return session


def session_valid(request: Request):
    return get_session(request) is not None


def authenticate(request: Request):
    session = get_session(request)

    if session is None:
        raise HTTPException(401, "Authentication required")

    return session


@router.get("/api/me")
def current_user(request: Request):
    session = authenticate(request)

    return {
        "username": session.username,
        "display_name": session.display_name,
        "authentication": session.authentication,
        "role": session.role,
    }



def login_page(error="", status_code=200):
    return HTMLResponse(
        f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Dinosaur Downloader</title>
<style>
body {{
    background: #0d110d;
    color: #b4ef22;
    font-family: Courier New, monospace;
    text-align: center;
    padding: 15vh 20px;
}}
a {{ color: #b4ef22; }}
p {{ color: #e3ebdf; }}
</style>
</head>
<body>
<h1>DINOSAUR DOWNLOADER_</h1>
<p>{escape(error)}</p>
<a href="/auth/login">RETRY AUTHENTICATION</a>
</body>
</html>""",
        status_code=status_code,
    )


def verify_origin(request):
    if request.headers.get("origin") != ORIGIN:
        raise HTTPException(403, "Invalid origin")


@router.post("/logout")
def logout(request: Request):
    verify_origin(request)

    with lock:
        session = sessions.pop(
            request.cookies.get(COOKIE, ""),
            None
        )

    target = "/"

    if (
        session is not None
        and session.expires > time.monotonic()
        and session.authentication == "OIDC"
    ):
        target = OIDC_ISSUER + "/logout"

    response = RedirectResponse(target, status_code=303)

    response.delete_cookie(
        COOKIE,
        path="/",
        secure=SECURE_COOKIE,
        httponly=True,
        samesite="strict"
    )

    response.delete_cookie(
        "downloader_oidc_flow",
        path="/auth",
        secure=True,
        httponly=True,
        samesite="lax"
    )

    return response


@router.get("/auth/login")
async def oidc_login(request: Request):
    if not OIDC_ENABLED:
        raise HTTPException(503, "SSO not configured")

    request.session.clear()

    try:
        return await oauth.dinolab.authorize_redirect(
            request,
            ORIGIN + "/auth/callback"
        )
    except Exception as exc:
        request.session.clear()
        logger.warning(
            "OIDC authorization initialization failed: %s",
            type(exc).__name__
        )
        return login_page(
            "IDENTITY PROVIDER UNAVAILABLE",
            503
        )


@router.get("/auth/callback")
async def oidc_callback(request: Request):
    if not OIDC_ENABLED:
        raise HTTPException(503, "SSO not configured")

    try:
        issuer = request.query_params.get("iss")

        if issuer is not None and issuer != OIDC_ISSUER:
            raise ValueError("Unexpected issuer")

        token = await oauth.dinolab.authorize_access_token(
            request,
            claims_options={
                "iss": {
                    "essential": True,
                    "values": [OIDC_ISSUER]
                }
            },
            leeway=30
        )

        # Authlib validates the signed ID token.
        claims = token.get("userinfo")

        if not claims or not claims.get("sub"):
            raise ValueError("Missing verified identity")

        # Fetch groups from the authenticated UserInfo endpoint.
        profile = await oauth.dinolab.userinfo(token=token)

        if profile.get("sub") != claims["sub"]:
            raise ValueError("UserInfo subject mismatch")

        groups = profile.get("groups")

        if (
            not isinstance(groups, list)
            or (
                OIDC_MEDIA_GROUP not in groups
                and OIDC_ADMIN_GROUP not in groups
            )
        ):
            request.session.clear()
            return login_page(
                "ACCESS DENIED - Media group required",
                403
            )

    except Exception as exc:
        request.session.clear()
        logger.warning(
            "OIDC callback rejected: %s",
            type(exc).__name__
        )
        return login_page(
            "SSO AUTHENTICATION FAILED - Try again",
            401
        )

    request.session.clear()

    now = time.monotonic()

    with lock:
        for key, expiry in list(sessions.items()):
            if expiry.expires <= now:
                sessions.pop(key, None)

        sessions.pop(
            request.cookies.get(COOKIE, ""),
            None
        )

        while len(sessions) >= 32:
            sessions.pop(next(iter(sessions)))

        session_id = secrets.token_urlsafe(32)
        sessions[session_id] = Session(
            expires=now + OIDC_SESSION_TTL,
            username=str(
                profile.get("preferred_username")
                or claims["sub"]
            )[:128],
            display_name=str(
                profile.get("name")
                or profile.get("preferred_username")
                or "DinoLab User"
            )[:128],
            authentication="OIDC",
            role=(
                "administrator"
                if OIDC_ADMIN_GROUP in groups
                else "media"
            ),
            subject=str(claims["sub"]),
        )

    response = RedirectResponse("/", status_code=303)

    response.set_cookie(
        COOKIE,
        session_id,
        max_age=OIDC_SESSION_TTL,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/"
    )

    logger.info("OIDC media user authenticated")

    return response


async def protect(request: Request, call_next):
    path = request.url.path
    method = request.method
    host = request.url.hostname

    if path == "/api/health" and method in ("GET", "HEAD"):
        return await call_next(request)

    if path == "/api/discover/streaming/metrics":
        if host in (
            "download.dinolab.space",
            "download.dinosaur.lan",
        ):
            return JSONResponse(
                {"detail": "Not found"},
                status_code=404,
            )

        authorization = request.headers.get("authorization", "")

        if (
            method in ("GET", "HEAD")
            and METRICS_TOKEN
            and secrets.compare_digest(
                authorization.encode(),
                ("Bearer " + METRICS_TOKEN).encode(),
            )
        ):
            return await call_next(request)

        return JSONResponse(
            {"detail": "Authentication required"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )

    if host == "download.dinosaur.lan":
        if method in ("GET", "HEAD"):
            return RedirectResponse(ORIGIN + "/", status_code=303)

        return JSONResponse(
            {"detail": "Use the canonical domain"},
            status_code=403,
        )

    if not OIDC_ENABLED:
        return JSONResponse(
            {"detail": "SSO not configured"},
            status_code=503,
        )

    if path in ("/auth/login", "/auth/callback") and method == "GET":
        if host != "download.dinolab.space":
            return JSONResponse(
                {"detail": "Invalid host"},
                status_code=403,
            )

    elif not session_valid(request):
        if path == "/api" or path.startswith("/api/"):
            return JSONResponse(
                {"detail": "Authentication required"},
                status_code=401,
                headers={"Cache-Control": "no-store"},
            )

        return RedirectResponse("/auth/login", status_code=303)

    if method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("origin") != ORIGIN:
            return JSONResponse(
                {"detail": "Invalid origin"},
                status_code=403,
            )

    response = await call_next(request)

    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"

    return response
