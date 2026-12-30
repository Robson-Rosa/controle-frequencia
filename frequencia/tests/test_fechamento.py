from datetime import date
from unittest import mock

import pytest
from django.contrib.admin.sites import site as admin_site
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import RequestFactory
from django.urls import reverse

from frequencia import fechamento as fluxo
from frequencia.models import (
    Equipe,
    EventoFechamento,
    FechamentoMes,
    Funcionario,
    Lancamento,
    MesNaoAbertoErro,
    SaldoFolga,
)
from frequencia.planilhas import gerar_folga_csv

from .helpers import criar_usuario, entrar

pytestmark = pytest.mark.django_db
S = FechamentoMes.Status


@pytest.fixture(autouse=True)
def base():
    call_command("loaddata", "equipes", "codigos", verbosity=0)
    call_command("criar_perfis", verbosity=0)


@pytest.fixture
def ana():
    return Funcionario.objects.create(
        re="900005-3", posto_graduacao="Sd PM", nome="ANA", equipe=Equipe.objects.get(nome="A"))


@pytest.fixture
def usuarios(client):
    return {p: criar_usuario(p.lower(), p) for p in ("Elaborador", "Conferente", "Comandante", "Administrador")}


def mes(ano, m, status=S.ABERTO):
    return FechamentoMes.objects.create(ano=ano, mes=m, opm="Unidade Exemplo", status=status)


def lancar(f, ano, m, mapa):
    for dia, cod in mapa.items():
        Lancamento.objects.create(funcionario=f, data=date(ano, m, dia), codigo_id=cod)


def saldo(f, ano, m):
    s = SaldoFolga.objects.get(funcionario=f, ano=ano, mes=m)
    return s.contador_final, s.pendentes_finais


def preencher_tudo(f, ano, m, mapa):
    """Lança 'A' em todos os dias não citados, para o mês não ter lacunas."""
    from calendar import monthrange
    for d in range(1, monthrange(ano, m)[1] + 1):
        Lancamento.objects.create(funcionario=f, data=date(ano, m, d), codigo_id=mapa.get(d, "A"))


def fechar_mes(ano, m, usuario):
    f = FechamentoMes.objects.get(ano=ano, mes=m)
    fluxo.conferir(f, usuario)
    return fluxo.fechar(f, usuario, confirmado=True)


# ---------------------------------------------------------------- fluxo
def test_fluxo_completo_grava_saldos(ana, usuarios):
    m = mes(2026, 1)
    SaldoFolga.objects.create(funcionario=ana, ano=2025, mes=12, contador_final=0, pendentes_finais=0)
    preencher_tudo(ana, 2026, 1, {d: "2" for d in range(1, 6)})
    fluxo.conferir(m, usuarios["Conferente"])
    m.refresh_from_db()
    assert m.status == S.CONFERIDO
    res = fluxo.fechar(m, usuarios["Comandante"])
    m.refresh_from_db()
    assert m.status == S.FECHADO and res.saldos_gravados == 1
    assert saldo(ana, 2026, 1) == (5, 0)
    assert [e.acao for e in m.eventos.all()] == ["CONFERIR", "FECHAR"]


def test_transicoes_invalidas(ana, usuarios):
    m = mes(2026, 1)
    u = usuarios["Comandante"]
    for acao in (lambda: fluxo.fechar(m, u), lambda: fluxo.devolver(m, u, "motivo suficiente"),
                 lambda: fluxo.reabrir(m, u, "motivo suficiente")):
        with pytest.raises(fluxo.FechamentoErro):
            acao()
    fluxo.conferir(m, u)
    with pytest.raises(fluxo.FechamentoErro):
        fluxo.conferir(m, u)


def test_devolver_exige_justificativa_e_reabre_para_edicao(ana, usuarios):
    m = mes(2026, 1)
    fluxo.conferir(m, usuarios["Conferente"])
    with pytest.raises(fluxo.FechamentoErro):
        fluxo.devolver(m, usuarios["Conferente"], "curto")
    fluxo.devolver(m, usuarios["Conferente"], "Faltou lançar o dia 10")
    m.refresh_from_db()
    assert m.status == S.ABERTO
    assert m.eventos.last().justificativa == "Faltou lançar o dia 10"


