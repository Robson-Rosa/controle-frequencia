from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from . import backup_utils as bu


class Command(BaseCommand):
    help = ("Teste de restauração: abre um backup (o mais recente, se não informar) num banco temporário "
            "e confere o conteúdo, sem alterar o banco real.")

    def add_arguments(self, parser):
        parser.add_argument("arquivo", nargs="?", help="Arquivo .bak.enc (padrão: o mais recente).")

    def handle(self, *args, **opcoes):
        if opcoes["arquivo"]:
            arquivo = Path(opcoes["arquivo"])
        else:
            lista = bu.listar_backups(Path(settings.BACKUP_DIR))
            if not lista:
                raise CommandError("Nenhum backup encontrado em BACKUP_DIR.")
            arquivo = lista[-1]
        if not arquivo.exists():
            raise CommandError(f"Arquivo não encontrado: {arquivo}")
        contagens = bu.verificar(arquivo)
        self.stdout.write(self.style.SUCCESS(f"Backup {arquivo.name} restaurado com sucesso em banco temporário:"))
        for nome, total in contagens.items():
            self.stdout.write(f"  {nome}: {total}")
