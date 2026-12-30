"""Administrator session endpoints."""

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from ..auth import AdminAuth, SESSION_COOKIE, SESSION_MAX_AGE, is_lan_request


class LoginInput(BaseModel):
    username: str
    password: str


def build_router(runtime, *, auth=None):
    auth = auth or AdminAuth(runtime)
    router = APIRouter(prefix="/api/v2/auth")

    @router.get("/me")
    def me(request: Request):
        username = auth.session_username(request)
        lan = is_lan_request(request)
        return {
            "authenticated": username is not None,
            "username": username,
            "auth_required": lan,
            "is_lan": lan,
        }

    @router.post("/login")
    def login(body: LoginInput, response: Response):
        if not auth.verify_credentials(body.username, body.password):
            raise HTTPException(status_code=401, detail="管理员账号或密码错误")
        response.set_cookie(
            SESSION_COOKIE, auth.issue_session(), max_age=SESSION_MAX_AGE,
            httponly=True, samesite="lax", path="/",
        )
        return {"authenticated": True, "username": auth.username}

    @router.post("/logout")
    def logout(response: Response):
        response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax")
        return {"authenticated": False}

    return router
