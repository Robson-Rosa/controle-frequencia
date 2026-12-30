from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import m2m_changed
from django.dispatch import receiver

User = get_user_model()


@receiver(m2m_changed, sender=User.groups.through)
def sincronizar_acesso_ao_admin(sender, instance, action, **kwargs):
    """Só quem está no grupo Administrador acessa o painel administrativo (is_staff)."""
    if action not in {"post_add", "post_remove", "post_clear"}:
        return
    if not isinstance(instance, User) or instance.is_superuser:
        return
    eh_administrador = instance.groups.filter(name="Administrador").exists()
    if instance.is_staff != eh_administrador:
        instance.is_staff = eh_administrador
        instance.save(update_fields=["is_staff"])


@receiver(user_logged_in)
def auditar_login(sender, request, user, **kwargs):
    from . import auditoria
    auditoria.registrar(request, auditoria.Acao.LOGIN, usuario=user)


@receiver(user_logged_out)
def auditar_logout(sender, request, user, **kwargs):
    from . import auditoria
    if user is not None:
        auditoria.registrar(request, auditoria.Acao.LOGOUT, usuario=user)


@receiver(user_login_failed)
def auditar_falha_de_login(sender, credentials, request=None, **kwargs):
    from . import auditoria
    informado = str((credentials or {}).get("username", ""))   # nunca grava a senha digitada
    auditoria.registrar(request, auditoria.Acao.LOGIN_FALHA, nome_usuario=informado)
