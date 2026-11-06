import pytest
from fastapi.testclient import TestClient
from onboard_rules import models  # noqa: F401  (register tables)
from onboard_rules.db import Base, get_session
from onboard_rules.main import app
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

AUTHOR = {"X-Actor": "alex", "X-Actor-Role": "author"}
OTHER_AUTHOR = {"X-Actor": "blake", "X-Actor-Role": "author"}
REVIEWER = {"X-Actor": "riley", "X-Actor-Role": "reviewer"}


@pytest.fixture
def client():
    """The app on an empty in-memory SQLite database. The lifespan (seeding) is not run."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)  # one shared connection for in-memory SQLite
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, expire_on_commit=False)

    def override():
        with maker() as session:
            yield session

    app.dependency_overrides[get_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()
    engine.dispose()
