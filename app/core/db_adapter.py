"""Generic database adapter layer.

Each concrete adapter (Postgres / MySQL / MSSQL) implements the same
interface so the rest of the app (sync engine + GUI) never has to branch on
database type. This is what makes the tool "dynamic and not strict to
postgres/mysql" - adding a 4th database later only means adding one more
adapter class here.
"""
import datetime
import decimal


class ConnectionError_(Exception):
    pass


# --------------------------------------------------------------- helpers --
def infer_generic_kind(source_type):
    """Best-effort mapping from a source column's reported type string to a
    small set of generic kinds, used to pre-fill a sensible target type in
    the mapping UI. The user can always override it."""
    t = (source_type or "").lower()
    if any(k in t for k in ("bigint", "int8")):
        return "BIGINT"
    if any(k in t for k in ("smallint", "tinyint", "int2", "bit", "bool")):
        return "BOOLEAN" if "bool" in t or t == "bit" else "SMALLINT"
    if "int" in t or "serial" in t:
        return "INTEGER"
    if any(k in t for k in ("numeric", "decimal", "money")):
        return "DECIMAL"
    if any(k in t for k in ("float", "double", "real")):
        return "FLOAT"
    if t.startswith("timestamp") or "datetime" in t:
        return "DATETIME"
    if t == "date":
        return "DATE"
    if any(k in t for k in ("text", "clob", "ntext", "json", "xml")):
        return "TEXT"
    if any(k in t for k in ("char", "varchar", "nvarchar", "string")):
        return "STRING"
    return "STRING"


def default_native_type(db_type, kind, length=255):
    kind = (kind or "STRING").upper()
    if db_type == "postgresql":
        return {
            "INTEGER": "INTEGER",
            "BIGINT": "BIGINT",
            "SMALLINT": "SMALLINT",
            "DECIMAL": "NUMERIC(18,4)",
            "FLOAT": "DOUBLE PRECISION",
            "BOOLEAN": "BOOLEAN",
            "DATE": "DATE",
            "DATETIME": "TIMESTAMP",
            "TEXT": "TEXT",
            "STRING": "VARCHAR(%d)" % length,
        }.get(kind, "TEXT")
    if db_type == "mysql":
        return {
            "INTEGER": "INT",
            "BIGINT": "BIGINT",
            "SMALLINT": "SMALLINT",
            "DECIMAL": "DECIMAL(18,4)",
            "FLOAT": "DOUBLE",
            "BOOLEAN": "TINYINT(1)",
            "DATE": "DATE",
            "DATETIME": "DATETIME",
            "TEXT": "TEXT",
            "STRING": "VARCHAR(%d)" % length,
        }.get(kind, "TEXT")
    if db_type == "mssql":
        return {
            "INTEGER": "INT",
            "BIGINT": "BIGINT",
            "SMALLINT": "SMALLINT",
            "DECIMAL": "DECIMAL(18,4)",
            "FLOAT": "FLOAT",
            "BOOLEAN": "BIT",
            "DATE": "DATE",
            "DATETIME": "DATETIME2",
            "TEXT": "NVARCHAR(MAX)",
            "STRING": "NVARCHAR(%d)" % length,
        }.get(kind, "NVARCHAR(MAX)")
    raise ValueError("Unknown db_type %s" % db_type)


def coerce_value(value):
    """Normalize driver-specific value types so they can move between any
    source/target pair (e.g. Decimal from postgres -> mysql float column)."""
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (datetime.date, datetime.datetime, datetime.time)):
        return value
    return value


