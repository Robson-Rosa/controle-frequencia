from datetime import date

import pytest

from frequencia.regras import (
    CodigoInvalido,
    EstadoFolga,
    calcular_folga,
    calcular_indices,
)

ANO, MES = 2026, 12


def lanc(mapa):
    """{dia: codigo} -> {date: codigo}"""
    return {date(ANO, MES, d): c for d, c in mapa.items()}


# ---------------- índices ----------------
def test_indices_basicos():
    ind = calcular_indices(ANO, MES, lanc({1: "2", 2: "1", 3: "0", 4: "A", 5: "F", 6: "F"}))
    assert ind.da == 3          # 2 + 1 + 0
    assert ind.aa == 3          # o 0 conta como unidade
    assert ind.ale == ind.gap == ind.ins == 31   # F não reduz nada


def test_ausencia_reduz_gap_e_ins_e_cv_reduz_so_ale():
    mapa = {d: "AUS" for d in range(20, 32)}      # 12 dias ausente
    mapa.update({d: "CV" for d in range(1, 8)})   # 7 dias de CV
    ind = calcular_indices(ANO, MES, lanc(mapa))
    assert ind.gap == ind.ins == 19
    assert ind.ale == 12


def test_lts_o_mes_inteiro_nao_reduz_indices():
    ind = calcular_indices(ANO, MES, lanc({d: "LTS" for d in range(1, 32)}))
    assert (ind.da, ind.aa, ind.ale, ind.gap, ind.ins) == (0, 0, 31, 31, 31)


def test_ausente_o_mes_inteiro_zera_tudo():
    ind = calcular_indices(ANO, MES, lanc({d: "AUS" for d in range(1, 32)}))
    assert (ind.ale, ind.gap, ind.ins) == (0, 0, 0)


def test_aus_zera_o_contador_de_folga():
    mapa = {d: "2" for d in range(1, 11)}
    mapa[11] = "AUS"
    r = calcular_folga(ANO, MES, lanc(mapa))
    assert r.estado_final.contador == 0


def test_codigo_invalido():
    with pytest.raises(CodigoInvalido):
        calcular_indices(ANO, MES, lanc({1: "X"}))


# ---------------- direito a folga ----------------
def test_14_servicos_geram_direito_no_14o_dia():
    r = calcular_folga(ANO, MES, lanc({d: "2" for d in range(1, 15)}))
    assert r.direitos_surgidos == [date(ANO, MES, 14)]
    assert r.disponivel_desde == date(ANO, MES, 15)       # dia seguinte ao 14º serviço
    assert r.estado_final == EstadoFolga(contador=0, pendentes=1)


def test_13_servicos_nao_geram_direito():
    r = calcular_folga(ANO, MES, lanc({d: "2" for d in range(1, 14)}))
    assert r.disponivel_desde is None
    assert r.estado_final.contador == 13


def test_contagem_reinicia_em_1_apos_o_14o():
    mapa = {d: "2" for d in range(1, 16)}   # 15 serviços
    r = calcular_folga(ANO, MES, lanc(mapa))
    assert r.estado_final == EstadoFolga(contador=1, pendentes=1)


def test_codigos_0_e_1_nao_contam_nem_interrompem():
    mapa = {d: "2" for d in range(1, 8)}
    mapa.update({8: "1", 9: "0"})
    mapa.update({d: "2" for d in range(10, 17)})   # 7 + 7 = 14
    r = calcular_folga(ANO, MES, lanc(mapa))
    assert r.disponivel_desde == date(ANO, MES, 17)


@pytest.mark.parametrize("pausa", ["A", "DS", "DR"])
def test_pausas_mantem_o_contador(pausa):
    mapa = {d: "2" for d in range(1, 8)}
    mapa[8] = pausa
    mapa.update({d: "2" for d in range(9, 16)})    # 7 + 7 = 14
    r = calcular_folga(ANO, MES, lanc(mapa))
    assert r.disponivel_desde == date(ANO, MES, 16)


