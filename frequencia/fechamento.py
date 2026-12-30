"""
Fluxo de fechamento do mês.

    ABERTO ──conferir──▶ CONFERIDO ──fechar──▶ FECHADO
       ▲                     │                    │
       └──────devolver───────┘                    │
       └────────────────reabrir───────────────────┘

  - Elaborador lança (mês ABERTO); Conferente confere; Comandante fecha.
  - Ao FECHAR, o estado final de folga de cada funcionário (contador e direitos
    pendentes) é gravado em SaldoFolga e alimenta o mês seguinte.
  - Mês CONFERIDO ou FECHADO não aceita alteração de lançamentos nem de cabeçalho.
  - Devolver e reabrir exigem justificativa e ficam registrados (EventoFechamento).
  - Reabrir e fechar de novo um mês recalcula, em cadeia, os saldos dos meses
    seguintes que já estavam fechados.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from django.db import transaction
from django.db.models import Count

from .models import EventoFechamento, FechamentoMes, Funcionario, Lancamento, SaldoFolga
from .regras import dias_no_mes
from .servicos import apurar_mes, funcionarios_do_mes, gravar_saldos, mes_anterior, proximo_mes

Status = FechamentoMes.Status
Acao = EventoFechamento.Acao
MIN_JUSTIFICATIVA = 10


class FechamentoErro(Exception):
    """Operação não permitida; a mensagem é exibida ao usuário."""


@dataclass
class Pendencias:
    celulas_em_branco: int = 0
    funcionarios_com_branco: int = 0
    am_sem_direito: list[tuple[Funcionario, list[date]]] = field(default_factory=list)
    sem_saldo_anterior: list[Funcionario] = field(default_factory=list)
    mes_anterior_nao_fechado: FechamentoMes | None = None
    posteriores_fechados: list[FechamentoMes] = field(default_factory=list)

    @property
    def tem_alertas(self) -> bool:
        """Alertas que o Comandante precisa confirmar ciência para fechar."""
        return bool(self.celulas_em_branco or self.am_sem_direito or self.sem_saldo_anterior)


@dataclass
class ResultadoFechamento:
    saldos_gravados: int = 0
    meses_recalculados: list[tuple[FechamentoMes, int]] = field(default_factory=list)


def _mes_anterior(fechamento: FechamentoMes) -> FechamentoMes | None:
    ano, mes = mes_anterior(fechamento.ano, fechamento.mes)
    return FechamentoMes.objects.filter(ano=ano, mes=mes).first()


def _posteriores_fechados(fechamento: FechamentoMes) -> list[FechamentoMes]:
    """Meses imediatamente seguintes que já estão fechados (a cadeia termina no primeiro que não estiver)."""
    encontrados, ano, mes = [], fechamento.ano, fechamento.mes
    while True:
        ano, mes = proximo_mes(ano, mes)
        proximo = FechamentoMes.objects.filter(ano=ano, mes=mes).first()
        if proximo is None or proximo.status != Status.FECHADO:
            return encontrados
        encontrados.append(proximo)


def levantar_pendencias(fechamento: FechamentoMes) -> Pendencias:
    ano, mes = fechamento.ano, fechamento.mes
    n = dias_no_mes(ano, mes)
    funcionarios = funcionarios_do_mes(ano, mes)
    lancados = dict(
        Lancamento.objects.filter(
            funcionario__in=funcionarios, data__range=(date(ano, mes, 1), date(ano, mes, n))
        ).values_list("funcionario").annotate(c=Count("id"))
    )
    em_branco = [n - lancados.get(f.id, 0) for f in funcionarios]
    pend = Pendencias(
        celulas_em_branco=sum(em_branco),
        funcionarios_com_branco=sum(1 for b in em_branco if b),
    )
    for a in apurar_mes(ano, mes):
        if a.resultado.am_sem_direito:
            pend.am_sem_direito.append((a.funcionario, a.resultado.am_sem_direito))
        if a.saldo_inicial_ausente:
            pend.sem_saldo_anterior.append(a.funcionario)
    anterior = _mes_anterior(fechamento)
    if anterior is not None and anterior.status != Status.FECHADO:
        pend.mes_anterior_nao_fechado = anterior
    pend.posteriores_fechados = _posteriores_fechados(fechamento)
    return pend


def _registrar(fechamento, acao, anterior, usuario, justificativa=""):
    EventoFechamento.objects.create(
        fechamento=fechamento, acao=acao, status_anterior=anterior,
        status_novo=fechamento.status, usuario=usuario, justificativa=justificativa.strip(),
    )


def _justificar(texto: str) -> str:
    texto = (texto or "").strip()
    if len(texto) < MIN_JUSTIFICATIVA:
        raise FechamentoErro(
            f"Informe a justificativa (mínimo de {MIN_JUSTIFICATIVA} caracteres): ela fica registrada."
        )
    return texto


def _travar(fechamento: FechamentoMes) -> FechamentoMes:
    """Relê o mês com bloqueio de linha (evita duas pessoas agindo ao mesmo tempo)."""
    return FechamentoMes.objects.select_for_update().get(pk=fechamento.pk)


@transaction.atomic
def conferir(fechamento: FechamentoMes, usuario) -> None:
    fechamento = _travar(fechamento)
    if fechamento.status != Status.ABERTO:
        raise FechamentoErro("Só é possível conferir um mês que está aberto.")
    fechamento.status = Status.CONFERIDO
    fechamento.save()
    _registrar(fechamento, Acao.CONFERIR, Status.ABERTO, usuario)


@transaction.atomic
def devolver(fechamento: FechamentoMes, usuario, justificativa: str) -> None:
    fechamento = _travar(fechamento)
    if fechamento.status != Status.CONFERIDO:
        raise FechamentoErro("Só é possível devolver para correção um mês que está conferido.")
    texto = _justificar(justificativa)
    fechamento.status = Status.ABERTO
    fechamento.save()
    _registrar(fechamento, Acao.DEVOLVER, Status.CONFERIDO, usuario, texto)


@transaction.atomic
def reabrir(fechamento: FechamentoMes, usuario, justificativa: str) -> None:
    fechamento = _travar(fechamento)
    if fechamento.status != Status.FECHADO:
        raise FechamentoErro("Só é possível reabrir um mês que está fechado.")
    texto = _justificar(justificativa)
    fechamento.status = Status.ABERTO
    fechamento.save()
    _registrar(fechamento, Acao.REABRIR, Status.FECHADO, usuario, texto)


@transaction.atomic
def fechar(fechamento: FechamentoMes, usuario, confirmado: bool = False) -> ResultadoFechamento:
    fechamento = _travar(fechamento)
    if fechamento.status != Status.CONFERIDO:
        raise FechamentoErro("Só é possível fechar um mês que já foi conferido.")
    pend = levantar_pendencias(fechamento)
    if pend.mes_anterior_nao_fechado is not None:
        raise FechamentoErro(
            f"Feche antes o mês anterior ({pend.mes_anterior_nao_fechado.referencia}): "
            "o saldo de folga dele alimenta este mês."
        )
    if pend.tem_alertas and not confirmado:
        raise FechamentoErro(
            "Há alertas neste mês (veja a lista). Marque a confirmação de que está ciente para fechar."
        )

    resultado = ResultadoFechamento(saldos_gravados=gravar_saldos(
        fechamento.ano, fechamento.mes, apurar_mes(fechamento.ano, fechamento.mes)))
    fechamento.status = Status.FECHADO
    fechamento.save()
    _registrar(fechamento, Acao.FECHAR, Status.CONFERIDO, usuario)

    # Meses seguintes já fechados dependem do saldo deste mês: recalcula em cadeia.
    for posterior in pend.posteriores_fechados:
        antes = {s.funcionario_id: (s.contador_final, s.pendentes_finais)
                 for s in SaldoFolga.objects.filter(ano=posterior.ano, mes=posterior.mes)}
        apuracoes = apurar_mes(posterior.ano, posterior.mes)
        gravar_saldos(posterior.ano, posterior.mes, apuracoes)
        alterados = sum(
            1 for a in apuracoes
            if antes.get(a.funcionario.id) != (a.resultado.estado_final.contador,
                                               a.resultado.estado_final.pendentes)
        )
        resultado.meses_recalculados.append((posterior, alterados))
        EventoFechamento.objects.create(
            fechamento=posterior, acao=Acao.RECALCULAR, status_anterior=Status.FECHADO,
            status_novo=Status.FECHADO, usuario=usuario,
            justificativa=f"Saldos recalculados após novo fechamento de {fechamento.referencia} "
                          f"({alterados} funcionário(s) com saldo alterado).",
        )
    return resultado
