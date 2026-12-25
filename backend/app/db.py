import os
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import Depends, HTTPException, Request
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import DeclarativeBase, Session


class Base(DeclarativeBase):
    pass


def database_url():
    try:
        url = make_url(os.environ['DATABASE_URL'])
        if url.drivername not in ('postgresql', 'postgresql+psycopg') or not url.database:
            raise ValueError
        return url.set(drivername='postgresql+psycopg')
    except (KeyError, ArgumentError, ValueError):
        raise RuntimeError('DATABASE_URL must specify a PostgreSQL database') from None


def make_engine():
    return create_engine(database_url(), pool_pre_ping=True, pool_size=5, max_overflow=2,
                         pool_timeout=3, hide_parameters=True,
                         connect_args={'connect_timeout': 3,
                                       'options': '-c lock_timeout=2s -c statement_timeout=5s'})


def release_head():
    config = Config(str(Path(__file__).resolve().parents[1] / 'alembic.ini'))
    head = ScriptDirectory.from_config(config).get_current_head()
    if not head:
        raise RuntimeError('Missing release revision')
    return head


def get_session(request: Request):
    with Session(request.app.state.engine) as session:
        yield session


def ready_session(request: Request, session: Session = Depends(get_session)):
    versions = session.scalars(text('SELECT version_num FROM alembic_version')).all()
    if versions != [request.app.state.head]:
        raise HTTPException(503)
    return session
