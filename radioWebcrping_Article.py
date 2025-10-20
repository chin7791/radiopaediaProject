import os
import re
import sys
import time
import json
import uuid
import random
import pyodbc
import datetime
import requests
import unicodedata
from bs4 import BeautifulSoup, BeautifulStoneSoup, NavigableString, Tag
from selenium.webdriver.support import expected_conditions as EC
from DataBaseModule import _connect, Select_Data, insert_many, Update_many, Select_One
from requests.adapters import HTTPAdapter, Retry
from urllib.parse import urlparse
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from article_menu_module import content_record
from io import BytesIO
from urllib.parse import urljoin
from bs4.element import Tag
from pathlib import Path
from typing import Union

# print("pyodbc version:", pyodbc.version)
# print("has Binary?:", hasattr(pyodbc, "Binary"))
# print("module file :", pyodbc.__file__)  # 確認載到的是真的 pyodbc
# 開始撈資料庫文章
sys.stdout.reconfigure(encoding='utf-8')


def build_session_with_retry() -> requests.Session:
    sess = requests.Session()
    # 常見 headers（可再依需要調整）
    # 加入瀏覽器 headers，避免被辨識為 bot
    sess.headers.update({
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/114.0.0.0 Safari/537.36"),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1"
    })
    retries = Retry(
        total=5,                    # 總重試次數
        backoff_factor=1.5,         # 指數退避係數
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["HEAD", "GET", "OPTIONS", "POST"]
    )
    adapter = HTTPAdapter(max_retries=retries)
    sess.mount("https://", adapter)
    sess.mount("http://", adapter)
    return sess


def create_driver():
    # 建立共用 WebDriver 初始化與錯誤重試封裝
    opts = webdriver.ChromeOptions()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")
    return webdriver.Chrome(service=Service(), options=opts)


def request_login(userID: str, userPWD: str) -> requests.Session | None:
    base_url = "https://radiopaedia.org/"
    login_url = "https://radiopaedia.org/sessions/new?lang=us&return_to=%2F%3Flang%3Dus"
    # === 建立 session ===
    sess = build_session_with_retry()

    # === 1) 先 GET login page 取 csrf token ===
    res_login_page = sess.get(login_url)
    # print(f"status code: {res_login_page.status_code}")

    soup = BeautifulSoup(res_login_page.text, "html.parser")
    inp = soup.find("input", {"name": "authenticity_token"})
    if inp is None:
        print("找不到 authenticity_token ，HTML 可能是 mobile 版")
        return None
    token = inp['value']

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


def polite_get(sess: requests.Session, url: str, base_delay: float = 1.5, max_jitter: float = 1.0) -> requests.Response:
    resp = sess.get(url)
    if resp.status_code == 429:
        retry_after = resp.headers.get("Retry-After")
        if retry_after:
            try:
                wait_s = int(retry_after)
            except ValueError:
                wait_s = 10
        else:
            wait_s = 10
        print(f"conn_url status: 429, wait {wait_s} s, url: {url}")
        time.sleep(wait_s+random.random())
        resp = sess.get(url)
    time.sleep(base_delay + random.random() * max_jitter)
    return resp


def safe_driver_get(driver, url, retires=3, wait=5):
    # 包含 retry 機制與 timeout 控制
    for attempt in range(retires):
        try:
            driver.get(url)
            return True
        except TimeoutException as e:
            print(f"[Retry {attempt + 1}] Timeout loading: {url}")
            time.sleep(wait)
        except Exception as e:
            print(f"[Retry {attempt + 1}] Error: {e}")
            time.sleep(wait)
    return False


'''
def _transfer_cookies_from_requests(see, driver, base_url = "https://radiopaedia.org")
    driver.get(base_url)
    for c in sess.cookies:
        driver.add_cookie({
            "name": c.name,
            "value": c.value,
            "domain": c.domain,
            "path": c.path
        })
'''


def extract_images_json(soup) -> list[dict]:
    images_data = []
    find_img = soup.select('div.SidebarStudyViewer')
    if not find_img:
        print("div.SidebarStudyViewer not find")
        return images_data
    # print("find_img: ", find_img)
    for d in find_img:
        raw = d.get_text(strip=True)
        # print(f"get text: {raw}")
        try:
            payload = json.loads(raw)
            inclusions = payload.get("inclusions", [])
            # print(f"json: {inclusions}")
            if isinstance(inclusions, list):
                images_data.extend(inclusions)
            ddx_inclusions = payload.get("ddx_inclusions", [])
            if isinstance(ddx_inclusions, list):
                images_data.extend(ddx_inclusions)
        except json.JSONDecodeError as e:
            print(f"[warn] JSON decode error: {e}")
    return images_data


def _transfer_cookies_fom_requests(sess, driver,  base="https://radiopaedia.org"):
    try:
        # 嘗試開啟 base 頁面以設定 cookies
        driver.get(base)
    except Exception as e:
        print(f"[Error] driver.get('{base}') failed: {e}")
        return  # 若開啟失敗則直接跳出，避免後續報錯

    for c in sess.cookies:
        if "radiopaedia.org" in c.domain:
            cookie = ({
                "name": c.name,
                "value": c.value,
                "domain": c.domain,
                "path": c.path or "/",
                "secure": bool(c.secure),
                "httpOnly": False
            })
            try:
                driver.add_cookie(cookie)
            except Exception:
                print(f"[Warning] Failed to add cookie {cookie['name']}: {e}")


def fetch_image_svg(url: str, sess, imagesData: list[dict], menus: list, driver: None, base="https://radiopaedia.org") -> bool:
    '''
    opts = webdriver.ChromeOptions()
    opts.add_argument("--headless=new")
    opts.add_argument("--no--sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")
    driver = webdriver.Chrome(service=Service(), options=opts)
    '''
    if driver is None:
        driver = create_driver()

    if sess is not None:
        _transfer_cookies_fom_requests(sess, driver)
    # print("url: ", url)
    # driver.get(url)
    # print("now at:", driver.current_url,"\n url: ", url)  # 除錯：確認不是 jpg 或登入頁
    if not safe_driver_get(driver, url):
        return False

    WebDriverWait(driver, 10).until(
        EC.presence_of_element_located(
            (By.CSS_SELECTOR, "#article-sidebar-info"))
    )
    WebDriverWait(driver, 10).until(
        EC.presence_of_element_located((By.CSS_SELECTOR, "div._2tl3bx9"))
    )

    soup = BeautifulSoup(driver.page_source, "html.parser")
    item = []
    select_ul = soup.find("div", class_="SidebarStudyViewer")
    article_images = soup.find("div", id="article-images")
    # print("article_images : ", article_images)
    # select_ul = soup.select('#div.SidebarStudyViewer ul li')
    # print("SidebarStudyViewer : ", select_ul)
    if select_ul:
        # article_images = soup.find("div", id="article-images")

        img_ul = select_ul.find("ul", class_="_2tl3bx1")

        # if img_ul is None:
        # li_tags = select_ul.select("ul li[data-image]")
        # print("img_ul : ", img_ul, li_tags)
        img_lis = None

        if img_ul:
            img_lis = img_ul.find_all("li")
        if img_lis:
            for li in img_lis:
                a = li.find("a")
                # print("image_case_url :", a)
                case_url = base + a.get('href')
                image_ID = case_url.split("#image-")[-1].strip()
                for img in imagesData:
                    # print("image_case_url :", str(img["imageId"]), "/", image_ID)
                    if str(img["imageId"]) == image_ID:
                        img["caseUrl"] = case_url

    '''
    panel = soup.select_one("div.panel-body")
    menu = []
    if panel:
        label = panel.find('span')
        if label and "Article:" in label.get_text(strip=True):
            for a in panel.select("ul > li > a"):
                text = a.get_text(strip=True)
                href = urljoin(base, a.get('href', ''))
                menu.append((text, href))
                print("lable a :", text)
    # print("menu:", menu)
    '''

    return True


NBSP_RX = re.compile(r"[\s\u00A0\u2009\u202F\u2060\uFEFF]+")


def _tight_sup_text(s: str) -> str:
    return NBSP_RX.sub("", s)


