import json
from datetime import date

import pytest
from django.contrib.messages import get_messages
from django.core.management import call_command
from django.urls import reverse

from frequencia.models import Equipe, FechamentoMes, Funcionario, Lancamento

from .helpers import criar_usuario, entrar

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def base():
    call_command("loaddata", "equipes", "codigos", verbosity=0)
    call_command("criar_perfis", verbosity=0)


@pytest.fixture
def equipe_a():
    return Equipe.objects.get(nome="A")


@pytest.fixture
def pessoas(equipe_a):
    f1 = Funcionario.objects.create(re="900005-3", posto_graduacao="Sd PM", nome="Ana", equipe=equipe_a, ordem=1)
    f2 = Funcionario.objects.create(re="900006-4", posto_graduacao="Cb PM", nome="Beto", equipe=equipe_a, ordem=2)
    return f1, f2


@pytest.fixture
def mes():
    return FechamentoMes.objects.create(ano=2026, mes=1, opm="Unidade Exemplo")


@pytest.fixture
def elab(client):
    return entrar(client, criar_usuario("elab", "Elaborador"))


def url_grade(equipe, ano=2026, mes=1):
    return reverse("grade", args=[ano, mes, equipe.id])


def mensagens(resp):
    return [str(m) for m in get_messages(resp.wsgi_request)]


# ---------------- acesso ----------------
def test_anonimo_vai_para_o_login(client, mes, equipe_a):
    for url in ["/frequencia/", url_grade(equipe_a), "/frequencia/novo/"]:
        resp = client.get(url)
        assert resp.status_code == 302 and "/account/login/" in resp.url


@pytest.mark.parametrize("perfil", ["Conferente", "Comandante"])
def test_conferente_e_comandante_so_consultam(client, mes, equipe_a, pessoas, perfil):
    entrar(client, criar_usuario("u", perfil))
    resp = client.get(url_grade(equipe_a))
    assert resp.status_code == 200
    assert b"<select" not in resp.content
    assert client.post(url_grade(equipe_a), {"cel-1-1": "2"}).status_code == 403
    assert Lancamento.objects.count() == 0


def test_administrador_nao_lanca(client, mes, equipe_a, pessoas):
    entrar(client, criar_usuario("adm", "Administrador"))
    assert client.get(url_grade(equipe_a)).status_code == 200
    assert client.post(url_grade(equipe_a), {}).status_code == 403


# ---------------- grade ----------------
def test_grade_mostra_funcionarios_dias_e_indices(client, elab, mes, equipe_a, pessoas):
    ana, _ = pessoas
    for d in (1, 3, 5):
        Lancamento.objects.create(funcionario=ana, data=date(2026, 1, d), codigo_id="2")
    html = client.get(url_grade(equipe_a)).content.decode()
    assert "900005-3" in html and "ANA" in html and "BETO" in html
    assert "QUI" in html and "SÁB" in html and ">31<" in html
    assert 'data-i="da">6<' in html           # 3 serviços de 12h: D.A = 6
    assert 'data-i="aa">3<' in html


def test_get_sem_equipe_redireciona_para_a_primeira(client, elab, mes):
    resp = client.get(reverse("grade", args=[2026, 1]))
    assert resp.status_code == 302
    assert resp.url == reverse("grade", args=[2026, 1, Equipe.objects.first().id])


def test_mes_inexistente_da_404(client, elab, equipe_a):
    assert client.get(url_grade(equipe_a, 2030, 5)).status_code == 404


def test_equipe_inexistente_da_404(client, elab, mes):
    assert client.get(reverse("grade", args=[2026, 1, 9999])).status_code == 404


def test_inativo_so_aparece_se_tiver_lancamento_no_mes(client, elab, mes, equipe_a, pessoas):
    ana, beto = pessoas
    beto.ativo = False
    beto.save()
    assert "BETO" not in client.get(url_grade(equipe_a)).content.decode()
    Lancamento.objects.create(funcionario=beto, data=date(2026, 1, 2), codigo_id="2")
    assert "BETO" in client.get(url_grade(equipe_a)).content.decode()


# ---------------- salvar ----------------
def test_salvar_cria_atualiza_e_apaga(client, elab, mes, equipe_a, pessoas):
    ana, beto = pessoas
    Lancamento.objects.create(funcionario=beto, data=date(2026, 1, 2), codigo_id="2")
    Lancamento.objects.create(funcionario=beto, data=date(2026, 1, 3), codigo_id="A")
    resp = client.post(url_grade(equipe_a), {
        f"cel-{ana.id}-1": "2",          # cria
        f"cel-{ana.id}-2": "am",         # cria (minúsculo é normalizado)
        f"cel-{beto.id}-2": "1",         # atualiza
        f"cel-{beto.id}-3": "",          # apaga
    })
    assert resp.status_code == 302
    assert Lancamento.objects.get(funcionario=ana, data=date(2026, 1, 1)).codigo_id == "2"
    assert Lancamento.objects.get(funcionario=ana, data=date(2026, 1, 2)).codigo_id == "AM"
    assert Lancamento.objects.get(funcionario=beto, data=date(2026, 1, 2)).codigo_id == "1"
    assert not Lancamento.objects.filter(funcionario=beto, data=date(2026, 1, 3)).exists()
    assert "4 alteração" in mensagens(resp)[0]


