import shutil
import tempfile
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from . import backup_utils as bu


class Command(BaseCommand):
    help = ("RESTAURA um backup sobre o banco REAL (substitui todos os dados atuais). "
            "Pare o serviço do sistema antes. Use verificar_backup para só testar.")

    def add_arguments(self, parser):
        parser.add_argument("arquivo", help="Arquivo .bak.enc a restaurar.")
        parser.add_argument("--confirmo", help="Digite o nome do banco para confirmar a substituição.")

    def handle(self, *args, **opcoes):
        arquivo = Path(opcoes["arquivo"])
        if not arquivo.exists():
            raise CommandError(f"Arquivo não encontrado: {arquivo}")
        banco = bu._banco()
        nome = str(banco["NAME"]) if bu.eh_postgres() else Path(str(banco["NAME"])).name
        if opcoes["confirmo"] != nome:
            raise CommandError(
                f"Isto SUBSTITUI todos os dados do banco '{nome}'. Para continuar, repita o comando "
                f"acrescentando: --confirmo {nome}")
        with tempfile.TemporaryDirectory() as tmp:
            bruto = Path(tmp) / "dump.bin"
            bu.descriptografar(arquivo, bruto)
            if bu.eh_postgres():
                conexao = bu._args_conexao(banco)
                with bu._env_pg(banco) as env:
                    bu._rodar([bu._ferramenta("pg_restore"), "--clean", "--if-exists", "--no-owner",
                               *conexao, "-d", banco["NAME"], str(bruto)], env)
            else:
                shutil.copyfile(bruto, banco["NAME"])
        self.stdout.write(self.style.SUCCESS(f"Backup {arquivo.name} restaurado no banco '{nome}'."))
