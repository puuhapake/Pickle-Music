import secrets

from ninja import Router
from ninja.errors import HttpError
from django.contrib.auth import authenticate

from .models import ApiToken
from .schemas import LoginIn, LoginOut
from .auth import T_PREFIX

router = Router()

@router.post("/login/", auth=None, response=LoginOut)
def login(request, data: LoginIn):
    user = authenticate(username=data.username, password=data.password)
    if user is None:
        raise HttpError(401, "Invalid credentials")
    token = secrets.token_hex(32)
    ApiToken.objects.create(user=user, token=token, device=data.device)
    return {
        "token": token,
        "username": user.username,
    }

@router.post("/logout/")
def logout(request):
    header = request.META.get("HTTP_AUTHORIZATION", "")
    if header.startswith(T_PREFIX):
        ApiToken.objects.filter(token=header[len(T_PREFIX):]).delete()
    
    return {
        "ok": True,
    }

@router.get("/me")
def me(request):
    return {
        "username": request.auth.username,
    }
