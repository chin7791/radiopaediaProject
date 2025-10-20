from bs4 import BeautifulSoup
import requests
import time
import random
import sys
import csv
import re
import unicodedata
import uuid
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from DataBaseModule import Insert_One, _connect, ConnDBResult, insert_many, Select_Data, Select_One, Update_many
from datetime import datetime
from article_menu_module import insertParams, make_params_list, _norm_text, build_lookup, bulid_looup_multi
from urllib.parse import urljoin
from collections import defaultdict

'''
Articles Menu 
存入 article_menu Table　，  title_flag = 'All'
li_text = 'Max_Pages' ， li_child_text 記錄總頁數， li_child_text_content 記錄總 Article 數
'''

sys.stdout.reconfigure(encoding='utf-8')
base_url = "https://radiopaedia.org/"
# login_url = "https://radiopaedia.org/sessions/new"
login_url = "https://radiopaedia.org/sessions/new?lang=us&return_to=%2F%3Flang%3Dus"
article_url = "https://radiopaedia.org/search?scope=articles&sort=date_of_last_edit"


userID = "changshun39@gmail.com"
userPWD = "813302011"


def request_login():
    # === 建立 session ===
    sess = requests.Session()
    # 加入瀏覽器 headers，避免被辨識為 bot
    sess.headers.update({
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/114.0.0.0 Safari/537.36"),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Referer": base_url,
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1"
    })

    # === 1) 先 GET login page 取 csrf token ===
    res_login_page = sess.get(login_url)
    print(f"login page url: {res_login_page.url}")
    print(f"status code: {res_login_page.status_code}")

    soup = BeautifulSoup(res_login_page.text, "html.parser")
    inp = soup.find("input", {"name": "authenticity_token"})
    if inp is None:
        print("找不到 authenticity_token ，HTML 可能是 mobile 版")
        return None
    else:
        token = inp['value']
        print(f"token: {token}")

    # 2) POST 帳密 + token 登入
    payload = {
        "authenticity": token,
        "user[identity]": userID,
        "user[password]": userPWD,
        "commit": "Log in"
    }
    # login 登入網頁
    login_res = sess.post(login_url, data=payload, allow_redirects=True)
    print("login status:", login_res.status_code)

    if login_res.status_code == 200 and (("Log out" in login_res.text) or sess.cookies.get_dict()):
        print("Login OK!!")
        return sess
    else:
        print("Login Fail!!", f"login status: {login_res.status_code}")
        return None


def request_logout(sess: requests.Session) -> bool:
    # 1) 先 GET 首頁（登入後），拿到實際的 logout 連結
    r = sess.get(base_url)  # ← 要 GET，不是 POST
    if r.status_code != 200:
        print("logout: fetch base page failed:", r.status_code)
        sess.close()
        return False

    soup = BeautifulSoup(r.text, "html.parser")
    a = soup.find("a", string=lambda s: s and s.strip().lower() == "log out")
    candidates = []
    if a and a.get("href"):
        candidates.append(urljoin(base_url, a["href"]))  # 例如 /sessions/logout
    # 備援常見路徑
    candidates += [urljoin(base_url, "/users/sign_out"),
                   urljoin(base_url, "/logout")]

    # 2) 先用 GET 嘗試（因為你抓到的就是 GET 連結）
    for url in candidates:
        res = sess.get(
            url, headers={"Referer": base_url}, allow_redirects=False)
        if res.status_code in (200, 302, 303, 204):
            print("logout OK (GET):", res.status_code, url)
            # 確認一下是否真的登出
            chk = sess.get(base_url)
            # print("check log out:", chk.text)
            ok = ("Log out" not in chk.text)
            sess.close()
            return ok

    print("logout failed; last status:", res.status_code, url)
    sess.close()
    return False


def crawl_article_pages(sess):
    global max_page
    res = sess.get(article_url)
    # print("Get Page Status: ", res.status_code)
    soup = BeautifulSoup(res.text, "html.parser")
    max_page = 1
    page_div = soup.find("div", class_="pagination clear")

    if page_div:
        for a in page_div.find_all("a"):
            txt = a.get_text(strip=True)
            if txt.isdigit():
                max_page = max(max_page, int(txt))
    print("maxPage: ", max_page)


all_params = []


