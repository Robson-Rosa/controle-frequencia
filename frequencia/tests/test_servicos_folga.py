from datetime import date
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from frequencia.models import Equipe, Funcionario, Lancamento, SaldoFolga
from frequencia.servicos import apurar_mes, gravar_saldos, mes_anterior

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def base():
    call_command("loaddata", "equipes", "codigos", verbosity=0)


def novo(re, nome, equipe="A", **kw):
    return Funcionario.objects.create(
        re=re, posto_graduacao="Sd PM", nome=nome, equipe=Equipe.objects.get(nome=equipe), **kw)


def lancar(func, ano, mes, mapa):
    for dia, codigo in mapa.items():
        Lancamento.objects.create(funcionario=func, data=date(ano, mes, dia), codigo_id=codigo)


def escrever(tmp_path, texto):
    arq = tmp_path / "s.csv"
    arq.write_text(texto, encoding="utf-8")
    return str(arq)


def comando(*args):
    saida = StringIO()
    call_command(*args, stdout=saida, stderr=StringIO())
    return saida.getvalue()


def test_mes_anterior():
    assert mes_anterior(2026, 3) == (2026, 2)
    assert mes_anterior(2026, 1) == (2025, 12)


def test_apuracao_usa_o_saldo_do_mes_anterior():
    ana = novo("900005-3", "Ana")
    SaldoFolga.objects.create(funcionario=ana, ano=2025, mes=12, contador_final=12, pendentes_finais=0)
    lancar(ana, 2026, 1, {1: "2", 2: "A", 3: "2"})            # 12 + 2 = 14 no dia 3
    (a,) = apurar_mes(2026, 1)
    assert a.resultado.direitos_surgidos == [date(2026, 1, 3)]
    assert a.resultado.disponivel_desde == date(2026, 1, 4)
    assert a.saldo_inicial_ausente is False


def test_sem_saldo_anterior_comeca_em_zero_e_avisa():
    ana = novo("900005-3", "Ana")
    lancar(ana, 2026, 1, {1: "2"})
    (a,) = apurar_mes(2026, 1)
    assert a.resultado.estado_inicial.contador == 0
    assert a.saldo_inicial_ausente is True


def test_so_equipes_de_12h_entram():
    novo("900005-3", "Ana", "A")
    novo("200555-3", "Beto", "ADMINISTRATIVO")
    novo("300555-3", "Caco", "LTS")
    nomes = [a.funcionario.nome for a in apurar_mes(2026, 1)]
    assert nomes == ["ANA"]


def test_inativo_so_entra_se_tiver_lancamento_no_mes():
    ana = novo("900005-3", "Ana", ativo=False)
    assert apurar_mes(2026, 1) == []
    lancar(ana, 2026, 1, {2: "2"})
    assert len(apurar_mes(2026, 1)) == 1


def test_encadeamento_14o_servico_no_ultimo_dia_vale_no_mes_seguinte():
    ana = novo("900005-3", "Ana")
    lancar(ana, 2026, 1, {d: "2" for d in range(18, 32)})     # o 14º serviço cai no dia 31
    gravar_saldos(2026, 1, apurar_mes(2026, 1))
    (fev,) = apurar_mes(2026, 2)
    assert fev.resultado.estado_inicial.pendentes == 1
    assert fev.resultado.disponivel_desde == date(2026, 2, 1)


def test_gravar_saldos_substitui_o_do_mesmo_mes():
    ana = novo("900005-3", "Ana")
    lancar(ana, 2026, 1, {1: "2"})
    gravar_saldos(2026, 1, apurar_mes(2026, 1))
    lancar(ana, 2026, 1, {2: "2"})
    gravar_saldos(2026, 1, apurar_mes(2026, 1))
    assert SaldoFolga.objects.filter(funcionario=ana, ano=2026, mes=1).count() == 1
    assert SaldoFolga.objects.get(funcionario=ana, ano=2026, mes=1).contador_final == 2


