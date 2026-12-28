from django.db import models
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    pass

class ApiToken(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    token = models.CharField(max_length=64, unique=True)
    device = models.CharField(max_length=100)
    created = models.DateTimeField(auto_now_add=True)
