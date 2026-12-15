from pathlib import Path
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from tool_errors import BusinessError


def _database_url():
    path = Path(__file__).resolve().parents[1] / ".env"
    config = dotenv_values(path, interpolate=False)
    required = ("DB_USER", "DB_PASSWORD", "DB_HOST", "DB_NAME")
    missing = [key for key in required if not (config.get(key) or "").strip()]
    if missing:
        raise RuntimeError("Missing .env settings: " + ", ".join(missing))
    return URL.create(
        "mysql+pymysql",
        username=config["DB_USER"],
        password=config["DB_PASSWORD"],
        host=config["DB_HOST"],
        database=config["DB_NAME"],
    )


engine = create_engine(_database_url())
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class InventorySession:
    def __init__(self):
        self.session = SessionLocal()

    def execute(self, sql, params=None):
        result = self.session.execute(text(sql), params)
        return result.mappings() if result.returns_rows else result

    def reserve_request(self, params):
        try:
            self.execute(
                "INSERT INTO requests (user_id, request_id) VALUES (:user_id, :request_id)",
                params,
            )
        except IntegrityError as exc:
            if exc.orig.args[:1] == (1062,):
                raise BusinessError("DUPLICATE_REQUEST") from None
            raise RuntimeError("Could not record the request.") from None

    def commit(self):
        self.session.commit()

    def rollback(self):
        self.session.rollback()

    def close(self):
        self.session.close()
