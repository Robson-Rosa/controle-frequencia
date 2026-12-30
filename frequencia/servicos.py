"""
Apuração mensal do direito à folga (liga o motor de regras ao banco de dados).

O estado de cada funcionário ao fim de um mês (contador de serviços de 12h e
direitos pendentes) fica em SaldoFolga e é o ponto de partida do mês seguinte.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from django.db import transaction
from django.db.models import Q

from .models import Funcionario, Lancamento, SaldoFolga
from .regras import EstadoFolga, RegraCodigo, ResultadoFolga, calcular_folga, dias_no_mes


@dataclass
class Apuracao:
    funcionario: Funcionario
    resultado: ResultadoFolga
    saldo_inicial_ausente: bool   # não havia saldo do mês anterior: contagem iniciada em 0


def mes_anterior(ano: int, mes: int) -> tuple[int, int]:
    return (ano - 1, 12) if mes == 1 else (ano, mes - 1)


def proximo_mes(ano: int, mes: int) -> tuple[int, int]:
    return (ano + 1, 1) if mes == 12 else (ano, mes + 1)


def funcionarios_regime_12h(ano: int, mes: int) -> list[Funcionario]:
    """Funcionários das equipes de 12h: ativos, mais inativos com lançamento no mês."""
    inicio, fim = date(ano, mes, 1), date(ano, mes, dias_no_mes(ano, mes))
    return list(
        Funcionario.objects.filter(equipe__regime_12h=True)
        .filter(Q(ativo=True) | Q(lancamentos__data__range=(inicio, fim)))
        .distinct()
        .select_related("equipe")
        .order_by("equipe__ordem", "ordem", "nome")
    )


def funcionarios_do_mes(ano: int, mes: int) -> list[Funcionario]:
    """Funcionários das equipes ativas, de todas as equipes, na ordem da planilha.

    Ativos, mais inativos que tenham lançamento no mês (para não sumirem do
    histórico de um mês já lançado).
    """
    inicio, fim = date(ano, mes, 1), date(ano, mes, dias_no_mes(ano, mes))
    return list(
        Funcionario.objects.filter(equipe__ativa=True)
        .filter(Q(ativo=True) | Q(lancamentos__data__range=(inicio, fim)))
        .distinct()
        .select_related("equipe")
        .order_by("equipe__ordem", "ordem", "nome")
    )


def tabela_codigos() -> dict[str, RegraCodigo]:
    """Regras de cada código cadastrado (inclui os criados pelo administrador)."""
    from .models import CodigoLancamento
    return {c.codigo: RegraCodigo(c.valor_servico, c.efeito_contador)
            for c in CodigoLancamento.objects.all()}


def apurar_mes(ano: int, mes: int) -> list[Apuracao]:
    funcionarios = funcionarios_regime_12h(ano, mes)
    inicio, fim = date(ano, mes, 1), date(ano, mes, dias_no_mes(ano, mes))

    lancamentos = defaultdict(dict)
    for l in Lancamento.objects.filter(funcionario__in=funcionarios, data__range=(inicio, fim)):
        lancamentos[l.funcionario_id][l.data] = l.codigo_id

    ano_ant, mes_ant = mes_anterior(ano, mes)
    saldos = {
        s.funcionario_id: s
        for s in SaldoFolga.objects.filter(funcionario__in=funcionarios, ano=ano_ant, mes=mes_ant)
    }

    tabela = tabela_codigos()
    apuracoes = []
    for f in funcionarios:
        saldo = saldos.get(f.id)
        estado = EstadoFolga(saldo.contador_final, saldo.pendentes_finais) if saldo else EstadoFolga()
        resultado = calcular_folga(ano, mes, lancamentos[f.id], estado, tabela)
        apuracoes.append(Apuracao(f, resultado, saldo_inicial_ausente=saldo is None))
    return apuracoes


@transaction.atomic
def gravar_saldos(ano: int, mes: int, apuracoes: list[Apuracao]) -> int:
    """Grava o estado final do mês (substitui o saldo anterior do mesmo mês)."""
    for a in apuracoes:
        SaldoFolga.objects.update_or_create(
            funcionario=a.funcionario, ano=ano, mes=mes,
            defaults={
                "contador_final": a.resultado.estado_final.contador,
                "pendentes_finais": a.resultado.estado_final.pendentes,
            },
        )
    return len(apuracoes)
