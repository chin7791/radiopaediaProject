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
from datetime import datetime
from DataBaseModule import Insert_One, _connect, ConnDBResult, insert_many
from article_menu_module import insertParams

sys.stdout.reconfigure(encoding='utf-8')
options = webdriver.ChromeOptions()
options.add_argument("--headless")
driver = webdriver.Chrome(service=Service(
    ChromeDriverManager().install()), options=options)

base_url = "https://radiopaedia.org/articles/medical-abbreviations-and-acronyms-"
connUrl = ""
for letter in string.ascii_lowercase:
    connUrl = f"{base_url}{letter}"
    driver.get(connUrl)
    # time.sleep(5)
    # ✅ 等待 h1 出現
    WebDriverWait(driver, 5).until(
        EC.presence_of_element_located((By.TAG_NAME, "h1"))
    )
    html = driver.page_source
    soup = bs4.BeautifulSoup(html, 'html.parser')
    full_title = soup.title.get_text(strip=True)
    # title = html_title.partition('|')[0].strip()
    title = re.sub(r'\s*\|.*$', '', full_title).strip()
    title_flag = title.split('(')[1].split(')')[0]
    print(f"title_flag: {title_flag}")
    body_div = soup.find("div", class_="body user-generated-content")
    row_params = []
    if body_div:
        ul_tag = body_div.find("ul", recursive=False)
        data_rows = []
        if ul_tag:
            if title_flag == "A":
                for li in ul_tag.find_all("li", recursive=False):
                    li_p1 = li.find('p')
                    li_text = li_p1.get_text(strip=True)
                    find_num = li_text.find(':')
                    li_text_content = ""

                    if find_num > 0:
                        li_text_content = li_text[find_num+1:len(li_text)]
                        li_text = li_text[:find_num]

                    li_a = li_p1.find('a')
                    li_src = ""
                    if li_a:
                        li_src = f'https://radiopaedia.org{li_a.get('href')}'

                    new_id = insertParams(
                        li_text, li_text, li_text_content, None, None, li_src, data_rows)
                    # print(f"parent: {li_text}：{li_text_content} / {new_id}")

                    ul_childs = li.find('ul', recursive=False)
                    if ul_childs:
                        li_childs = ul_childs.find_all("li", recursive=False)
                        len_li_2 = len(li_childs)
                        for li_child in li_childs:
                            li_p2 = li_child.find("p")
                            li_text_child = li_p2.get_text(strip=True)
                            new_id1 = insertParams(
                                li_text, li_text, li_text_content, li_text_child, None, li_src, data_rows)
                            # print(
                            #    f"parent: {li_text}：{li_text_content}/ child: {li_text_child} / {new_id1}")
        for item in data_rows:
            print(f"i{item[0]}/{item[1]}/{item[2]}/{item[3]}/{item[4]}")
