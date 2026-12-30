import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

pytestmark = pytest.mark.django_db

User = get_user_model()
SENHA = "senha-de-teste-bem-longa-91"


@pytest.fixture(autouse=True)
def perfis():
    call_command("criar_perfis", verbosity=0)


def criar_usuario(nome, perfil=None, com_2fa=False):
    user = User.objects.create_user(username=nome, password=SENHA)
    if perfil:
        user.groups.add(Group.objects.get(name=perfil))
        user.refresh_from_db()
    dispositivo = None
    if com_2fa:
        dispositivo = TOTPDevice.objects.create(user=user, name="default", confirmed=True)
    return user, dispositivo


def token_atual(dispositivo):
    return f"{totp(dispositivo.bin_key, step=dispositivo.step, t0=dispositivo.t0, digits=dispositivo.digits):06d}"


def login_completo(client, usuario, dispositivo=None):
    """Faz o login real, passando pelo segundo fator quando existe."""
    resp = client.post("/account/login/", {
        "login_view-current_step": "auth",
        "auth-username": usuario.username,
        "auth-password": SENHA,
    })
    if dispositivo is not None:
        resp = client.post("/account/login/", {
            "login_view-current_step": "token",
            "token-otp_token": token_atual(dispositivo),
        })
    return resp


# ---------------- acesso sem login ----------------
def test_painel_exige_login(client):
    resp = client.get("/")
    assert resp.status_code == 302 and "/account/login/" in resp.url


def test_admin_exige_login(client):
    resp = client.get("/admin/", follow=True)
    assert "/account/login/" in resp.redirect_chain[-1][0]


def test_pagina_de_login_abre_sem_recursos_externos(client):
    resp = client.get("/account/login/")
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "cdnjs" not in html and "http://" not in html and "https://" not in html


# ---------------- segundo fator ----------------
@pytest.mark.parametrize("perfil", ["Elaborador", "Conferente", "Administrador"])
def test_perfis_com_2fa_obrigatorio_vao_para_configuracao(client, perfil):
    user, _ = criar_usuario(f"u_{perfil}", perfil)
    login_completo(client, user)
    resp = client.get("/")
    assert resp.status_code == 302 and "/account/two_factor/setup/" in resp.url


def test_comandante_entra_sem_2fa(client):
    user, _ = criar_usuario("cmd", "Comandante")
    login_completo(client, user)
    assert client.get("/").status_code == 200


def test_superusuario_exige_2fa(client):
    user = User.objects.create_superuser("root", password=SENHA)
    login_completo(client, user)
    resp = client.get("/")
    assert resp.status_code == 302 and "/account/two_factor/setup/" in resp.url


def test_login_com_2fa_pede_token_e_libera_painel(client):
    user, dispositivo = criar_usuario("elab", "Elaborador", com_2fa=True)
    resp = client.post("/account/login/", {
        "login_view-current_step": "auth",
        "auth-username": "elab", "auth-password": SENHA,
    })
    assert resp.status_code == 200                 # ainda no formulário do token
    assert client.get("/").status_code == 302      # sem token não está logado
    login_completo(client, user, dispositivo)
    assert client.get("/").status_code == 200


def test_token_errado_nao_loga(client):
    user, dispositivo = criar_usuario("elab", "Elaborador", com_2fa=True)
    client.post("/account/login/", {
        "login_view-current_step": "auth",
        "auth-username": "elab", "auth-password": SENHA,
    })
    client.post("/account/login/", {
        "login_view-current_step": "token", "token-otp_token": "000000",
    })
    assert client.get("/").status_code == 302


# ---------------- bloqueio por tentativas (axes) ----------------
def test_bloqueio_apos_5_tentativas_erradas(client):
    criar_usuario("alvo", "Comandante")
    for _ in range(5):
        client.post("/account/login/", {
            "login_view-current_step": "auth",
            "auth-username": "alvo", "auth-password": "errada",
        })
    # mesmo com a senha certa, a conta está bloqueada
    resp = client.post("/account/login/", {
        "login_view-current_step": "auth",
        "auth-username": "alvo", "auth-password": SENHA,
    })
    assert resp.status_code in (403, 429)
    assert client.get("/").status_code == 302