class BaseAdapter:
    db_type = None
    placeholder = "%s"

    # -- connections ---------------------------------------------------
    def connect(self, info, database=None):
        raise NotImplementedError

    def test_connection(self, info):
        try:
            conn = self.connect(info, database=info.get("database") or None)
            conn.close()
            return True, "Connection successful"
        except Exception as e:  # noqa: BLE001 - surface any driver error to the UI
            return False, str(e)

    def quote_ident(self, name):
        raise NotImplementedError

    # -- server / database level ---------------------------------------
    def list_databases(self, info):
        raise NotImplementedError

    def database_exists(self, info, db_name):
        return db_name in self.list_databases(info)

    def create_database(self, info, db_name):
        raise NotImplementedError

    # -- table level -----------------------------------------------------
    def list_tables(self, info):
        raise NotImplementedError

    def table_exists(self, info, table):
        return table in self.list_tables(info)

    def get_columns(self, info, table):
        """Returns list of (column_name, source_type_string)."""
        raise NotImplementedError

    def create_table(self, info, table, columns, pk_col=None):
        """columns: list of (name, native_type)"""
        raise NotImplementedError

    # -- data --------------------------------------------------------------
    def fetch_rows(self, info, table, columns, watermark_col=None, since_value=None, limit=None):
        raise NotImplementedError

    def fetch_rows_range(self, info, table, columns, date_col, start, end, offset=0, limit=500):
        """One page of rows with start <= date_col < end, in a fully
        deterministic order (date column, then every fetched column) so
        OFFSET paging neither skips nor repeats rows across pages. Used by
        the resync worker; live sync keeps using fetch_rows()."""
        cols = list(dict.fromkeys([date_col] + list(columns)))
        conn = self.connect(info, database=info.get("database") or None)
        try:
            cur = conn.cursor()
            ph = self.placeholder
            order_sql = ", ".join(self.quote_ident(c) for c in cols)
            sql = "SELECT %s FROM %s WHERE %s >= %s AND %s < %s ORDER BY %s %s" % (
                ", ".join(self.quote_ident(c) for c in cols), self.quote_ident(table),
                self.quote_ident(date_col), ph, self.quote_ident(date_col), ph,
                order_sql, self._page_sql(int(offset), int(limit)),
            )
            cur.execute(sql, [start, end])
            return [dict(zip(cols, (coerce_value(v) for v in r))) for r in cur.fetchall()]
        finally:
            conn.close()

    def _page_sql(self, offset, limit):
        return "LIMIT %d OFFSET %d" % (limit, offset)

    def row_exists(self, conn, table, key_columns, key_values):
        raise NotImplementedError

    def upsert_row(self, conn, table, row, pk_col=None, key_columns=None):
        """Insert row (dict of column->value). If pk_col is set, performs a
        real upsert. Otherwise falls back to an existence check against
        key_columns before inserting (dedupe-by-natural-key, matching the
        pattern used by the original attendance_sync script)."""
        raise NotImplementedError


# ------------------------------------------------------------------ Postgres
class PostgresAdapter(BaseAdapter):
    db_type = "postgresql"
    placeholder = "%s"

    def _driver(self):
        import psycopg2
        return psycopg2

    def connect(self, info, database=None):
        psycopg2 = self._driver()
        return psycopg2.connect(
            host=info["host"],
            port=int(info.get("port") or 5432),
            dbname=database or info.get("database") or "postgres",
            user=info["user"],
            password=info.get("password", ""),
            connect_timeout=10,
        )

    def quote_ident(self, name):
        return '"%s"' % name.replace('"', '""')

    def list_databases(self, info):
        conn = self.connect(info, database="postgres")
        try:
            cur = conn.cursor()
            cur.execute("SELECT datname FROM pg_database WHERE datistemplate = false ORDER BY datname")
            return [r[0] for r in cur.fetchall()]
        finally:
            conn.close()

    def create_database(self, info, db_name):
        conn = self.connect(info, database="postgres")
        try:
            conn.autocommit = True
            cur = conn.cursor()
            cur.execute("CREATE DATABASE %s" % self.quote_ident(db_name))
        finally:
            conn.close()

    def list_tables(self, info):
        conn = self.connect(info)
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema='public' ORDER BY table_name"
            )
            return [r[0] for r in cur.fetchall()]
        finally:
            conn.close()

    def get_columns(self, info, table):
        conn = self.connect(info)
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position",
                (table,),
            )
            return cur.fetchall()
        finally:
            conn.close()

    def create_table(self, info, table, columns, pk_col=None):
        conn = self.connect(info)
        try:
            cur = conn.cursor()
            col_defs = ['%s %s' % (self.quote_ident(c), t) for c, t in columns]
            if pk_col:
                col_defs.append("PRIMARY KEY (%s)" % self.quote_ident(pk_col))
            sql = "CREATE TABLE IF NOT EXISTS %s (%s)" % (self.quote_ident(table), ", ".join(col_defs))
            cur.execute(sql)
            conn.commit()
        finally:
            conn.close()

    def fetch_rows(self, info, table, columns, watermark_col=None, since_value=None, limit=None):
        conn = self.connect(info)
        try:
            cur = conn.cursor()
            col_sql = ", ".join(self.quote_ident(c) for c in columns)
            sql = "SELECT %s FROM %s" % (col_sql, self.quote_ident(table))
            params = []
            if watermark_col and since_value is not None:
                sql += " WHERE %s > %%s" % self.quote_ident(watermark_col)
                params.append(since_value)
            if watermark_col:
                sql += " ORDER BY %s ASC" % self.quote_ident(watermark_col)
            if limit:
                sql += " LIMIT %d" % limit
            cur.execute(sql, params)
            rows = cur.fetchall()
            return [dict(zip(columns, (coerce_value(v) for v in r))) for r in rows]
        finally:
            conn.close()

    def row_exists(self, conn, table, key_columns, key_values):
        cur = conn.cursor()
        where = " AND ".join("%s = %%s" % self.quote_ident(c) for c in key_columns)
        cur.execute("SELECT 1 FROM %s WHERE %s LIMIT 1" % (self.quote_ident(table), where), key_values)
        return cur.fetchone() is not None

    def upsert_row(self, conn, table, row, pk_col=None, key_columns=None):
        cur = conn.cursor()
        cols = list(row.keys())
        col_sql = ", ".join(self.quote_ident(c) for c in cols)
        ph_sql = ", ".join(["%s"] * len(cols))
        if pk_col:
            update_cols = [c for c in cols if c != pk_col]
            update_sql = ", ".join("%s = EXCLUDED.%s" % (self.quote_ident(c), self.quote_ident(c)) for c in update_cols)
            sql = "INSERT INTO %s (%s) VALUES (%s) ON CONFLICT (%s) DO UPDATE SET %s" % (
                self.quote_ident(table), col_sql, ph_sql, self.quote_ident(pk_col), update_sql or "%s=%s" % (self.quote_ident(pk_col), self.quote_ident(pk_col))
            )
            cur.execute(sql, list(row.values()))
            return True
        else:
            key_columns = key_columns or cols
            if self.row_exists(conn, table, key_columns, [row[c] for c in key_columns]):
                return False
            sql = "INSERT INTO %s (%s) VALUES (%s)" % (self.quote_ident(table), col_sql, ph_sql)
            cur.execute(sql, list(row.values()))
            return True


