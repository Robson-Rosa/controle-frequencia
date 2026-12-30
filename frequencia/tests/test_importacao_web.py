
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse

from frequencia import importacao
from frequencia.models import Equipe, FechamentoMes, Funcionario, RegistroAuditoria, SaldoFolga

from .helpers import criar_usuario, entrar

pytestmark = pytest.mark.django_db

CSV = ("re;posto_graduacao;nome;equipe;ordem\n"
       "900018-0;1º sgt pm;fredo;INT C/D;1\n"
       "900005-3;Sd PM;Ana;A;2\n")


@pytest.fixture(autouse=True)
def base():
    call_command("loaddata", "equipes", "codigos", verbosity=0)
    call_command("criar_perfis", verbosity=0)


def arquivo(texto, nome="dados.csv", codificacao="utf-8"):
    return SimpleUploadedFile(nome, texto.encode(codificacao), content_type="text/csv")


def adm(client):
    user = criar_usuario("adm", "Administrador")
    entrar(client, user)
    return user


def conferir(client, tipo, texto, **extra):
    return client.post(reverse("importar_dados", args=(tipo,)),
                       {"acao": "conferir", "arquivo": arquivo(texto), **extra})


def gravar(client, tipo, texto, **extra):
    return client.post(reverse("importar_dados", args=(tipo,)),
                       {"acao": "gravar", "conteudo": texto, **extra}, follow=True)


# ------------------------------------------------------------ funcionários
def test_conferir_mostra_previa_e_nao_grava(client):
    adm(client)
    r = conferir(client, "funcionarios", CSV)
    html = r.content.decode()
    assert r.status_code == 200 and "Prévia da importação" in html and "FREDO" in html
    assert "Confirmar e gravar" in html and Funcionario.objects.count() == 0


def test_confirmar_grava_audita_e_volta_ao_inicio(client):
    adm(client)
    r = gravar(client, "funcionarios", CSV)
    assert "Importação concluída: 2 novo(s)" in r.content.decode()
    assert Funcionario.objects.get(re="900018-0").nome == "FREDO"
    reg = RegistroAuditoria.objects.get(acao="IMPORTACAO")
    assert reg.nome_usuario == "adm" and "2 novo(s)" in reg.detalhe


def test_reimportar_marca_sem_mudanca_e_atualiza_so_o_que_mudou(client):
    adm(client)
    gravar(client, "funcionarios", CSV)
    alterado = CSV.replace("Sd PM;Ana;A;2", "Cb PM;Ana;B;2")
    html = conferir(client, "funcionarios", alterado).content.decode()
    assert "1</strong> a atualizar" in html and "1</strong> sem mudança" in html


def test_erros_bloqueiam_gravacao_e_listam_linhas(client):
    adm(client)
    ruim = CSV + "555555-5;Sd PM;ZE;INEXISTENTE;4\n12;Sd PM;CURTO;A;5\n"
    html = conferir(client, "funcionarios", ruim).content.decode()
    assert "2 erro(s)" in html and "equipe desconhecida" in html and "Confirmar e gravar" not in html
    gravar(client, "funcionarios", ruim)
    assert Funcionario.objects.count() == 0


def test_aceita_csv_do_excel_em_windows_1252_e_virgula(client):
    adm(client)
    texto = CSV.replace(";", ",").replace("fredo", "JOSÉ AÇÃO")
    r = client.post(reverse("importar_dados", args=("funcionarios",)),
                    {"acao": "conferir", "arquivo": arquivo(texto, codificacao="cp1252")})
    assert "JOSÉ AÇÃO" in r.content.decode()


def test_colunas_ausentes_e_arquivo_invalido(client):
    adm(client)
    html = client.post(reverse("importar_dados", args=("funcionarios",)),
                       {"acao": "conferir", "arquivo": arquivo("re;nome\n1;2\n")}, follow=True).content.decode()
    assert "Colunas ausentes" in html
    r = client.post(reverse("importar_dados", args=("funcionarios",)), {"acao": "conferir"})
    assert "Escolha o arquivo" in r.content.decode()
    binario = SimpleUploadedFile("x.csv", b"\x00\x01\x02")
    r = client.post(reverse("importar_dados", args=("funcionarios",)), {"acao": "conferir", "arquivo": binario})
    assert "não parece ser um CSV" in r.content.decode()


