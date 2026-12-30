"""Funções de apoio para os testes das telas."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.plugins.otp_totp.models import TOTPDevice

SENHA = "senha-de-teste-bem-longa-91"
User = get_user_model()


def criar_usuario(nome, perfil):
    user = User.objects.create_user(username=nome, password=SENHA)
    user.groups.add(Group.objects.get(name=perfil))
    return User.objects.get(pk=user.pk)


def entrar(client, user):
    """Entra já com o segundo fator verificado (sem repetir o fluxo completo)."""
    dispositivo = TOTPDevice.objects.create(user=user, name="default", confirmed=True)
    client.force_login(user)
    sessao = client.session
    sessao[DEVICE_ID_SESSION_KEY] = dispositivo.persistent_id
    sessao.save()
    return user