def extract_text_with_sup(tag: Tag) -> str:
    if isinstance(tag, NavigableString):
        return tag.strip()

    text_parts = []

    for content in tag.contents:
        # print("first_content:", content)
        if isinstance(content, Tag) and content.name in ("ul", "ol", "li"):
            break

        if isinstance(content, NavigableString):
            txt = content.replace("\n", " ").strip()
            if txt:
                if text_parts and (not text_parts[-1].endswith(" ")) and (not txt.startswith(".")) and (not txt.startswith(",")):
                    text_parts.append(" ")
                text_parts.append(txt)
            print("tag_content:", text_parts[-1])
        elif isinstance(content, Tag):
            # print("content:", content)
            if content.name == "sup":
                # print("sup_text:", sup_text)
                sup_map = str.maketrans({
                    "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴",
                    "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹",
                    "+": "⁺", "-": "⁻", "=": "⁼", "(": "⁽", ")": "⁾",
                    "a": "ᵃ", "b": "ᵇ", "c": "ᶜ", "d": "ᵈ", "e": "ᵉ",
                    "g": "ᵍ", "h": "ʰ", "i": "ᶦ", "j": "ʲ", "k": "ᵏ",
                    "l": "ˡ", "m": "ᵐ", "n": "ⁿ", "o": "ᵒ", "p": "ᵖ",
                    "r": "ʳ", "s": "ˢ", "t": "ᵗ", "u": "ᵘ", "v": "ᵛ",
                    "w": "ʷ", "x": "ˣ", "y": "ʸ", "z": "ᶻ"
                })
                sup_text = content.get_text(separator="", strip=True)
                if sup_text:
                    if text_parts and not text_parts[-1].endswith(" "):
                        text_parts.append(" ")
                    sup = _tight_sup_text(sup_text).translate(sup_map)
                    text_parts.append(sup)
                # print("sup_text1:", sup)
            elif content.name == "sub":
                sup_text = content.get_text(strip=True)
                if sup_text:
                    if text_parts and not text_parts[-1].endswith(" "):
                        text_parts.append(" ")
                    sub_map = str.maketrans(
                        "0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")
                    text_parts.append(sup_text.translate(sub_map))
            else:
                inner_text_parts = []
                for c in content.contents:
                    print("tag_content.contents: ", c)
                    if isinstance(c, NavigableString):
                        txt = c.strip().replace("\xa0", " ")
                        if txt:
                            inner_text_parts.append(txt)
                    elif isinstance(c, Tag):
                        if c.name in ("ul", "ol", "li"):
                            break
                        t = c.get_text(strip=True)

                        if t:
                            inner_text_parts.append(t)

                        if c.name == "a":
                            nxt = c.next_sibling
                            while nxt and isinstance(nxt, NavigableString):
                                txt = nxt.strip().replace("\xa0", " ")
                            if txt:
                                inner_text_parts.append(txt)
                            nxt = nxt.next_sibling

                inner_text = " ".join(inner_text_parts).strip()

                # inner_text = content.get_text(strip=True)

                if inner_text:
                    if text_parts and (not text_parts[-1].endswith(" ")) and (not txt.startswith(".")) and (not txt.startswith(",")):
                        # if content.name not in ["strong", "a", "span"]:
                        text_parts.append(" ")
                    text_parts.append(inner_text)

                # if text_parts and not text_parts[-1].endswith((" ", "\n")):

                # print("tag_content_Tag: ", inner_text)
    # print("text_parts: ", text_parts)
    return "".join(text_parts)
    # return " ".join(filter(None, text_parts))


