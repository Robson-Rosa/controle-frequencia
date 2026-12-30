"""Funções compartilhadas pelos comandos de backup (cópia, criptografia e restauração de teste)."""
import os
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.management.base import CommandError

PREFIXO = "frequencia_"
SUFIXO = ".bak.enc"


def fernet() -> Fernet:
    chave = settings.BACKUP_CHAVE
    if not chave:
        raise CommandError("BACKUP_CHAVE não está definida no .env. Gere uma com: python manage.py gerar_chave_backup")
    try:
        return Fernet(chave.encode())
    except (ValueError, TypeError) as erro:
        raise CommandError("BACKUP_CHAVE inválida (gere outra com gerar_chave_backup).") from erro


def _banco():
    return settings.DATABASES["default"]


def eh_postgres() -> bool:
    return _banco()["ENGINE"].endswith("postgresql")


def _ferramenta(nome: str) -> str:
    """Localiza pg_dump, pg_restore etc. (PG_BIN no .env, ou o que estiver no PATH do Windows)."""
    candidatos = []
    if settings.PG_BIN:
        candidatos += [str(Path(settings.PG_BIN) / nome), str(Path(settings.PG_BIN) / f"{nome}.exe")]
    achado = shutil.which(nome)
    if achado:
        candidatos.append(achado)
    for c in candidatos:
        if Path(c).exists():
            return c
    raise CommandError(f"Não encontrei '{nome}'. Informe a pasta do PostgreSQL em PG_BIN no .env.")


def _campo_pgpass(texto: str) -> str:
    return str(texto).replace("\\", "\\\\").replace(":", "\\:")


@contextmanager
def _env_pg(banco: dict):
    """Ambiente para as ferramentas do PostgreSQL, com a senha num arquivo temporário (pgpass).

    Não usamos a variável PGPASSWORD: no Windows ela é lida na página de código local e senhas com
    acento ou símbolos podem chegar diferentes. O arquivo é gravado em UTF-8, como o banco espera,
    fica só na pasta temporária e é apagado ao final.
    """
    descritor, caminho = tempfile.mkstemp(prefix="pgpass_", suffix=".conf")
    try:
        with os.fdopen(descritor, "w", encoding="utf-8", newline="\n") as arq:
            arq.write(f"*:*:*:{_campo_pgpass(banco['USER'])}:{_campo_pgpass(banco.get('PASSWORD', ''))}\n")
        env = os.environ.copy()
        env.pop("PGPASSWORD", None)
        env["PGPASSFILE"] = caminho
        env["PGCLIENTENCODING"] = "UTF8"
        yield env
    finally:
        try:
            os.remove(caminho)
        except OSError:
            pass


def _args_conexao(banco: dict) -> list[str]:
    return ["-h", str(banco["HOST"]), "-p", str(banco["PORT"]), "-U", str(banco["USER"])]


def _rodar(cmd: list[str], env=None):
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise CommandError(f"Falha em {Path(cmd[0]).name}: {r.stderr.strip()[:500]}")
    return r


def gerar_dump(destino: Path) -> None:
    banco = _banco()
    if eh_postgres():
        with _env_pg(banco) as env:
            _rodar([_ferramenta("pg_dump"), "-Fc", "--no-owner", *_args_conexao(banco),
                    "-f", str(destino), banco["NAME"]], env)
    else:
        origem = sqlite3.connect(str(banco["NAME"]))
        copia = sqlite3.connect(str(destino))
        with copia:
            origem.backup(copia)
        copia.close()
        origem.close()


def criptografar(origem: Path, destino: Path) -> None:
    destino.write_bytes(fernet().encrypt(origem.read_bytes()))


def descriptografar(arquivo: Path, destino: Path) -> None:
    try:
        destino.write_bytes(fernet().decrypt(arquivo.read_bytes()))
    except InvalidToken as erro:
        raise CommandError("Não foi possível abrir o backup: chave errada ou arquivo corrompido/alterado.") from erro


def listar_backups(pasta: Path) -> list[Path]:
    return sorted(pasta.glob(f"{PREFIXO}*{SUFIXO}"))


def criar_backup(pasta: Path) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    nome = f"{PREFIXO}{datetime.now():%Y%m%d_%H%M%S}{SUFIXO}"
    final = pasta / nome
    with tempfile.TemporaryDirectory() as tmp:
        bruto = Path(tmp) / "dump.bin"
        gerar_dump(bruto)
        criptografar(bruto, final)         # o arquivo sem criptografia só existe na pasta temporária
    return final


def aplicar_retencao(pasta: Path, dias: int, minimo: int = 7) -> list[Path]:
    """Apaga backups mais velhos que 'dias', mantendo sempre pelo menos os 'minimo' mais recentes."""
    arquivos = listar_backups(pasta)
    limite = datetime.now().timestamp() - dias * 86400
    removidos = []
    for arq in arquivos[:-minimo] if len(arquivos) > minimo else []:
        if arq.stat().st_mtime < limite:
            arq.unlink()
            removidos.append(arq)
    return removidos


def verificar(arquivo: Path) -> dict:
    """Restaura o backup num banco TEMPORÁRIO e confere o conteúdo. Não toca no banco real."""
    with tempfile.TemporaryDirectory() as tmp:
        bruto = Path(tmp) / "dump.bin"
        descriptografar(arquivo, bruto)
        if eh_postgres():
            return _verificar_postgres(bruto)
        return _verificar_sqlite(bruto)


def _verificar_sqlite(bruto: Path) -> dict:
    con = sqlite3.connect(str(bruto))
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise CommandError("O backup está corrompido (integrity_check falhou).")
        return _contagens(lambda sql: con.execute(sql).fetchone()[0])
    finally:
        con.close()


def _verificar_postgres(bruto: Path) -> dict:
    banco = _banco()
    temporario = f"{banco['NAME']}_verificacao"
    conexao = _args_conexao(banco)
    with _env_pg(banco) as env:
        subprocess.run([_ferramenta("dropdb"), "--if-exists", *conexao, temporario],
                       capture_output=True, env=env)
        _rodar([_ferramenta("createdb"), "-E", "UTF8", "-T", "template0", "--locale=C",
                *conexao, temporario], env)
        try:
            _rodar([_ferramenta("pg_restore"), "--no-owner", *conexao, "-d", temporario, str(bruto)], env)

            def consulta(sql):
                r = _rodar([_ferramenta("psql"), *conexao, "-d", temporario, "-t", "-A", "-c", sql], env)
                return int(r.stdout.strip())
            return _contagens(consulta)
        finally:
            subprocess.run([_ferramenta("dropdb"), "--if-exists", *conexao, temporario],
                           capture_output=True, env=env)


def _contagens(consulta) -> dict:
    tabelas = {"funcionários": "frequencia_funcionario", "lançamentos": "frequencia_lancamento",
               "meses": "frequencia_fechamentomes", "usuários": "auth_user"}
    return {nome: consulta(f"SELECT COUNT(*) FROM {tab}") for nome, tab in tabelas.items()}