def test_virada_de_ano():
    ana = novo("900005-3", "Ana")
    lancar(ana, 2025, 12, {d: "2" for d in range(1, 8)})
    gravar_saldos(2025, 12, apurar_mes(2025, 12))
    (jan,) = apurar_mes(2026, 1)
    assert jan.resultado.estado_inicial.contador == 7


# ---------------- comando apurar_folga ----------------
def test_comando_mostra_equipe_nome_e_data():
    ana = novo("900005-3", "Ana")
    lancar(ana, 2026, 1, {d: "2" for d in range(1, 15)})
    texto = comando("apurar_folga", "2026", "1")
    assert "[A]" in texto and "ANA" in texto and "15/01" in texto
    assert SaldoFolga.objects.count() == 0             # sem --gravar, nada é gravado


def test_comando_grava_e_encadeia_meses():
    ana = novo("900005-3", "Ana")
    lancar(ana, 2026, 1, {d: "2" for d in range(18, 32)})
    comando("apurar_folga", "2026", "1", "--ate", "2026-03", "--gravar")
    assert SaldoFolga.objects.filter(funcionario=ana).count() == 3
    assert SaldoFolga.objects.get(funcionario=ana, ano=2026, mes=3).pendentes_finais == 1


def test_comando_encadeado_exige_gravar():
    with pytest.raises(CommandError):
        call_command("apurar_folga", "2026", "1", "--ate", "2026-03")


def test_comando_valida_argumentos():
    with pytest.raises(CommandError):
        call_command("apurar_folga", "2026", "13")
    with pytest.raises(CommandError):
        call_command("apurar_folga", "2026", "3", "--ate", "2026-01", "--gravar")
    with pytest.raises(CommandError):
        call_command("apurar_folga", "2026", "1", "--ate", "março", "--gravar")


def test_comando_avisa_am_sem_direito():
    ana = novo("900005-3", "Ana")
    lancar(ana, 2026, 1, {5: "AM"})
    assert "AM sem direito em 05/01" in comando("apurar_folga", "2026", "1")


# ---------------- comando importar_saldos ----------------
def test_importar_saldos_grava_e_alimenta_a_apuracao(tmp_path):
    ana = novo("900005-3", "Ana")
    arq = escrever(tmp_path, "re;contador;pendentes\n900005-3;12;1\n")
    call_command("importar_saldos", arq, "--ano", "2025", "--mes", "12", verbosity=0)
    saldo = SaldoFolga.objects.get(funcionario=ana, ano=2025, mes=12)
    assert (saldo.contador_final, saldo.pendentes_finais) == (12, 1)
    (a,) = apurar_mes(2026, 1)
    assert a.resultado.disponivel_desde == date(2026, 1, 1)


def test_importar_saldos_simular_nao_grava(tmp_path):
    novo("900005-3", "Ana")
    arq = escrever(tmp_path, "re;contador;pendentes\n900005-3;5;0\n")
    call_command("importar_saldos", arq, "--ano", "2025", "--mes", "12", "--simular", verbosity=0)
    assert SaldoFolga.objects.count() == 0


@pytest.mark.parametrize("linha", [
    "999999-9;1;0",        # R.E não cadastrado
    "900005-3;14;0",       # contador fora de 0-13
    "900005-3;-1;0",
    "900005-3;a;0",
    "900005-3;3;-2",
])
def test_importar_saldos_com_erro_nao_grava_nada(tmp_path, linha):
    novo("900005-3", "Ana")
    arq = escrever(tmp_path, f"re;contador;pendentes\n{linha}\n")
    with pytest.raises(CommandError):
        call_command("importar_saldos", arq, "--ano", "2025", "--mes", "12", verbosity=0)
    assert SaldoFolga.objects.count() == 0


def test_importar_saldos_recusa_re_repetido(tmp_path):
    novo("900005-3", "Ana")
    arq = escrever(tmp_path, "re;contador;pendentes\n900005-3;1;0\n900005-3;2;0\n")
    with pytest.raises(CommandError):
        call_command("importar_saldos", arq, "--ano", "2025", "--mes", "12", verbosity=0)
    assert SaldoFolga.objects.count() == 0
