"""
Configurações do projeto Controle de Frequência.

Segredos e opções de ambiente vêm do arquivo .env (nunca vai para o Git).
"""
from datetime import timedelta
from pathlib import Path

from decouple import Csv, config
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Básico
# ---------------------------------------------------------------------------
SECRET_KEY = config("SECRET_KEY")
DEBUG = config("DEBUG", default=False, cast=bool)
ALLOWED_HOSTS = config("ALLOWED_HOSTS", default="", cast=Csv())
CSRF_TRUSTED_ORIGINS = config("CSRF_TRUSTED_ORIGINS", default="", cast=Csv())

PRODUCAO = config("PRODUCAO", default=False, cast=bool)
if PRODUCAO and DEBUG:
    raise ImproperlyConfigured("DEBUG deve ser False quando PRODUCAO=True.")
if PRODUCAO and (len(SECRET_KEY) < 50 or SECRET_KEY.startswith("django-insecure")):
    raise ImproperlyConfigured("Em produção, use uma SECRET_KEY longa e aleatória (veja o guia do servidor).")
if PRODUCAO and not ALLOWED_HOSTS:
    raise ImproperlyConfigured("Em produção, informe ALLOWED_HOSTS no .env.")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # segurança: bloqueio de tentativas e dois fatores
    "axes",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "two_factor",
    # auditoria
    "simple_history",
    # aplicativo do projeto
    "frequencia",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "frequencia.middleware.ExigirDoisFatoresMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "simple_history.middleware.HistoryRequestMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",  # deve ser o último
]

if PRODUCAO:   # entrega os arquivos estáticos (CSS/JS) sem precisar de outro programa
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Teste no seu computador: SQLite (padrão). Servidor: PostgreSQL (DB_ENGINE=postgresql no .env).
if config("DB_ENGINE", default="sqlite") == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": config("DB_NAME", default="frequencia"),
            "USER": config("DB_USER", default="frequencia"),
            "PASSWORD": config("DB_PASSWORD"),
            "HOST": config("DB_HOST", default="127.0.0.1"),
            "PORT": config("DB_PORT", default="5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# ---------------------------------------------------------------------------
# Senhas
# ---------------------------------------------------------------------------
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Login, bloqueio por tentativas (axes) e sessão
# ---------------------------------------------------------------------------
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",  # primeiro: aplica o bloqueio
    "django.contrib.auth.backends.ModelBackend",
]

LOGIN_URL = "two_factor:login"
LOGIN_REDIRECT_URL = "painel"
LOGOUT_REDIRECT_URL = "two_factor:login"

AXES_FAILURE_LIMIT = 5                       # 5 tentativas erradas...
AXES_COOLOFF_TIME = timedelta(minutes=30)    # ...bloqueiam por 30 minutos
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_TEMPLATE = "bloqueado.html"

SESSION_COOKIE_AGE = 30 * 60                 # sessão expira após 30 min sem uso
SESSION_SAVE_EVERY_REQUEST = True            # cada acesso renova os 30 min
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# Perfis (grupos) que são obrigados a usar a autenticação em dois fatores.
# Administradores (is_staff) e superusuários sempre precisam de 2FA.
GRUPOS_EXIGEM_2FA = ["Elaborador", "Conferente", "Administrador"]

# ---------------------------------------------------------------------------
# Produção (ative no servidor com PRODUCAO=True no .env)
# ---------------------------------------------------------------------------
ATRAS_DE_PROXY = config("ATRAS_DE_PROXY", default=False, cast=bool)
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

if PRODUCAO:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = config("HSTS_SEGUNDOS", default=3600, cast=int)
    # Rede interna: sem subdomínios e sem lista de pré-carregamento de navegadores (só vale para domínios públicos).
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    SECURE_HSTS_PRELOAD = False
    SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]
    if ATRAS_DE_PROXY:
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Atrás do Caddy todas as conexões chegam de 127.0.0.1: o IP real vem no cabeçalho X-Forwarded-For.
# O bloqueio de tentativas (axes) e a auditoria passam a enxergar o IP verdadeiro de cada computador.
if ATRAS_DE_PROXY:
    AXES_IPWARE_PROXY_COUNT = 1
    AXES_IPWARE_META_PRECEDENCE_ORDER = ["HTTP_X_FORWARDED_FOR"]

# ---------------------------------------------------------------------------
# Idioma, fuso e arquivos estáticos
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

if PRODUCAO:
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }

# ---------------------------------------------------------------------------
# Registros (logs) e backup
# ---------------------------------------------------------------------------
LOG_DIR = Path(config("LOG_DIR", default=str(BASE_DIR / "logs")))
_handlers = {"console": {"class": "logging.StreamHandler"}}
if PRODUCAO:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _handlers["arquivo"] = {
        "class": "logging.handlers.RotatingFileHandler",
        "filename": str(LOG_DIR / "sistema.log"),
        "maxBytes": 5_000_000, "backupCount": 20, "encoding": "utf-8",
        "formatter": "padrao",
    }
_destino = ["arquivo"] if PRODUCAO else ["console"]
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"padrao": {"format": "{asctime} {levelname} {name} {message}", "style": "{"}},
    "handlers": _handlers,
    "loggers": {
        "frequencia.auditoria": {"handlers": _destino, "level": "INFO", "propagate": False},
        "django.security": {"handlers": _destino, "level": "WARNING", "propagate": False},
        "django.request": {"handlers": _destino, "level": "WARNING", "propagate": False},
        "axes": {"handlers": _destino, "level": "WARNING", "propagate": False},
    },
}

# Backup: pasta de destino (outro disco ou pasta de rede), chave de criptografia e retenção.
BACKUP_DIR = config("BACKUP_DIR", default=str(BASE_DIR / "backups"))
BACKUP_CHAVE = config("BACKUP_CHAVE", default="")
BACKUP_RETENCAO_DIAS = config("BACKUP_RETENCAO_DIAS", default=60, cast=int)
PG_BIN = config("PG_BIN", default="")      # pasta do PostgreSQL com pg_dump/pg_restore (Windows)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
