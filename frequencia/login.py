"""Tela de login com aviso de erro e contagem das tentativas restantes antes do bloqueio."""
from axes.handlers.proxy import AxesProxyHandler
from django.conf import settings
from two_factor.views import LoginView as LoginBase


def minutos_de_bloqueio() -> int:
    return int(settings.AXES_COOLOFF_TIME.total_seconds() // 60)


class LoginView(LoginBase):
    # O nome da classe define o prefixo dos campos do formulário ("login_view"): não renomear.
    def get_context_data(self, form, **kwargs):
        contexto = super().get_context_data(form=form, **kwargs)
        if self.request.method == "POST" and form.is_bound and form.errors:
            etapa = self.steps.current
            if etapa == "auth":
                usuario = (form.data.get("auth-username") or "").strip()
                falhas = AxesProxyHandler.get_failures(self.request, {"username": usuario})
                restantes = max(settings.AXES_FAILURE_LIMIT - falhas, 0)
                contexto.update(credencial_invalida=True, tentativas_restantes=restantes,
                                minutos_bloqueio=minutos_de_bloqueio())
            else:
                contexto["token_invalido"] = True
        return contexto
