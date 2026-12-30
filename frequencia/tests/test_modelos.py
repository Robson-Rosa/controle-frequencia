from datetime import date
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction

from frequencia.models import (
    CodigoLancamento,
    Equipe,
    FechamentoMes,
    Funcionario,
    Lancamento,
    SaldoFolga,
)
from frequencia.regras import CODIGOS_VALIDOS, EQUIPES_REGIME_12H

pytestmark = pytest.mark.django_db

CSV_OK = (
    "re;posto_graduacao;nome;equipe;ordem\n"
    "900018-0;1° Sgt PM ;SERVIDOR TESTE 18 ;INT C/D;1\n"
    "900002-a;Cb PM;SERVIDOR TESTE 02;ADMINISTRATIVO;2\n"
    "900020-1;Sd PM;SERVIDOR TESTE 20;ESCOLAR;3\n"
)


@pytest.fixture(autouse=True)
def dados_iniciais():
    call_command("loaddata", "equipes", "codigos", verbosity=0)


@pytest.fixture
def equipe_a():
    return Equipe.objects.get(nome="A")


@pytest.fixture
def funcionario(equipe_a):
    return Funcionario.objects.create(
        re="900005-3", posto_graduacao="Sd PM", nome="Teste", equipe=equipe_a, ordem=1
    )


def escrever(tmp_path, conteudo, nome="f.csv"):
    arq = tmp_path / nome
    arq.write_text(conteudo, encoding="utf-8")
    return str(arq)


# ---------------- dados iniciais ----------------
def test_onze_equipes_e_regime_12h_igual_ao_motor():
    assert Equipe.objects.count() == 11
    do_banco = set(Equipe.objects.filter(regime_12h=True).values_list("nome", flat=True))
    assert do_banco == EQUIPES_REGIME_12H


def test_codigos_iguais_ao_motor():
    codigos = set(CodigoLancamento.objects.values_list("codigo", flat=True))
    assert codigos == CODIGOS_VALIDOS


# ---------------- funcionário ----------------
def test_re_e_normalizado(equipe_a):
    f = Funcionario.objects.create(
        re="  900002-a ", posto_graduacao="1° Sgt  PM ", nome=" fulano  silva ", equipe=equipe_a
    )
    assert f.re == "900002-A"
    assert f.posto_graduacao == "1º Sgt PM"
    assert f.nome == "FULANO SILVA"


def test_re_unico(funcionario, equipe_a):
    with pytest.raises(IntegrityError), transaction.atomic():
        Funcionario.objects.create(
            re="900005-3", posto_graduacao="Cb PM", nome="Outro", equipe=equipe_a
        )


def test_equipe_com_funcionarios_nao_pode_ser_apagada(funcionario, equipe_a):
    from django.db.models import ProtectedError
    with pytest.raises(ProtectedError):
        equipe_a.delete()


# ---------------- lançamento ----------------
def test_um_lancamento_por_funcionario_por_dia(funcionario):
    Lancamento.objects.create(funcionario=funcionario, data=date(2026, 1, 5), codigo_id="2")
    with pytest.raises(IntegrityError), transaction.atomic():
        Lancamento.objects.create(funcionario=funcionario, data=date(2026, 1, 5), codigo_id="A")


def test_lancamento_com_codigo_inexistente_e_recusado(funcionario):
    with pytest.raises(IntegrityError), transaction.atomic():
        Lancamento.objects.create(funcionario=funcionario, data=date(2026, 1, 5), codigo_id="XX")
        connection.check_constraints()  # o SQLite só confere chaves estrangeiras ao final


def test_historico_registra_alteracao(funcionario):
    lanc = Lancamento.objects.create(funcionario=funcionario, data=date(2026, 1, 5), codigo_id="2")
    lanc.codigo_id = "A"
    lanc.save()
    assert lanc.history.count() == 2