# --------------------------------------------------------------------- MySQL
class MySQLAdapter(BaseAdapter):
    db_type = "mysql"
    placeholder = "%s"

    def _driver(self):
        import mysql.connector
        return mysql.connector

    def connect(self, info, database=None):
        mysqlc = self._driver()
        kwargs = dict(
            host=info["host"],
            port=int(info.get("port") or 3306),
            user=info["user"],
            password=info.get("password", ""),
            connection_timeout=10,
            # Forces the connector's pure-Python implementation instead of its
            # C extension. The C extension delegates authentication to native
            # plugin modules that aren't always present (this is the cause of
            # "Authentication plugin 'mysql_native_password' cannot be loaded"
            # on accounts still using that older auth method) - the pure
            # implementation has every standard auth method built in.
            use_pure=True,
        )
        if database:
            kwargs["database"] = database
        return mysqlc.connect(**kwargs)

    def quote_ident(self, name):
        return "`%s`" % name.replace("`", "``")

    def list_databases(self, info):
        conn = self.connect(info)
        try:
            cur = conn.cursor()
            cur.execute("SHOW DATABASES")
            system_dbs = {"information_schema", "mysql", "performance_schema", "sys"}
            return [r[0] for r in cur.fetchall() if r[0] not in system_dbs]
        finally:
            conn.close()

    def create_database(self, info, db_name):
        conn = self.connect(info)
        try:
            cur = conn.cursor()
            cur.execute("CREATE DATABASE IF NOT EXISTS %s" % self.quote_ident(db_name))
        finally:
            conn.close()

    def list_tables(self, info):
        conn = self.connect(info, database=info.get("database"))
        try:
            cur = conn.cursor()
            cur.execute("SHOW TABLES")
            return [r[0] for r in cur.fetchall()]
        finally:
            conn.close()

    def get_columns(self, info, table):
        conn = self.connect(info, database=info.get("database"))
        try:
            cur = conn.cursor()
            # column_type (e.g. "varchar(50)") rather than data_type ("varchar"):
            # this type is reused verbatim in CREATE TABLE, and MySQL rejects a
            # bare VARCHAR with error 1064.
            cur.execute(
                "SELECT column_name, column_type FROM information_schema.columns "
                "WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
                (info.get("database"), table),
            )
            return [
                tuple(v.decode() if isinstance(v, (bytes, bytearray)) else v for v in r)
                for r in cur.fetchall()
            ]
        finally:
            conn.close()

    def create_table(self, info, table, columns, pk_col=None):
        conn = self.connect(info, database=info.get("database"))
        try:
            cur = conn.cursor()
            col_defs = ['%s %s' % (self.quote_ident(c), t) for c, t in columns]
            if pk_col:
                col_defs.append("PRIMARY KEY (%s)" % self.quote_ident(pk_col))
            sql = "CREATE TABLE IF NOT EXISTS %s (%s)" % (self.quote_ident(table), ", ".join(col_defs))
            cur.execute(sql)
            conn.commit()
        finally:
            conn.close()

    def fetch_rows(self, info, table, columns, watermark_col=None, since_value=None, limit=None):
        conn = self.connect(info, database=info.get("database"))
        try:
            cur = conn.cursor()
            col_sql = ", ".join(self.quote_ident(c) for c in columns)
            sql = "SELECT %s FROM %s" % (col_sql, self.quote_ident(table))
            params = []
            if watermark_col and since_value is not None:
                sql += " WHERE %s > %%s" % self.quote_ident(watermark_col)
                params.append(since_value)
            if watermark_col:
                sql += " ORDER BY %s ASC" % self.quote_ident(watermark_col)
            if limit:
                sql += " LIMIT %d" % limit
            cur.execute(sql, params)
            rows = cur.fetchall()
            return [dict(zip(columns, (coerce_value(v) for v in r))) for r in rows]
        finally:
            conn.close()

    def row_exists(self, conn, table, key_columns, key_values):
        cur = conn.cursor()
        where = " AND ".join("%s = %%s" % self.quote_ident(c) for c in key_columns)
        cur.execute("SELECT 1 FROM %s WHERE %s LIMIT 1" % (self.quote_ident(table), where), key_values)
        return cur.fetchone() is not None

    def upsert_row(self, conn, table, row, pk_col=None, key_columns=None):
        cur = conn.cursor()
        cols = list(row.keys())
        col_sql = ", ".join(self.quote_ident(c) for c in cols)
        ph_sql = ", ".join(["%s"] * len(cols))
        if pk_col:
            update_cols = [c for c in cols if c != pk_col]
            update_sql = ", ".join("%s = VALUES(%s)" % (self.quote_ident(c), self.quote_ident(c)) for c in update_cols)
            sql = "INSERT INTO %s (%s) VALUES (%s) ON DUPLICATE KEY UPDATE %s" % (
                self.quote_ident(table), col_sql, ph_sql, update_sql or "%s=%s" % (self.quote_ident(pk_col), self.quote_ident(pk_col))
            )
            cur.execute(sql, list(row.values()))
            return True
        else:
            key_columns = key_columns or cols
            if self.row_exists(conn, table, key_columns, [row[c] for c in key_columns]):
                return False
            sql = "INSERT INTO %s (%s) VALUES (%s)" % (self.quote_ident(table), col_sql, ph_sql)
            cur.execute(sql, list(row.values()))
            return True


