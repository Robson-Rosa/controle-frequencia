"""
Apura o direito à folga mensal e mostra o resultado no terminal.

Uso:
    python manage.py apurar_folga 2026 1                      (só mostra)
    python manage.py apurar_folga 2026 1 --gravar             (mostra e grava os saldos)
    python manage.py apurar_folga 2026 1 --ate 2026-03 --gravar   (encadeia vários meses)

O saldo gravado ao fim de um mês é o ponto de partida do mês seguinte.
"""
import re

from django.core.management.base import BaseCommand, CommandError

from frequencia.servicos import apurar_mes, gravar_saldos
from frequencia.utils import MESES


def dd_mm(data):
    return f"{data:%d/%m}" if data else "-"


class Command(BaseCommand):
    help = "Apura o direito à folga mensal (14 serviços de 12h)."

    def add_arguments(self, parser):
        parser.add_argument("ano", type=int)
        parser.add_argument("mes", type=int)
        parser.add_argument("--gravar", action="store_true", help="Grava o saldo final do mês.")
        parser.add_argument("--ate", help="Último mês a apurar em sequência, no formato AAAA-MM.")

    def handle(self, *args, **opcoes):
        ano, mes = opcoes["ano"], opcoes["mes"]
        if not 1 <= mes <= 12:
            raise CommandError("Mês inválido (use 1 a 12).")
        ate = None
        if opcoes["ate"]:
            achou = re.fullmatch(r"(\d{4})-(\d{2})", opcoes["ate"])
            if not achou or not 1 <= int(achou.group(2)) <= 12:
                raise CommandError("Use --ate no formato AAAA-MM, por exemplo 2026-03.")
            ate = (int(achou.group(1)), int(achou.group(2)))
            if ate < (ano, mes):
                raise CommandError("--ate não pode ser anterior ao mês inicial.")
            if not opcoes["gravar"]:
                raise CommandError("Para encadear meses use também --gravar: cada mês depende do saldo do anterior.")

        atual = (ano, mes)
        while True:
            self.mostrar(*atual, gravar=opcoes["gravar"])
            if ate is None or atual >= ate:
                break
            atual = (atual[0] + 1, 1) if atual[1] == 12 else (atual[0], atual[1] + 1)

    def mostrar(self, ano, mes, gravar):
        apuracoes = apurar_mes(ano, mes)
        self.stdout.write(self.style.MIGRATE_HEADING(
            f"\nDireito à folga: {MESES[mes - 1]} de {ano}"))
        cab = f"{'R.E':<11}{'NOME':<12}{'CONT.INI':>8}{'PEND.INI':>9}  {'DISPONÍVEL DESDE':<17}{'AM USADA':<10}{'CONT.FIM':>8}{'PEND.FIM':>9}  AVISOS"
        equipe_atual = None
        for a in apuracoes:
            if a.funcionario.equipe != equipe_atual:
                equipe_atual = a.funcionario.equipe
                self.stdout.write(self.style.SUCCESS(f"\n[{equipe_atual.sigla}]"))
                self.stdout.write(cab)
            r = a.resultado
            avisos = []
            if r.am_sem_direito:
                avisos.append("AM sem direito em " + ", ".join(dd_mm(d) for d in r.am_sem_direito))
            if r.direitos_a_partir_de and r.direitos_a_partir_de[-1].month != mes:
                avisos.append(f"novo direito a partir de {dd_mm(r.direitos_a_partir_de[-1])}")
            if a.saldo_inicial_ausente:
                avisos.append("sem saldo do mês anterior (início em 0)")
            self.stdout.write(
                f"{a.funcionario.re:<11}{a.funcionario.nome[:11]:<12}"
                f"{r.estado_inicial.contador:>8}{r.estado_inicial.pendentes:>9}  "
                f"{dd_mm(r.disponivel_desde):<17}{', '.join(dd_mm(d) for d in r.folgas_usadas) or '-':<10}"
                f"{r.estado_final.contador:>8}{r.estado_final.pendentes:>9}  {'; '.join(avisos)}"
            )
        if gravar:
            total = gravar_saldos(ano, mes, apuracoes)
            self.stdout.write(self.style.SUCCESS(f"\nSaldos gravados: {total} funcionário(s)."))
