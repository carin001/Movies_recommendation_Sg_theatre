"""Run the app's real data layer against a SQLite-backed MySQL-wire server.

Proves: schema applies, every query executes, placeholders bind in order, upserts
work, and the full HTTP flow behaves. Does NOT prove MySQL/OceanBase fidelity —
sqlglot rewrites the dialect on the way to SQLite.

    python tests/run_fake_mysql.py
"""
import pathlib
import re
import sqlite3
import sys

import sqlglot
from mysql_mimic import AuthPlugin, IdentityProvider, MysqlServer, Session, User, utils
from mysql_mimic.auth import Success

ROOT = pathlib.Path(__file__).resolve().parent.parent


INDEX_RE = re.compile(r",\s*INDEX\s+(\w+)\s*\(([^)]*)\)")


def load_schema_sqlite() -> list[str]:
    """Translate the MySQL migration into SQLite DDL.

    Two SQLite gaps to work around — neither is a property of the app's schema:
      * SQLite rejects INDEX declarations inside CREATE TABLE, so they are hoisted
        into standalone CREATE INDEX statements.
      * SQLite has no ON UPDATE CURRENT_TIMESTAMP.
    """
    # Apply every migration in order, exactly as Flyway would.
    migrations = sorted((ROOT / "backend/resources/db/migration").glob("V*.sql"))
    ddl = "\n".join(p.read_text() for p in migrations)
    cleaned = "\n".join(ln for ln in ddl.splitlines() if not ln.strip().startswith("--"))

    out: list[str] = []
    for sql in (s.strip() for s in cleaned.split(";")):
        if not sql:
            continue
        translated = sqlglot.transpile(sql, read="mysql", write="sqlite")[0]
        translated = translated.replace(" ON UPDATE CURRENT_TIMESTAMP", "")

        table_match = re.search(r"CREATE TABLE (\w+)", translated)
        indexes = INDEX_RE.findall(translated)
        if table_match and indexes:
            table = table_match.group(1)
            translated = INDEX_RE.sub("", translated).replace("(,", "(").replace(", )", ")")
            out.append(translated)
            for name, columns in indexes:
                out.append(f"CREATE INDEX {name} ON {table} ({columns})")
            continue
        out.append(translated)
    return out


"""sqlglot emits `ON DUPLICATE KEY UPDATE SET …` for SQLite, which is invalid —
it leaks the MySQL keyword and the SET. SQLite's own upsert is
`ON CONFLICT DO UPDATE SET …`, so rewrite the tail after translation."""
UPSERT_RE = re.compile(r"ON DUPLICATE KEY UPDATE\s+SET\s+", re.IGNORECASE)


class SQLiteSession(Session):
    conn: sqlite3.Connection

    async def query(self, expression, sql, attrs):
        # `expression` is the parsed statement; render it back to MySQL text so the
        # transpile to SQLite happens exactly once.
        text = expression.sql(dialect="mysql")
        translated = sqlglot.transpile(text, read="mysql", write="sqlite")[0]
        translated = translated.replace(" ON UPDATE CURRENT_TIMESTAMP", "")
        translated = UPSERT_RE.sub("ON CONFLICT DO UPDATE SET ", translated)

        verb = text.lstrip().split(None, 1)[0].upper()
        if verb in {"INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER"}:
            self.conn.executescript(translated + ";")
            self.conn.commit()
            return [], []

        cursor = self.conn.execute(translated)
        rows = cursor.fetchall()
        columns = [d[0] for d in cursor.description] if cursor.description else []
        return rows, columns


class AcceptAllAuth(AuthPlugin):
    """Accept any password. Local test server only — never expose this anywhere."""

    name = "mysql_native_password"
    client_plugin_name = "mysql_native_password"

    async def auth(self, auth_info=None):
        # The handshake may resume this generator with the client's auth_info after
        # we ask for a nonce, or it may go straight to a decision. We don't care
        # about the identity — this server only exists for a local test run.
        if auth_info is None:
            yield utils.nonce(20) + b"\x00"
        yield Success("app")


class AnyUserIdentity(IdentityProvider):
    def get_plugins(self):
        return [AcceptAllAuth()]

    async def get_user(self, username: str) -> User | None:
        return User(name=username, auth_plugin=AcceptAllAuth.name)

    def get_default_plugin(self):
        return AcceptAllAuth()


def make_session_factory(conn: sqlite3.Connection):
    def factory() -> SQLiteSession:
        session = SQLiteSession()
        session.conn = conn
        return session

    return factory


async def serve(port: int = 3307) -> None:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    for statement in load_schema_sqlite():
        conn.executescript(statement + ";")
    conn.commit()

    server = MysqlServer(
        make_session_factory(conn),
        identity_provider=AnyUserIdentity(),
    )
    await server.serve_forever(port=port, host="127.0.0.1")


if __name__ == "__main__":
    import asyncio

    asyncio.run(serve(int(sys.argv[1]) if len(sys.argv) > 1 else 3307))