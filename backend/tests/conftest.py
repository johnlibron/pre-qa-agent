import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import make_sessionmaker
from app.judge import OfflineJudge
from app.main import create_app
from app.reports import load_samples
from app.service import PreQaService


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        web_origins="http://localhost:3200",
        preqa_model="offline",
        offline_delay_seconds=0,
        custom_rules_dir=tmp_path / "rules",
        classifier="phrases",
        files_dir=tmp_path / "files",
        warm_files=False,
    )


@pytest.fixture
def service(settings):
    return PreQaService(settings, make_sessionmaker(settings.database_url), OfflineJudge())


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings, OfflineJudge())) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def samples():
    return load_samples()
