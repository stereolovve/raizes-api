import os
import sys
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env(nome, padrao=None):
    valor = os.environ.get(nome)
    return padrao if valor is None or valor.strip() == "" else valor.strip()


def env_bool(nome, padrao=False):
    return str(env(nome, str(padrao))).lower() in {"1", "true", "yes", "sim"}


TESTANDO = len(sys.argv) > 1 and sys.argv[1] == "test"
DEBUG = env_bool("DEBUG", False)
SECRET_KEY = env("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG or TESTANDO:
        SECRET_KEY = "chave-apenas-para-desenvolvimento-nao-use-em-producao"
    else:
        raise RuntimeError("Defina SECRET_KEY no .env (veja .env.example).")

ALLOWED_HOSTS = [h.strip() for h in env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
if env("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(env("RENDER_EXTERNAL_HOSTNAME"))
CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS if "." in h and not h[0].isdigit()]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "raizes",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "raizes.api.middleware.RequestIdMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
}]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": env("DATABASE_PATH", str(BASE_DIR / "db.sqlite3")),
        "OPTIONS": {"timeout": 20},
    }
}
MIGRATION_MODULES = {"raizes": "raizes.infrastructure.migrations"}

AUTH_USER_MODEL = "raizes.Usuario"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
APPEND_SLASH = False

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "raizes.api.paginacao.Paginacao",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "raizes.api.erros.tratador_de_excecoes",
    "DEFAULT_THROTTLE_RATES": {"login": "10000/min" if TESTANDO else env("THROTTLE_LOGIN", "30/min")},
    "UNAUTHENTICATED_USER": None,
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(env("JWT_ACCESS_MINUTES", "60"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(env("JWT_REFRESH_DAYS", "1"))),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "SIGNING_KEY": env("JWT_SIGNING_KEY", SECRET_KEY),
    "AUTH_HEADER_TYPES": ("Bearer",),
    "UPDATE_LAST_LOGIN": True,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "API Raízes do Nordeste",
    "DESCRIPTION": (
        "Back-end multicanal (APP, TOTEM, BALCAO, PICKUP, WEB) da rede de lanchonetes "
        "Raízes do Nordeste: unidades, cardápio por unidade, estoque, pedidos, pagamento "
        "simulado (mock), fidelidade com consentimento, promoções, LGPD e auditoria.\n\n"
        "**Como autenticar:** faça `POST /api/v1/auth/login`, copie o `accessToken` e "
        "clique em **Authorize**.\n\n"
        "**Erro padrão:** toda falha retorna `{error, message, details[], timestamp, path, requestId}`."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
    "COMPONENT_SPLIT_REQUEST": True,
    "SWAGGER_UI_SETTINGS": {"persistAuthorization": True, "docExpansion": "none", "tagsSorter": "alpha"},
    "ENUM_NAME_OVERRIDES": {
        "CanalPedidoEnum": "raizes.domain.enums.CanalPedido.choices",
        "StatusPedidoEnum": "raizes.domain.enums.StatusPedido.choices",
        "PerfilEnum": "raizes.domain.enums.Perfil.choices",
        "FormaPagamentoEnum": "raizes.domain.enums.FormaPagamento.choices",
    },
}

PAGAMENTO_MOCK_PERMITE_SIMULACAO = env_bool("PAGAMENTO_MOCK_PERMITE_SIMULACAO", True)
PAGAMENTO_MOCK_LIMITE_APROVACAO = env("PAGAMENTO_MOCK_LIMITE_APROVACAO", "500.00")
PEDIDO_EXPIRACAO_MINUTOS = int(env("PEDIDO_EXPIRACAO_MINUTOS", "30"))

LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"padrao": {"format": "%(asctime)s %(levelname)s [%(name)s] %(message)s"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "padrao"},
        "arquivo": {"class": "logging.handlers.RotatingFileHandler", "filename": str(LOG_DIR / "api.log"),
                    "maxBytes": 5_000_000, "backupCount": 3, "formatter": "padrao", "encoding": "utf-8"},
    },
    "loggers": {
        "raizes": {"handlers": ["console", "arquivo"], "level": "INFO"},
        "django.request": {"handlers": ["arquivo"], "level": "WARNING"},
    },
}

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"
