import string
import requests
import bs4
import os
import urllib
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import time
from selenium.webdriver.support import expected_conditions as EC
import re
import datetime
import sys
import pyodbc
import sys
import uuid
import random
from datetime import datetime
from DataBaseModule import Insert_One, _connect, ConnDBResult, insert_many, Select_Data, Update_One
from article_menu_module import insertParams, make_params_list, _norm_text, build_lookup, bulid_looup_multi

'''
醫學字詞 ， 存入article_menu Table ， title_flag ！= 'All'
'''
sys.stdout.reconfigure(encoding='utf-8')
# ------- Selenium 偽裝設定 -------
options = webdriver.ChromeOptions()
options.add_argument("--disable-blink-features=AutomationControlled")
options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                     "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")
driver = webdriver.Chrome(service=Service(
    ChromeDriverManager().install()), options=options)
driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
    "source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
})
# --------------------------------

base_url = "https://radiopaedia.org/articles/medical-abbreviations-and-acronyms-"
connUrl = ""
all_params = []
for idx, letter in enumerate(string.ascii_lowercase):
    connUrl = f"{base_url}{letter}"
    driver.get(connUrl)

    # Selenium，但加「隨機等待」＋降低偵測
    WebDriverWait(driver, 8).until(
        lambda d: d.execute_script("return document.readyState") == "complete"
    )
    # 等到 h1 出現（最多 5 秒）
    WebDriverWait(driver, 8).until(
        EC.presence_of_all_elements_located((By.TAG_NAME, "h1"))
    )
    # 模擬滑動及隨機延遲
    for _ in range(random.randint(1, 3)):
        driver.execute_script("window.scrollBy(0, 500);")
        time.sleep(random.uniform(0.3, 0.8))

    html = driver.page_source
    soup = bs4.BeautifulSoup(html, 'html.parser')
    full_title = soup.title.get_text(strip=True)
    # title = html_title.partition('|')[0].strip()
    title = re.sub(r'\s*\|.*$', '', full_title).strip()
    if '(' in title and ')' in title:
        title_flag = title.split('(')[1].split(')')[0]
    else:
        title_flag = title
    # print(f"title_flag: {title_flag}")

    body_div = soup.find("div", class_="body user-generated-content")

    if body_div:
        ul_tag = body_div.find("ul", recursive=False)
        data_rows = []
        if ul_tag:
            if title_flag == "A":
                for li in ul_tag.find_all("li", recursive=False):
                    li_p = li.find('p')
                    li_text = li_p.get_text(strip=True)
                    find_num = li_text.find(':')
                    li_text_content = ""
                    if find_num > 0:
                        li_text_content = li_text[find_num +
                                                  1:len(li_text)].strip()
                        li_text = li_text[:find_num].strip()

                    li_src = ""
                    li_a = li_p.find('a')
                    if li_a:
                        li_src = f'https://radiopaedia.org{li_a.get('href')}'

                    new_id = insertParams(
                        title_flag, li_text, li_text_content, None, None, li_src, None, None, data_rows)

                    ul_childs = li.find_all('ul', recursive=False)
                    li_child_text = ""
                    li_child_text_content = ""
                    # dt_now = datetime.now()
                    if ul_childs:
                        for ul_child in ul_childs:
                            ul_child_li = ul_child.find_all(
                                "li", recursive=False)
                            for li_child in ul_child_li:
                                li_child_p = li_child.find('p')
                                li_child_text = li_child_p.get_text(strip=True)
                                li_child_text_num = li_child_text.find(':')
                                li_child_text_content = ""
                                li_child_src = ""
                                if li_child_text_num > 0:
                                    li_child_text_content = li_child_text[li_child_text_num+1:len(
                                        li_child_text)]
                                    li_child_text = li_child_text[:li_child_text_num]
                                li_child_src = li_child_p.find('a')
                                if li_child_src:
                                    li_child_src = f'https://radiopaedia.org{li_child_src.get('href')}'

                                new_id1 = insertParams(
                                    title_flag, li_text, li_text_content, li_child_text, li_child_text_content, li_child_src, None, None, data_rows)
                            # print(
                            #    f"title_flag: {title_flag} / {li_text}/{li_text_content}  / liChild: {li_child_text}/{li_child_text_content} / src: {li_src}")
        # 整理rows 資料加入createDateTime
        '''
        for i, d in enumerate(data_rows):
            # dt = d.get("createDT")
            if d[7] is None:
                temp = list(d)
                temp[7] = datetime.now().strftime("%Y/%m/%d %H:%M:%S")
                data_rows[i] = tuple[temp]
        '''
        for d in data_rows:
            if not d.get("createDT"):
                d["createDT"] = datetime.now()
                # d["createDT"] = datetime.now().strftime("%Y/%m/%d %H:%M:%S")
        page_params = make_params_list(data_rows)
        all_params.extend(page_params)
        print(f"{title_flag}  len: {len(page_params)}")
     # 每爬 8 頁就休息 30 秒
    if idx % 8 == 0 and idx > 0:
        print(f"{title_flag} ==> rest")

    # 每頁抓完停 1~3 秒
    time.sleep(random.uniform(1.2, 3.0))

driver.quit()
print(f"total_counts = {len(all_params)}")
# for r in all_params:
# print(f"i{r[0]}/{r[1]}/{r[2]}/{r[3]}/{r[4]}/{r[5]}/{r[6]}/{r[7]}")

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
    acrony_sqlstr = "Select * from article_menu where title_flag != ?  and li_text != ? "
    a_params = ['All', 'Max_Pages']
    a_res = Select_Data(acrony_sqlstr, conn, a_params)
    if a_res.ok:
        a_records = a_res.data
        for ar in a_records:
            titleFlag = ar["title_flag"]
            a_text = ar["li_text"]

    sqlstr = (
        "Insert Into article_menu "
        "(article_main_id, title_flag, li_text, li_text_content, "
        "li_child_text, li_child_text_content, text_src, abstract, createDT) "
        " values (?, ?, ?, ?, ?, ?, ?, ?)"
    )
    try:
        result = insert_many(sqlstr, conn, all_params)
        print(f"{result.ok}/ {result.error}")
    except Exception as e:
        print(f"Encounter exception: {e}")
    finally:
        conn.close()
