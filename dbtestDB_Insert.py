import pyodbc
import sys
import uuid
from DataBaseModule import Insert_One, _connect, ConnDBResult, insert_many

sys.stdout.reconfigure(encoding='utf-8')
conn = None
connStr = (
    "DRIVER={ODBC Driver 18 for SQL Server};"
    "SERVER=localhost,1433;"
    "DATABASE=radiopaediaDB;"
    "UID=xrayuser;PWD=1qaz2wsx;"
    "Encrypt=yes;TrustServerCertificate=yes"
)
conn_obj = _connect(connStr)
conn = conn_obj.conn
if conn is not None:
    sqlstr = """
    Insert Into article_menu (
        article_main_id, title_flag, li_text, li_text_content, li_child_text, li_child_text_content, text_src
        ) values (?, ?, ?, ?, ?, ?, ?)
    """
    newId = str(uuid.uuid4())  # 產生一個新的 UUID
    '''
    row = {
        "article_main_id": newId,
        "title_flag": "A",
        "li_text": "Example text",
        "li_text_content": "",
        "li_child_text": "",
        "li_child_text_content": "",
        "text_src": ""
    }

    params = (
        row["article_main_id"],
        row["title_flag"],
        row["li_text"],
        row["li_child_text_content"],
        row["li_child_text"],
        row["li_child_text_content"],
        row["text_src"]
    )
    '''

    # result = Insert_One(sqlstr, conn, params)
    row_params = []
    for i in range(1, 11):
        new_id = str(uuid.uuid4())
        row = {
            "article_main_id": new_id,
            "title_flag": chr(65 + i),
            "li_text": f"Example text{i}",
            "li_text_content": "",
            "li_child_text": "",
            "li_child_text_content": "",
            "text_src": ""
        }
        params = (
            row["article_main_id"],
            row["title_flag"],
            row["li_text"],
            row["li_child_text_content"],
            row["li_child_text"],
            row["li_child_text_content"],
            row["text_src"]
        )
        row_params.append(params)

    result = insert_many(sqlstr, conn, row_params)

    print(f"{result.ok}/ {result.error}")
