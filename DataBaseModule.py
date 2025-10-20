import pyodbc
import sys
import json
import uuid
import decimal
import datetime
import re
from typing import Any, Iterable, List, Dict, Optional, Tuple, NamedTuple


sys.stdout.reconfigure(encoding='utf-8')


class radkoDBerror(RuntimeError):
    def __init__(self, message: str, *, sql: str, params: Iterable[Any] | None, sqlstate: str | None, cause: Exception):
        super().__init__(message)
        self.sql = sql
        self.params = list(params or [])
        self.sqlstate = sqlstate
        self.cause = cause              # 原始 pyodbc 例外


def _extract_sqlstate(err: Exception) -> str | None:
    # 從錯誤訊息中抓第一個像 [HY000]/[42S22] 這種 SQLSTATE
    m = re.search(r"\[([0-9A-Z]{5})\]", str(err))
    return m.group(1) if m else None


class DBResult(NamedTuple):
    ok: bool
    data: list[pyodbc.Row] | None
    error: dict[str, Any] | None


class ConnDBResult(NamedTuple):
    ok: bool
    conn: Optional[pyodbc.Connection]
    error: Optional[dict[str, Any]]


def _connect(connDB_str: str) -> ConnDBResult:
    try:
        conn = pyodbc.connect(connDB_str)
        # 1) 給 VARCHAR/CHAR → 用 UTF-8
        conn.setdecoding(pyodbc.SQL_CHAR, encoding='utf-8')
        # 2) 給 NVARCHAR/NCHAR → 一定要 UTF-16LE
        conn.setdecoding(pyodbc.SQL_WCHAR, encoding='utf-16le')
        # 3) Python 傳參數進 DB 的編碼（對 MSSQL 建議也設 UTF-16LE
        conn.setencoding('utf-16le')
        return ConnDBResult(True, conn, None)
    except pyodbc.Error as e:
        return ConnDBResult(False, None, {
            "type": type(e).__name__,
            "sqlstate": _extract_sqlstate(e),
            "message": str(e),
            "stage": "connect",
        })
    except Exception as e:
        return ConnDBResult(False, None, {
            "type": type(e).__name__,
            "sqlstate": None,
            "message": str(e),
            "stage": "connect",
        })

# def radioDB_Select(SQlStr: str, connStr, params: Optional[Iterable[Any]] = None) -> List[pyodbc.Row]:


def _as_list(params):
    # 把參數統一成 list；避免單一字串被當成可迭代而逐字元列出
    if params is None:
        return []
    if isinstance(params, (str, bytes)):
        return [params]
    try:
        return list(params)     # list/tuple 會變成 list
    except TypeError:
        return [params]         # 單一非可迭代值


def _fetchall_as_dicts(cur):
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def Select_Data(SQlStr: str, conn: Optional[pyodbc.Connection] = None,
                params: Optional[Iterable[Any]] = None) -> DBResult:
    try:
        cursor = None
        if conn is None:
            return DBResult(False, None, {
                "type": None,
                "sqlstate": None,
                "message": "Not Conn Object",
                "sql": None,
                "params": _as_list(params),
            })
        p_list = _as_list(params)
        cursor = conn.cursor()
        cursor.execute(SQlStr, p_list)

        if cursor.description is None:
            return DBResult(True, [], {
                "type": None,
                "sqlstate": None,
                "message": f"cursor.description: {cursor.description}",
                "sql": SQlStr,
                "params": _as_list(params),
            })

        rows = _fetchall_as_dicts(cursor)
        return DBResult(True, rows, {
            "type": None,
            "sqlstate": None,
            "message": f"Query Rows: {len(rows)}",
            "sql": SQlStr,
            "params": _as_list(params),
        })
    except pyodbc.Error as e:
        return DBResult(False, None, {
            "type": type(e).__name__,
            "sqlstate": _extract_sqlstate(e),
            "message": str(e),
            "sql": SQlStr,
            "params": _as_list(params),
        })


def Select_One(SQlStr: str, conn: Optional[pyodbc.Connection] = None,
               params: Optional[Iterable[Any]] = None) -> DBResult:
    try:
        cursor = None
        if conn is None:
            return DBResult(False, None, {
                "type": None,
                "sqlstate": None,
                "message": "Not Conn Object",
                "sql": None,
                "params": _as_list(params),
            })
        p_list = _as_list(params)
        cursor = conn.cursor()
        cursor.execute(SQlStr, p_list)
        row = cursor.fetchone()
        return DBResult(True, row, {
            "type": None,
            "sqlstate": None,
            "message": "Query OK!",
            "sql": SQlStr,
            "params": [],
        })
    except Exception as e:
        return DBResult(False, None, {
            "type": type(e).__name__,
            "sqlstate": _extract_sqlstate(e),
            "message": str(e),
            "sql": SQlStr,
            "params": list(params or []),
        })
    except pyodbc.Error as e:
        return DBResult(False, None, {
            "type": type(e).__name__,
            "sqlstate": _extract_sqlstate(e),
            "message": str(e),
            "sql": SQlStr,
            "params": _as_list(params),
        })


