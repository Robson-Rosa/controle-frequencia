"""
Motor de regras do Controle de Frequência e do Direito a Folga Mensal.

Módulo puro (sem Django, sem banco), para ser testado de forma isolada.
Regras confirmadas:
  - Só o código "2" (serviço de 12h) soma na contagem.
  - Códigos "0" e "1" não contam e não interrompem.
  - A, AM, DS, DR: interrompem (valem 0), mantendo o contador atual.
  - F, LPA, LTS, CV e AUS (ausente): interrompem e reiniciam o contador em 0.
  - Ao chegar em 14 serviços surge 1 direito de folga mensal e o contador
    volta a 0 (o próximo serviço de 12h conta como 1).
  - AM consome 1 direito acumulado. Direitos pendentes se acumulam.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta

LIMITE_SERVICOS = 14

CODIGOS_VALIDOS = {"0", "1", "2", "A", "AM", "F", "LPA", "DS", "LTS", "CV", "DR", "AUS"}
VALOR_NUMERICO = {"0": 0, "1": 1, "2": 2}
CODIGOS_PAUSA = {"A", "AM", "DS", "DR"}
CODIGOS_ZERAM = {"F", "LPA", "LTS", "CV", "AUS"}

EQUIPES_REGIME_12H = {
    "A", "B", "C", "D",
    "INTERMEDIÁRIA A/B", "INTERMEDIÁRIA C/D", "RPM",
}


class CodigoInvalido(ValueError):
    pass


@dataclass(frozen=True)
class RegraCodigo:
    """Como um código de lançamento se comporta no cálculo.

    valor:  número usado em D.A e A.A (None = código não numérico).
    efeito: "SOMA" (conta serviço de 12h), "NENHUM", "PAUSA" (interrompe sem zerar)
            ou "ZERA" (interrompe e zera o contador).
    """
    valor: int | None
    efeito: str


def _tabela_padrao() -> dict[str, RegraCodigo]:
    tabela = {c: RegraCodigo(None, "NENHUM") for c in CODIGOS_VALIDOS}
    for c, v in VALOR_NUMERICO.items():
        tabela[c] = RegraCodigo(v, "SOMA" if c == "2" else "NENHUM")
    for c in CODIGOS_PAUSA:
        tabela[c] = RegraCodigo(None, "PAUSA")
    for c in CODIGOS_ZERAM:
        tabela[c] = RegraCodigo(None, "ZERA")
    return tabela


TABELA_PADRAO = _tabela_padrao()


# --------------------------------------------------------------------------
# Índices da planilha de frequência
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Indices:
    da: int    # D.A: soma dos números lançados
    aa: int    # A.A: cada número lançado conta como 1 unidade
    ale: int   # dias do mês - dias de ausência - dias de CV
    gap: int   # dias do mês - dias de ausência
    ins: int   # dias do mês - dias de ausência


def dias_no_mes(ano: int, mes: int) -> int:
    return calendar.monthrange(ano, mes)[1]


def calcular_indices(ano: int, mes: int, lancamentos: dict[date, str],
                     tabela: dict[str, RegraCodigo] | None = None) -> Indices:
    """lancamentos: {data: codigo}. Valida cada código e calcula os índices.

    Regras (confirmadas pelo modelo atual da planilha):
      - D.A soma os números lançados (0, 1 e 2); A.A conta cada número como 1;
      - GAP e INS = dias do mês - dias de ausência (AUS);
      - ALE = GAP - dias de convalescência (CV);
      - F (férias) e LTS não reduzem nenhum dos três.
    """
    tabela = tabela or TABELA_PADRAO
    da = aa = ausencia = convalescenca = 0
    for data, codigo in lancamentos.items():
        regra = tabela.get(codigo)
        if regra is None:
            raise CodigoInvalido(f"Código inválido '{codigo}' em {data:%d/%m/%Y}")
        if regra.valor is not None:
            da += regra.valor
            aa += 1
        elif codigo == "AUS":
            ausencia += 1
        elif codigo == "CV":
            convalescenca += 1
    gap = dias_no_mes(ano, mes) - ausencia
    return Indices(da=da, aa=aa, ale=gap - convalescenca, gap=gap, ins=gap)


# --------------------------------------------------------------------------
# Direito a folga mensal
# --------------------------------------------------------------------------
@dataclass
class EstadoFolga:
    """Estado que atravessa a virada de mês (gravado no fechamento)."""
    contador: int = 0     # serviços de 12h acumulados (0 a 13)
    pendentes: int = 0    # direitos adquiridos e ainda não usados


@dataclass
class ResultadoFolga:
    inicio_mes: date
    estado_inicial: EstadoFolga = field(default_factory=EstadoFolga)
    # dia em que o funcionário cumpriu o 14º serviço
    direitos_surgidos: list[date] = field(default_factory=list)
    # dia seguinte ao 14º serviço: a partir dele a folga pode ser tirada
    # (se o 14º serviço foi no último dia do mês, cai no dia 1 do mês seguinte)
    direitos_a_partir_de: list[date] = field(default_factory=list)
    folgas_usadas: list[date] = field(default_factory=list)      # dias de AM que consumiram direito
    am_sem_direito: list[date] = field(default_factory=list)     # AM lançada sem saldo (alerta)
    contador_por_dia: dict[date, int] = field(default_factory=dict)
    pendentes_por_dia: dict[date, int] = field(default_factory=dict)  # disponíveis naquele dia
    estado_final: EstadoFolga = field(default_factory=EstadoFolga)

    @property
    def disponivel_desde(self) -> date | None:
        """Primeiro dia DESTE mês em que há folga disponível.

        Direito que já vinha pendente do mês anterior vale desde o dia 1;
        caso contrário, é o dia seguinte ao 14º serviço, se cair neste mês.
        """
        if self.estado_inicial.pendentes > 0:
            return self.inicio_mes
        for data in self.direitos_a_partir_de:
            if data.year == self.inicio_mes.year and data.month == self.inicio_mes.month:
                return data
        return None


def calcular_folga(
    ano: int,
    mes: int,
    lancamentos: dict[date, str],
    estado_inicial: EstadoFolga | None = None,
    tabela: dict[str, RegraCodigo] | None = None,
) -> ResultadoFolga:
    tabela = tabela or TABELA_PADRAO
    inicial = estado_inicial or EstadoFolga()
    contador, pendentes = inicial.contador, inicial.pendentes
    res = ResultadoFolga(
        inicio_mes=date(ano, mes, 1),
        estado_inicial=EstadoFolga(inicial.contador, inicial.pendentes),
    )

    for dia in range(1, dias_no_mes(ano, mes) + 1):
        data = date(ano, mes, dia)
        codigo = lancamentos.get(data)
        novo_direito_hoje = False

        if codigo is not None and codigo not in tabela:
            raise CodigoInvalido(f"Código inválido '{codigo}' em {data:%d/%m/%Y}")
        efeito = tabela[codigo].efeito if codigo is not None else "NENHUM"

        if efeito == "ZERA":
            contador = 0                       # reinicia; direitos já adquiridos permanecem
        elif efeito == "SOMA":
            contador += 1
            if contador == LIMITE_SERVICOS:
                pendentes += 1
                novo_direito_hoje = True
                res.direitos_surgidos.append(data)
                res.direitos_a_partir_de.append(data + timedelta(days=1))
                contador = 0                   # o próximo serviço de 12h conta como 1
        elif codigo == "AM":                   # AM é código do sistema: consome direito
            if pendentes > 0:
                pendentes -= 1
                res.folgas_usadas.append(data)
            else:
                res.am_sem_direito.append(data)
        # "0", "1", "A", "DS", "DR" e dia sem lançamento: não alteram o contador

        res.contador_por_dia[data] = contador
        # o direito conquistado hoje só fica disponível a partir de amanhã
        res.pendentes_por_dia[data] = pendentes - (1 if novo_direito_hoje else 0)

    res.estado_final = EstadoFolga(contador=contador, pendentes=pendentes)
    return res