def fetch_content(url: str, sess, artUUID: str, contentRow: list, referenceData: list,
                  driver=None, base="https://radiopaedia.org") -> bytes:
    # 截取文章內容
    '''
    opts = webdriver.ChromeOptions()
    opts.add_argument("--headless=new")
    opts.add_argument("--no--sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")
    driver = webdriver.Chrome(service=Service(), options=opts)
    '''
    if driver is None:
        driver = create_driver()

    if sess is not None:
        _transfer_cookies_fom_requests(sess, driver)

    # driver.get(url)
    # print("now at:", driver.current_url,"\n url: ", url)  # 除錯：確認不是 jpg 或登入頁
    if not safe_driver_get(driver, url):
        return b""

    try:
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located(
                (By.XPATH,
                    "//div[contains(@class,'body') and contains(@class,'user-generated-content')]")
            )
        )
    except TimeoutException:
        print("WebDriverWait Content Error: ", driver.current_url)
        if "sessions/new" in driver.current_url:
            print("[Warning] web to foward login。")
        return b""

    soup = BeautifulSoup(driver.page_source, "html.parser")

    '''
        取文章內容 contentRow
        1. 將文章內容組成一篇文章，回傳bytes
        2. 將文章分項成為Row Record ，回傳至contentRow
    '''
    body_div = soup.find("div", "body user-generated-content")
    panel_div = soup.find(
        "div", class_="panel panel-info visible-sm visible-xs rb-quick-links")
    texts = []
    # print("panel: ", panel_div)
    sec_texts = []
    if body_div and panel_div:
        for node in body_div.children:
            # print("node text: ", node.get_text(" ", strip=True))
            if node == panel_div:           # 到 panel_div 就停
                break
            if isinstance(node, Tag) and node.name == 'h4':    # 碰到第一個 h4 也停
                break
            if not isinstance(node, Tag):   # 避免 NavigableString
                continue

            if node.name == "p":
                # text = node.get_text(" ", strip=True)
                text = extract_text_with_sup(node)
                # print("[debug] panel node text: ", text)
                if text:
                    texts.append(text)
                    sec_texts.append(text)
            if node.name == "h5":
                text_h5 = extract_text_with_sup(node)
                # print("[debug] 段落內容：", text)
                if text_h5:
                    texts.append(text_h5)
                    sec_texts.append(text_h5)
            elif node.name in ("ul", "li"):
                for li in node.find_all("li", recursive=False):
                    '''
                    li_text = li.get_text(" ", strip=True)
                    if li_text:
                        texts.append(("  • " + li_text))
                        sec_texts.append(("  • " + li_text))
                    '''
                    print("body_div: ", li)
                    head = li.find("p")
                    if head:
                        # head_text = head.get_text(" ", strip=True)
                        head_text = extract_text_with_sup(head)
                        # print("head1_panel:", head_text)
                    else:
                        '''
                        parts = [extract_text_with_sup(t)
                                 for t in li.find_all(recursive=False)]
                        head_text = "".join([t for t in parts if t])
                        # print("head2_panel:", head_text)
                        '''

                        parts = []
                        for t in li.contents:  # ← 改成 contents 才能拿到 NavigableString
                            # print("li_part_t: ", t)
                            if isinstance(t, NavigableString):
                                txt = t.strip().replace("\xa0", " ")  # &nbsp; 轉空白
                                if txt:
                                    parts.append(txt)
                            elif isinstance(t, Tag):
                                txt = extract_text_with_sup(t)
                                if txt:
                                    parts.append(txt)

                        head_text = " ".join([t for t in parts if t]).strip()

                    if head_text:
                        texts.append(("  • "+head_text))
                        sec_texts.append(("  • "+head_text))

                    strongTag = li.find("strong")
                    if strongTag and not head:
                        strongText = strongTag.get_text(strip=True)
                        if strongText:
                            texts.append(("  • "+strongText))
                            sec_texts.append(("  • "+strongText))

                    li_ul = li.find(['ul', 'ol'], recursive=False)
                    if li_ul:
                        for sub_li in li_ul.find_all('li', recursive=False):
                            sub_head = sub_li.find("p", recursive=False)
                            # print("li_li_text: ", sub_head)
                            if sub_head:
                                # sub_head_text = sub_head.get_text(" ", strip=True)
                                sub_head_text = extract_text_with_sup(sub_head)
                                # print("sub_head:", sub_head_text)
                            else:
                                sub_parts = [extract_text_with_sup(tt)
                                             for tt in sub_li.find_all(recursive=False)]
                                sub_head_text = " ".join(
                                    [tt for tt in sub_parts if tt])
                                # print("sub_part:", sub_head_text)

                            if sub_head_text:
                                texts.append(("   ◦ "+sub_head_text))
                                sec_texts.append(("   ◦ "+sub_head_text))

                            li_ul2 = sub_li.find(['ul', 'ol'], recursive=False)
                            if li_ul2:
                                for sub_li2 in li_ul2.find_all('li', recursive=False):
                                    sub_head2 = sub_li2.find(
                                        "p", recursive=False)

                                    if sub_head2:
                                        # sub_head_text = sub_head.get_text(" ", strip = True)
                                        sub_head_text2 = extract_text_with_sup(
                                            sub_head2)
                                        print("node text sub head1: ",
                                              sub_head_text2)
                                    else:
                                        sub_parts2 = [extract_text_with_sup(ttt)
                                                      for ttt in sub_li2.find_all(recursive=False)]
                                        sub_head_text2 = " ".join(
                                            [ttt for ttt in sub_parts2 if ttt])

                                    if sub_head_text:
                                        texts.append(
                                            ("     ▪ "+sub_head_text2))
                                        sec_texts.append(
                                            ("     ▪ "+sub_head_text2))
                                    else:
                                        li_text_parts = []
                                        for c in sub_li2.contents:
                                            if isinstance(c, NavigableString):
                                                li_text_parts.append(c.strip())
                                            elif isinstance(c, Tag) and c.name != "ul":
                                                li_text_parts.append(
                                                    c.get_text(" ", strip=True))

                                        li_3_text = " ".join(
                                            [part for part in li_text_parts if part])

                                        if li_3_text:
                                            texts.append(("   ◦ "+li_3_text))
                                            sec_texts.append(
                                                ("   ◦ "+li_3_text))

    elif body_div and panel_div is None:
        for node in body_div.children:
            # print("node text: ", node.get_text(" ", strip=True))
            if isinstance(node, Tag) and node.name == 'h4':    # 碰到第一個 h4 也停
                break
            if not isinstance(node, Tag):
                continue

            if node.name == "p":
                # text = node.get_text(" ", strip=True)
                text = extract_text_with_sup(node)
                # print("[debug] 段落內容：", text)
                if text:
                    texts.append(text)
                    sec_texts.append(text)
            if node.name == "h5":
                text_h5 = extract_text_with_sup(node)
                # print("[debug] 段落內容：", text)
                if text_h5:
                    texts.append(text_h5)
                    sec_texts.append(text_h5)
            elif node.name in ("ul", "li"):
                for li in node.find_all("li", recursive=False):
                    # li_text = li.get_text(" ", strip=True)

                    # li_text = extract_text_with_sup(li)
                    # print("[debug] node text li: ", li)
                    '''
                    if li_text:
                        texts.append(("  • " + li_text))
                        sec_texts.append(("  • " + li_text))
                    '''
                    head = li.find("p")
                    if head:
                        # head_text = head.get_text(" ", strip=True)
                        head_text = extract_text_with_sup(head)
                        # print("node text head1: ", head_text)
                    else:
                        # parts = [extract_text_with_sup(t) for t in li.find_all(recursive=False)]
                        # parts = [t for t in li.find_all(string=True)]

                        parts = []
                        for t in li.contents:  # ← 改成 contents 才能拿到 NavigableString
                            # print("li_part_t: ", t)
                            if isinstance(t, NavigableString):
                                txt = t.strip().replace("\xa0", " ")  # &nbsp; 轉空白
                                if txt:
                                    parts.append(txt)
                            elif isinstance(t, Tag):
                                txt = extract_text_with_sup(t)
                                if txt:
                                    parts.append(txt)

                        head_text = " ".join([t for t in parts if t]).strip()

                        '''
                        parts = []
                        for t in li.find_all(recursive=False):
                            # print("li_1_parts: ", extract_text_with_sup(t))
                            parts.append(extract_text_with_sup(t))

                        if isinstance(parts, list):
                            head_text = " ".join([t for t in parts if t])
                        else:
                            head_text = parts.strip()
                        '''
                        # print("node text head2: ", head_text)

                    if head_text:
                        texts.append(("  • "+head_text))
                        sec_texts.append(("  • "+head_text))

                    strongTag = li.find("strong")
                    if strongTag and not head:
                        strongText = strongTag.get_text(strip=True)
                        if strongText:
                            texts.append(("  • "+strongText))
                            sec_texts.append(("  • "+strongText))

                    li_ul = li.find(['ul', 'ol'], recursive=False)
                    if li_ul:
                        for sub_li in li_ul.find_all('li', recursive=False):
                            sub_head = sub_li.find("p", recursive=False)
                            # print("[debug] li_li_text: ", sub_head)
                            if sub_head:
                                # sub_head_text = sub_head.get_text(" ", strip = True)
                                sub_head_text = extract_text_with_sup(
                                    sub_head)
                                print("node text sub head1: ",
                                      sub_head_text)
                            else:
                                sub_parts = [extract_text_with_sup(
                                    tt) for tt in sub_li.find_all(recursive=False)]
                                sub_head_text = " ".join(
                                    [tt for tt in sub_parts if tt])
                                # print("node text sub head2: ",sub_head_text)

                            if sub_head_text:
                                texts.append(("   ◦ "+sub_head_text))
                                sec_texts.append(("   ◦ "+sub_head_text))

                            li_ul2 = sub_li.find(['ul', 'ol'], recursive=False)
                            if li_ul2:
                                for sub_li2 in li_ul2.find_all('li', recursive=False):
                                    sub_head2 = sub_li2.find(
                                        "p", recursive=False)

                                    if sub_head2:
                                        # sub_head_text = sub_head.get_text(" ", strip = True)
                                        sub_head_text2 = extract_text_with_sup(
                                            sub_head2)
                                        # print("node text sub head1: ",sub_head_text2)
                                    else:
                                        sub_parts2 = [extract_text_with_sup(ttt)
                                                      for ttt in sub_li2.find_all(recursive=False)]
                                        sub_head_text2 = " ".join(
                                            [ttt for ttt in sub_parts2 if ttt])

                                    if sub_head_text:
                                        texts.append(
                                            ("     ▪ "+sub_head_text2))
                                        sec_texts.append(
                                            ("     ▪ "+sub_head_text2))
                                    else:
                                        li_text_parts = []
                                        for c in sub_li2.contents:
                                            if isinstance(c, NavigableString):
                                                li_text_parts.append(c.strip())
                                            elif isinstance(c, Tag) and c.name != "ul":
                                                li_text_parts.append(
                                                    c.get_text(" ", strip=True))
                                        li_3_text = " ".join(
                                            [part for part in li_text_parts if part])
                                        if li_3_text:
                                            texts.append(("   ◦ "+li_3_text))
                                            sec_texts.append(
                                                ("   ◦ "+li_3_text))

    top_text_black = "\n".join(sec_texts)
    top_blob_bytes = top_text_black.encode("utf-8")
    sec_rec = content_record("body", "head", "",
                             top_blob_bytes, "", "", artUUID, 0)
    # print("sect_rec: ", sec_rec)
    contentRow.append(sec_rec)

    h4S = body_div.select('h4')
    h4_count = 0

    for h4 in h4S:
        h4text = h4.get_text(" ", strip=True)
        mHref = h4.get("id")
        second_text = []        # 段落文字
        video_src = ""
        h4_count += 1
        # print("flag: ", h4text)
        texts.append(h4text)
        for node in h4.find_next_siblings():
            text = ""
            if isinstance(node, NavigableString):
                # 只是一段空白文字，跳過
                if not node.strip():
                    continue
                # 若你想保留純文字，也可以在這裡處理
                continue
            '''
            if not isinstance(node, NavigableString):
                if isinstance(node, NavigableString) and not node.strip():
                    continue
                continue
            '''
            if node.name == "h4":
                # 下一個章節到了，結束這個 h4 的掃描
                break

            if node.name in ('p'):
                # text = node.get_text(" ", strip=True)
                text = extract_text_with_sup(node)
                if text:
                    texts.append(" "+text)
                    second_text.append(" "+text)
                # print("p", h4text, second_text)
            elif node.name in ('h5'):
                # text = node.get_text(" ", strip=True)
                text = extract_text_with_sup(node)
                if text:
                    texts.append(" ◎"+text)
                    second_text.append(" ◎"+text)
            elif node.name in ('div'):
                iframes = node.find("iframe")
                if iframes:
                    src = iframes.get("src")

                    if src:
                        texts.append("[Video] " + src)
                        second_text.append("[Video] " + src)
                        video_src = src
            elif node.name in ('ul', 'ol'):
                for li in node.find_all("li", recursive=False):
                    head = li.find("p")
                    head_text = ""
                    # print("h4_li_text:", li)
                    if head:
                        # head = head.get_text(" ", strip=True)
                        head_text = extract_text_with_sup(head)
                    else:
                        '''
                        parts = [extract_text_with_sup(t) for t in li.find_all(
                            string=True, recursive=False)]
                        head_text = " ".join([t for t in parts if t])
                        '''
                        parts = []
                        for t in li.find_all(string=True):
                            # print("li_1_parts: ", extract_text_with_sup(t))
                            parts.append(extract_text_with_sup(t))

                        # print("[debug] node h4 li text: ", parts)
                        if isinstance(parts, list):
                            head_text = " ".join([t for t in parts if t])
                        else:
                            head_text = parts.strip()

                    if len(head_text) > 0:
                        texts.append(("  • "+head_text))
                        second_text.append(("  • "+head_text))

                    strongTag = li.find("strong")
                    if strongTag and not head:
                        strongText = strongTag.get_text(strip=True)
                        if strongText:
                            texts.append(("  • "+strongText))
                            second_text.append(("  • "+strongText))

                    # print("node h4 text head2: ", head_text)
                    '''
                    li_a = li.find("a")
                    if li_a and not li_ul and not head:
                        a_href = li_a.get("href")
                        a_text = li_a.get_text(strip=True)
                        if a_href:
                            texts.append(("  • "+a_text))
                            second_text.append(("  • "+a_text))
                            ####
                            else:
                                sub_li_text = sub_li.get_text(
                                    " ", strip=True)
                                if sub_li_text:
                                    texts.append(("   - "+sub_li_text))
                                    second_text.append(
                                        ("   - "+sub_li_text))
                            ###
                    '''
                    li_ul = li.find(['ul', 'ol'], recursive=False)
                    if li_ul:
                        for sub_li in li_ul.find_all('li', recursive=False):
                            sub_head = sub_li.find("p", recursive=False)

                            # print("li_li_text: ", sub_head)
                            if sub_head:
                                # sub_head_text = sub_head.get_text(" ", strip = True)
                                sub_head_text = extract_text_with_sup(
                                    sub_head)
                                # print("sub_head:", sub_head_text)
                            else:
                                sub_parts = [extract_text_with_sup(tt) for tt in sub_li.find_all(
                                    tring=True, recursive=False)]
                                sub_head_text = " ".join(
                                    [tt for tt in sub_parts if tt])
                                # print("sub_part:", sub_head_text)

                            if sub_head_text:
                                texts.append(("   ◦ "+sub_head_text))
                                second_text.append(("   ◦ "+sub_head_text))
                            else:
                                li_text_parts = []
                                for c in sub_li.contents:
                                    if isinstance(c, NavigableString):
                                        li_text_parts.append(c.strip())
                                    elif isinstance(c, Tag) and c.name != "ul":
                                        # li_text_parts.append(c.get_text(" ", strip=True))
                                        li_text_parts.append(
                                            extract_text_with_sup(c))
                                li_2_text = " ".join(
                                    [part for part in li_text_parts if part])
                                if li_2_text:
                                    texts.append(("   ◦ "+li_2_text))
                                    second_text.append(("   ◦ "+li_2_text))

                            sub_li_ul = sub_li.find("ul", recursive=False)
                            if sub_li_ul:
                                sub_li_ul_li = sub_li_ul.find_all(
                                    "li", recursive=False)
                                if sub_li_ul_li:
                                    for sub_li_li in sub_li_ul_li:
                                        li_3_head = sub_li_li.find("p")
                                        if li_3_head:
                                            # li_3_head_text = li_3_head.get_text(" ", strip=True)
                                            li_3_head_text = extract_text_with_sup(
                                                li_3_head)
                                        else:
                                            li_3_parts = [extract_text_with_sup(ttt) for ttt in sub_li_li.find_all(
                                                tring=True, recursive=False)]
                                            li_3_head_text = " ".join(
                                                [ttt for ttt in li_3_parts if ttt])

                                        if li_3_head_text:
                                            texts.append(
                                                ("     ▪ "+li_3_head_text))
                                            second_text.append(
                                                ("     ▪ "+li_3_head_text))
                                        else:
                                            li_3_text_parts = []
                                            for c in sub_li_li.contents:
                                                if isinstance(c, NavigableString):
                                                    li_3_text_parts.append(
                                                        c.strip())
                                                elif isinstance(c, Tag) and c.name != "ul":
                                                    # li_3_text_parts.append(c.get_text(" ", strip=True))
                                                    li_3_text_parts.append(
                                                        extract_text_with_sup(c))

                                            li_3_text = " ".join(
                                                [part for part in li_3_text_parts if part])

                                            if li_3_text:
                                                texts.append(
                                                    ("     ▪ "+li_3_text))
                                                second_text.append(
                                                    ("     ▪ "+li_3_text))

                                        li_ul_4 = sub_li_li.find("ul")
                                        if li_ul_4:
                                            for li_4 in li_ul_4:
                                                li_4_head = li_4.find(
                                                    "p")
                                                if li_4_head:
                                                    # li_4_head_text = li_4_head.get_text(" ", strip = True)
                                                    li_4_head_text = extract_text_with_sup(
                                                        li_4_head)
                                                else:
                                                    li_4_parts = [extract_text_with_sup(tttt) for tttt in li_4.find_all(
                                                        tring=True, recursive=False)]
                                                    li_4_head_text = " ".join(
                                                        [tttt for tttt in li_4_parts if tttt])

                                                if li_4_head_text:
                                                    texts.append(
                                                        ("        ▫ "+li_4_head_text))
                                                    second_text.append(
                                                        ("        ▫ "+li_4_head_text))

                                                else:
                                                    li_4_text = li_4.get_text(
                                                        " ", strip=True)
                                                    texts.append(
                                                        ("        ▫ "+li_4_text))
                                                    second_text.append(
                                                        ("        ▫ "+li_4_text))

                # print("p", h4text, second_text)
        # print("sec_text:", second_text)
        # print("video: ", video_src)
        sec_text_black = "\n".join(second_text)
        sec_blob_bytes = sec_text_black.encode("utf-8")
        sec_rec = content_record("body", "h4", h4text,
                                 sec_blob_bytes, mHref, video_src, artUUID, h4_count)
        contentRow.append(sec_rec)

        # print("sec_rec: ", sec_rec)

    text_black = "\n".join(texts)
    blob_bytes = text_black.encode("utf-8")
    # html_text = "<section>" + "".join(texts) + "</section>"
    # print("blob: ", blob_bytes.decode("utf-8"))

    '''
        取reference 文獻資料
    '''
    '''
    try:
        WebDriverWait(driver, 5).until(
            EC.presence_of_element_located(
                (By.CSS_SELECTOR, "#references"))
        )
        soup = BeautifulSoup(driver.page_source, "html.parser")
        items = []
        select_ul = soup.select(
            '#references .js-content.content ul li')
        # print(select_ul)
        if select_ul:
            for li in select_ul:
                raw_text = li.get_text(" ", strip=True)

                doi_a = li.find("a", href=re.compile(
                    r"^https?://(\.)?doi\.org/", re.I))
                pubmed_a = li.find(
                    "a", href=re.compile(r"pubmed", re.I))
                doi_url = doi_a.get('href') if doi_a else ""
                pubmed_url = pubmed_a.get("href") if pubmed_a else ""
                # refText = re.sub(r"^\s*\d+\.\s*", "", raw_text) # 去掉編號

                parts = [p.strip()
                            for p in raw_text.split(". ") if p.strip()]
                nums = parts[0] if parts else ""
                authors = parts[1] if len(parts) > 1 else ""
                title = parts[2] if len(parts) > 2 else ""
                journal = parts[3] if len(parts) > 3 else ""
                publishedDate = parts[4] if len(parts) > 4 else ""

                items.append({
                    "no": nums,
                    "author": authors,
                    "title": title,
                    "journal": journal,
                    "publishedDate": publishedDate,
                    "doi": doi_url,
                    "pubmed": pubmed_url,
                    "reference": raw_text,
                    "artUUId": artUUID,
                })
        referenceData.extend(items)

        if len(items) > 0:
            return blob_bytes
    except TimeoutException:
        print("f[Warning] not find references div: ", driver.current_url)
        return blob_bytes
    # print("reference items len: ", len(items), "/ len: ", len(referenceData))
    '''
    return blob_bytes