def crawl_article_content(sess, maxPages, output_csv='radiopaedia_articles.csv',
                          pause_every: int = 30, pause_seconds: float = 3.0,
                          jitter: tuple[float, float] | None = None,) -> int:
    """
    sess        : 已經成功登入的 requests.Session()
    start_page  : 起始頁數
    end_page    : 結束頁數
    output_csv  : 輸出的 CSV 檔名
    """
    print(f"pages total: {max_page}")
    article_rows = 0

    page_url = f"https://radiopaedia.org/search"
    records = []
    data_rows = []
    base_referer = "https://radiopaedia.org/search?scope=articles&sort=date_of_last_edit"
    delay_lo, delay_hi = 0.4, 0.8       # 無 429 時的每頁延遲
    no429_streak = 0                    # 無 429 時的每頁延遲
    row_count = 0
    print(f"start:  {datetime.now()}")
    for p in range(1, 1+1):
        params = {
            'page': p,
            'scope': 'articles',
            'sort': 'date_of_last_edit'
        }
        referer = f"{base_referer}&page={max(1, p-1)}"
        soup = None
        for attempt in range(4):
            try:
                r = sess.get(page_url, params=params,
                             headers={"Referer": referer}, allow_redirects=False, timeout=30)
            except requests.RequestException as e:
                wait = min(120, (2**attempt) + random.uniform(0, 2))
                print(
                    f"page {p}, attempt {attempt}, exception: {e}, wait={wait:.1f}s")
                time.sleep(wait)
                continue

            if r.status_code != 200:
                ra = r.headers.get('Retry-After')
                wait = float(ra) if ra else min(
                    120, (2 ** attempt) + random.uniform(0, 2))
                print(
                    f"page {p}, status= {r.status_code}  url: {r.request.url} retry:{ra}")
                time.sleep(wait)
                continue
            # 成功拿到 200 → 跳出
            break
        else:
            print(f"[skip] url:{referer}   all retries failed. ")
            continue
            '''
            if not r.ok:
                print(f"page {p}, status={r.status_code}  url:{r.request.url}")
                continue
            '''

        soup = BeautifulSoup(r.text, 'html.parser')

        listings = soup.find(
            "div", class_="col-xs-12 search-results-listing")
        if listings:
            a_tags = listings.find_all("a")
            if a_tags:
                for tag in a_tags:
                    a_href = f"https://radiopaedia.org{tag['href']}" if a_tags else None
                    title_div = tag.find('div', class_='col-xs-12 no-padding')
                    title_h4 = tag.find(
                        'h4', class_='search-result-title-text') if title_div else None
                    title = title_h4.get_text(strip=True) if title_h4 else None

                    body_div = tag.find(
                        'div',  class_='search-result-body')
                    body = body_div.get_text(
                        strip=True) if body_div else None
                    records.append((a_href, title, body))
                    new_id1 = insertParams(
                        "All", "", title, None, None, a_href, body, None, data_rows)
                    row_count += 1
                print(f"page: {p}  rows: {row_count}  ")

        # 把每頁固定 sleep 改成：沒 429 → 只睡 0.4–0.8 秒；遇到 429 → 依 Retry-After 或指數退避。也把 Referer 設成「上一頁」，風控更不敏感。
        time.sleep(random.uniform(delay_lo, delay_hi))  # 也可以加上每頁的微小隨機延遲（降低規律性）
        no429_streak += 1
        if no429_streak % 15 == 0:
            time.sleep(random.uniform(10, 20))

    for d in data_rows:
        if not d.get("createDT"):
            d["createDT"] = datetime.now()
            # d["createDT"] = datetime.now().strftime("%Y/%m/%d %H:%M:%S")
    page_params = make_params_list(data_rows)
    all_params.extend(page_params)

    article_rows = len(page_params)
    return article_rows


def get_by_title(lookup: dict[str, dict], title: str) -> dict | None:
    return lookup.get(_norm_text(title))


