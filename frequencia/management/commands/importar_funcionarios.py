"""
Importa funcionários de um CSV (separador ';' ou ',', UTF-8 ou Excel).

Colunas obrigatórias: re;posto_graduacao;nome;equipe;ordem

Uso:
    python manage.py importar_funcionarios dados_teste/funcionarios_teste.csv
    python manage.py importar_funcionarios arquivo.csv --simular

A importação é "tudo ou nada": se qualquer linha tiver erro, nada é gravado.
Funcionários já existentes (mesmo R.E) são atualizados, sem duplicar.
(A mesma importação existe na tela "Importar dados" do sistema.)
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from frequencia import importacao


class Command(BaseCommand):
    help = "Importa funcionários de um arquivo CSV (separador ';')."

    def add_arguments(self, parser):
        parser.add_argument("arquivo", help="Caminho do arquivo CSV")
        parser.add_argument("--simular", action="store_true",
                            help="Valida e mostra o resultado sem gravar nada no banco.")

    def handle(self, *args, **opcoes):
        caminho = Path(opcoes["arquivo"])
        if not caminho.is_file():
            raise CommandError(f"Arquivo não encontrado: {caminho}")
        try:
            texto = importacao.decodificar(caminho.read_bytes())
            resultado = importacao.importar_funcionarios(texto, gravar=not opcoes["simular"])
        except importacao.ImportacaoErro as erro:
            raise CommandError(str(erro)) from erro
        if resultado.erros:
            for erro in resultado.erros:
                self.stderr.write(self.style.ERROR(erro))
            raise CommandError(f"Importação cancelada: {len(resultado.erros)} erro(s). Nada foi gravado.")
        prefixo = "SIMULAÇÃO (nada gravado): " if opcoes["simular"] else ""
        self.stdout.write(self.style.SUCCESS(
            f"{prefixo}{resultado.criados} criado(s), {resultado.atualizados} atualizado(s)."))