def test_arquivo_grande_demais_e_recusado(client):
    adm(client)
    grande = "re;posto_graduacao;nome;equipe;ordem\n" + "x" * (importacao.TAMANHO_MAXIMO + 10)
    r = client.post(reverse("importar_dados", args=("funcionarios",)), {"acao": "conferir", "arquivo": arquivo(grande)})
    assert "grande demais" in r.content.decode()


# ------------------------------------------------------------ saldos
def test_saldos_previa_gravacao_e_valor_atual(client):
    adm(client)
    Funcionario.objects.create(re="900005-3", posto_graduacao="Sd PM", nome="ANA", equipe=Equipe.objects.get(nome="A"))
    texto = "re;contador;pendentes\n900005-3;12;1\n"
    html = conferir(client, "saldos", texto, ano=2025, mes=12).content.decode()
    assert "1</strong> novo(s)" in html and SaldoFolga.objects.count() == 0
    gravar(client, "saldos", texto, ano=2025, mes=12)
    s = SaldoFolga.objects.get()
    assert (s.ano, s.mes, s.contador_final, s.pendentes_finais) == (2025, 12, 12, 1)
    html = conferir(client, "saldos", "re;contador;pendentes\n900005-3;3;0\n", ano=2025, mes=12).content.decode()
    assert "12 / 1" in html and "a atualizar" in html
    assert "(12/2025)" in RegistroAuditoria.objects.get(acao="IMPORTACAO").detalhe


def test_saldos_recusa_mes_fechado_e_dados_invalidos(client):
    adm(client)
    Funcionario.objects.create(re="900005-3", posto_graduacao="Sd PM", nome="ANA", equipe=Equipe.objects.get(nome="A"))
    FechamentoMes.objects.create(ano=2025, mes=12, status=FechamentoMes.Status.FECHADO)
    r = conferir(client, "saldos", "re;contador;pendentes\n900005-3;1;0\n", ano=2025, mes=12)
    assert "está fechado" in r.content.decode()
    for linha in ("999999-9;1;0", "900005-3;14;0", "900005-3;a;0", "900005-3;1;-1"):
        r = conferir(client, "saldos", f"re;contador;pendentes\n{linha}\n", ano=2025, mes=11)
        assert "erro(s)" in r.content.decode()
    r = conferir(client, "saldos", "re;contador;pendentes\n900005-3;1;0\n", ano="", mes="")
    assert "Informe o ano e o mês" in r.content.decode()
    assert SaldoFolga.objects.count() == 0


# ------------------------------------------------------------ permissões e modelo
@pytest.mark.parametrize("perfil", ["Elaborador", "Conferente", "Comandante"])
def test_outros_perfis_nao_importam(client, perfil):
    entrar(client, criar_usuario("u", perfil))
    assert client.get(reverse("importar_inicio")).status_code == 403
    assert client.get(reverse("importar_dados", args=("funcionarios",))).status_code == 403
    assert client.post(reverse("importar_dados", args=("saldos",)), {"acao": "gravar", "conteudo": "x"}).status_code == 403
    assert client.get(reverse("importar_modelo", args=("funcionarios",))).status_code == 403


def test_exige_login_e_tipo_desconhecido(client):
    assert client.get(reverse("importar_inicio")).status_code == 302
    adm(client)
    assert client.get(reverse("importar_dados", args=("outra-coisa",))).status_code == 404


def test_modelo_baixavel_e_inicio_lista_as_duas(client):
    adm(client)
    r = client.get(reverse("importar_modelo", args=("saldos",)))
    assert r.status_code == 200 and r["Cache-Control"] == "no-store"
    assert r.content.decode("utf-8-sig").startswith("re;contador;pendentes")
    html = client.get(reverse("importar_inicio")).content.decode()
    assert "Importar funcionários" in html and "Importar saldos de folga" in html
    assert "Importar dados" in client.get(reverse("painel")).content.decode()


def test_modelo_de_funcionarios_e_aceito_pelo_proprio_importador():
    r = importacao.importar_funcionarios(importacao.MODELO_FUNCIONARIOS, gravar=False)
    assert not r.erros and r.criados == 2


def test_importacao_exige_post_para_gravar_e_csrf(client):
    adm(client)
    assert client.get(reverse("importar_dados", args=("funcionarios",))).status_code == 200
    from django.test import Client
    c = Client(enforce_csrf_checks=True)
    entrar(c, criar_usuario("x", "Administrador"))
    assert c.post(reverse("importar_dados", args=("funcionarios",)), {"acao": "gravar", "conteudo": CSV}).status_code == 403
