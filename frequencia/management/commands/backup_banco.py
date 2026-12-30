from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from . import backup_utils as bu


class Command(BaseCommand):
    help = "Cria um backup criptografado do banco na pasta BACKUP_DIR e aplica a retenção."

    def add_arguments(self, parser):
        parser.add_argument("--destino", help="Pasta de destino (padrão: BACKUP_DIR do .env).")

    def handle(self, *args, **opcoes):
        pasta = Path(opcoes["destino"] or settings.BACKUP_DIR)
        arquivo = bu.criar_backup(pasta)
        self.stdout.write(self.style.SUCCESS(f"Backup criado: {arquivo} ({arquivo.stat().st_size // 1024} KB)"))
        for velho in bu.aplicar_retencao(pasta, settings.BACKUP_RETENCAO_DIAS):
            self.stdout.write(f"Removido pela retenção: {velho.name}")