def test_reabrir_exige_justificativa(ana, usuarios):
    m = mes(2026, 1)
    preencher_tudo(ana, 2026, 1, {})
    fechar_mes(2026, 1, usuarios["Comandante"])
    with pytest.raises(fluxo.FechamentoErro):
        fluxo.reabrir(m, usuarios["Comandante"], "   ")
    fluxo.reabrir(m, usuarios["Comandante"], "Correção de lançamento do dia 5")
    m.refresh_from_db()
    assert m.status == S.ABERTO


def test_mes_anterior_precisa_estar_fechado(ana, usuarios):
    mes(2026, 1)
    fev = mes(2026, 2)
    fluxo.conferir(fev, usuarios["Conferente"])
    with pytest.raises(fluxo.FechamentoErro, match="mês anterior"):
        fluxo.fechar(fev, usuarios["Comandante"], confirmado=True)


def test_primeiro_mes_do_sistema_fecha_sem_anterior(ana, usuarios):
    m = mes(2026, 1)
    preencher_tudo(ana, 2026, 1, {})
    fluxo.conferir(m, usuarios["Conferente"])
    fluxo.fechar(m, usuarios["Comandante"], confirmado=True)


def test_alertas_exigem_confirmacao(ana, usuarios):
    m = mes(2026, 1)
    lancar(ana, 2026, 1, {1: "2"})                 # restante em branco + sem saldo anterior
    fluxo.conferir(m, usuarios["Conferente"])
    p = fluxo.levantar_pendencias(m)
    assert p.celulas_em_branco == 30 and p.tem_alertas and p.sem_saldo_anterior == [ana]
    with pytest.raises(fluxo.FechamentoErro, match="ciente"):
        fluxo.fechar(m, usuarios["Comandante"])
    m.refresh_from_db()
    assert m.status == S.CONFERIDO and not SaldoFolga.objects.exists()
    fluxo.fechar(m, usuarios["Comandante"], confirmado=True)


def test_am_sem_direito_e_alerta(ana, usuarios):
    m = mes(2026, 1)
    SaldoFolga.objects.create(funcionario=ana, ano=2025, mes=12, contador_final=0, pendentes_finais=0)
    preencher_tudo(ana, 2026, 1, {5: "AM"})
    p = fluxo.levantar_pendencias(m)
    assert p.am_sem_direito and p.am_sem_direito[0][0] == ana


# ---------------------------------------------------------------- trava do modelo
def test_trava_de_lancamentos_por_status(ana):
    m = mes(2026, 1)
    lanc = Lancamento.objects.create(funcionario=ana, data=date(2026, 1, 3), codigo_id="1")
    for status in (S.CONFERIDO, S.FECHADO):
        FechamentoMes.objects.filter(pk=m.pk).update(status=status)
        with pytest.raises(MesNaoAbertoErro):
            Lancamento.objects.create(funcionario=ana, data=date(2026, 1, 4), codigo_id="1")
        lanc.codigo_id = "2"
        with pytest.raises(MesNaoAbertoErro):
            lanc.save()
        with pytest.raises(MesNaoAbertoErro):
            lanc.delete()
        with pytest.raises(ValidationError):
            lanc.full_clean()
    FechamentoMes.objects.filter(pk=m.pk).update(status=S.ABERTO)
    lanc.codigo_id = "2"
    lanc.save()


def test_trava_aceita_data_como_texto(ana):
    mes(2026, 1, S.FECHADO)
    with pytest.raises(MesNaoAbertoErro):
        Lancamento(funcionario=ana, data="2026-01-04", codigo_id="1").save()


