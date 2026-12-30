from cryptography.fernet import Fernet
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Gera uma chave nova para criptografar os backups (guarde-a fora do servidor!)."

    def handle(self, *args, **opcoes):
        self.stdout.write(Fernet.generate_key().decode())
        self.stderr.write("Copie a linha acima para BACKUP_CHAVE no .env e guarde uma cópia em local seguro. "
                          "Sem esta chave NÃO é possível restaurar nenhum backup.")
