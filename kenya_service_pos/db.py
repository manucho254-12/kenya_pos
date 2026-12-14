"""Small MySQL helper built on PyMySQL. One connection per web request."""
from pathlib import Path

import pymysql
from flask import g
from pymysql.cursors import DictCursor

import config


def connect(with_database=True):
    options = dict(config.DB, charset="utf8mb4", cursorclass=DictCursor, autocommit=False,
                   init_command="SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
    if with_database:
        options["database"] = config.DB_NAME
    return pymysql.connect(**options)


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_error=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.rollback()  # anything not committed is discarded
        conn.close()


def query(sql, args=()):
    with get_db().cursor() as cur:
        cur.execute(sql, args)
        return list(cur.fetchall())


def one(sql, args=()):
    rows = query(sql, args)
    return rows[0] if rows else None


def execute(sql, args=()):
    """Run a write statement and return the new row id. Call commit() afterwards."""
    with get_db().cursor() as cur:
        cur.execute(sql, args)
        return cur.lastrowid


def commit():
    get_db().commit()


def rollback():
    get_db().rollback()


def init_schema():
    """Create the database and tables if they do not exist."""
    server = connect(with_database=False)
    with server.cursor() as cur:
        name = config.DB_NAME.replace("`", "")
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{name}` CHARACTER SET utf8mb4")
    server.commit()
    server.close()

    conn = connect()
    sql = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with conn.cursor() as cur:
        for statement in sql.split(";"):
            if statement.strip():
                cur.execute(statement)
    conn.commit()
    conn.close()