def test_configuracao_de_bloqueio_e_sessao():
    assert settings.AXES_FAILURE_LIMIT == 5
    assert settings.AXES_COOLOFF_TIME.total_seconds() == 30 * 60
    assert settings.SESSION_COOKIE_AGE == 30 * 60
    assert settings.SESSION_SAVE_EVERY_REQUEST is True


# ---------------- senhas ----------------
def test_senha_curta_e_recusada():
    with pytest.raises(ValidationError):
        validate_password("Curta1!")


def test_senha_comum_e_recusada():
    with pytest.raises(ValidationError):
        validate_password("password123456")


def test_senhas_usam_argon2():
    user, _ = criar_usuario("x")
    assert user.password.startswith("argon2")


# ---------------- perfis e permissões ----------------
def test_quatro_perfis_criados_e_idempotentes():
    call_command("criar_perfis", verbosity=0)
    assert set(Group.objects.values_list("name", flat=True)) == {
        "Elaborador", "Conferente", "Comandante", "Administrador"}


def test_separacao_de_funcoes():
    def pode(perfil, perm):
        return Group.objects.get(name=perfil).permissions.filter(codename=perm).exists()

    assert pode("Elaborador", "add_lancamento")
    assert not pode("Elaborador", "fechar_fechamento")
    assert not pode("Conferente", "add_lancamento")
    assert pode("Conferente", "conferir_fechamento")
    assert pode("Comandante", "fechar_fechamento") and pode("Comandante", "reabrir_fechamento")
    assert not pode("Comandante", "add_lancamento")
    assert not pode("Administrador", "add_lancamento")
    assert pode("Administrador", "change_funcionario")


def test_so_administrador_vira_staff():
    admin, _ = criar_usuario("adm", "Administrador")
    elab, _ = criar_usuario("elab", "Elaborador")
    assert admin.is_staff and not elab.is_staff
    admin.groups.clear()
    admin.refresh_from_db()
    assert not admin.is_staff


def test_elaborador_nao_acessa_o_admin(client):
    user, dispositivo = criar_usuario("elab", "Elaborador", com_2fa=True)
    login_completo(client, user, dispositivo)
    resp = client.get("/admin/", follow=True)
    assert "/account/login/" in resp.redirect_chain[-1][0]


def test_administrador_com_2fa_abre_o_admin(client):
    user, dispositivo = criar_usuario("adm", "Administrador", com_2fa=True)
    login_completo(client, user, dispositivo)
    assert client.get("/admin/").status_code == 200


# ---------------- painel e logout ----------------
def test_painel_mostra_perfil_e_permissoes(client):
    user, _ = criar_usuario("cmd", "Comandante")
    login_completo(client, user)
    html = client.get("/").content.decode()
    assert "Comandante" in html and "Fechar o mês" in html
    assert "Lançar e corrigir a frequência" not in html


def test_logout_so_por_post(client):
    user, _ = criar_usuario("cmd", "Comandante")
    login_completo(client, user)
    assert client.get("/sair/").status_code == 405
    assert client.post("/sair/").status_code == 302
    assert client.get("/").status_code == 302


# ---------------- avisos na tela de login ----------------
def _tentar(client, usuario, senha):
    return client.post("/account/login/", {
        "login_view-current_step": "auth", "auth-username": usuario, "auth-password": senha})


def test_login_errado_avisa_quantas_tentativas_restam(client):
    criar_usuario("alvo", "Comandante")
    esperado = {1: "Restam <strong>4 tentativas", 2: "Restam <strong>3 tentativas",
                3: "Restam <strong>2 tentativas", 4: "Resta <strong>1 tentativa</strong>"}
    for n in range(1, 5):
        html = _tentar(client, "alvo", "errada").content.decode()
        assert "Usuário ou senha incorretos" in html
        assert esperado[n] in html


def test_quinta_tentativa_mostra_pagina_de_bloqueio(client):
    criar_usuario("alvo", "Comandante")
    for _ in range(4):
        _tentar(client, "alvo", "errada")
    resp = _tentar(client, "alvo", "errada")
    assert resp.status_code in (403, 429)
    assert "temporariamente bloqueado" in resp.content.decode()
    assert "30 minutos" in resp.content.decode()


def test_login_correto_nao_mostra_aviso_de_erro(client):
    criar_usuario("alvo", "Comandante")
    html = client.get("/account/login/").content.decode()
    assert "Usuário ou senha incorretos" not in html
