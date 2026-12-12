import pytest
from fastapi.testclient import TestClient
from app import database
from app import main as app_main
from app.main import app

@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(database, 'DB_PATH', tmp_path / 'test.sqlite3')
    monkeypatch.setattr(app_main, 'ADMIN_KEY', 'test-admin-secret-for-fair-value-suite')
    with TestClient(app) as test_client:
        yield test_client
