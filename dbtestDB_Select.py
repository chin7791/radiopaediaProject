import pyodbc
import sys
from DataBaseModule import _connect, radioDB_Select, ConnDBResult

# 讓 Python 對終端機用 UTF-8 輸出（避免 VS Code/Windows 亂碼
sys.stdout.reconfigure(encoding='utf-8')
conn = None
cursor = None

connStr = (
    "DRIVER={ODBC Driver 18 for SQL Server};"
    "SERVER=localhost,1433;"
    "DATABASE=radiopaediaDB;"
    "UID=xrayuser;PWD=1qaz2wsx;"
    "Encrypt=yes;TrustServerCertificate=yes"
)
connClass = _connect(connStr)
if connClass.ok:
    conn = connClass.conn
    print(f"Connection DB OK")
else:
    err = connClass.error
    print(f"Connection DB Error: {err['type']}  sqlstate={err['sqlstate']}\n"
          f"msg={err['message']}")
if conn is not None:
    selectStr = "Select * From article_menu"
    records = radioDB_Select(selectStr, conn)
    if not records.ok:
        err = records.error
        param_strs = ", ".join(map(str, err.get('params', [])))
        print(f"[DB Error] {err['type']}  sqlstate={err['sqlstate']} \n"
              f"sql={err['sql']}   params={param_strs} \n"
              f"msg={err['message']}")
    else:
        for r in records.data:
            print(
                f"article_main_id = {r.article_main_id}\t{r.title_flag}\t{r.li_text}")
        conn.close()