def fetch_references(url: str, sess, artUUID, driver: None, base="https://radiopaedia.org"):
    # 暫不用,因為太浪費資源
    '''
    opts = webdriver.ChromeOptions()
    opts.add_argument("--headless=new")
    opts.add_argument("--no--sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")
    driver = webdriver.Chrome(service=Service(), options=opts)
    '''
    if driver is None:
        driver = create_driver()

    driver = create_driver()

    if sess is not None:
        _transfer_cookies_fom_requests(sess, driver)

    if not safe_driver_get(driver, url):
        print("[Error] Failed to load: ", url)
        return None

    # print("url: ", url)
    # driver.get(url)
    # print("now at:", driver.current_url,"\n url: ", url)  # 除錯：確認不是 jpg 或登入頁
    try:
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located(
                (By.CSS_SELECTOR, "#references"))
        )

        soup = BeautifulSoup(driver.page_source, "html.parser")
        items = []
        select_ul = soup.select(
            '#references .js-content.content ul li')
        # print(select_ul)
        if select_ul:
            for li in select_ul:
                raw_text = li.get_text(" ", strip=True)

                li_aS = li.find_all("a")
                pubmed_url = ""
                doi_url = ""
                doi_text = ""
                a_count = 0
                if li_aS:
                    for a in li_aS:
                        a_count += 1
                        pubmed_a = a.find(
                            "a", href=re.compile(r"pubmed", re.I))
                        a_text = a.get_text(strip=True)

                        # 要改用判斷 pubmed 字元有無
                        # print("li_a: ", a)
                        if pubmed_a:
                            pubmed_url = pubmed_a.get("href")
                        else:
                            if a_text:
                                if (a_text.find("Pubmed") != -1) or (a_text.find("pubmed") != -1):
                                    pubmed_url = a.get('href') if a else ""
                                else:
                                    if len(doi_url) == 0:
                                        doi_url = a.get(
                                            'href') if a else ""
                                    if len(pubmed_url) == 0 and a_count > 1:
                                        pubmed_url = a.get(
                                            'href') if a else ""

                                if a_text.find("doi") != -1:
                                    doi_text = a_text
                '''
                doi_a = li.find("a", href=re.compile(
                    r"^https?://(\.)?doi\.org/", re.I))
                pubmed_a = li.find(
                    "a", href=re.compile(r"pubmed", re.I))
                doi_url = doi_a.get('href') if doi_a else ""
                pubmed_url = pubmed_a.get("href") if pubmed_a else ""
                # refText = re.sub(r"^\s*\d+\.\s*", "", raw_text) # 去掉編號
                if len(doi_url) == 0:
                    li_a = li.find("a")
                    if li_a:
                        doi_url = li_a.get("href")
                '''

                parts = [p.strip()
                         for p in raw_text.split(". ") if p.strip()]
                nums = parts[0] if parts else ""
                match_nums = re.search(r"\d+", nums)  # \d+ 表示一段連續數字
                match_str = re.search(r'[A-Za-z]', nums)

                tmp_author = ""
                match_numx_index = 0
                if match_nums and match_str:
                    match_numx_index = match_nums.end()
                    tmp_author = nums[match_numx_index:]
                    nums = match_nums.group()
                    # print("match_nums: ", match_nums, "/ ",match_str, "/ ", tmp_author)

                isbn_index = -1
                for idx, part in enumerate(parts):
                    if "ISBN" in part:
                        isbn_index = idx
                        break

                doi_index = -1
                for idx, part in enumerate(parts):
                    if "doi" in part:
                        doi_index = idx
                        break

                pubmed_index = -1
                for idx, part in enumerate(parts):
                    if ("Pubmed" in part) or ("pubmed" in part):
                        pubmed_index = idx
                        break

                author_index = -1
                for idx, part in enumerate(parts):
                    if "et al" in part:
                        author_index = idx
                        break
                published_index = -1
                for idx, part in enumerate(parts):
                    if bool(re.search(r'\((.*?)\)', part)):
                        published_index = idx
                        break

                journal = ""

                authors_count = 0
                # print(nums, ". doi_idx:", doi_index)
                if isbn_index != -1:
                    print("isbn_index:", isbn_index, len(parts),
                          parts[(isbn_index-1)], "-", parts[isbn_index])
                    authors = parts[1:(isbn_index-1)]
                    title_part = parts[(isbn_index-1):isbn_index]
                    title = ". ".join(title_part)
                    publishedDate = ""
                    if len(parts) > 5:
                        journal = parts[(isbn_index-1):(isbn_index+1)]
                        if (len(parts[4]) <= 15) or (len(parts[4]) <= 20 and ("," in parts[4])):
                            authors = parts[1:5]
                            title_part = parts[5:(isbn_index)]
                        elif (len(parts[3]) <= 15) or (len(parts[3]) <= 20 and ("," in parts[3])):
                            authors = parts[1:4]
                            title_part = parts[4:(isbn_index)]
                        elif (len(parts[2]) <= 15) or (len(parts[2]) <= 20 and ("," in parts[2])):
                            authors = parts[1:3]
                            title_part = parts[3:(isbn_index)]
                        else:
                            authors = parts[1]
                            title_part = parts[2:(isbn_index)]

                        title = ". ".join(title_part)
                        journal = parts[isbn_index]

                        '''
                        if bool(re.search(r"\d", parts[(isbn_index-2)])):
                            journal = parts[(isbn_index-2):]
                            title_part = parts[2:(isbn_index-2)]
                            title = ". ".join(title_part)
                        '''
                        '''
                        if author_index > 1:
                            authors = parts[1:(author_index+1)]
                            title = parts[(author_index+1)]
                            journal = parts[(author_index+2)
                                                :(isbn_index+1)]
                        '''
                    else:
                        authors = parts[1]
                        title = parts[2]
                        journal = parts[3:]
                        if len(parts) == 3 and isbn_index < 3:
                            journal = parts[isbn_index]
                            title = parts[(isbn_index-1)]
                            authors = ""
                        if doi_index == -1 and pubmed_index == -1 and len(parts) == 5:
                            journal = parts[isbn_index]
                            title = parts[(isbn_index-1)]
                            authors = parts[1:(isbn_index-1)]

                        if len(title) < 15:
                            authors = parts[1:(isbn_index-1)]
                            title = parts[(isbn_index-1)]
                            journal = parts[isbn_index]

                else:
                    # print("debug pud 1:", doi_index, pubmed_index, len(parts), parts[2])
                    authors = parts[1] if len(parts) > 1 else ""
                    title = parts[2] if len(parts) > 2 else ""
                    authors_count = authors.count(",")

                    if doi_index > 5:
                        journal = parts[3:(doi_index - 1)]
                        publishedDate = parts[(doi_index-1)]
                        if pubmed_index > 5 and author_index > 1:
                            authors = parts[1:(author_index+1)]
                            title = parts[(author_index+1)]
                            journal = parts[(author_index+2)]
                            publishedDate = parts[published_index]
                        elif pubmed_index > 5 and author_index == -1:
                            if len(tmp_author) > 0:
                                authors = tmp_author
                                title = parts[1]
                                journal = parts[2]
                            if len(parts[2]) < 10:
                                authors = parts[1:3]
                                title = parts[3]
                                journal = parts[(doi_index-2)]
                            if len(journal) > 1 and len(parts[(doi_index-3)]) > 40:
                                journal = parts[(doi_index-2)]
                                title = parts[2:(doi_index-2)]
                                author = parts[1]
                        if author_index == -1 and pubmed_index == -1:
                            # print("1_journal:  ", journal)
                            journal_str = ""
                            if isinstance(journal, list):
                                journal_str = ". ".join(journal)
                            if len(journal_str) > 50 and len(authors) > 5:
                                journal = parts[(doi_index-2)]
                                title = parts[2:(doi_index-2)]
                            else:
                                journal = parts[(doi_index-2)]
                                title = parts[(doi_index-3)]
                                authors = parts[1:(doi_index-3)]
                    elif doi_index == 5:
                        journal = parts[(doi_index - 2)]
                        publishedDate = parts[(doi_index-1)]
                        # if len(title)<11:
                        # print("author 2:", authors)
                    elif doi_index == pubmed_index and (doi_index > 2 and doi_index < 5):
                        publishedDate = parts[(doi_index-1)]
                        journal = parts[(doi_index - 2)]
                        if bool(re.search(r'\((.*?)\)', publishedDate)) and len(tmp_author) == 0:
                            journal = ""
                        if len(tmp_author) > 0:
                            authors = tmp_author
                            title = parts[1]
                            journal = parts[2]
                        else:
                            if authors_count == 0:
                                authors = ""
                                journal = parts[2:(doi_index - 1)]
                                title = parts[1] if len(parts) > 1 else ""
                        # print("author 3:", authors)
                    elif doi_index == -1:
                        # print("debug pud 2:", doi_index, pubmed_index, len(parts), parts[2])
                        if pubmed_index != -1:
                            if a_count == 1:
                                publishedDate = parts[(
                                    pubmed_index-1)]
                                journal = parts[(
                                    pubmed_index-2)]
                                if pubmed_index > 4 and author_index > 1:
                                    authors = parts[1:(author_index+1)]
                                    title = parts[(author_index+1)]
                                    journal = ""
                                    publishedDate = parts[pubmed_index-1]
                                if pubmed_index > 5 and author_index < 1 and len(parts[(pubmed_index-3)]) < 10:
                                    authors = parts[1]
                                    title = parts[2]
                                    journal = parts[(
                                        pubmed_index-3):(pubmed_index-1)]
                            elif a_count == 2:
                                if pubmed_index == 5:
                                    if author_index <= 1:
                                        publishedDate = parts[(
                                            pubmed_index-1)]
                                        journal = parts[(
                                            pubmed_index-2)]
                                    else:
                                        authors = parts[1:(author_index+1)]
                                        # print( "author: ", parts[1], "/", parts[(author_index+1)])
                                        title = parts[(author_index+1)]
                                        journal = parts[(author_index+2)]
                                        if bool(re.search(r'\((.*?)\)', journal)):
                                            publishedDate = journal
                                            journal = ""
                                elif pubmed_index > 5:
                                    # 補
                                    publishedDate = parts[published_index]
                                    if author_index < 1:
                                        journal = parts[3:published_index]
                                    else:
                                        authors = parts[1:(author_index+1)]
                                        title = parts[(author_index+1)]
                                        journal = parts[(author_index+2)]
                                else:
                                    publishedDate = parts[(
                                        pubmed_index-2)]
                                    journal = parts[(
                                        pubmed_index-3)]
                                    if pubmed_index > 5 and author_index > 1:
                                        authors = parts[1:(author_index+1)]
                                        title = parts[(author_index+1)]
                                        journal = parts[(author_index+2)]
                            # print("pulished 1:", parts[2], "/", parts[1])
                        else:
                            # print("pulished 1:", len(parts), "/", len(parts[3]), "/", parts[4])
                            if len(parts) > 4:
                                journal = parts[3]
                                publishedDate = parts[4:]
                                if author_index > 1:
                                    authors = parts[1:(author_index+1)]
                                    title = parts[(author_index+1)]
                                    journal = parts[(author_index+2)]
                                elif author_index == 1:
                                    max_parts = len(parts)
                                    journal = parts[(max_parts-1)]
                                    author = parts[1]
                                    title = parts[2:(max_parts-1)]
                                    publishedDate = ""
                                else:
                                    ####
                                    if len(parts[3]) > 40:
                                        author = parts[1]
                                        title = parts[2:4]
                                        journal = parts[4:]
                            else:
                                if len(parts) == 4:
                                    publishedDate = parts[3]
                                    if bool(re.search(r'\((.*?)\)', publishedDate)):
                                        journal = ""
                                    else:
                                        journal = parts[3]
                                        publishedDate = ""
                                elif len(parts) == 3:
                                    title = parts[1]
                                    publishedDate = parts[2]
                                    authors = ""
                                    journal = ""

                                else:
                                    publishedDate = ""
                                    if bool(re.search(r'\((.*?)\)', authors)):
                                        journal = ""
                                        title = author
                                        authors = ""
                                # print("pulished 3:", parts[2], "/", parts[1])
                    else:
                        journal = ""

                        # print("4_author:  ", authors)

                items.append({
                    "no": nums,
                    "author": authors,
                    "title": title,
                    "journal": journal,
                    "publishedDate": publishedDate,
                    "doi": doi_url,
                    "pubmed": pubmed_url,
                    "reference": raw_text,
                    "artUUId": artUUID,
                })

                print(doi_index, pubmed_index, author_index, len(parts), "  reference:", {
                    "no": nums,
                    "author": authors,
                    "title": title,
                    "journal": journal,
                    "publishedDate": publishedDate,
                    "doi": doi_url,
                    "pubmed": pubmed_url,
                    "reference": raw_text,
                    "artUUId": artUUID,
                }, "\n")

        return items
    except TimeoutException:
        print("f[Warning] not find references div: ", driver.current_url)
        return None
    # referenceData.extend(items)


