from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.urls import include, path
from two_factor.admin import AdminSiteOTPRequired
from two_factor.urls import urlpatterns as urls_dois_fatores

from frequencia import views
from frequencia.login import LoginView as LoginComAviso

# O painel administrativo só abre para quem passou pelo segundo fator.
admin.site.__class__ = AdminSiteOTPRequired

urlpatterns = [
    path("account/login/", LoginComAviso.as_view(), name="login"),   # login com aviso de tentativas
    path("", include(urls_dois_fatores)),   # login, configuração do 2FA, etc.
    path("admin/", admin.site.urls),
    path("sair/", LogoutView.as_view(), name="sair"),  # só aceita POST
    path("frequencia/", include("frequencia.urls")),
    path("", views.painel, name="painel"),
]
