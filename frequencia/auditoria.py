"""Trilha de auditoria de acessos (quem entrou, de onde, quem baixou o quê)."""
import logging

from axes.helpers import get_client_ip_address

from .models import RegistroAuditoria

log = logging.getLogger("frequencia.auditoria")
Acao = RegistroAuditoria.Acao


def registrar(request, acao, usuario=None, nome_usuario="", detalhe=""):
    """Grava no banco e no arquivo de log. Nunca derruba a tela se o registro falhar."""
    try:
        ip = get_client_ip_address(request) if request is not None else None
        if usuario is None and request is not None:
            candidato = getattr(request, "user", None)
            usuario = candidato if getattr(candidato, "is_authenticated", False) else None
        nome = nome_usuario or (usuario.get_username() if usuario else "")
        RegistroAuditoria.objects.create(
            acao=acao, usuario=usuario, nome_usuario=nome[:150], ip=ip or None, detalhe=detalhe[:200])
        log.info("%s usuario=%s ip=%s %s", acao, nome, ip, detalhe)
    except Exception:  # noqa: BLE001 - a auditoria não pode impedir o uso do sistema
        log.exception("Falha ao registrar auditoria (%s)", acao)