def Get_Article_Content(sess: requests.Session, url: str, articleTitle: str,
                        artUUID: str, contenData: list, contentRow: list, dataImages: list,
                        referenceData: list, contentBytes: bytearray, rev_createDT: datetime) -> bool:
    result = False
    if not sess:
        return result

    req = polite_get(sess, url)
    if req.status_code != 200:
        print(f"conn_url status: {req.status_code} , url: {url}")
        return result
    soup = BeautifulSoup(req.text, "html.parser")
    print(f"url_1: {url}")
    by_author = soup.find_all("div", class_="author-info")
    author_name = ""
    author_href = ""
    revision_dt = None
    content_bytes = None
    if by_author:
        for i, au in enumerate(by_author):
            author_tag = au.find("a")
            if author_tag:
                # 作者名
                author_name = author_tag.text.strip()
                # 作者連結
                author_href = f"https://radiopaedia.org{author_tag['href']}"

            for s in au.stripped_strings:
                if "on" in s:
                    dt = re.search(r"\d{1,2} \w{3} \d{4}",
                                   s.strip().split("on", 1)[1].strip())
                    if dt:
                        date_re = dt.group(0)
                        revision_dt = datetime.datetime.strptime(
                            date_re, "%d %b %Y")
    try:
        driver = create_driver()
        # 將內容組成一篇文章
        content_bytes = fetch_content(
            url, sess, artUUID, contentRow, referenceData, driver)
        # 截取文獻
        ref_items = fetch_references(url, sess, artUUID, driver)

        if ref_items:
            referenceData.extend(ref_items)
        # print(author_name, " / ", author_href, " / ", revision_dt, " / ", artUUID)

        article_param = [author_name, author_href, revision_dt,
                         pyodbc.Binary(content_bytes), None, contentBytes, artUUID]

        if (rev_createDT is not None) and isinstance(rev_createDT, datetime.datetime):
            article_param = [author_name, author_href, revision_dt,
                             pyodbc.Binary(content_bytes), rev_createDT, contentBytes, artUUID]

        # print("author: ", author_name, author_href, revision_dt)
        # print("article_content: ", article_param, "\n")
        contenData.append(article_param)

        if len(contentRow) > 0:
            result = True

        # 取文章大綱
        content = soup.find("div", class_="body user-generated-content")
        menu_content = content.find("div", class_="panel-body")
        art_content_menu = []
        if menu_content:
            art_ul = menu_content.find("ul")
            # print(art_ul.get_text(" ", strip=True))
            if art_ul:
                art_lis = art_ul.find_all("li")
                for li in art_ul.find_all("li"):
                    li_title = li.get_text(strip=True)

                    li_a = li.find("a")
                    # print("a:", li_a)
                    li_href = ""
                    if li_a:
                        li_href = li_a.get("href")
                    art_content_menu.append(["li", li_title, li_href])
                    # print("li", li_title, li_href)

        # for row in contentRow:
        #    print(row, "\n")

        imagesData = extract_images_json(soup)

        for img in imagesData:
            img_record = dict(img)
            img_record["artUUID"] = artUUID
            img_record["articleTitle"] = articleTitle
            img_url = img['thumbnail']
            img_record["filename"] = os.path.basename(urlparse(img_url).path)
            img_record["caseUrl"] = ""
            dataImages.append(img_record)

        if len(imagesData) > 0:
            fetch_image_svg(url, sess, dataImages, art_content_menu, driver)

        # print(f"ul: {svg_ul}")
        svg_div = soup.find(
            "div", "two-column-flex-sidebar two-column-layout-sidebar-no-padding two-column-layout-sidebar bg-white")
        # print(f"svg: {svg_src}")
    finally:
        if driver:
            driver.quit()
    return result