def get_article_section(sess, artSection: str, pause_every: int = 30, pause_seconds: float = 3.0,
                        jitter: tuple[float, float] | None = None) -> list:
    page_url = f"https://radiopaedia.org/search"
    records = []
    data_rows = []
    base_referer = "https://radiopaedia.org/search?lang=us&scope=articles&sort=date_of_last_edit"
    delay_lo, delay_hi = 0.4, 0.8       # 無 429 時的每頁延遲
    no429_streak = 0                    # 無 429 時的每頁延遲
    row_count = 0
    section_url = f"{base_referer}&page=1&section={artSection}"
    res = sess.get(section_url)

    soup = BeautifulSoup(res.text, "html.parser")
    max_page = 1
    page_div = soup.find("div", class_="pagination clear")

    if page_div:
        for a in page_div.find_all("a"):
            txt = a.get_text(strip=True)
            # print("page: ", txt)
            if txt.isdigit():
                max_page = max(max_page, int(txt))
        # print("section_maxPage: ", max_page)

    print("Get Section Page:  url: ", section_url, "max:", max_page)

    # print(f"start:  {datetime.now()}")
    section_list = []
    for p in range(1, max_page+1):
        params = {
            'page': p,
            'scope': 'articles',
            'sort': 'date_of_last_edit',
            'section': artSection
        }
        referer = f"{base_referer}&page={max(1, p-1)}&section={artSection}"
        soup = None
        for attempt in range(4):  # 有5次重試的機會
            try:
                r = sess.get(page_url, params=params,
                             headers={"Referer": referer}, allow_redirects=False, timeout=30)
            except requests.RequestException as e:
                wait = min(120, (2 ** attempt) + random.uniform(0, 2))
                print(
                    f"section {artSection} page {p}, attempt {attempt}, exception: {e}, wait={wait:.1f}s")
                time.sleep(wait)
                continue
            # print(
            #    f"page {p}, status= {r.status_code}  url: {r.request.url} ")
            if r.status_code != 200:
                ra = r.headers.get('Retry-After')
                wait = float(ra) if ra else min(
                    120, (2 ** attempt) + random.uniform(0, 2))
                print(
                    f"page {p}, status= {r.status_code}  url: {r.request.url} retry:{ra}")
                time.sleep(wait)
                continue
            # 200 OK 就跳出重試圈
            break
        else:
            print(f"[skip] url:{referer}   all retries failed. ")
            continue

        soup1 = BeautifulSoup(r.text, 'html.parser')

        listings = soup1.find(
            "div", class_="col-xs-12 search-results-listing")
        if listings:
            a_tags = listings.find_all("a")
            if a_tags:
                for tag in a_tags:
                    a_href = f"https://radiopaedia.org{tag['href']}" if a_tags else None
                    title_div = tag.find('div', class_='col-xs-12 no-padding')
                    title_h4 = tag.find(
                        'h4', class_='search-result-title-text') if title_div else None
                    title = title_h4.get_text(strip=True) if title_h4 else None
                    section_list.append([artSection, title, a_href])

        time.sleep(random.uniform(delay_lo, delay_hi))  # 也可以加上每頁的微小隨機延遲（降低規律性）
        no429_streak += 1
        if no429_streak % 40 == 0:
            time.sleep(random.uniform(10, 20))

    return section_list


