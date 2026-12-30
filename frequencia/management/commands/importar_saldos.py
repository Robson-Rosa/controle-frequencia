"""
Importa o saldo de folga dos funcionários (ao implantar o sistema).

Informe o saldo no FIM do mês anterior ao primeiro mês lançado no sistema.
Exemplo: se o primeiro mês do sistema é janeiro/2026, use --ano 2025 --mes 12.

CSV (separador ';'): re;contador;pendentes
    contador   = serviços de 12h acumulados (0 a 13)
    pendentes  = direitos de folga já conquistados e ainda não tirados

Uso:
    python manage.py importar_saldos saldos.csv --ano 2025 --mes 12
    python manage.py importar_saldos saldos.csv --ano 2025 --mes 12 --simular
(A mesma importação existe na tela "Importar dados" do sistema.)
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from frequencia import importacao


class Command(BaseCommand):
    help = "Importa o saldo de folga (contador e direitos pendentes)."

    def add_arguments(self, parser):
        parser.add_argument("arquivo")
        parser.add_argument("--ano", type=int, required=True)
        parser.add_argument("--mes", type=int, required=True)
        parser.add_argument("--simular", action="store_true")

    def handle(self, *args, **opcoes):
        ano, mes = opcoes["ano"], opcoes["mes"]
        caminho = Path(opcoes["arquivo"])
        if not caminho.is_file():
            raise CommandError(f"Arquivo não encontrado: {caminho}")
        try:
            texto = importacao.decodificar(caminho.read_bytes())
            resultado = importacao.importar_saldos(texto, ano, mes, gravar=not opcoes["simular"])
        except importacao.ImportacaoErro as erro:
            raise CommandError(str(erro)) from erro
        if resultado.erros:
            for erro in resultado.erros:
                self.stderr.write(self.style.ERROR(erro))
            raise CommandError(f"Importação cancelada: {len(resultado.erros)} erro(s). Nada foi gravado.")
        prefixo = "SIMULAÇÃO (nada gravado): " if opcoes["simular"] else ""
        self.stdout.write(self.style.SUCCESS(f"{prefixo}{len(resultado.linhas)} saldo(s) para {mes:02d}/{ano}."))