# --------------------------------------------------------------------- MSSQL
class MSSQLAdapter(BaseAdapter):
    db_type = "mssql"
    placeholder = "?"

    def _page_sql(self, offset, limit):
        return "OFFSET %d ROWS FETCH NEXT %d ROWS ONLY" % (offset, limit)

    def _driver(self):
        import pyodbc
        return pyodbc

    def _pick_driver_name(self, pyodbc):
        preferred = [
            "ODBC Driver 18 for SQL Server",
            "ODBC Driver 17 for SQL Server",
            "ODBC Driver 13 for SQL Server",
            "SQL Server Native Client 11.0",
            "SQL Server",
        ]
        available = pyodbc.drivers()
        for p in preferred:
            if p in available:
                return p
        if available:
            return available[0]
        raise ConnectionError_(
            "No SQL Server ODBC driver found. Install 'ODBC Driver 17 for SQL Server' "
            "(Microsoft) and try again."
        )

    def connect(self, info, database=None):
        pyodbc = self._driver()
        driver = self._pick_driver_name(pyodbc)
        server = info["host"]
        if info.get("port"):
            server = "%s,%s" % (info["host"], info["port"])
        conn_str = (
            "DRIVER={%s};SERVER=%s;DATABASE=%s;UID=%s;PWD=%s;"
            "TrustServerCertificate=yes;Connection Timeout=10" % (
                driver, server, database or info.get("database") or "master",
                info["user"], info.get("password", ""),
            )
        )
        return pyodbc.connect(conn_str, autocommit=False)

    def quote_ident(self, name):
        return "[%s]" % name.replace("]", "]]")

    def list_databases(self, info):
        conn = self.connect(info, database="master")
        try:
            cur = conn.cursor()
            cur.execute("SELECT name FROM sys.databases WHERE database_id > 4 ORDER BY name")
            return [r[0] for r in cur.fetchall()]
        finally:
            conn.close()

    def create_database(self, info, db_name):
        conn = self.connect(info, database="master")
        try:
            conn.autocommit = True
            cur = conn.cursor()
            cur.execute("CREATE DATABASE %s" % self.quote_ident(db_name))
        finally:
            conn.close()

    def list_tables(self, info):
        conn = self.connect(info)
        try:
            cur = conn.cursor()
            cur.execute("SELECT table_name FROM information_schema.tables WHERE table_type='BASE TABLE' ORDER BY table_name")
            return [r[0] for r in cur.fetchall()]
        finally:
            conn.close()

    def get_columns(self, info, table):
        conn = self.connect(info)
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_name=? ORDER BY ordinal_position",
                (table,),
            )
            return cur.fetchall()
        finally:
            conn.close()

    def create_table(self, info, table, columns, pk_col=None):
        conn = self.connect(info)
        try:
            cur = conn.cursor()
            col_defs = ['%s %s' % (self.quote_ident(c), t) for c, t in columns]
            if pk_col:
                col_defs.append("PRIMARY KEY (%s)" % self.quote_ident(pk_col))
            sql = (
                "IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = '%s') "
                "CREATE TABLE %s (%s)" % (table.replace("'", "''"), self.quote_ident(table), ", ".join(col_defs))
            )
            cur.execute(sql)
            conn.commit()
        finally:
            conn.close()

    def fetch_rows(self, info, table, columns, watermark_col=None, since_value=None, limit=None):
        conn = self.connect(info)
        try:
            cur = conn.cursor()
            col_sql = ", ".join(self.quote_ident(c) for c in columns)
            top_sql = "TOP %d " % limit if limit else ""
            sql = "SELECT %s%s FROM %s" % (top_sql, col_sql, self.quote_ident(table))
            params = []
            if watermark_col and since_value is not None:
                sql += " WHERE %s > ?" % self.quote_ident(watermark_col)
                params.append(since_value)
            if watermark_col:
                sql += " ORDER BY %s ASC" % self.quote_ident(watermark_col)
            cur.execute(sql, params)
            rows = cur.fetchall()
            return [dict(zip(columns, (coerce_value(v) for v in r))) for r in rows]
        finally:
            conn.close()

    def row_exists(self, conn, table, key_columns, key_values):
        cur = conn.cursor()
        where = " AND ".join("%s = ?" % self.quote_ident(c) for c in key_columns)
        cur.execute("SELECT TOP 1 1 FROM %s WHERE %s" % (self.quote_ident(table), where), key_values)
        return cur.fetchone() is not None

    def upsert_row(self, conn, table, row, pk_col=None, key_columns=None):
        cur = conn.cursor()
        cols = list(row.keys())
        values = list(row.values())
        if pk_col:
            key_columns = [pk_col]
        else:
            key_columns = key_columns or cols
        key_values = [row[c] for c in key_columns]
        if self.row_exists(conn, table, key_columns, key_values):
            if not pk_col:
                return False
            update_cols = [c for c in cols if c != pk_col]
            if update_cols:
                set_sql = ", ".join("%s = ?" % self.quote_ident(c) for c in update_cols)
                where = " AND ".join("%s = ?" % self.quote_ident(c) for c in key_columns)
                cur.execute(
                    "UPDATE %s SET %s WHERE %s" % (self.quote_ident(table), set_sql, where),
                    [row[c] for c in update_cols] + key_values,
                )
            return True
        col_sql = ", ".join(self.quote_ident(c) for c in cols)
        ph_sql = ", ".join(["?"] * len(cols))
        cur.execute("INSERT INTO %s (%s) VALUES (%s)" % (self.quote_ident(table), col_sql, ph_sql), values)
        return True


_ADAPTERS = {
    "postgresql": PostgresAdapter,
    "mysql": MySQLAdapter,
    "mssql": MSSQLAdapter,
}


def get_adapter(db_type):
    try:
        return _ADAPTERS[db_type]()
    except KeyError:
        raise ValueError("Unsupported database type: %s" % db_type)
