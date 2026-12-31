from ninja.security import APIKeyHeader
from .models import ApiToken


T_PREFIX = "Token "

class TokenAuth(APIKeyHeader):
    param_name = "Authorization"

    def authenticate(self, request, key):
        if not key or not key.startswith(T_PREFIX):
            return None
        
        token = (
            ApiToken.objects
            .select_related("user")
            .filter(token=key[len(T_PREFIX):])
            .first()
        )
        return token.user if token else None
