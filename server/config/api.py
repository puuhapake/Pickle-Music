from ninja import NinjaAPI
api = NinjaAPI(urls_namespace="api")

@api.get("/ping")
def ping(request):
    return {
        "pong": True
    }