@pytest.mark.parametrize("zera", ["F", "LPA", "LTS", "CV"])
def test_zeradores_reiniciam_o_contador(zera):
    mapa = {d: "2" for d in range(1, 11)}          # 10 serviços
    mapa[11] = zera
    mapa.update({d: "2" for d in range(12, 18)})   # 6 serviços
    r = calcular_folga(ANO, MES, lanc(mapa))
    assert r.disponivel_desde is None
    assert r.estado_final.contador == 6


def test_zerador_nao_apaga_direito_ja_adquirido():
    mapa = {d: "2" for d in range(1, 15)}          # direito no dia 14
    mapa[15] = "F"
    r = calcular_folga(ANO, MES, lanc(mapa))
    assert r.estado_final == EstadoFolga(contador=0, pendentes=1)


def test_am_consome_direito_e_mostra_saldo():
    mapa = {d: "2" for d in range(1, 15)}
    mapa[16] = "AM"
    r = calcular_folga(ANO, MES, lanc(mapa))
    assert r.folgas_usadas == [date(ANO, MES, 16)]
    assert r.pendentes_por_dia[date(ANO, MES, 15)] == 1
    assert r.pendentes_por_dia[date(ANO, MES, 16)] == 0


def test_am_sem_direito_gera_alerta():
    r = calcular_folga(ANO, MES, lanc({5: "AM"}))
    assert r.am_sem_direito == [date(ANO, MES, 5)]
    assert r.estado_final.pendentes == 0


def test_virada_de_mes_usa_estado_inicial():
    # chegou ao dia 31 do mês anterior com 12 serviços; precisa de mais 2
    r = calcular_folga(ANO, MES, lanc({1: "2", 2: "2"}), EstadoFolga(contador=12, pendentes=0))
    assert r.disponivel_desde == date(ANO, MES, 3)


def test_direito_pendente_acumula_entre_meses():
    r = calcular_folga(ANO, MES, {}, EstadoFolga(contador=3, pendentes=2))
    assert r.estado_final == EstadoFolga(contador=3, pendentes=2)


def test_dois_direitos_no_mesmo_mes():
    estado = EstadoFolga(contador=13, pendentes=0)
    mapa = {d: "2" for d in range(1, 16)}          # 1 completa o 14º; depois mais 14 => 15 dias
    r = calcular_folga(ANO, MES, lanc(mapa), estado)
    assert len(r.direitos_surgidos) == 2


# ---------------- regras de disponibilidade (dia seguinte ao 14º serviço) ----------------
def test_pendentes_por_dia_so_conta_o_direito_a_partir_do_dia_seguinte():
    r = calcular_folga(ANO, MES, lanc({d: "2" for d in range(1, 15)}))
    assert r.pendentes_por_dia[date(ANO, MES, 14)] == 0
    assert r.pendentes_por_dia[date(ANO, MES, 15)] == 1


def test_14o_servico_no_ultimo_dia_do_mes_vale_no_mes_seguinte():
    r = calcular_folga(ANO, MES, lanc({d: "2" for d in range(18, 32)}))   # 14 serviços, o 14º no dia 31
    assert r.direitos_surgidos == [date(ANO, MES, 31)]
    assert r.direitos_a_partir_de == [date(ANO + 1, 1, 1)]
    assert r.disponivel_desde is None                     # ainda não há folga disponível em dezembro
    assert r.estado_final == EstadoFolga(contador=0, pendentes=1)  # mas o saldo segue para janeiro


def test_direito_pendente_do_mes_anterior_vale_desde_o_dia_1():
    r = calcular_folga(ANO, MES, {}, EstadoFolga(contador=3, pendentes=1))
    assert r.disponivel_desde == date(ANO, MES, 1)


def test_dois_direitos_listam_as_duas_datas():
    r = calcular_folga(ANO, MES, lanc({d: "2" for d in range(1, 16)}), EstadoFolga(contador=13, pendentes=0))
    assert r.direitos_a_partir_de == [date(ANO, MES, 2), date(ANO, MES, 16)]
