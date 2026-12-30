import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.admin.sites import site as admin_site
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import RequestFactory
from django.urls import reverse

from frequencia.management.commands import backup_utils as bu
from frequencia.models import FechamentoMes, RegistroAuditoria

from .helpers import criar_usuario, entrar

pytestmark = pytest.mark.django_db
A = RegistroAuditoria.Acao


@pytest.fixture(autouse=True)
def base():
    call_command("loaddata", "equipes", "codigos", verbosity=0)
    call_command("criar_perfis", verbosity=0)


# ---------------------------------------------------------------- auditoria
def test_login_e_logout_ficam_registrados(client):
    user = criar_usuario("cmd", "Comandante")
    entrar(client, user)
    client.post(reverse("sair"))
    acoes = list(RegistroAuditoria.objects.order_by("id").values_list("acao", "nome_usuario"))
    assert (A.LOGIN, "cmd") in acoes and (A.LOGOUT, "cmd") in acoes


def test_login_errado_registra_usuario_digitado_mas_nunca_a_senha(client):
    criar_usuario("alvo", "Comandante")
    client.post("/account/login/", {"login_view-current_step": "auth",
                                    "auth-username": "alvo", "auth-password": "SenhaSecretaErrada123"})
    r = RegistroAuditoria.objects.get(acao=A.LOGIN_FALHA)
    assert r.nome_usuario == "alvo" and r.ip
    campos = " ".join(str(getattr(r, f.name)) for f in r._meta.fields)
    assert "SenhaSecretaErrada123" not in campos


def test_download_de_planilha_fica_registrado_com_usuario_e_arquivo(client):
    FechamentoMes.objects.create(ano=2026, mes=1, opm="Unidade Exemplo")
    user = criar_usuario("elab", "Elaborador")
    entrar(client, user)
    assert client.get(reverse("baixar_planilha", args=(2026, 1, "frequencia", "csv"))).status_code == 200
    r = RegistroAuditoria.objects.get(acao=A.DOWNLOAD)
    assert r.usuario == user and r.detalhe == "controle_frequencia_2026-01.csv"


def test_falha_na_auditoria_nao_derruba_o_sistema(client, monkeypatch):
    monkeypatch.setattr(RegistroAuditoria.objects, "create", lambda **kw: 1 / 0)
    criar_usuario("alvo", "Comandante")
    resp = client.post("/account/login/", {"login_view-current_step": "auth",
                                           "auth-username": "alvo", "auth-password": "errada"})
    assert resp.status_code == 200


def test_auditoria_somente_leitura_no_admin_e_visivel_ao_administrador():
    adm = admin_site._registry[RegistroAuditoria]
    admin = criar_usuario("adm", "Administrador")
    admin.is_superuser = True
    req = RequestFactory().get("/")
    req.user = admin
    assert not adm.has_add_permission(req) and not adm.has_change_permission(req)
    assert not adm.has_delete_permission(req) and adm.get_actions(req) == {}
    assert criar_usuario("adm2", "Administrador").has_perm("frequencia.view_registroauditoria")
    assert not criar_usuario("elab", "Elaborador").has_perm("frequencia.view_registroauditoria")


# ---------------------------------------------------------------- backup
@pytest.fixture
def chave(settings):
    from cryptography.fernet import Fernet
    settings.BACKUP_CHAVE = Fernet.generate_key().decode()
    return settings.BACKUP_CHAVE


def _banco_falso(destino: Path, funcionarios=3):
    con = sqlite3.connect(destino)
    for tab in ("frequencia_funcionario", "frequencia_lancamento", "frequencia_fechamentomes", "auth_user"):
        con.execute(f"CREATE TABLE {tab} (id INTEGER)")
    for i in range(funcionarios):
        con.execute("INSERT INTO frequencia_funcionario VALUES (?)", (i,))
    con.commit()
    con.close()


@pytest.fixture
def com_banco_falso(monkeypatch):
    monkeypatch.setattr(bu, "gerar_dump", lambda destino: _banco_falso(destino))
    monkeypatch.setattr(bu, "eh_postgres", lambda: False)


def test_backup_sai_criptografado_e_restaura_com_a_chave(tmp_path, chave, com_banco_falso):
    arq = bu.criar_backup(tmp_path)
    assert arq.name.startswith("frequencia_") and arq.name.endswith(".bak.enc")
    assert b"SQLite format" not in arq.read_bytes()[:100]        # nada legível: está criptografado
    assert bu.verificar(arq)["funcionários"] == 3


