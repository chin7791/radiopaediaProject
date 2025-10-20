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


def ArticleContentWebscring(sess: requests.Session, article_url: str) -> int:
    checkValue = 0
    res = sess.get(article_url)
    soup = bs4.BeautifulSoup(res.text, 'html.parser')
    
    return checkValue


def article_WebScraping(sess: requests.Session, url: str) -> int:
    checkValue = 0
    options = webdriver.ChromeOptions()
    options.add_argument("--headless")
    driver = webdriver.Chrome(service=Service(
        ChromeDriverManager().install()), options=options)
    # url = "https://radiopaedia.org/articles/klebsiella-pneumonia?lang=us"
    driver.get(url)
    # time.sleep(5)
    # ✅ 等待 h1 出現
    WebDriverWait(driver, 10).until(
        EC.presence_of_element_located((By.TAG_NAME, "h1"))
    )
    html = driver.page_source
    print("klebsiella" in driver.title.lower())  # 印出 Selenium 控制的網址（確認是不是跳轉了）

    # 頁面title
    soup = bs4.BeautifulSoup(driver.page_source, 'html.parser')
    h1_tags = soup.find("h1", class_=lambda x: x and 'header-title' in x)
    title1 = ""
    author_name = ""
    revision_dt = datetime.datetime.now
    if h1_tags:
        title1 = h1_tags.text.strip()
        print(f"title :  {title1}")

    # 抓作者 及 維護日期
    h1_tags1 = soup.find_all("div", class_="author-info")
    for i, h1 in enumerate(h1_tags1):
        author_tag = h1.find("a")
        author_name = author_tag.text.strip()
        for s in h1.stripped_strings:
            if "on" in s:
                dt = re.search(r"\d{1,2} \w{3} \d{4}",
                               s.strip().split("on", 1)[1].strip())
                if dt:
                    date_re = dt.group(0)
                    revision_dt = datetime.datetime.strptime(
                        date_re, "%d %b %Y")
                    print(
                        f"index:{i} / site: {revision_dt}")


# imp_tags = soup.find_all("img")

'''
for img in soup.find_all("img"):
    src = img.get("src")
    if src and src.startswith("http"):
        print(src)
'''
