r"""Inicia o sistema com o Waitress (servidor de aplicação para Windows).

O Waitress escuta apenas em 127.0.0.1: quem recebe a rede (com HTTPS) é o Caddy.
Uso (o serviço do Windows já faz isso): python servidor\servir.py
"""
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from waitress import serve  # noqa: E402

from config.wsgi import application  # noqa: E402

if __name__ == "__main__":
    porta = int(os.environ.get("PORTA_INTERNA", "8000"))
    print(f"Controle de Frequência no ar em http://127.0.0.1:{porta} (somente local)")
    serve(application, host="127.0.0.1", port=porta, threads=8, url_scheme="https",
          trusted_proxy="127.0.0.1", trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto"},
          clear_untrusted_proxy_headers=True)