# ---------------------------------------------------------------- cascata
def test_reabrir_e_fechar_recalcula_meses_seguintes(ana, usuarios):
    cmd = usuarios["Comandante"]
    for m in (1, 2, 3):
        mes(2026, m)
    SaldoFolga.objects.create(funcionario=ana, ano=2025, mes=12, contador_final=0, pendentes_finais=0)
    preencher_tudo(ana, 2026, 1, {d: "2" for d in range(19, 32)})     # 13 serviços
    preencher_tudo(ana, 2026, 2, {1: "2"})                            # 14º no dia 1/2
    preencher_tudo(ana, 2026, 3, {})
    for m in (1, 2, 3):
        fechar_mes(2026, m, cmd)
    assert saldo(ana, 2026, 1) == (13, 0)
    assert saldo(ana, 2026, 2) == (0, 1)
    assert saldo(ana, 2026, 3) == (0, 1)

    jan = FechamentoMes.objects.get(ano=2026, mes=1)
    fluxo.reabrir(jan, cmd, "Faltava um serviço do dia 18")
    Lancamento.objects.filter(funcionario=ana, data=date(2026, 1, 18)).update(codigo_id="2")
    fluxo.conferir(jan, cmd)
    res = fluxo.fechar(jan, cmd, confirmado=True)
    assert saldo(ana, 2026, 1) == (0, 1)
    assert [(mm.mes, n) for mm, n in res.meses_recalculados] == [(2, 1), (3, 1)]
    # O serviço do dia 1/2 vira o 1º do novo ciclo: contador 1, 1 direito pendente
    assert saldo(ana, 2026, 2) == (1, 1)
    assert saldo(ana, 2026, 3) == (1, 1)
    assert FechamentoMes.objects.get(ano=2026, mes=2).eventos.filter(acao="RECALCULAR").exists()


def test_cascata_para_no_primeiro_mes_nao_fechado(ana, usuarios):
    cmd = usuarios["Comandante"]
    for m in (1, 2, 3):
        mes(2026, m)
    for m in (1, 2):
        preencher_tudo(ana, 2026, m, {})
        fechar_mes(2026, m, cmd)
    preencher_tudo(ana, 2026, 3, {})                 # março segue aberto
    jan = FechamentoMes.objects.get(ano=2026, mes=1)
    fluxo.reabrir(jan, cmd, "Revisão de lançamentos")
    fluxo.conferir(jan, cmd)
    res = fluxo.fechar(jan, cmd, confirmado=True)
    assert [mm.mes for mm, _ in res.meses_recalculados] == [2]
    assert not SaldoFolga.objects.filter(ano=2026, mes=3).exists()


# ---------------------------------------------------------------- telas e permissões
def test_painel_exige_login(client, ana):
    mes(2026, 1)
    r = client.get(reverse("fechamento", args=(2026, 1)))
    assert r.status_code == 302 and "login" in r.url


def test_acoes_so_aceitam_post(client, ana, usuarios):
    mes(2026, 1)
    entrar(client, usuarios["Comandante"])
    assert client.get(reverse("acao_fechamento", args=(2026, 1, "conferir"))).status_code == 405


def test_acao_desconhecida_404(client, ana, usuarios):
    mes(2026, 1)
    entrar(client, usuarios["Comandante"])
    assert client.post(reverse("acao_fechamento", args=(2026, 1, "apagar"))).status_code == 404


@pytest.mark.parametrize("perfil,acao,permitido", [
    ("Elaborador", "conferir", False), ("Conferente", "conferir", True), ("Comandante", "conferir", False),
    ("Administrador", "conferir", False),
])
def test_permissao_de_conferir(client, ana, usuarios, perfil, acao, permitido):
    m = mes(2026, 1)
    entrar(client, usuarios[perfil])
    r = client.post(reverse("acao_fechamento", args=(2026, 1, acao)))
    m.refresh_from_db()
    assert (r.status_code == 302) is permitido
    assert (m.status == S.CONFERIDO) is permitido


@pytest.mark.parametrize("perfil,esperado", [
    ("Elaborador", False), ("Conferente", False), ("Comandante", True), ("Administrador", False)])
def test_permissao_de_fechar_e_reabrir(client, ana, usuarios, perfil, esperado):
    preencher_tudo(ana, 2026, 1, {})
    m = mes(2026, 1, S.CONFERIDO)
    entrar(client, usuarios[perfil])
    r = client.post(reverse("acao_fechamento", args=(2026, 1, "fechar")), {"confirmo": "1"})
    m.refresh_from_db()
    assert (m.status == S.FECHADO) is esperado
    if not esperado:
        assert r.status_code == 403
    r = client.post(reverse("acao_fechamento", args=(2026, 1, "reabrir")), {"justificativa": "motivo bem claro"})
    m.refresh_from_db()
    assert (m.status == S.ABERTO) is esperado


