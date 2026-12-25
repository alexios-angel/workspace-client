import json

import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.oauth2.credentials import Credentials
from stand_in import Google

from workspace_client import Client, cli, discovery, sign_in


@pytest.fixture(autouse=True)
def pauses(monkeypatch, tmp_path):
    """Nobody is signed in, nothing is kept from before, and waiting takes no time."""
    for name in ("GOOGLE_APPLICATION_CREDENTIALS", "GCE_METADATA_HOST", sign_in.TOKEN):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(tmp_path / "gcloud"))
    monkeypatch.setattr(sign_in.shutil, "which", lambda name: None)
    monkeypatch.setattr(sign_in, "_is_on_google", lambda: False)
    monkeypatch.setattr(
        discovery.platformdirs, "user_cache_path", lambda *_, **__: tmp_path / "cache"
    )
    waited = []
    monkeypatch.setattr("time.sleep", waited.append)
    return waited


@pytest.fixture
def google():
    return Google()


@pytest.fixture
def session(google):
    session = requests.Session()
    session.mount("https://", google)
    return session


@pytest.fixture
def client(session):
    return Client(Credentials("good"), session=session)


@pytest.fixture
def run(session, monkeypatch, capfd):
    """Run the command, signed in with a token. Return its exit code, output and errors."""
    monkeypatch.setenv(sign_in.TOKEN, "good")
    monkeypatch.setattr("workspace_client.client.requests.Session", lambda: session)

    def run(*arguments):
        try:
            code = cli.main([str(one) for one in arguments])
        except SystemExit as stopped:
            code = stopped.code
        return code, *capfd.readouterr()

    return run


@pytest.fixture
def key_file(tmp_path):
    """The key file of a service account, which nobody knows."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    file = tmp_path / "key.json"
    file.write_text(
        json.dumps(
            {
                "type": "service_account",
                "client_email": "robot@example.com",
                "private_key": key.decode(),
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        )
    )
    return file