# ---------------- fechamento e saldo ----------------
def test_um_fechamento_por_mes():
    FechamentoMes.objects.create(ano=2026, mes=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        FechamentoMes.objects.create(ano=2026, mes=1)


def test_um_saldo_por_funcionario_por_mes(funcionario):
    SaldoFolga.objects.create(funcionario=funcionario, ano=2026, mes=1, contador_final=3)
    with pytest.raises(IntegrityError), transaction.atomic():
        SaldoFolga.objects.create(funcionario=funcionario, ano=2026, mes=1)


# ---------------- importação ----------------
def test_importacao_limpa_dados_e_preserva_zero_a_esquerda(tmp_path):
    call_command("importar_funcionarios", escrever(tmp_path, CSV_OK), verbosity=0)
    f = Funcionario.objects.get(nome="SERVIDOR TESTE 18")
    assert f.re == "900018-0"
    assert f.posto_graduacao == "1º Sgt PM"
    assert f.equipe.nome == "INTERMEDIÁRIA C/D"
    assert Funcionario.objects.get(re="900002-A").nome == "SERVIDOR TESTE 02"
    assert Funcionario.objects.get(nome="SERVIDOR TESTE 20").equipe.nome == "RONDA ESCOLAR"


def test_importacao_e_idempotente(tmp_path):
    arq = escrever(tmp_path, CSV_OK)
    call_command("importar_funcionarios", arq, verbosity=0)
    call_command("importar_funcionarios", arq, verbosity=0)
    assert Funcionario.objects.count() == 3


def test_importacao_simulada_nao_grava(tmp_path):
    call_command("importar_funcionarios", escrever(tmp_path, CSV_OK), "--simular", verbosity=0)
    assert Funcionario.objects.count() == 0


def test_importacao_com_erro_nao_grava_nada(tmp_path):
    ruim = CSV_OK + "555555-5;Sd PM;ZE;EQUIPE-INEXISTENTE;4\n"
    with pytest.raises(CommandError):
        call_command("importar_funcionarios", escrever(tmp_path, ruim), verbosity=0)
    assert Funcionario.objects.count() == 0


def test_importacao_recusa_re_repetido_e_invalido(tmp_path):
    ruim = CSV_OK + "900018-0;Sd PM;REPETIDO;A;9\n" + "12;Sd PM;CURTO;A;10\n"
    with pytest.raises(CommandError):
        call_command("importar_funcionarios", escrever(tmp_path, ruim), verbosity=0)
    assert Funcionario.objects.count() == 0


def test_importacao_exige_colunas(tmp_path):
    with pytest.raises(CommandError):
        call_command("importar_funcionarios", escrever(tmp_path, "re;nome\n1;2\n"), verbosity=0)


ARQUIVO_TESTE = Path(__file__).resolve().parents[2] / "dados_teste" / "funcionarios_teste.csv"


@pytest.mark.skipif(not ARQUIVO_TESTE.exists(), reason="dados_teste/funcionarios_teste.csv ausente")
def test_importacao_do_arquivo_de_teste_cadastra_23():
    call_command("importar_funcionarios", str(ARQUIVO_TESTE), verbosity=0)
    assert Funcionario.objects.count() == 23
    assert Funcionario.objects.filter(equipe__nome="A").count() == 4


# ---------------- painel administrativo ----------------
def test_admin_exige_login(client):
    resp = client.get("/admin/", follow=True)
    assert "/account/login/" in resp.redirect_chain[-1][0]


def test_admin_abre_todas_as_telas(client, funcionario):
    from django.contrib.auth import get_user_model
    from django_otp.oath import totp
    from django_otp.plugins.otp_totp.models import TOTPDevice

    senha = "senha-de-teste-bem-longa-91"
    root = get_user_model().objects.create_superuser("root", password=senha)
    disp = TOTPDevice.objects.create(user=root, name="default", confirmed=True)
    client.post("/account/login/", {"login_view-current_step": "auth",
                                    "auth-username": "root", "auth-password": senha})
    token = f"{totp(disp.bin_key, step=disp.step, t0=disp.t0, digits=disp.digits):06d}"
    client.post("/account/login/", {"login_view-current_step": "token",
                                    "token-otp_token": token})
    for modelo in ["equipe", "funcionario", "codigolancamento", "lancamento",
                   "fechamentomes", "saldofolga"]:
        resp = client.get(f"/admin/frequencia/{modelo}/")
        assert resp.status_code == 200, modelo
