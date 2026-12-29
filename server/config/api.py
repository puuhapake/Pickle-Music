from ninja import NinjaAPI, Router
from accounts.auth import TokenAuth


api = NinjaAPI(
    urls_namespace="api",
    auth=TokenAuth(),
)

router = Router()
api.add_router("/auth", router)

@api.get("/ping")
def ping(request):
    return {
        "pong": True,
    }

@router.get("/me")
def me(request):
    return {
        "username": request.auth.username,
    }