def test_conferente_pode_devolver(client, ana, usuarios):
    m = mes(2026, 1, S.CONFERIDO)
    entrar(client, usuarios["Conferente"])
    client.post(reverse("acao_fechamento", args=(2026, 1, "devolver")), {"justificativa": "Erro no dia 3"})
    m.refresh_from_db()
    assert m.status == S.ABERTO


def test_elaborador_nao_devolve(client, ana, usuarios):
    m = mes(2026, 1, S.CONFERIDO)
    entrar(client, usuarios["Elaborador"])
    assert client.post(reverse("acao_fechamento", args=(2026, 1, "devolver")),
                       {"justificativa": "tentando devolver"}).status_code == 403


def test_fechar_pela_tela_exige_checkbox_com_alertas(client, ana, usuarios):
    lancar(ana, 2026, 1, {1: "2"})
    m = mes(2026, 1, S.CONFERIDO)
    entrar(client, usuarios["Comandante"])
    url = reverse("acao_fechamento", args=(2026, 1, "fechar"))
    r = client.post(url, follow=True)
    m.refresh_from_db()
    assert m.status == S.CONFERIDO and "ciente" in r.content.decode()
    client.post(url, {"confirmo": "1"})
    m.refresh_from_db()
    assert m.status == S.FECHADO


def test_painel_mostra_botoes_conforme_perfil_e_status(client, ana, usuarios):
    mes(2026, 1)
    entrar(client, usuarios["Conferente"])
    html = client.get(reverse("fechamento", args=(2026, 1))).content.decode()
    assert "Marcar como conferido" in html and "Fechar o mês" not in html


def test_painel_exibe_historico(client, ana, usuarios):
    m = mes(2026, 1)
    fluxo.conferir(m, usuarios["Conferente"])
    entrar(client, usuarios["Comandante"])
    html = client.get(reverse("fechamento", args=(2026, 1))).content.decode()
    assert "conferente" in html and "Histórico" in html


def test_grade_nao_grava_em_mes_travado(client, ana, usuarios):
    """Mês foi conferido enquanto a pessoa editava: nada é salvo e aparece a mensagem."""
    m = mes(2026, 1)
    entrar(client, usuarios["Elaborador"])
    url = reverse("grade", args=(2026, 1, ana.equipe_id))
    with mock.patch.object(Lancamento, "save", side_effect=MesNaoAbertoErro("O mês 01/2026 está conferido.")):
        r = client.post(url, {f"cel-{ana.id}-1": "2"}, follow=True)
    assert r.status_code == 200 and "Nada foi salvo" in r.content.decode()
    assert not Lancamento.objects.exists()


# ---------------------------------------------------------------- admin
def test_admin_status_somente_leitura(usuarios):
    adm = admin_site._registry[FechamentoMes]
    assert "status" in adm.readonly_fields


def test_admin_lancamento_travado_em_mes_fechado(ana, usuarios):
    mes(2026, 1)
    lanc = Lancamento.objects.create(funcionario=ana, data=date(2026, 1, 3), codigo_id="1")
    user = usuarios["Administrador"]
    user.is_superuser = True
    req = RequestFactory().get("/")
    req.user = user
    adm = admin_site._registry[Lancamento]
    assert adm.has_change_permission(req, lanc) and adm.has_delete_permission(req, lanc)
    FechamentoMes.objects.filter(ano=2026, mes=1).update(status=S.FECHADO)
    assert not adm.has_change_permission(req, lanc) and not adm.has_delete_permission(req, lanc)
    assert "delete_selected" not in adm.get_actions(req)


def test_admin_eventos_somente_leitura(usuarios):
    user = usuarios["Administrador"]
    user.is_superuser = True
    req = RequestFactory().get("/")
    req.user = user
    adm = admin_site._registry[EventoFechamento]
    assert not adm.has_add_permission(req) and not adm.has_change_permission(req) \
        and not adm.has_delete_permission(req)


def test_administrador_ve_eventos_pelo_perfil(usuarios):
    assert usuarios["Administrador"].has_perm("frequencia.view_eventofechamento")


