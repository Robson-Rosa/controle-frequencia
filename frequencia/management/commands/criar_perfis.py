"""
Cria (ou atualiza) os perfis de acesso e suas permissões.

Uso:
    python manage.py criar_perfis

Pode ser executado quantas vezes quiser: ele sempre deixa cada perfil
exatamente com as permissões definidas em frequencia/perfis.py.
"""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError

from frequencia.perfis import PERFIS


class Command(BaseCommand):
    help = "Cria os perfis Elaborador, Conferente, Comandante e Administrador."

    def handle(self, *args, **opcoes):
        for nome, codenames in PERFIS.items():
            esperadas = set(codenames)
            permissoes = Permission.objects.filter(
                content_type__app_label__in=["frequencia", "auth"],
                codename__in=esperadas,
            )
            achadas = {p.codename for p in permissoes}
            if achadas != esperadas:
                raise CommandError(
                    f"Permissões não encontradas para {nome}: {sorted(esperadas - achadas)}. "
                    "Rode 'python manage.py migrate' antes."
                )
            grupo, criado = Group.objects.get_or_create(name=nome)
            grupo.permissions.set(permissoes)
            self.stdout.write(
                f"{'Criado' if criado else 'Atualizado'}: {nome} ({len(achadas)} permissões)"
            )
