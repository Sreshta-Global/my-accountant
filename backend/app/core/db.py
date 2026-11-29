from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal: sessionmaker | None = None


def engine():
    global _engine, _SessionLocal
    if _engine is None:
        _engine = create_engine(get_settings().database_url, pool_pre_ping=True, future=True)
        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False, autoflush=False)
    return _engine


def session_factory() -> sessionmaker:
    engine()
    assert _SessionLocal is not None
    return _SessionLocal


def set_tenant(db: Session, firm_id: int | None, platform_admin: bool = False) -> None:
    """Scope the current transaction for Postgres row-level security.

    Every tenant table has a policy that only shows rows whose firm_id equals
    app.firm_id, unless app.platform_admin is 'on'. The settings are local to
    the transaction, so they cannot leak between requests on a pooled connection.
    """
    db.execute(
        text("select set_config('app.firm_id', :f, true), set_config('app.platform_admin', :p, true)"),
        {"f": str(firm_id or 0), "p": "on" if platform_admin else "off"},
    )


def get_db() -> Iterator[Session]:
    db = session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def db_session(firm_id: int | None = None, platform_admin: bool = False) -> Iterator[Session]:
    db = session_factory()()
    try:
        set_tenant(db, firm_id, platform_admin)
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
