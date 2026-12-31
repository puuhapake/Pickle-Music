from ninja import Schema


class LoginIn(Schema):
    username: str
    password: str
    device: str

class LoginOut(Schema):
    token: str
    username: str