def download_images(sess: requests.Session, url, save_dir, filename=None):
    os.makedirs(save_dir, exist_ok=True)
    imgID = ""
    if url:
        mat_ch = re.search(r"/images/(\d+)/", url)
        imgID = mat_ch.group(1)

    if not filename:
        filename = os.path.basename(url.split("?")[0])
    if filename:
        filename = re.sub(r'[\\/*?:"<>|]', "-", filename)

    # 因為有同檔名,但不同imgID 所以下載的檔名再重組
    full_filename = f"{imgID}--{filename}"
    # print("filename:", (full_filename), "dir: ", save_dir)
    path = os.path.join(save_dir,  full_filename)

    # 如果檔案已經存在，就直接回傳，不重複下載
    if os.path.exists(path):
        # print(f"[skip] already exists: {path}")
        return path

    r = polite_get(sess, url)
    if r.status_code == 200:
        with open(path, "wb") as f:
            f.write(r.content)
        return path
    else:
        print(f"[warn] download fail: {r.status_code}  {url}")
        return None


def save_content_txt(content, filename="file_txt\\print_bytes.txt"):
    # 寫入txt
    if isinstance(content, (bytes, bytearray)):
        text = content.decode("utf-8", errors="replace")
    else:
        text = str(content)

    with open(filename, "w", encoding="utf-8") as f:
        f.write(f"images url: {text}\n")
    print(f"Write OK {filename}")


