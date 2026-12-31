from ninja import NinjaAPI
from accounts.auth import TokenAuth

from accounts.api import (
    router    
)
from catalog.api import (
    albums_router, tracks_router, playlists_router, entries_router
)


api = NinjaAPI(
    urls_namespace="api",
    auth=TokenAuth(),
)

@api.get("/ping")
def ping(request):
    return {
        "pong": True,
    }

api.add_router("/auth", router)
api.add_router("/albums", albums_router)
api.add_router("/tracks", tracks_router)
api.add_router("/playlists", playlists_router)
api.add_router("/entries", entries_router)