if __name__ == "__main__":
    sess = request_login()
    insert_params = []
    update_params = []

    if sess:
        crawl_article_pages(sess)
        article_rows = crawl_article_content(
            sess, max_page, output_csv='radiopaedia_articles.csv',
            pause_every=30,  # ← 每 30 頁暫停
            pause_seconds=3.0,  # ← 暫停 3 秒
            jitter=(-0.5, 0.8))  # ← 可選：加入些微抖動，讓時間更像人類行為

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
            # 查DB Table 上次抓到最到的筆數是多少
            print("conn is none?", conn is None)
            sqlStr_S = "Select * from article_menu where title_flag = ? and li_text = ?"
            params_S = ["All", "Max_Pages"]
            MaxPage_result = Select_Data(sqlStr_S, conn, params_S)
            print(MaxPage_result.ok, MaxPage_result.error)
            rows_S = MaxPage_result.data or []
            max_rows = 0

            if rows_S:
                row = rows_S[0]
                raw = row["li_child_text_content"]
                max_rows = int(str(raw).strip())

            sqlStr_S1 = "Select * from article_menu where title_flag = ? and li_text != ?"
            params_S1 = ["All", "Max_Pages"]
            article_result = Select_Data(sqlStr_S1, conn, params_S1)
            article_records = article_result.data or []
            lookup_title = defaultdict(list)
            if article_records:
                lookup_title = build_lookup(article_records)

            if max_rows == 0 and article_rows > 0:
                allRows = len(all_params)
                data_row = []
                new_id2 = insertParams(
                    "All", "Max_Pages", None, str(max_page), allRows, None, None, datetime.now(), data_row)
                all_params.extend(make_params_list(data_row))
                insert_params = all_params

            # print("rows:", max_rows, len(all_params))
            # print("lookup: ", lookup_title)
            notDiff_rows = 0
            if max_rows > 0:
                cols = ["article_main_id", "title_flag", "li_text", "li_text_content",
                        "li_child_text", "li_child_text_content", "text_src", "abstract", "createDT"]

                for r in all_params:
                    # 爬到的資料 li_text_content
                    rec = dict(zip(cols, r))
                    title = _norm_text(rec.get("li_text_content")) or ""
                    abstract = _norm_text(rec["abstract"])
                    new_abstract = rec["abstract"]
                    new_src = rec["text_src"]
                    hit = get_by_title(lookup_title, title)

                    if hit:
                        # print(title, " hit:", hit)
                        hit_abstract = _norm_text(hit["abstract"])
                        hit_key = hit["article_main_id"]
                        hit_old_src = hit["text_src"]
                        # print("arstract:", len(abstract), "/", len(hit_abstract), hit["article_main_id"])
                        if (len(abstract) != len(hit_abstract)) or (new_src != hit_old_src):
                            update_list = [new_abstract,
                                           new_src, None, hit_key]
                            update_params.append(update_list)
                        else:
                            notDiff_rows += 1
                    else:
                        insert_params.append(r)
                        # print("not hit: ", hit)

            print("all rows:", len(all_params), "update_ rows:", len(update_params),
                  "insert_ rows:", len(insert_params), "not different: ", notDiff_rows, "datetime: ", datetime.now())

            if len(update_params) > 0:
                for r in update_params:
                    if not r[2]:
                        r[2] = datetime.now()
                updatSqlStr = "update article_menu set abstract=?, text_src=?, modifyDT=? where article_main_id=?"
                res = Update_many(updatSqlStr, conn, update_params)
                print(res.error)

            if len(insert_params) > 0:
                sqlstr = (
                    "Insert Into article_menu "
                    "(article_main_id, title_flag, li_text, li_text_content, "
                    "li_child_text, li_child_text_content, text_src, abstract, createDT) "
                    " values (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                )
                try:
                    result = insert_many(sqlstr, conn, insert_params)
                    print(result.ok, result.error)
                finally:
                    if conn and max_rows == 0:
                        conn.close()

            if len(update_params) > 0 and len(insert_params) > 0 and max_rows > 0:
                updateSqlStr = "update article_menu set li_child_text=?, li_child_text_content=? where title_flag = ? and li_text = ?"
                update_list = [max_page, article_rows, "All", "Max_Pages"]
                update_param = []
                update_param.append(update_list)
                try:
                    res = Update_many(updateSqlStr, conn, update_param)
                    print("update_All_MaxPages:", res.error)
                finally:
                    if conn:
                        conn.close()

            article_section = ["Anatomy", "Approach", "Artificial+Intelligence",
                               "Classifications", "Gamuts", "Imaging+Technology", "Interventional+Radiology",
                               "Mnemonics", "Pathology", "Radiography", "Signs", "Staging", "Syndromes"]

            # article_section = ["Syndromes"]
            section_list = []
            section_list_all = []
            for s in article_section:
                print("section_list: ", s)
                section_list = get_article_section(sess, s,
                                                   pause_every=30,  # ← 每 30 頁暫停
                                                   pause_seconds=3.0,  # ← 暫停 3 秒
                                                   # ← 可選：加入些微抖動，讓時間更像人類行為)
                                                   jitter=(-0.5, 0.8))
                section_list_all.extend(section_list)

            article_section = []
            article_section_notlist = []
            for sc in section_list_all:
                sectionStr = sc[0].strip()
                titleS = sc[1].strip()
                hrefS = sc[2].strip()
                sqlStr_S1 = "Select * from article_menu where title_flag = ? and li_text_content = ? and text_src = ?"
                params_S1 = ["All", titleS, hrefS]
                art_res = Select_Data(sqlStr_S1, conn, params_S1)
                art_records = art_res.data or []
                sectionDT = datetime.now()
                if art_records:
                    articleID = art_records[0]["article_main_id"] if isinstance(
                        art_records, list) and art_records else ""
                    section_check_sql = "select * from article_section where article_main_id = ? and section_name = ? and article_title =?"
                    sec_param = [articleID, sectionStr, titleS]
                    sec_res = Select_One(section_check_sql, conn, sec_param)
                    # print("sec_res: ", sec_res.ok, "/", sec_res.error)
                    if not sec_res.data:
                        # print("sec_res: ", articleID)
                        article_section.append(
                            [str(uuid.uuid4()), sectionStr, articleID, titleS, hrefS, sectionDT])
                else:
                    article_section_notlist.append(
                        [sectionStr, titleS, hrefS])

                    # print("articl: ", art_records.get("article_main_id"))
            print("section_list: ", len(section_list), "/",
                  len(section_list_all), "/ insert: ", len(article_section))
            if len(article_section) > 0:
                section_insert_sql = ("insert into article_section ("
                                      "section_ID,section_name,article_main_id,article_title,article_url,createDT)"
                                      " values ( ?, ?, ?, ?, ?, ?)")
                sectionRes = insert_many(
                    section_insert_sql, conn, article_section)
                if sectionRes.ok == False:
                    print("sectoin_insert_error: ", sectionRes.error)

            if len(article_section_notlist) > 0:
                with open("radiopaedia_articles.csv", 'w', newline='', encoding='utf-8') as f:
                    writer = csv.writer(f)
                    writer.writerow(['sectionStr', 'titleS', 'hrefS'])
                    for row in article_section_notlist:
                        writer.writerow(row)
                    print(
                        f"Done! Total {len(article_section_notlist)} rows save to {"radiopaedia_articles.csv"}")

    out = request_logout(sess)
    print("logout result:", out)