def test_backup_com_chave_errada_ou_alterado_e_recusado(tmp_path, chave, com_banco_falso, settings):
    from cryptography.fernet import Fernet
    arq = bu.criar_backup(tmp_path)
    dados = bytearray(arq.read_bytes())
    dados[len(dados) // 2] ^= 0x01
    adulterado = tmp_path / "frequencia_adulterado.bak.enc"
    adulterado.write_bytes(bytes(dados))
    with pytest.raises(CommandError, match="corrompido|chave"):
        bu.verificar(adulterado)
    settings.BACKUP_CHAVE = Fernet.generate_key().decode()
    with pytest.raises(CommandError, match="chave"):
        bu.verificar(arq)


def test_backup_sem_chave_configurada_nao_gera_arquivo(tmp_path, settings, com_banco_falso):
    settings.BACKUP_CHAVE = ""
    with pytest.raises(CommandError, match="BACKUP_CHAVE"):
        bu.criar_backup(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_retencao_apaga_antigos_mas_preserva_os_mais_recentes(tmp_path):
    agora = time.time()
    for i in range(10):                                   # 10 backups, todos com 100 dias
        arq = tmp_path / f"frequencia_2026010{i}_000000.bak.enc"
        arq.write_bytes(b"x")
        os.utime(arq, (agora - 100 * 86400, agora - 100 * 86400))
    removidos = bu.aplicar_retencao(tmp_path, dias=60, minimo=7)
    assert len(removidos) == 3 and len(bu.listar_backups(tmp_path)) == 7


def test_retencao_nao_apaga_backups_recentes(tmp_path):
    for i in range(10):
        (tmp_path / f"frequencia_2026010{i}_000000.bak.enc").write_bytes(b"x")
    assert bu.aplicar_retencao(tmp_path, dias=60, minimo=7) == []


def test_comando_backup_e_verificar(tmp_path, chave, com_banco_falso, settings, capsys):
    settings.BACKUP_DIR = str(tmp_path)
    call_command("backup_banco")
    call_command("verificar_backup")
    assert "restaurado com sucesso" in capsys.readouterr().out


def test_restaurar_exige_confirmacao_pelo_nome_do_banco(tmp_path, chave):
    arq = tmp_path / "frequencia_x.bak.enc"
    arq.write_bytes(b"x")
    with pytest.raises(CommandError, match="--confirmo"):
        call_command("restaurar_backup", str(arq))
    with pytest.raises(CommandError, match="--confirmo"):
        call_command("restaurar_backup", str(arq), confirmo="errado")


def test_gerar_chave_backup_produz_chave_valida(capsys):
    from cryptography.fernet import Fernet
    call_command("gerar_chave_backup")
    Fernet(capsys.readouterr().out.strip().encode())


# ---------------------------------------------------------------- produção
def _rodar_com_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in {"DB_ENGINE", "PRODUCAO", "DEBUG"}}
    env.update(DJANGO_SETTINGS_MODULE="config.settings", **extra)
    return subprocess.run([sys.executable, "-c", "import django; django.setup()"],
                          cwd=settings.BASE_DIR, env=env, capture_output=True, text=True)


CHAVE_FORTE = "k" * 60


def test_producao_recusa_debug_ligado():
    r = _rodar_com_env(PRODUCAO="True", DEBUG="True", SECRET_KEY=CHAVE_FORTE, ALLOWED_HOSTS="x.local")
    assert r.returncode != 0 and "DEBUG" in r.stderr


def test_producao_recusa_chave_fraca_e_host_vazio():
    r = _rodar_com_env(PRODUCAO="True", DEBUG="False", SECRET_KEY="curta", ALLOWED_HOSTS="x.local")
    assert r.returncode != 0 and "SECRET_KEY" in r.stderr
    r = _rodar_com_env(PRODUCAO="True", DEBUG="False", SECRET_KEY=CHAVE_FORTE, ALLOWED_HOSTS="")
    assert r.returncode != 0 and "ALLOWED_HOSTS" in r.stderr


def test_producao_correta_sobe_com_https_e_cookies_seguros(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in {"DB_ENGINE", "PRODUCAO", "DEBUG"}}
    env.update(DJANGO_SETTINGS_MODULE="config.settings", PRODUCAO="True", DEBUG="False",
               SECRET_KEY=CHAVE_FORTE, ALLOWED_HOSTS="x.local", ATRAS_DE_PROXY="True",
               LOG_DIR=str(tmp_path))
    codigo = ("import django; django.setup(); from django.conf import settings as s; "
              "print(s.SECURE_SSL_REDIRECT, s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE, "
              "s.SECURE_HSTS_SECONDS>0, s.AXES_IPWARE_PROXY_COUNT)")
    r = subprocess.run([sys.executable, "-c", codigo], cwd=settings.BASE_DIR, env=env,
                       capture_output=True, text=True)
    assert r.stdout.split() == ["True", "True", "True", "True", "1"], r.stderr


def test_arquivos_de_implantacao_existem_e_nao_vazam_segredos():
    raiz = Path(settings.BASE_DIR)
    for nome in ("servidor/servir.py", "servidor/Caddyfile", "servidor/instalar_servicos.ps1",
                 ".env.exemplo", "GUIA_SERVIDOR.md", "requirements-servidor.txt"):
        assert (raiz / nome).exists(), nome
    exemplo = (raiz / ".env.exemplo").read_text(encoding="utf-8")
    assert "BACKUP_CHAVE=\n" in exemplo and "DEBUG=False" in exemplo


def test_senha_do_banco_vai_em_arquivo_pgpass_utf8_e_e_apagada():
    banco = {"USER": "frequencia", "PASSWORD": "Sênha:ção\\#9$x"}
    with bu._env_pg(banco) as env:
        caminho = Path(env["PGPASSFILE"])
        assert "PGPASSWORD" not in env
        linha = caminho.read_text(encoding="utf-8").rstrip("\n")
        assert linha == r"*:*:*:frequencia:Sênha\:ção\\#9$x"      # ':' e '\' escapados, acentos em UTF-8
    assert not caminho.exists()


def test_arquivo_pgpass_e_apagado_mesmo_com_erro():
    with pytest.raises(RuntimeError):
        with bu._env_pg({"USER": "u", "PASSWORD": "p"}) as env:
            caminho = Path(env["PGPASSFILE"])
            raise RuntimeError("falha")
    assert not caminho.exists()