def insert_many(sqlstr: str, conn: Optional[pyodbc.Connection] = None,
                params: Optional[Iterable[Any]] = None) -> DBResult:
    try:
        if not params:
            return DBResult(False, None, {
                "type": None,
                "sqlstate": None,
                "message": "Note: Not Params",
                "sql": None,
                "params": [],
            })
        i = 0
        if conn is None:
            return DBResult(False, None, {
                "type": None,
                "sqlstate": None,
                "message": "Not Conn Object",
                "sql": None,
                "params": [],
            })
        cursor = conn.cursor()
        cursor.fast_executemany = True
        cursor.executemany(sqlstr, params)
        conn.commit()
        return DBResult(True, None, {
            "type": None,
            "sqlstate": None,
            "message": f"DataBase Insert OK!",
            "sql": sqlstr,
            "params": [],
        })
    except Exception as e:
        return DBResult(False, None, {
            "type": type(e).__name__,
            "sqlstate": _extract_sqlstate(e),
            "message": str(e),
            "sql": sqlstr,
            "params": list(params or []),
        })
    except pyodbc.Error as e:
        return DBResult(False, None, {
            "type": type(e).__name__,
            "sqlstate": _extract_sqlstate(e),
            "message": str(e),
            "sql": sqlstr,
            "params": list(params or []),
        })


def Insert_One(SQlStr: str, conn: Optional[pyodbc.Connection] = None,
               params: Optional[Iterable[Any]] = None) -> DBResult:
    try:
        if conn is not None:
            cursor = conn.cursor()
            cursor.execute(SQlStr, params or [])
            conn.commit()
            return DBResult(True, None, None)
        else:
            return DBResult(True, None, {
                "type": type(e).__name__,
                "sqlstate": None,
                "message": "Not Conn Object",
                "sql": SQlStr,
                "params": list(params or []),
            })
    except pyodbc.Error as e:
        return DBResult(False, None, {
            "type": type(e).__name__,
            "sqlstate": _extract_sqlstate(e),
            "message": str(e),
            "sql": SQlStr,
            "params": list(params or []),
        })


def radioDB_Insert(insertStr: str):
    try:
        connStr = (
            "DRIVER={ODBC Driver 18 for SQL Server};"
            "SERVER=localhost,1433;"
            "DATABASE=radiopaediaDB;"
            "UID=xrayuser;PWD=1qaz2wsx;"
            "Encrypt=yes;TrustServerCertificate=yes"
        )
        with _connect(connStr) as conn:
            cursor = conn.cursor()
            sqlStr = ""
            cursor.execute(sqlStr)
            # print('Connect [mssql] database successfully!')
    except Exception as e:
        print(f"Encounter exception: {e}")
    finally:
        conn.close()


def Update_One(SQlStr: str, conn: Optional[pyodbc.Connection] = None,
               params: Optional[Iterable[Any]] = None) -> DBResult:
    try:
        cursor = None
        if conn is None:
            return DBResult(False, None, {
                "type": None,
                "sqlstate": None,
                "message": "Not Conn Object",
                "sql": None,
                "params": _as_list(params),
            })
        p_list = _as_list(params)
        cursor = conn.cursor()
        cursor.execute(SQlStr, p_list)
        rowcount = cursor.rowcount
        conn.commit()
        cursor.close()
        return DBResult(True, None, {
            "type": None,
            "sqlstate": None,
            "message": "Database Update OK!",
            "rowcount": rowcount,
            "sql": SQlStr,
            "params": list(params or []),
        })
    except pyodbc.Error as e:
        return DBResult(False, None, {
            "type": type(e).__name__,
            "sqlstate": _extract_sqlstate(e),
            "message": str(e),
            "sql": SQlStr,
            "params": _as_list(params),
        })


def Update_many(SQlStr: str, conn: Optional[pyodbc.Connection] = None,
                params_seq: Optional[Iterable[Iterable[Any]]] = None) -> DBResult:
    try:
        cursor = None
        if not params_seq:
            return DBResult(False, None, {
                "type": None,
                "sqlstate": None,
                "message": "Note: Not Params",
                "sql": SQlStr,
                "params": [],
            })

        if conn is None:
            return DBResult(False, None, {
                "type": None,
                "sqlstate": None,
                "message": "Not Conn Object",
                "sql": None,
                "params": list(params_seq or []),
            })

        cursor = conn.cursor()
        cursor.executemany(SQlStr, params_seq)
        conn.commit()
        rowcount = cursor.rowcount
        cursor.close()
        return DBResult(True, None, {
            "type": None,
            "sqlstate": None,
            "message": "Database Update OK!",
            "rowcount": rowcount,
            "sql": SQlStr,
            "params": [],
        })
    except pyodbc.Error as e:
        return DBResult(False, None, {
            "type": type(e).__name__,
            "sqlstate": _extract_sqlstate(e),
            "message": str(e),
            "sql": SQlStr,
            "params": list(params_seq or []),
        })
