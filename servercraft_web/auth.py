from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .db import get_db

router = APIRouter()


def get_current_user(request: Request) -> str | None:
    return request.session.get("user_email")


@router.get("/login")
async def login(request: Request):
    from .app import oauth

    redirect_uri = request.url_for("auth_callback")
    return await oauth.google.authorize_redirect(request, str(redirect_uri))


@router.get("/auth/callback")
async def auth_callback(request: Request):
    from .app import oauth

    token = await oauth.google.authorize_access_token(request)
    userinfo = token.get("userinfo", {})
    email = userinfo.get("email", "")

    if not email:
        return HTMLResponse(
            "<html><body style='background:#141420;color:#fff;font-family:sans-serif;"
            "display:flex;justify-content:center;align-items:center;height:100vh;'>"
            "<div style='text-align:center'>"
            "<h1>Access Denied</h1>"
            "<p>Your account is not authorized for Servercraft.</p>"
            "</div></body></html>",
            status_code=403,
        )

    with get_db() as db:
        row = db.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
    if not row:
        return HTMLResponse(
            "<html><body style='background:#141420;color:#fff;font-family:sans-serif;"
            "display:flex;justify-content:center;align-items:center;height:100vh;'>"
            "<div style='text-align:center'>"
            "<h1>Access Denied</h1>"
            "<p>Your account is not authorized for Servercraft.</p>"
            "</div></body></html>",
            status_code=403,
        )

    request.session["user_email"] = email.strip().lower()
    request.session["user_name"] = userinfo.get("name", email)
    return RedirectResponse(url="/")


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    response = RedirectResponse(url="/login")
    response.delete_cookie("session")
    return response
