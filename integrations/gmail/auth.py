"""Autenticação OAuth 2.0 (fluxo de app instalado). Nunca pede a senha do Gmail.

O token fica em arquivo local (secrets/token.json, fora do Git). Se o app OAuth estiver
em modo "Testing" no Google Cloud, o refresh token expira em 7 dias: basta autenticar de novo.
"""
from __future__ import annotations

import os
from pathlib import Path


def get_service(client_secret_file: Path, token_file: Path, scopes: list[str]):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if Path(token_file).exists():
        creds = Credentials.from_authorized_user_file(str(token_file), scopes)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception:  # token revogado/expirado (ex.: 7 dias em modo Testing)
                creds = None
        if not creds or not creds.valid:
            if not Path(client_secret_file).exists():
                raise FileNotFoundError(
                    f"Arquivo OAuth não encontrado: {client_secret_file}. Veja o README (seção Gmail API)."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_file), scopes)
            creds = flow.run_local_server(port=0)
        Path(token_file).parent.mkdir(parents=True, exist_ok=True)
        Path(token_file).write_text(creds.to_json(), encoding="utf-8")
        try:
            os.chmod(token_file, 0o600)
        except OSError:
            pass
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    email = service.users().getProfile(userId="me").execute()["emailAddress"]
    return service, email
