import pymysql
from contextlib import contextmanager
from pymysql.cursors import DictCursor
from flask import g
from config import Config


def get_connection(use_db=True):
    kwargs = {
        "host": Config.MYSQL_HOST,
        "user": Config.MYSQL_USER,
        "password": Config.MYSQL_PASSWORD,
        "port": Config.MYSQL_PORT,
        "cursorclass": DictCursor,
        "autocommit": False,
    }
    if use_db:
        kwargs["database"] = Config.MYSQL_DB
    return pymysql.connect(**kwargs)


def get_db():
    if "db" not in g:
        g.db = get_connection(use_db=True)
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        if error is not None:
            db.rollback()
        db.close()


def write_execute(sql, params=None):
    """Run a write query and commit immediately so data is never lost on request end."""
    cursor = execute(sql, params)
    commit()
    return cursor


def execute(sql, params=None):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(sql, params or ())
    return cursor


def fetchone(sql, params=None):
    cursor = execute(sql, params)
    return cursor.fetchone()


def fetchall(sql, params=None):
    cursor = execute(sql, params)
    return cursor.fetchall()


def commit():
    get_db().commit()


def rollback():
    get_db().rollback()


@contextmanager
def transaction():
    """Run a block of write_execute-style statements as one atomic unit.

    Usage:
        with transaction():
            execute("INSERT ...")
            execute("INSERT ...")
    If any statement inside the block raises, everything is rolled back and
    nothing is committed (ACID - atomicity). On success, a single commit is
    issued at the end.
    """
    db = get_db()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
