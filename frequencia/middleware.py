from django.conf import settings
from django.shortcuts import redirect

# Caminhos que precisam continuar acessíveis para quem ainda não ativou o 2FA.
CAMINHOS_ISENTOS = ("/account/", "/sair/", "/static/")


def usuario_exige_2fa(user) -> bool:
    """Superusuários, administradores (is_staff) e os perfis de GRUPOS_EXIGEM_2FA."""
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    return user.groups.filter(name__in=settings.GRUPOS_EXIGEM_2FA).exists()


class ExigirDoisFatoresMiddleware:
    """Quem precisa de 2FA e ainda não está verificado vai para a configuração.

    Quem já tem dispositivo cadastrado é desafiado no próprio login, então só
    chega aqui sem verificação quem ainda não configurou o segundo fator.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if (
            user.is_authenticated
            and not request.path.startswith(CAMINHOS_ISENTOS)
            and usuario_exige_2fa(user)
            and not user.is_verified()
        ):
            return redirect("two_factor:setup")
        return self.get_response(request)