# ---------------------------------------------------------------- planilha
def test_planilha_de_folga_avisa_saldo_provisorio(ana):
    mes(2026, 1)                                    # janeiro ainda aberto
    fev = mes(2026, 2)
    lancar(ana, 2026, 2, {1: "2"})
    texto = gerar_folga_csv(fev).decode("utf-8-sig")
    assert "provisório" in texto


def test_planilha_de_folga_sem_aviso_quando_anterior_fechado(ana, usuarios):
    jan = mes(2026, 1)
    preencher_tudo(ana, 2026, 1, {})
    fechar_mes(2026, 1, usuarios["Comandante"])
    fev = mes(2026, 2)
    lancar(ana, 2026, 2, {1: "2"})
    assert "provisório" not in gerar_folga_csv(fev).decode("utf-8-sig")


# ---------------------------------------------------------------- códigos criados pelo administrador
def test_codigo_novo_funciona_na_grade_sem_erro_500(client, ana, usuarios):
    from frequencia.models import CodigoLancamento
    CodigoLancamento.objects.create(codigo="TRE", descricao="Treinamento", efeito_contador="PAUSA", ordem=40)
    CodigoLancamento.objects.create(codigo="3", descricao="Serviço 24h", valor_servico=3,
                                    efeito_contador="NENHUM", ordem=41)
    mes(2026, 1)
    entrar(client, usuarios["Elaborador"])
    url = reverse("grade", args=(2026, 1, ana.equipe_id))
    r = client.post(url, {f"cel-{ana.id}-1": "TRE", f"cel-{ana.id}-2": "3"}, follow=True)
    assert r.status_code == 200 and Lancamento.objects.count() == 2
    assert client.get(url).status_code == 200            # a tela continua abrindo
    resp = client.post(reverse("api_indices"), data={"ano": 2026, "mes": 1,
                       "codigos": ["TRE", "3"] + [""] * 29}, content_type="application/json")
    assert resp.status_code == 200 and resp.json()["da"] == 3 and resp.json()["aa"] == 1


def test_codigo_novo_respeita_o_efeito_na_folga(ana):
    from frequencia.models import CodigoLancamento
    from frequencia.servicos import apurar_mes
    CodigoLancamento.objects.create(codigo="XZ", descricao="Zera contagem", efeito_contador="ZERA", ordem=40)
    CodigoLancamento.objects.create(codigo="XP", descricao="Pausa contagem", efeito_contador="PAUSA", ordem=41)
    lancar(ana, 2026, 1, {1: "2", 2: "2", 3: "XP", 4: "2", 5: "XZ", 6: "2"})
    (a,) = apurar_mes(2026, 1)
    assert a.resultado.contador_por_dia[date(2026, 1, 4)] == 3      # XP pausou sem zerar
    assert a.resultado.estado_final.contador == 1                  # XZ zerou; depois 1 serviço


def test_codigo_de_sistema_nao_pode_ser_apagado_nem_alterado_no_admin(usuarios):
    from frequencia.models import CodigoLancamento
    user = usuarios["Administrador"]
    user.is_superuser = True
    req = RequestFactory().get("/")
    req.user = user
    adm = admin_site._registry[CodigoLancamento]
    sistema = CodigoLancamento.objects.get(codigo="AM")
    novo = CodigoLancamento.objects.create(codigo="tre", descricao="x", efeito_contador="PAUSA")
    assert novo.codigo == "TRE"                                     # sempre maiúsculo
    assert not adm.has_delete_permission(req, sistema) and adm.has_delete_permission(req, novo)
    assert "efeito_contador" in adm.get_readonly_fields(req, sistema)
    assert adm.get_readonly_fields(req, novo) == ()


def test_exclusao_em_massa_de_codigos_removida_e_administrador_nao_exclui(usuarios):
    from frequencia.models import CodigoLancamento
    user = usuarios["Administrador"]
    req = RequestFactory().get("/")
    req.user = user
    adm = admin_site._registry[CodigoLancamento]
    assert "delete_selected" not in adm.get_actions(req)
    assert not user.has_perm("frequencia.delete_codigolancamento")
    assert not user.has_perm("frequencia.delete_funcionario")