def test_campo_ausente_nao_apaga_nada(client, elab, mes, equipe_a, pessoas):
    ana, _ = pessoas
    Lancamento.objects.create(funcionario=ana, data=date(2026, 1, 4), codigo_id="2")
    client.post(url_grade(equipe_a), {f"cel-{ana.id}-1": "2"})
    assert Lancamento.objects.filter(funcionario=ana, data=date(2026, 1, 4)).exists()


def test_codigo_invalido_nao_salva_nada(client, elab, mes, equipe_a, pessoas):
    ana, _ = pessoas
    resp = client.post(url_grade(equipe_a), {f"cel-{ana.id}-1": "2", f"cel-{ana.id}-2": "XX"})
    assert resp.status_code == 200
    assert Lancamento.objects.count() == 0
    assert any("inválido" in m for m in mensagens(resp))


def test_funcionario_de_outra_equipe_e_ignorado(client, elab, mes, equipe_a, pessoas):
    outra = Equipe.objects.get(nome="B")
    de_fora = Funcionario.objects.create(re="999999-9", posto_graduacao="Sd PM", nome="Fora", equipe=outra)
    client.post(url_grade(equipe_a), {f"cel-{de_fora.id}-1": "2"})
    assert Lancamento.objects.count() == 0


@pytest.mark.parametrize("status", ["CONFERIDO", "FECHADO"])
def test_mes_nao_aberto_bloqueia_lancamento(client, elab, mes, equipe_a, pessoas, status):
    ana, _ = pessoas
    FechamentoMes.objects.filter(pk=mes.pk).update(status=status)
    assert b"<select" not in client.get(url_grade(equipe_a)).content
    resp = client.post(url_grade(equipe_a), {f"cel-{ana.id}-1": "2"})
    assert resp.status_code == 302
    assert Lancamento.objects.count() == 0
    assert any("não está aberto" in m or "não é possível" in m for m in mensagens(resp))


def test_historico_registra_quem_alterou(client, elab, mes, equipe_a, pessoas):
    ana, _ = pessoas
    client.post(url_grade(equipe_a), {f"cel-{ana.id}-1": "2"})
    lanc = Lancamento.objects.get(funcionario=ana)
    assert lanc.history.first().history_user == elab


# ---------------- API de índices ----------------
def chamar_api(client, codigos, ano=2026, mes=1):
    return client.post(reverse("api_indices"),
                       data=json.dumps({"ano": ano, "mes": mes, "codigos": codigos}),
                       content_type="application/json")


def test_api_indices(client, elab):
    codigos = [""] * 31
    codigos[0:3] = ["2", "1", "0"]
    codigos[10:15] = ["CV"] * 5
    codigos[25:31] = ["AUS"] * 6
    dados = chamar_api(client, codigos).json()
    assert dados == {"da": 3, "aa": 3, "ale": 20, "gap": 25, "ins": 25}


def test_api_recusa_codigo_invalido_e_tamanho_errado(client, elab):
    assert chamar_api(client, ["ZZ"] + [""] * 30).status_code == 400
    assert chamar_api(client, ["2"] * 10).status_code == 400
    assert chamar_api(client, [""] * 31, mes=13).status_code == 400


def test_api_so_aceita_post_e_exige_login(client):
    assert client.get(reverse("api_indices")).status_code in (302, 405)
    assert chamar_api(client, [""] * 31).status_code == 302


# ---------------- meses e cabeçalho ----------------
def test_elaborador_cria_mes_com_cabecalho(client, elab):
    resp = client.post("/frequencia/novo/", {
        "ano": 2026, "mes": 2, "opm": "Unidade Exemplo", "cod_opm": "000000000",
        "local": "Quartel em Cotia", "elaborador_nome": "Fulana", "elaborador_funcao": "Aux P/1",
        "conferente_nome": "Beltrano", "conferente_funcao": "Enc ADM",
        "comandante_nome": "Ciclano", "comandante_funcao": "Cmt Cia",
    })
    assert resp.status_code == 302
    novo = FechamentoMes.objects.get(ano=2026, mes=2)
    assert novo.status == "ABERTO" and novo.comandante_nome == "Ciclano"


def test_novo_mes_sugere_o_cabecalho_do_ultimo(client, elab, mes):
    html = client.get("/frequencia/novo/").content.decode()
    assert "Unidade Exemplo" in html


def test_mes_duplicado_e_recusado(client, elab, mes):
    resp = client.post("/frequencia/novo/", {"ano": 2026, "mes": 1})
    assert resp.status_code == 200
    assert FechamentoMes.objects.filter(ano=2026, mes=1).count() == 1


def test_comandante_nao_cria_mes(client, mes):
    entrar(client, criar_usuario("cmd", "Comandante"))
    assert client.get("/frequencia/novo/").status_code == 403


def test_elaborador_edita_cabecalho_so_com_mes_aberto(client, elab, mes):
    url = reverse("cabecalho", args=[2026, 1])
    client.post(url, {"opm": "NOVA OPM", "cod_opm": "", "local": ""})
    mes.refresh_from_db()
    assert mes.opm == "NOVA OPM"
    FechamentoMes.objects.filter(pk=mes.pk).update(status="FECHADO")
    resp = client.post(url, {"opm": "OUTRA", "cod_opm": "", "local": ""})
    mes.refresh_from_db()
    assert mes.opm == "NOVA OPM" and resp.status_code == 302


def test_lista_de_meses(client, elab, mes):
    html = client.get("/frequencia/").content.decode()
    assert "Janeiro de 2026" in html and "Aberto" in html
