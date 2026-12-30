"""
Teste de regressão com os dados de teste de janeiro/2026 (fictícios):
23 funcionários, preenchidos pelo usuário. Os valores esperados foram
conferidos linha a linha; onde o esperado anotado à mão divergiu, valeu o motor.
"""
import json
from datetime import date
from pathlib import Path

import pytest
from django.core.management import call_command

from frequencia.models import Equipe, Funcionario, Lancamento, SaldoFolga
from frequencia.regras import EstadoFolga, calcular_folga, calcular_indices
from frequencia.servicos import apurar_mes

REFERENCIA = json.loads((Path(__file__).parent / "dados" / "jan2026_referencia.json").read_text(encoding="utf-8"))


def mapa_de(linha):
    return {date(2026, 1, d): c for d, c in enumerate(linha["codigos"], start=1) if c}


@pytest.mark.parametrize("linha", REFERENCIA, ids=[l["nome"] for l in REFERENCIA])
def test_indices_e_folga_do_motor(linha):
    ind = calcular_indices(2026, 1, mapa_de(linha))
    assert (ind.da, ind.aa, ind.ale, ind.gap, ind.ins) == (
        linha["da"], linha["aa"], linha["ale"], linha["gap"], linha["ins"])
    if linha["regime_12h"]:
        r = calcular_folga(2026, 1, mapa_de(linha),
                           EstadoFolga(linha["contador_inicial"], linha["pendentes_iniciais"]))
        assert (r.disponivel_desde.day if r.disponivel_desde else None) == linha["disponivel_desde"]
        assert r.estado_final == EstadoFolga(linha["contador_final"], linha["pendentes_finais"])
        assert [d.day for d in r.folgas_usadas] == linha["folgas_usadas"]
        assert [d.day for d in r.am_sem_direito] == linha["am_sem_direito"]


@pytest.mark.django_db
def test_apuracao_pelo_banco_reproduz_a_referencia():
    call_command("loaddata", "equipes", "codigos", verbosity=0)
    for linha in REFERENCIA:
        f = Funcionario.objects.create(
            re=linha["re"], posto_graduacao="Sd PM", nome=linha["nome"],
            equipe=Equipe.objects.get(nome=linha["equipe"]))
        for data, codigo in mapa_de(linha).items():
            Lancamento.objects.create(funcionario=f, data=data, codigo_id=codigo)
        if linha["contador_inicial"] or linha["pendentes_iniciais"]:
            SaldoFolga.objects.create(funcionario=f, ano=2025, mes=12,
                                      contador_final=linha["contador_inicial"],
                                      pendentes_finais=linha["pendentes_iniciais"])
    esperado = {l["nome"]: l for l in REFERENCIA if l["regime_12h"]}
    apuracoes = apurar_mes(2026, 1)
    assert {a.funcionario.nome for a in apuracoes} == set(esperado)
    for a in apuracoes:
        ref = esperado[a.funcionario.nome]
        r = a.resultado
        assert (r.disponivel_desde.day if r.disponivel_desde else None) == ref["disponivel_desde"], ref["nome"]
        assert r.estado_final == EstadoFolga(ref["contador_final"], ref["pendentes_finais"]), ref["nome"]