if __name__ == "__main__":
    userID = "changshun39@gmail.com"
    userPWD = "813302011"
    sess = request_login(userID, userPWD)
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
    all_article = []
    if conn:
        # sqlStr = "Select * from article_menu where title_flag =? and li_text !=?"
        sqlStr = ("select  A.* , S.*"
                  " from article_menu A left join article_section S on A.article_main_id = S.article_main_id"
                  " where A.title_flag =? and A.li_text !=?"
                  " order by S.section_name, S.article_title"
                  )
        param = ["All", "Max_Pages"]
        result = Select_Data(sqlStr, conn, param)
        # print("Query Articles: ", result.error)
        if result.ok:
            all_article = result.data
    # print(f"rows: {len(all_article)} / resultOK: {result.ok}")

    contenData = []
    imagesData = []
    contenRows = []
    referenceS = []
    for art in all_article:
        art_id = art["article_main_id"]
        art_src = art["text_src"]
        art_text = art["li_text_content"]
        old_content = art["content_bytes"]
        rev_createDT = art["revision_create_dt"]
        articleTitle = art_text.replace(" ", "-")
        sectionName = art["section_name"] if art["section_name"] else ""
        if sectionName.startswith("Signs") and art_text.startswith("A"):
            # print(f"images url: {content.decode("utf-8")}")
            # save_content_txt(content)
            get_article_data = Get_Article_Content(
                sess, art_src, articleTitle, art_id, contenData, contenRows, imagesData, referenceS, old_content, rev_createDT)
            found = 0

    # print(f"rows: {len(contenData)} / {len(contenRows)} / ref: {len(referenceS)}")
    # print("contentRow: ", contenRows)

    # Article 內容更新
    if len(contenData) > 0:
        update_conten = []
        update_modify = []
        for d in contenData:
            param = d
            if d[4] is None:
                d[4] = datetime.datetime.now()
            old_bytes = d[5] if isinstance(d[5], (bytes, bytearray)) else b""
            new_bytes = d[3] if isinstance(d[3], (bytes, bytearray)) else b""

            if len(old_bytes) > 0:
                d[5] = datetime.datetime.now()
            else:
                d[5] = None

            # print("content: ", new_bytes.decode("utf-8"), "\n")
            # print(f"bytes len: {len(new_bytes)} / {len(old_bytes)}")
            if len(new_bytes) != len(old_bytes):
                update_conten.append(d)
                # print("list: ", d)

        if len(update_conten):
            updateSQLstr = (
                " update article_menu set author_name= ?, author_href= ?, revision_dt= ?,"
                " content_bytes= ?, revision_create_dt= ?, revision_mode_dt= ?"
                " where article_main_id= ?"
            )
            res = Update_many(updateSQLstr, conn, update_conten)
            if res.ok:
                print(f"update rows: {len(contenData)}")
            else:
                print(f"update Content: {res.error}")

    if len(contenRows) > 0:
        contentQuery = ("select  content_ID, article_main_id, target, html_type, title,"
                        "text, old_text, href, href_1, createDT, modifyDT, h4_no"
                        " from article_contents "
                        " where article_main_id = ? and target = ? and html_type = ? and title = ?")
        contentInsertSQL = ("insert into article_contents ("
                            "content_ID, article_main_id, target, html_type, title,text, href, href_1, createDT, h4_no) "
                            " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                            )
        contentUpdateSQL = (
            "update article_contents set text = ?, old_text = ?, modifyDT = ?, h4_no = ? where content_ID = ?")
        contentInsertParam = []
        contentUpdateParam = []
        contentDT = datetime.datetime.now()
        for row in contenRows:
            articleUUID = row["artUUID"].strip()
            html_type = row["html_type"].strip()
            target = row["target"].strip()
            title = row["title"].strip() if row["title"] else ""
            text = row["text"]
            href1 = row["href"].strip() if row["href"] else ""
            href2 = row["href1"].strip() if row["href1"] else ""
            h4No = row["h4_no"] if row["h4_no"] else 0
            paramC = [articleUUID, target, html_type, title]

            print(articleUUID, " content: ", html_type, " / ",
                  title, " /  \n    ", text.decode("utf-8"))
            if conn:
                resC = Select_One(contentQuery, conn, paramC)
                contentOne = None
                if resC.ok == False:
                    print("Content Query: ", resC.error)
                else:
                    contentOne = resC.data
                # print("content len: ", len(text), "/",  len(contentOne[5]), " / ", len(contentOne[6]))

                if contentOne:
                    old_href1 = contentOne[8] if contentOne[8] else ""
                    # print("Content Compara: ", len(text), "/", len(contentOne[5]), "  ",
                    #      len(href2), "/", len(old_href1), "  ", h4No, "/", contentOne[11])
                    if (len(text) != len(contentOne[5])) or (href2 != old_href1) or (h4No != contentOne[11]):
                        old_text = contentOne[5]
                        paraC_U = [text, old_text,
                                   contentDT, h4No, contentOne[0]]
                        contentUpdateParam.append(paraC_U)
                else:
                    paramC_I = [str(uuid.uuid4()), articleUUID, target,
                                html_type, title, text, href1, href2, contentDT, h4No]
                    contentInsertParam.append(paramC_I)

        print("content_Insert_count: ", len(contentInsertParam),
              " / Update_count: ", len(contentUpdateParam))
        if len(contentInsertParam) > 0:
            if conn:
                resC_I = insert_many(
                    contentInsertSQL, conn, contentInsertParam)
                print("Content Insert: ", resC_I.error)
        if len(contentUpdateParam) > 0:
            if conn:
                resC_U = Update_many(
                    contentUpdateSQL, conn, contentUpdateParam)
                print("Content Update: ", resC_U.error)

    if len(referenceS) > 0:
        # print("ref_len: ", len(referenceS))
        refQuery = "select * from article_reference where article_main_id = ? and title =? "
        refInsertSQL = (" insert into dbo.article_reference ("
                        " reference_ID,article_main_id,number,authors,title,"
                        " journal,publishedDate,doi,pubmed,reference,createDT) "
                        " values ( ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                        )
        refUpdateSQL = ("update article_reference set journal = ?, publishedDate = ?, doi = ?, "
                        " pubmed = ?, authors=? , modifyDT = ? where reference_ID = ?")
        refInsertParam = []
        reftUpdateParam = []
        refDT = datetime.datetime.now()
        for ref in referenceS:
            # print("reference: ", ref)
            number = ref["no"].strip()
            author = ref["author"]
            if isinstance(author, list):
                authorStr = ". ".join(author).strip()
            else:
                authorStr = author.strip()

            title = ref["title"]
            if isinstance(title, list):
                titleStr = ". ".join(title).strip()
            else:
                titleStr = title.strip()

            journal = ref["journal"]
            if isinstance(journal, list):
                journalStr = ". ".join(
                    [item.rstrip(".") for item in journal]).strip()
            else:
                journalStr = journal.strip()

            publishedDate = ref["publishedDate"]
            if isinstance(publishedDate, list):
                publishedDateStr = ". ".join(publishedDate).strip()
            else:
                publishedDateStr = publishedDate.strip()

            doi = ref["doi"].strip()
            pubmed = ref["pubmed"].strip()
            reference = ref["reference"].strip()
            artUUId = ref["artUUId"].strip()
            paramR = [artUUId, titleStr]
            if conn:
                resR_Q = Select_One(refQuery, conn, paramR)
                if resR_Q.data:
                    resR_Q_data = resR_Q.data
                    old_author = resR_Q_data[3].strip()
                    old_Journal = resR_Q_data[5].strip()
                    old_publishedDate = resR_Q_data[6].strip()
                    old_doi = resR_Q_data[7].strip()
                    ref_ID = resR_Q_data[0].strip()
                    if (journalStr.lower() != old_Journal.lower()) or (publishedDateStr.lower() != old_publishedDate.lower()) or (doi.lower() != old_doi.lower()) or (authorStr.lower() != old_author.lower()):
                        referenceUpdate = [
                            journalStr, publishedDateStr, doi, pubmed, authorStr, refDT, ref_ID]
                        reftUpdateParam.append(referenceUpdate)
                else:
                    # print("ref_data", resR_Q.data)
                    referenceInsert = [str(uuid.uuid4(
                    )), artUUId, number, authorStr, titleStr, journalStr, publishedDateStr, doi, pubmed, reference, refDT]
                    refInsertParam.append(referenceInsert)

        # print("ref_len:", len(refInsertParam))
        if len(refInsertParam) > 0:
            resR_I = insert_many(refInsertSQL, conn, refInsertParam)
            if resR_I.ok == False:
                print("reference Insert error: ", resR_I.error)
            else:
                print("reference Insert OK: ", resR_I.error)

        if len(reftUpdateParam) > 0:
            resR_U = Update_many(refUpdateSQL, conn, reftUpdateParam)
            if resR_U.ok == False:
                print("reference update error: ", resR_U.error)
            else:
                print("reference update OK: ", resR_U.error)

                # 下載 Image
    found = 0
    for img in imagesData:
        imgSrc = img['thumbnail']
        imgID = img['imageId']
        imgTitle = img['articleTitle']
        # print("image save: ", img)
        if imgTitle:
            imgTitle = re.sub(r'[\\/*?:"<>|]', "-", imgTitle)
        # print("imgTitle: ", imgTitle, "imgSrc: ", imgSrc)
        try:
            saves = download_images(
                sess, imgSrc, os.path.join("articleImages", imgTitle))
            if saves:
                found += 1
            else:
                print(f"image save: {imgID} / Src: {imgSrc}")
        except Exception as e:
            print("Image Download Error:", e, "\n", imgTitle, imgSrc)
        # 連續次數下載會沒有清掉資料的時候

    # Image DB Insert / Update
    if found > 0:
        param_insert = []
        param_update = []
        now_datetime = datetime.datetime.now()
        # print(imagesData)

        for img in imagesData:
            # print(img, "\n")
            ImgSQLStr_S = ("Select img_UUID, imageId, studyId, caseSlug, caption, isStack, diagCertainty, thumbnail, "
                           "article_main_id, articleTitle, filename, caseUrl, creatDT, modifyDT "
                           "from article_images Where imageId = ? and studyId = ? and article_main_id = ?")
            param_query = [img.get("imageId"), img.get("studyId"),
                           img.get("artUUID")]
            # print("img: ", img)
            res = Select_One(ImgSQLStr_S, conn, param_query)
            articleTitle = re.sub(
                r'[\\/*?:"<>|]', "-", img.get("articleTitle")) if img.get("articleTitle") else ""
            if not res.data:
                param_insert.append([
                    str(uuid.uuid4()),
                    img.get("imageId"),
                    img.get("studyId"),
                    img.get("caseSlug"),
                    img.get("caption"),
                    img.get("isStack"),
                    img.get("diagnosticCertainty"),
                    img.get("thumbnail"),
                    img.get("artUUID"),
                    articleTitle,
                    img.get("filename"),
                    img.get("caseUrl") or "",
                    now_datetime
                ])
            else:
                resData = res.data
                # print("resData:", resData)
                old_UUID = resData[0]
                url1 = img.get("thumbnail").strip()
                url2 = resData[7].strip()
                caseUrl1 = img.get("caseUrl").strip()
                caseUrl2 = resData[11].strip()
                title1 = img.get("articleTitle")
                title2 = resData[9].strip()

                if (url1.lower() != url2.lower()) or (len(caseUrl1) > 0 and (caseUrl1.lower() != caseUrl2.lower())) or (articleTitle.lower() != title2.lower()):
                    print("Compara Image: ", url1, "/", url2, "  ", caseUrl1,
                          "/", caseUrl2, "  ", articleTitle, "/", title2)
                    param_update.append([
                        img.get("caseSlug"),
                        img.get("caption"),
                        img.get("isStack"),
                        img.get("diagnosticCertainty"),
                        img.get("thumbnail"),
                        articleTitle,
                        img.get("filename"),
                        img.get("caseUrl") or "",
                        now_datetime,
                        old_UUID
                    ])

        print(f"Image insertS: {len(param_insert)} / {len(param_update)}")
        if len(param_insert) > 0:
            imgSQLStr_I = (
                "INSERT INTO article_images"
                "(img_UUID, imageId, studyId, caseSlug, caption, isStack, diagCertainty,"
                "thumbnail, article_main_id, articleTitle, filename, caseUrl, creatDT) "
                "  VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)"
            )

            ins_result = insert_many(imgSQLStr_I, conn, param_insert)
            if ins_result.ok:
                print("Images insert Count: ", len(param_insert))
            else:
                print("Images insert fail: ", ins_result.error)

        if len(param_update) > 0:
            imgSQLStr_U = (" Update article_images set "
                           " caseSlug = ?, caption = ?, isStack = ?, diagCertainty = ?, thumbnail = ?, "
                           " articleTitle = ?, filename = ?, caseUrl = ?, modifyDT = ?"
                           " Where img_UUID = ?"
                           )

            update_result = Update_many(imgSQLStr_U, conn, param_update)
            if update_result.ok:
                print("Images Update Count: ", len(param_update))
            else:
                print("Images Update fail: ", update_result.error)
