from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import (  # noqa: E402
    Base,
    SessionLocal,
    check_database_connection,
    engine,
    get_db,
)
from app.main import app  # noqa: E402


class TestDatabaseInfrastructure(unittest.TestCase):
    """Tests for SQLAlchemy engine, session lifecycle, and connectivity."""

    def test_engine_initialization(self):
        self.assertIsNotNone(engine)
        self.assertEqual(engine.url.drivername, "postgresql+psycopg")
        self.assertTrue(engine.pool._pre_ping)

    def test_base_declarative_class(self):
        self.assertTrue(hasattr(Base, "metadata"))

    def test_session_local_creation(self):
        session = SessionLocal()
        try:
            self.assertIsInstance(session, Session)
            self.assertIs(session.bind, engine)
        finally:
            session.close()

    def test_get_db_session_lifecycle(self):
        generator = get_db()
        session = next(generator)
        self.assertIsInstance(session, Session)

        with patch.object(session, "close", wraps=session.close) as close_spy:
            with self.assertRaises(StopIteration):
                next(generator)
            close_spy.assert_called_once()

    def test_database_connectivity_and_postgis(self):
        status = check_database_connection()
        self.assertTrue(status["connected"], msg=f"DB error: {status.get('error')}")
        self.assertEqual(status["database"], "traintrack")
        self.assertIsNotNone(status["postgres_version"])
        self.assertIn("PostgreSQL", status["postgres_version"])
        self.assertTrue(status["postgis_available"])
        self.assertIsNotNone(status["postgis_version"])
        self.assertIsNone(status["error"])

    def test_connection_failure_handling_does_not_expose_credentials(self):
        mock_engine = MagicMock()
        mock_engine.connect.side_effect = OperationalError(
            "SELECT 1",
            {},
            Exception("connection failed for postgresql+psycopg://postgres:secret@localhost:5433/traintrack"),
        )

        status = check_database_connection(target_engine=mock_engine)
        self.assertFalse(status["connected"])
        self.assertIsNone(status["database"])
        self.assertIsNotNone(status["error"])
        self.assertNotIn("secret", status["error"])
        self.assertNotIn("password", status["error"].lower())

    def test_unreachable_port_failure_handling(self):
        bad_engine = create_engine(
            "postgresql+psycopg://postgres:invalid@127.0.0.1:59999/nonexistent",
            connect_args={"connect_timeout": 1},
        )
        try:
            status = check_database_connection(target_engine=bad_engine)
            self.assertFalse(status["connected"])
            self.assertIsNotNone(status["error"])
            self.assertNotIn("invalid", status["error"])
        finally:
            bad_engine.dispose()

    def test_fastapi_lifespan_and_existing_endpoints(self):
        with TestClient(app) as client:
            root_response = client.get("/")
            self.assertEqual(root_response.status_code, 200)
            self.assertEqual(root_response.json()["application"], "TrainTrack")

            health_response = client.get("/api/v1/system/health")
            self.assertEqual(health_response.status_code, 200)
            self.assertEqual(health_response.json()["status"], "operational")

            info_response = client.get("/api/v1/system/info")
            self.assertEqual(info_response.status_code, 200)
            self.assertEqual(info_response.json()["organization"], "Falkenbeast Labs")

            self.assertTrue(app.state.db_status["connected"])


if __name__ == "__main__":
    unittest.main()
