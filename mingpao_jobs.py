#!/usr/bin/env python3
"""
Ming Pao Job Scraper for Primary English Teacher Positions
Scrapes job listings and sends top 3 matches via Telegram
"""

import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import requests
import urllib3
from bs4 import BeautifulSoup
from requests.packages.urllib3.exceptions import InsecureRequestWarning

# Stream stdout line-by-line so GitHub Actions logs appear in real time
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)

# Suppress SSL warnings
urllib3.disable_warnings(InsecureRequestWarning)

# Hong Kong Timezone (UTC+8)
HKT = timezone(timedelta(hours=8))

# File to track sent jobs (ordered list, capped to avoid unbounded growth)
SENT_JOBS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mingpao_sent_jobs.json')
MAX_SENT_JOBS = 1000

# Cache file for school district lookups
SCHOOL_DISTRICT_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'school_district_cache.json')

# Guard file recording the last date (HKT) a message was sent, plus outage-alert
# state so redundant scheduled runs send at most ONE message/alert.
LAST_RUN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'last_run.json')


def hkt_now():
    """Return current naive datetime in Hong Kong time (UTC+8) for consistent date comparison."""
    return datetime.now(HKT).replace(tzinfo=None)


def hkt_today():
    """Return today's date string in Hong Kong time (UTC+8)."""
    return datetime.now(HKT).strftime('%Y-%m-%d')


def load_run_state():
    """Load run state dict from last_run.json."""
    try:
        if os.path.exists(LAST_RUN_FILE):
            with open(LAST_RUN_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}


def save_run_state(state):
    """Persist run state dict to last_run.json."""
    try:
        with open(LAST_RUN_FILE, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
            f.write('\n')
    except Exception as e:
        print(f"   寫入 last_run 失敗: {e}")


def already_sent_today():
    return load_run_state().get('last_sent_date') == hkt_today()


def mark_sent_today():
    state = load_run_state()
    state['last_sent_date'] = hkt_today()
    state['outage_alerted'] = False
    state.pop('last_error', None)
    state.pop('last_error_date', None)
    save_run_state(state)

# HK Districts list for matching
HK_DISTRICTS = [
    '中西區', '灣仔區', '東區', '南區', '油尖旺區', '深水埗區', 
    '九龍城區', '黃大仙區', '觀塘區', '荃灣區', '屯門區', '元朗區',
    '北區', '大埔區', '西貢區', '沙田區', '葵青區', '離島區'
]

# Hardcoded school district lookup (school name keywords -> district)
SCHOOL_DISTRICT_LOOKUP = {
    # 黃大仙區
    "ST. PATRICK'S CATHOLIC PRIMARY": "黃大仙區",
    "PO KONG VILLAGE": "黃大仙區",
    "聖博德": "黃大仙區",
    "慈雲山": "黃大仙區",
    "黃大仙": "黃大仙區",
    "鑽石山": "黃大仙區",
    "慈正": "黃大仙區",
    "慈民": "黃大仙區",
    "慈安": "黃大仙區",
    "聖文德": "黃大仙區",
    
    # 觀塘區
    "觀塘": "觀塘區",
    "藍田": "觀塘區",
    "油塘": "觀塘區",
    "秀茂坪": "觀塘區",
    "將軍澳": "西貢區",  # Note: Tseung Kwan O is actually Sai Kung
    "樂善堂": "觀塘區",
    "九龍灣": "觀塘區",
    "牛頭角": "觀塘區",
    "四順": "觀塘區",
    "聖若翰": "觀塘區",  # 九龍灣聖若翰天主教小學
    
    # 九龍城區
    "九龍城": "九龍城區",
    "土瓜灣": "九龍城區",
    "何文田": "九龍城區",
    "啟德": "九龍城區",
    "馬頭圍": "九龍城區",
    "馬頭涌": "九龍城區",
    "聖羅撒": "九龍城區",
    
    # 油尖旺區
    "油尖旺": "油尖旺區",
    "旺角": "油尖旺區",
    "尖沙咀": "油尖旺區",
    "油麻地": "油尖旺區",
    "大角咀": "油尖旺區",
    
    # 深水埗區
    "深水埗": "深水埗區",
    "長沙灣": "深水埗區",
    "石硤尾": "深水埗區",
    
    # 沙田區
    "沙田": "沙田區",
    "大圍": "沙田區",
    "火炭": "沙田區",
    "馬鞍山": "沙田區",
    "第一城": "沙田區",
    "禾輋": "沙田區",
    "沙田圍": "沙田區",
    
    # 大埔區
    "大埔": "大埔區",
    
    # 北區
    "北區": "北區",
    "上水": "北區",
    "粉嶺": "北區",
    
    # 元朗區
    "元朗": "元朗區",
    "天水圍": "元朗區",
    
    # 屯門區
    "屯門": "屯門區",
    
    # 荃灣區
    "荃灣": "荃灣區",
    "梨木樹": "荃灣區",
    "石圍角": "荃灣區",
    "三水同鄉會劉本章": "荃灣區",  # 三水同鄉會劉本章學校
    "劉本章": "荃灣區",
    
    # 葵青區
    "葵青": "葵青區",
    "葵涌": "葵青區",
    "青衣": "葵青區",
    # Note: 路德會啟聾學校 is now found via web search, not hardcoded
    
    # 西貢區
    "西貢": "西貢區",
    
    # 離島區
    "離島": "離島區",
    "大嶼山": "離島區",
    "東涌": "離島區",
    
    # 東區
    "東區": "東區",
    "筲箕灣": "東區",
    "柴灣": "東區",
    "小西灣": "東區",
    
    # 灣仔區
    "灣仔": "灣仔區",
    
    # 中西區
    "中西區": "中西區",
    "西環": "中西區",
    
    # 南區
    "南區": "南區",
    "香港仔": "南區",
    "鴨脷洲": "南區",

    # === Patched: common primary schools by full name (English / Chinese) ===
    # 灣仔區
    "MARYMOUNT PRIMARY": "灣仔區",
    "瑪利曼小學": "灣仔區",
    "ST. JOSEPH'S PRIMARY": "灣仔區",
    "聖若瑟小學": "灣仔區",
    "ROSARYHILL": "灣仔區",
    "玫瑰崗": "灣仔區",
    "ST. PAUL'S CONVENT": "灣仔區",
    "聖保祿學校": "灣仔區",
    # 油尖旺區
    "SAINT MARY'S CANOSSIAN": "油尖旺區",
    "嘉諾撒聖瑪利": "油尖旺區",
    # 中西區
    "ST. STEPHEN'S": "中西區",
    "聖士提反": "中西區",
    # 大埔區
    "SAM SHUI NATIVES ASSOCIATION SCHOOL HUEN KING WING": "大埔區",
    "三水同鄉會禤景榮": "大埔區",
    "禤景榮": "大埔區",
    "教育大學賽馬會小學": "大埔區",
    # 深水埗區
    "ST. FRANCIS OF ASSISI'S": "深水埗區",
    "聖方濟各英文小學": "深水埗區",
    "美孚": "深水埗區",
    "荔枝角": "深水埗區",
    # 九龍城區
    "DIOCESAN PREPARATORY": "九龍城區",
    "拔萃小學": "九龍城區",
    "DIOCESAN BOYS'": "九龍城區",
    "拔萃男書院附屬小學": "九龍城區",
    "LA SALLE PRIMARY": "九龍城區",
    "喇沙小學": "九龍城區",
    "MARYKNOLL CONVENT": "九龍城區",
    "瑪利諾修院": "九龍城區",
    "HOLY FAMILY CANOSSIAN": "九龍城區",
    "嘉諾撒聖家": "九龍城區",
    "九龍塘": "九龍城區",
    "紅磡": "九龍城區",
    "黃埔": "九龍城區",
    "灣仔堂基道小學": "九龍城區",
    # 油尖旺區
    "DIOCESAN GIRLS'": "油尖旺區",
    "拔萃女小學": "油尖旺區",
    # 沙田區
    "BAPTIST LUI MING CHOI": "沙田區",
    "浸信會呂明才": "沙田區",
    "烏溪沙": "沙田區",
    "大水坑": "沙田區",
    # 觀塘區
    "LING LIANG CHURCH M H LAU": "觀塘區",
    "靈糧堂劉梅軒": "觀塘區",
    "佐敦谷": "觀塘區",
    "坪石": "觀塘區",
    # 西貢區
    "調景嶺": "西貢區",
    "坑口": "西貢區",
    "寶琳": "西貢區",
    "康城": "西貢區",
    # 元朗區
    "十八鄉": "元朗區",
    "朗屏": "元朗區",
    "洪水橋": "元朗區",
    "錦田": "元朗區",
    # 荃灣區
    "深井": "荃灣區",
    # 葵青區
    "石籬": "葵青區",
    "葵盛": "葵青區",
    "祖堯": "葵青區",
    "麗瑤": "葵青區",
    # 離島區
    "LING LIANG CHURCH SAU TAK": "離島區",
    "靈糧堂秀德": "離島區",
    "愉景灣": "離島區",
    "長洲": "離島區",
    "梅窩": "離島區",
    # 東區
    "QUARRY BAY SCHOOL": "東區",
    "鰂魚涌": "東區",
    "太古": "東區",
    "康山": "東區",
    "北角": "東區",
    "炮台山": "東區",
    "杏花邨": "東區",
    # 灣仔區
    "銅鑼灣": "灣仔區",
    "跑馬地": "灣仔區",
    "大坑": "灣仔區",
    # 中西區
    "半山": "中西區",
    "堅尼地城": "中西區",
    "石塘咀": "中西區",
    "西營盤": "中西區",
    # 南區
    "薄扶林": "南區",
    "華富": "南區",
    "置富": "南區",
    "田灣": "南區",
    "赤柱": "南區",
    "黃竹坑": "南區",
}

# Specific school-name overrides checked BEFORE generic place-name substrings
# (e.g., "灣仔堂基道小學" is in Kowloon City, not Wan Chai).
EXACT_SCHOOL_DISTRICT_OVERRIDES = {
    "灣仔堂基道小學": "九龍城區",
    "CCC WANCHAI CHURCH KEI TO": "九龍城區",
    "保良局錦泰小學": "黃大仙區",
    "PO LEUNG KUK GRANDMONT": "黃大仙區",
    "香港普通話研習社科技創意小學": "元朗區",
    "聖伯多祿天主教小學": "南區",
    "ST. PETER'S CATHOLIC PRIMARY": "南區",
    "優才書院": "西貢區",
    "G.T. COLLEGE": "西貢區",
    "順德聯誼總會梁潔華小學": "西貢區",
    "聖保羅書院小學": "南區",
    "ST. PAUL'S COLLEGE PRIMARY": "南區",
    "聖保羅男女中學附屬小學": "南區",
    "ST. PAUL'S CO-EDUCATIONAL COLLEGE PRIMARY": "南區",
    "聖公會基福小學": "深水埗區",
    "中華基督教會協和小學(長沙灣)": "深水埗區",
    "中華基督教會協和小學": "油尖旺區",
    "聖公會聖多馬小學": "深水埗區",
    "東華三院高可寧紀念小學": "葵青區",
    "東華三院羅裕積小學": "油尖旺區",
    "華富邨寶血小學": "南區",
    "寶血小學": "灣仔區",
    "香港真光中學小學部": "灣仔區",
    "TRUE LIGHT MIDDLE SCHOOL ( PRIMARY SECTION )": "灣仔區",
    "保良局陳守仁小學": "油尖旺區",
    "CAMOES TAN SIU LIN": "油尖旺區",
    "聖公會聖彼得小學": "中西區",
    "SKH ST PETER'S": "中西區",
    "S.K.H. ST. PETER'S": "中西區",
    "港澳信義會小學": "西貢區",
    "保良局馮晴紀念小學": "西貢區",
    "中華基督教會基真小學": "葵青區",
    "聖公會何澤芸小學": "葵青區",
    "郭怡雅神父紀念學校": "葵青區",
    "香港扶幼會盛德中心學校": "觀塘區",
    "聖家學校": "九龍城區",
}


def load_district_cache():
    """Load cached school district lookups"""
    try:
        if os.path.exists(SCHOOL_DISTRICT_CACHE_FILE):
            with open(SCHOOL_DISTRICT_CACHE_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception as e:
        print(f"   讀取地區緩存錯誤: {e}")
    return {}


def save_district_cache(cache):
    """Save school district cache to file (sorted keys for clean diffs)."""
    try:
        with open(SCHOOL_DISTRICT_CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(cache, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write('\n')
    except Exception as e:
        print(f"   保存地區緩存錯誤: {e}")


def search_web_for_district(school_name):
    """
    Search for school district information using Tavily API (if configured).
    Avoids scraping raw HTML menus from school directories (which list all 18
    districts in navigation bars and previously poisoned the district cache).
    Returns district name or None if not found.
    """
    tavily_key = os.environ.get('TAVILY_API_KEY')
    if not tavily_key:
        return None

    try:
        search_query = f'"{school_name}" 香港 小學 地址 屬於哪一區 district'
        headers = {'Authorization': f'Bearer {tavily_key}'}
        payload = {
            'query': search_query,
            'max_results': 3,
            'include_answer': True,
        }
        resp = requests.post(
            'https://api.tavily.com/search',
            headers=headers,
            json=payload,
            timeout=15,
        )
        if resp.status_code != 200:
            return None

        data = resp.json()
        answer = data.get('answer', '') or ''
        snippets = ' '.join(r.get('content', '') for r in data.get('results', []))

        # Explicit English "<Name> District" patterns (avoids matching generic words
        # like "Central", "Eastern", "North", or "Southern" out of context).
        eng_district_patterns = [
            (r'\bcentral\s*(?:and|&)\s*western(?:\s+district)?\b', '中西區'),
            (r'\bwan\s+chai\s+district\b', '灣仔區'),
            (r'\beastern\s+district\b', '東區'),
            (r'\bsouthern\s+district\b', '南區'),
            (r'\byau\s+tsim\s+mong(?:\s+district)?\b', '油尖旺區'),
            (r'\bsham\s+shui\s+po(?:\s+district)?\b', '深水埗區'),
            (r'\bkowloon\s+city\s+district\b', '九龍城區'),
            (r'\bwong\s+tai\s+sin(?:\s+district)?\b', '黃大仙區'),
            (r'\bkwun\s+tong\s+district\b', '觀塘區'),
            (r'\btsuen\s+wan\s+district\b', '荃灣區'),
            (r'\btuen\s+mun(?:\s+district)?\b', '屯門區'),
            (r'\byuen\s+long(?:\s+district)?\b', '元朗區'),
            (r'\bnorth\s+district\b', '北區'),
            (r'\btai\s+po(?:\s+district)?\b', '大埔區'),
            (r'\bsai\s+kung(?:\s+district)?\b', '西貢區'),
            (r'\bsha\s*tin(?:\s+district)?\b', '沙田區'),
            (r'\bkwai\s+tsing(?:\s+district)?\b', '葵青區'),
            (r'\bislands\s+district\b', '離島區'),
        ]

        # Check Tavily's synthesized answer first, then result snippets
        for text_block in (answer, snippets):
            if not text_block:
                continue
            for district in HK_DISTRICTS:
                if district in text_block:
                    return district
            for pattern, chinese_name in eng_district_patterns:
                if re.search(pattern, text_block, re.I):
                    return chinese_name
    except Exception as e:
        print(f"   網上搜尋地區錯誤: {e}")

    return None

# Configuration
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
# Read from the TELEGRAM_CHAT_ID secret (no hard-coded fallback, so the chat ID
# is not exposed if the repo is made public).
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
BASE_URL = "https://jump.mingpao.com"
SEARCH_URL = f"{BASE_URL}/job/search/Jobs"

# Keywords
KEYWORDS = ["english", "英文", "英文科", "English Teacher", "老師", "教師", "英文教師"]

# --- Performance / search-depth tuning ---
NUM_PAGES = 12          # listing pages to scan (more = searches further back)
FETCH_WORKERS = 1       # detail pages fetched one at a time: over the single
                        # WireGuard tunnel mingpao drops/rate-limits (429)
                        # concurrent requests, while sequential fetches succeed
DETAIL_SLEEP = 1.0      # seconds between detail-page fetches
PAGE_SLEEP = 0.3        # seconds between listing-page fetches
# Date windows (hours) tried in order until we have >=3 jobs; widened well past
# 7 days so the bot keeps searching further when recent posts are scarce.
SEARCH_WINDOWS = [24, 48, 72, 168, 336, 720]  # 1d, 2d, 3d, 7d, 14d, 30d
MIN_JOBS = 3            # target number of jobs to send

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'zh-HK,zh;q=0.9,en;q=0.8',
}


def send_telegram_message(message):
    """Send message via Telegram bot"""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("⚠️ 缺少 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID，跳過發送。")
        return None
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        'chat_id': TELEGRAM_CHAT_ID,
        'text': message,
        'parse_mode': 'HTML',
        'disable_web_page_preview': True
    }
    try:
        response = requests.post(url, json=payload, timeout=30)
        return response.json()
    except Exception as e:
        print(f"Error sending Telegram message: {e}")
        return None


def handle_source_outage(reason, dry_run=False):
    """Record outage details in last_run.json and send a single-shot Telegram
    alert (only once per outage, reset automatically on the next successful run).
    """
    state = load_run_state()
    state['last_error'] = reason
    state['last_error_date'] = hkt_today()

    if not dry_run and not state.get('outage_alerted'):
        alert_msg = (
            f"<b>⚠️ 明報 JUMP 職位抓取異常</b>\n"
            f"<i>日期：{hkt_today()}</i>\n\n"
            f"原因：{escape_html(reason)}\n"
            f"每日職位推送將暫時停發，系統會繼續按排程檢查，連線恢復後自動恢復發送。"
            f"（此提醒只發送一次，不會重複刷屏）"
        )
        res = send_telegram_message(alert_msg)
        if res and res.get('ok'):
            state['outage_alerted'] = True
            print("📢 已發送單次故障通知至 Telegram（後續重試不會重複發送）。")

    if not dry_run:
        save_run_state(state)


class SourceBlockedError(RuntimeError):
    """Raised when the source website blocks access (e.g., HTTP 403 / Cloudflare challenge)."""


def is_cloudflare_or_forbidden_block(status_code, headers=None, body=''):
    """Detect non-retriable HTTP 403 / Cloudflare anti-bot challenge responses."""
    if status_code != 403:
        return False, None
    hdrs = {k.lower(): v for k, v in (headers or {}).items()}
    body_lower = (body or '')[:2000].lower()
    if (
        hdrs.get('cf-mitigated', '').lower() == 'challenge'
        or 'challenges.cloudflare.com' in body_lower
        or '<title>just a moment...</title>' in body_lower
    ):
        return True, 'HTTP 403 (Cloudflare anti-bot challenge)'
    return True, 'HTTP 403 Forbidden'


def fetch_page(url, params=None, attempts=4):
    """Fetch page with retries and backoff for transient errors.
    Fails fast on HTTP 403 / Cloudflare anti-bot challenges instead of hammering
    all retries across all pages.
    """
    for attempt in range(attempts):
        try:
            response = requests.get(url, params=params, headers=HEADERS, timeout=30, verify=False)
            is_blocked, block_reason = is_cloudflare_or_forbidden_block(
                response.status_code, response.headers, response.text
            )
            if is_blocked:
                raise SourceBlockedError(f"{block_reason} for url: {response.url}")
            if response.status_code == 429:
                raise requests.HTTPError("429 Too Many Requests")
            response.raise_for_status()
            return response.text
        except SourceBlockedError:
            raise
        except Exception as e:
            print(f"Attempt {attempt + 1} failed: {e}")
            if attempt + 1 < attempts:
                wait = 3 * (attempt + 1)
                if '429' in str(e):
                    wait *= 3
                time.sleep(wait)
    return None


def parse_job_date(date_text):
    """Parse job posting date like '23 Apr 26' into datetime"""
    if not date_text:
        return None
    try:
        # Clean up the text
        date_text = date_text.strip()
        # Parse formats like "23 Apr 26" or "23 Apr 2026"
        for fmt in ['%d %b %y', '%d %b %Y', '%d %B %y', '%d %B %Y']:
            try:
                return datetime.strptime(date_text, fmt)
            except ValueError:
                continue
    except Exception as e:
        print(f"   Error parsing date '{date_text}': {e}")
    return None


def parse_job_listings(html):
    """Parse job listings from HTML"""
    soup = BeautifulSoup(html, 'html.parser')
    jobs = []
    
    # Look for job listings in the #jobListing element
    job_listing = soup.find('ul', id='jobListing')
    
    if job_listing:
        items = job_listing.find_all('li', {'adid': True})
        print(f"   Found {len(items)} job items in #jobListing")
        
        for item in items:
            try:
                # Extract AdID
                ad_id = item.get('adid', '')
                
                # Find job title link
                title_link = item.find('a', href=re.compile(r'/job/'))
                if not title_link:
                    continue
                
                title = title_link.get_text(strip=True)
                job_url = title_link['href']
                if not job_url.startswith('http'):
                    job_url = f"{BASE_URL}{job_url}"
                
                # Find school/company name - look for link with CustNo
                school = "Unknown"
                school_link = item.find('a', href=re.compile(r'CustNo='))
                if school_link:
                    school = school_link.get_text(strip=True)
                else:
                    # Fallback: look for company name in various places
                    school_elem = item.find(['span', 'div'], class_=re.compile('company|school|employer', re.I))
                    if school_elem:
                        school = school_elem.get_text(strip=True)
                    else:
                        # Try to find in the item text after the title
                        item_text = item.get_text(separator=' ', strip=True)
                        lines = [l.strip() for l in item_text.split('\n') if l.strip()]
                        if len(lines) > 1:
                            school = lines[1] if len(lines[1]) < 50 else "Unknown"
                
                # Extract posted date
                posted_date = None
                date_elem = item.find('span', class_=re.compile('date|posted', re.I))
                if date_elem:
                    posted_date = parse_job_date(date_elem.get_text(strip=True))
                else:
                    # Try to find date pattern in text
                    date_match = re.search(r'(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4})', item.get_text())
                    if date_match:
                        posted_date = parse_job_date(date_match.group(1))
                
                jobs.append({
                    'title': title,
                    'school': school,
                    'url': job_url,
                    'ad_id': ad_id,
                    'posted_date': posted_date,
                    'full_text': item.get_text(separator=' ', strip=True)
                })
            except Exception as e:
                print(f"   Error parsing item: {e}")
                continue
    
    # Alternative: look for any links with /job/ in href
    if not jobs:
        job_links = soup.find_all('a', href=re.compile(r'/job/\d+'))
        seen = set()
        for link in job_links:
            href = link.get('href', '')
            if href in seen:
                continue
            seen.add(href)
            
            title = link.get_text(strip=True)
            job_url = href if href.startswith('http') else f"{BASE_URL}{href}"
            
            jobs.append({
                'title': title,
                'school': 'Unknown',
                'url': job_url,
                'full_text': title
            })
    
    return jobs


def matches_keywords(text):
    """Check if text matches any keywords"""
    if not text:
        return False, None
    text_lower = text.lower()
    for keyword in KEYWORDS:
        if keyword.lower() in text_lower:
            return True, keyword
    return False, None


# Regex patterns for secondary-only grade/exam markers (safe word boundaries)
SECONDARY_REGEX = re.compile(
    r'\b(?:dse|hkdse|sec\.?\s*(?:section|div|division|school)|'
    r's[1-6]\s*[-–至to]\s*s[1-6]|f\.?[1-6]\s*[-–至to]\s*f\.?[1-6]|form\s*[1-6])\b',
    re.I,
)


def is_secondary_school(text):
    """Check if text indicates secondary school - used for exclusion"""
    if not text:
        return False
    text_lower = text.lower()
    secondary_indicators = [
        'secondary', '中學', 'college', '中學部',
        '中一', '中二', '中三', '中四', '中五', '中六', '高中', '初中',
    ]
    if any(ind in text_lower for ind in secondary_indicators):
        return True
    return bool(SECONDARY_REGEX.search(text))


def is_primary_school(text):
    """Check if text indicates primary school"""
    if not text:
        return False
    indicators = ['小學', 'primary', 'p.s.', '小一至小六', '小學部']
    return any(ind in text.lower() for ind in indicators)


def is_confirmed_primary_school(school_name, content, title=''):
    """
    STRICT PRIMARY ONLY filter.
    Considers the job TITLE as well as the school name — many primary posts
    (e.g. 助理小學學位教師 / APSM, 小學學位教師) state 小學 in the title even when
    the employer name or detail page does not literally contain 小學/primary.
    Excludes jobs whose title explicitly targets secondary (e.g. DSE, 中四至中六,
    Sec Section) even when posted by a through-train (中小學) school.
    Returns True if primary indicators are found in the title, school name, OR content.
    """
    # If the job TITLE itself explicitly targets secondary (e.g. DSE / 中四至中六 /
    # Sec Section) and does not mention primary, reject even for through-train schools.
    if title and is_secondary_school(title) and not is_primary_school(title):
        return False

    # Title is the strongest signal for APSM-style government/aided posts whose
    # employer name omits 小學, so check it together with the school name.
    name_text = f"{title} {school_name}".strip()
    if not name_text:
        return False

    has_secondary = is_secondary_school(name_text)
    has_primary = is_primary_school(name_text)

    # Secondary indicated and no primary indicator anywhere in title/name -> exclude
    if has_secondary and not has_primary:
        return False

    # Accept if primary indicators in title or school name (strong signal)
    if has_primary:
        return True

    # Otherwise check content if available
    if content and is_primary_school(content):
        return True

    return False


# Non-teaching roles to exclude
NON_TEACHING_KEYWORDS = [
    '文書助理', '行政主任', '庶務', '校工', '言語治療', '社工', '書記', '文員',
    '秘書', '司機', '保安', '清潔', '校務處', '實驗室技術員', '圖書館助理',
    '資訊科技員', '網頁管理', '總務', '會計', '出納', '人事', '維修',
    '助理員', '協調員', '校巴', '電腦技術',
    'clerk', 'admin', 'secretary', 'driver', 'security', 'cleaner',
    'assistant (non-teaching)', 'technician', 'librarian assistant'
]

# Substitute/temporary teacher keywords to reject
SUBSTITUTE_KEYWORDS = [
    '代課', '供替', '日薪代課', '短期代課',
    'substitute', 'relief', 'supply',
]

SUBSTITUTE_REGEX = re.compile(r'\b(?:substitute|relief|supply)\b', re.I)


def is_substitute_role(title):
    """Check if the job is a substitute / supply / relief teacher role."""
    text = title or ''
    for kw in ('代課', '供替', '日薪代課', '短期代課'):
        if kw in text:
            return True, kw
    m_sub = SUBSTITUTE_REGEX.search(text)
    if m_sub:
        return True, m_sub.group(0).lower()
    return False, None

# Support / assistant (NON-degree) roles to reject.
# The user wants APSM (助理小學學位教師, a registered degree teacher), NOT teaching
# assistants / support teachers / activity tutors. None of these match "助理小學學位教師".
SUPPORT_ROLE_KEYWORDS = [
    '教學助理', '教師助理', '課室助理', '課堂助理', '活動助理', '專科助理',
    '助教', '助理教師', '副教師',
    '活動導師', '英文導師', '英語導師',
    'teaching assistant', 'teacher assistant', 'associate teacher',
    'classroom assistant', 'learning assistant',
    'activity tutor', 'english tutor', 'language tutor',
]

# Support-teacher keywords that should be rejected UNLESS the posting is a combined
# recruitment ad that also explicitly advertises a degree post (APSM / PSM / 學位教師).
CONDITIONAL_SUPPORT_KEYWORDS = [
    '支援教師', '支援老師', '學習支援', '教學支援',
    'support teacher', 'learning support',
]

# Teaching role indicators (TA / teaching assistant deliberately excluded — see
# SUPPORT_ROLE_KEYWORDS — because the user only wants degree teachers / APSM).
TEACHING_KEYWORDS = [
    '教師', '老師', 'teacher',
    '學位教師', '小學學位教師', '助理小學學位教師', 'APSM', 'GM', 'SGM', 'PSM',
    '常額教師', '合約教師',
]

DEGREE_POST_REGEX = re.compile(r'(?:助理小學學位教師|小學學位教師|\bapsm\b|\bpsm\b)', re.I)


def is_support_role(title):
    """Check if the job is a (non-degree) teaching-assistant / support / tutor role to reject."""
    text = (title or '').lower()
    for keyword in SUPPORT_ROLE_KEYWORDS:
        if keyword.lower() in text:
            return True, keyword
    if re.search(r'\belta\b', text):
        return True, 'ELTA'
    # Reject support-teacher roles unless the ad also explicitly hires APSM/PSM degree posts
    if not DEGREE_POST_REGEX.search(title or ''):
        for keyword in CONDITIONAL_SUPPORT_KEYWORDS:
            if keyword.lower() in text:
                return True, keyword
    return False, None

# Social service organization, tutorial center, and non-HK employer keywords to exclude
SOCIAL_SERVICE_KEYWORDS = [
    '服務處', '社會服務', '基督教服務', '社福', 'NGO', '非政府機構',
    '服務中心', '福利會', '善會', '慈善', '社工服務',
]

TUTORIAL_CENTER_KEYWORDS = [
    '課程中心', '教育中心', '補習', '研習中心',
    'tutorial', 'learning centre', 'learning center',
]

NON_HK_SCHOOL_KEYWORDS = [
    '深圳市', '廣州市', '佛山', '珠海市', '中山市', '大灣區', '港澳子弟學校',
    'shenzhen', 'guangzhou', 'foshan', 'zhuhai',
]

# Special school keywords (for adding note)
SPECIAL_SCHOOL_KEYWORDS = [
    '啟聾', '聾', '盲', '特殊', '匡智', '明愛', '扶康會',
    'deaf', 'blind', 'special school'
]


def is_social_service_org(school_name):
    """Check if employer is a social service org, tutorial center, or non-HK school."""
    if not school_name:
        return True  # Reject if no school name

    school_lower = school_name.lower()

    # Reject non-HK (Mainland) schools
    for kw in NON_HK_SCHOOL_KEYWORDS:
        if kw in school_lower:
            return True

    # Reject social service orgs
    for kw in SOCIAL_SERVICE_KEYWORDS:
        if kw.lower() in school_lower:
            return True

    # Reject tutorial / international course centres unless explicitly a primary school
    is_explicit_primary = '小學' in school_name or 'primary school' in school_lower
    if not is_explicit_primary:
        for kw in TUTORIAL_CENTER_KEYWORDS:
            if kw in school_lower:
                return True

    # Must contain school-related keywords
    school_keywords = ['學校', '小學', 'primary', 'school', '小學部']
    has_school_keyword = any(kw in school_lower for kw in school_keywords)
    return not has_school_keyword  # Reject if no school keyword


def is_special_school(school_name):
    """Check if school is a special school for adding note"""
    if not school_name:
        return False
    school_lower = school_name.lower()
    return any(kw in school_lower for kw in SPECIAL_SCHOOL_KEYWORDS)


def deduplicate_jobs(jobs):
    """Remove duplicate jobs with same school+title combination"""
    seen = {}
    unique_jobs = []
    
    for job in jobs:
        key = f"{job.get('school', '')}|{job.get('title', '')}"
        if key not in seen:
            seen[key] = job
            unique_jobs.append(job)
        else:
            # Keep the one with more recent date if available
            existing = seen[key]
            if job.get('posted_date') and existing.get('posted_date'):
                if job['posted_date'] > existing['posted_date']:
                    seen[key] = job
                    unique_jobs.remove(existing)
                    unique_jobs.append(job)
    
    return unique_jobs


def is_non_teaching_role(title):
    """Check if the job is a non-teaching role - only check title"""
    text = title.lower()
    for keyword in NON_TEACHING_KEYWORDS:
        if keyword.lower() in text:
            return True, keyword
    return False, None


def is_teaching_role(title, content=''):
    """Check if the job is clearly a teaching position"""
    title_lower = title.lower()
    
    # First check title for non-teaching roles
    is_non_teaching, matched_keyword = is_non_teaching_role(title)
    if is_non_teaching:
        return False, f"non-teaching:{matched_keyword}"
    
    # Check title for teaching indicators (strong signal)
    for keyword in TEACHING_KEYWORDS:
        if keyword.lower() in title_lower:
            return True, f"teaching:{keyword}"
    
    # If not found in title, check content as fallback
    if content:
        content_lower = content.lower()
        for keyword in TEACHING_KEYWORDS:
            if keyword.lower() in content_lower:
                return True, f"teaching-in-content:{keyword}"
    
    return False, "no-teaching-keyword"


# Other subjects to check against (if these appear in title, it's not English)
OTHER_SUBJECTS = [
    # 中文 (Chinese)
    '中文科', '中文教師', '中文老師', '中文', 'chinese teacher', 'chinese',
    # 數學 (Math)
    '數學科', '數學', 'math teacher', 'mathematics', 'maths',
    # 常識 / 通識
    '常識', '通識',
    # 音樂 (Music)
    '音樂', 'music teacher',
    # 體育 (PE / Physical)
    '體育', 'physical teacher', 'physical education', 'pe teacher', 'p.e.',
    # 視藝 (Art)
    '視藝', '美術', 'art teacher', 'visual arts',
    # 科學 / STEM
    '科學', 'science teacher', 'stem',
    # 電腦 / IT
    '電腦', '資訊科技', 'ict teacher', 'computer',
    # 其他
    '地理', 'geography', '歷史', 'history', '生物', 'biology',
    '化學', 'chemistry', '物理', 'physics', '普通話', 'putonghua',
    '公社', '經濟', 'economics', '會計', 'accounting', 'bafs',
    # 宗教 (Religious)
    '宗教', '聖經', 'religious studies',
]


# Word-boundary regex for short English subject abbreviations (PE, ICT, STEAM, etc.)
OTHER_SUBJECT_ABBREV_REGEX = re.compile(
    r'\b(?:pe|p\.e\.|ict|steam|stem|math|maths|music|science|visual arts|religious education)\b',
    re.I,
)

# Medium-of-Instruction (MOI) phrases where "English" describes teaching language,
# NOT the English language subject itself (e.g. "PE in English", "Maths using English as the MOI").
MOI_PHRASE_REGEX = re.compile(
    r'\btaught\s+in\s+english\b|'
    r'\busing\s+english\s+as\s+(?:the\s+)?(?:moi|medium\s+of\s+instruction)\b|'
    r'\benglish\s+as\s+(?:the\s+)?(?:moi|medium\s+of\s+instruction)\b|'
    r'\bin\s+english\s+medium\b|'
    r'\benglish[- ]medium\b|'
    r'\bin\s+english\b',
    re.I,
)

# Non-subject extracurricular activity titles that mention "English"
NON_SUBJECT_ENGLISH_PHRASES = [
    'english musical', 'english drama', 'director of english',
    'english activity', 'english ambassador',
]


def is_english_subject(title, content=''):
    """
    Check if job is for English subject.
    
    Logic:
    0. Reject NET (Native English Teacher) and extracurricular musical/drama roles.
    1. Strip MOI phrases ("in English", "taught in English", "using English as the MOI");
       if title still explicitly mentions English subject → auto confirmed.
    2. If title has teaching keywords (學位教師/APSM/GM) and no other subject →
       MUST check content and find explicit English-subject signals to confirm.
    3. Otherwise REJECT.
    """
    if not title:
        return False, 'no_title'

    # LEVEL 0: Reject NET (Native English Teacher) postings (all hyphenation/word orders).
    if re.search(r'\bNETs?\b', title):
        return False, 'title_is_net_teacher'
    _t_lower = title.lower()
    if re.search(r'\bnative[- ]?(?:speaking[- ]?english|english[- ]?speaking)\b', _t_lower):
        return False, 'title_is_net_teacher'
    _net_phrases = [
        'native english teacher',
        '外籍英語',
        '外籍英文',
        '以英語為母語',
    ]
    for _ph in _net_phrases:
        if _ph in _t_lower:
            return False, 'title_is_net_teacher'

    # Reject extracurricular non-subject English roles (e.g. Director of English Musical)
    for _ph in NON_SUBJECT_ENGLISH_PHRASES:
        if _ph in _t_lower:
            return False, 'non_subject_english_activity'

    title_lower = _t_lower
    title_no_moi = MOI_PHRASE_REGEX.sub(' ', title_lower)
    had_moi_phrase = title_no_moi != title_lower
    content_lower = content.lower() if content else ''

    # LEVEL 1: Title explicitly mentions English as a subject (not merely MOI) → AUTO CONFIRMED
    english_title_keywords = [
        'english', '英文科', '英語科', '英文教師', '英文老師',
        '英語教師', '英語老師', 'english teacher', '教英文', '任教英文',
    ]
    english_in_title = any(kw in title_no_moi for kw in english_title_keywords)
    if english_in_title:
        return True, 'title_has_english'

    # Check if title mentions OTHER subjects (if so, it's not English)
    has_other_subject = (
        any(subj.lower() in title_no_moi for subj in OTHER_SUBJECTS)
        or bool(OTHER_SUBJECT_ABBREV_REGEX.search(title_no_moi))
        or bool(re.search(r'\bIT\b', title))
    )
    if has_other_subject:
        reason = 'moi_not_english_subject' if had_moi_phrase else 'title_has_other_subject'
        return False, reason

    # LEVEL 2: Title has teaching role but no specific subject → MUST CHECK CONTENT FOR ENGLISH
    teaching_keywords = ['學位教師', 'apsm', 'sgm', 'psm', '老師', '教師', 'teacher']
    has_teaching_keyword = (
        any(kw in title_no_moi for kw in teaching_keywords)
        or bool(re.search(r'\bgm\b', title_no_moi))
    )

    if has_teaching_keyword:
        # Check content for English - MUST find an EXPLICIT English-SUBJECT signal.
        # NOTE: a bare "english" / "英文" in the description is NOT enough — almost
        # every HK teaching post asks for "good command of English", which used to
        # cause generic posts (e.g. 支援教師/TA) to be mis-classified as English.
        if content and len(content) > 100:
            english_subject_signals = [
                '英文科', '英語科', '英文教師', '英文老師', '英語教師', '英語老師',
                '教英文', '任教英文', '教授英文', '英文課', '英文班',
                'english teacher', 'teach english', 'teaching of english',
                'english panel', 'english subject', 'english language teacher',
                'subject teacher (english)', 'subject: english', 'panel (english)',
            ]
            content_has_english = any(kw in content_lower for kw in english_subject_signals)
            if content_has_english:
                return True, 'content_has_english'
            else:
                return False, 'content_no_english'
        else:
            return False, 'content_failed_cannot_confirm_english'

    return False, 'not_english_role'


def strip_html_tags(text):
    """Remove all HTML tags from text"""
    if not text:
        return ""
    # Use regex to remove HTML tags
    clean = re.sub(r'<[^>]+>', '', text)
    return clean.strip()


def fetch_job_details(url):
    """Fetch and parse job detail page"""
    html = fetch_page(url)
    if not html:
        return {'content': '', 'salary': 'Not specified'}
    
    soup = BeautifulSoup(html, 'html.parser')
    
    # Extract content - try multiple selectors
    content = ""
    
    # Try job description container
    content_elem = soup.find('div', class_=re.compile('job-detail|jobDescription|job-desc', re.I))
    if content_elem:
        content = content_elem.get_text(separator=' ', strip=True)
    
    # Try main content area
    if not content:
        content_elem = soup.find('main') or soup.find('article') or soup.find('div', class_=re.compile('content|main', re.I))
        if content_elem:
            content = content_elem.get_text(separator=' ', strip=True)
    
    # Fallback: get all text from body
    if not content:
        body = soup.find('body')
        if body:
            content = body.get_text(separator=' ', strip=True)
    
    # Extract salary - look for salary section
    salary = "Not specified"
    
    # Try to find salary in specific elements
    salary_elem = soup.find(string=re.compile(r'(薪金|月薪|Salary)', re.I))
    if salary_elem:
        # Get parent element text
        parent = salary_elem.parent
        if parent:
            salary_text = parent.get_text(strip=True)
            # Extract text after the label
            salary_match = re.search(r'(薪金|月薪|Salary)[：:\s]*([^\n<]+)', salary_text, re.I)
            if salary_match:
                salary = strip_html_tags(salary_match.group(2)).strip()
    
    # Fallback: regex on full HTML
    if salary == "Not specified":
        salary_match = re.search(r'(薪金|月薪|Salary)[：:\s]*([^\n<]+)', html, re.I)
        if salary_match:
            salary = strip_html_tags(salary_match.group(2)).strip()[:50]
    
    return {'content': content, 'salary': salary}


# Well-known DSS & Private primary schools whose names contain religious terms
# (e.g. 聖 / 拔萃 / 救恩) and would otherwise be misclassified as 津貼小學.
KNOWN_DSS_SCHOOLS = [
    '聖保羅書院小學', "ST. PAUL'S COLLEGE PRIMARY",
    '聖保羅男女中學附屬小學', "ST. PAUL'S CO-EDUCATIONAL COLLEGE PRIMARY",
    '拔萃男書院附屬小學', "DIOCESAN BOYS' SCHOOL PRIMARY",
    '英華小學', 'YING WA PRIMARY',
    '保良局陳守仁小學', 'CAMOES TAN SIU LIN',
    '保良局林文燦英文小學', 'LAM MAN CHAN ENGLISH',
    '港大同學會小學', 'HKUGA PRIMARY',
    '優才書院', '優才(楊殷有娣)書院', 'G.T. COLLEGE',
    '福建中學附屬學校', 'FUKIEN SECONDARY SCHOOL AFFILIATED',
    '王錦輝中小學', 'WONG KAM FAI',
    '培基小學', 'STEWARDS POOI KEI',
    '播道書院', 'EVANGEL COLLEGE',
    '培僑書院', 'PUI KIU COLLEGE',
    '嶺南大學香港同學會小學', 'LINGNAN UNIVERSITY ALUMNI',
    '和富慈善基金李宗德小學', 'W F JOSEPH LEE',
    '聖瑪加利男女英文中小學', "ST. MARGARET'S CO",
    '真道書院', 'LOGOS ACADEMY',
    '保良局陸慶濤小學', 'LUK HING TOO',
    '播道會恩福', '基督教香港信義會宏信書院',
]

KNOWN_PRIVATE_SCHOOLS = [
    '拔萃女小學', "DIOCESAN GIRLS' JUNIOR",
    '拔萃小學', 'DIOCESAN PREPARATORY',
    '聖方濟各英文小學', "ST. FRANCIS OF ASSISI'S ENGLISH",
    '聖若瑟英文小學', "ST. JOSEPH'S ANGLO-CHINESE PRIMARY",
    '救恩學校', 'KAU YAN SCHOOL',
    '高主教書院小學部', 'RAIMONDI COLLEGE PRIMARY',
    '聖類斯中學(小學部)', 'ST. LOUIS SCHOOL (PRIMARY',
    '九龍真光中學(小學部)', 'KOWLOON TRUE LIGHT',
    '香港真光中學小學部', 'TRUE LIGHT MIDDLE SCHOOL ( PRIMARY',
    '聖嘉勒小學', "ST. CLARE'S PRIMARY",
    '九龍靈光小學', 'EMMANUEL PRIMARY',
    '德望小學', 'GOOD HOPE PRIMARY',
    '民生書院小學', 'MUNSANG COLLEGE PRIMARY',
    '九龍塘宣道小學', 'ALLIANCE PRIMARY SCHOOL, KOWLOON TONG',
    '培正小學', 'PUI CHING PRIMARY',
    '香港培道小學', 'POO TOI PRIMARY',
]


def search_school_info(school_name):
    """Determine school type and district from school name (with cache + lookup + Tavily)."""
    return infer_school_info_from_name(school_name)


# Global cache for district lookups (loaded once)
_district_cache = None

def get_district_cache():
    """Get or load the district cache"""
    global _district_cache
    if _district_cache is None:
        _district_cache = load_district_cache()
    return _district_cache


def lookup_district_from_name(school_name):
    """Deterministic district lookup: exact school overrides first, then place/school dictionary."""
    name_upper = (school_name or '').upper()
    for keyword, dist in EXACT_SCHOOL_DISTRICT_OVERRIDES.items():
        if keyword.upper() in name_upper:
            return dist
    for keyword, dist in SCHOOL_DISTRICT_LOOKUP.items():
        if keyword.upper() in name_upper:
            return dist
    return None


def infer_school_info_from_name(school_name):
    """
    Determine school type and district from school name.
    District priority: exact overrides -> cache -> local dictionary -> Tavily web search.
    School type priority: 官立 -> 直資 -> 私立/國際 -> 津貼 (default).
    Returns dict with type_chinese and district.
    """
    name = (school_name or '').upper()
    name_lower = (school_name or '').lower()

    cache = get_district_cache()

    # 1. Exact school overrides take precedence even over stale cache entries
    override_dist = None
    for keyword, dist in EXACT_SCHOOL_DISTRICT_OVERRIDES.items():
        if keyword.upper() in name:
            override_dist = dist
            break

    if override_dist:
        district = override_dist
        print(f"      📖 學校對照表: {district}")
    elif school_name in cache:
        district = cache[school_name]
        print(f"      📍 地區緩存: {district}")
    else:
        # 2. Local deterministic dictionary (place names & known schools)
        dict_dist = lookup_district_from_name(school_name)
        if dict_dist:
            district = dict_dist
            cache[school_name] = district
            save_district_cache(cache)
            print(f"      📖 字典查找: {district}")
        else:
            # 3. Tavily web search fallback (only when local lookup has no match)
            web_district = search_web_for_district(school_name)
            if web_district:
                district = web_district
                cache[school_name] = district
                save_district_cache(cache)
                print(f"      🔍 網上搜尋地區: {district}")
            else:
                district = '未知地區'

    # School type classification (specific types checked BEFORE generic religious/aided)
    if '官立' in name or 'GOVERNMENT PRIMARY' in name:
        school_type = '官立小學'
    elif '直資' in name or 'dss' in name_lower or any(k.upper() in name for k in KNOWN_DSS_SCHOOLS):
        school_type = '直資小學'
    elif (
        '私立' in name or 'private' in name_lower or '國際' in name
        or 'international' in name_lower
        or any(k.upper() in name for k in KNOWN_PRIVATE_SCHOOLS)
    ):
        school_type = '私立小學'
    else:
        school_type = '津貼小學'

    return {'type_chinese': school_type, 'district': district}


def load_sent_jobs_list():
    """Load ordered, deduplicated list of already sent job URLs."""
    try:
        if os.path.exists(SENT_JOBS_FILE):
            with open(SENT_JOBS_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    return list(dict.fromkeys(data))
    except Exception as e:
        print(f"   讀取已發送職位記錄錯誤: {e}")
    return []


def load_sent_jobs():
    """Load set of already sent job URLs."""
    return set(load_sent_jobs_list())


def save_sent_jobs(sent_urls):
    """Save ordered, deduplicated, size-capped list of sent job URLs (stable git diffs)."""
    try:
        if isinstance(sent_urls, list):
            ordered = list(dict.fromkeys(sent_urls))
        else:
            ordered = sorted(set(sent_urls))
        if len(ordered) > MAX_SENT_JOBS:
            ordered = ordered[-MAX_SENT_JOBS:]
        with open(SENT_JOBS_FILE, 'w', encoding='utf-8') as f:
            json.dump(ordered, f, ensure_ascii=False, indent=2)
            f.write('\n')
    except Exception as e:
        print(f"   保存已發送職位記錄錯誤: {e}")


def filter_jobs_by_date(jobs, hours=24):
    """Filter jobs posted within the last N hours (HKT)."""
    cutoff = hkt_now() - timedelta(hours=hours)
    return [job for job in jobs if job.get('posted_date') and job['posted_date'] >= cutoff]


def rank_jobs(jobs):
    """
    Rank jobs and return top 3, preferring variety (one job per school when possible).
    """
    for job in jobs:
        score = 0
        reasons = []
        
        if job.get('is_primary'):
            score += 5
            reasons.append("✓ Primary")
        
        if job.get('is_english'):
            score += 5
            reasons.append("✓ English")
        
        if job.get('is_primary') and job.get('is_english'):
            score += 3
            reasons.append("✓ Primary English")
        
        # Bonus for having English explicitly in title
        title = job.get('title', '').lower()
        if any(kw in title for kw in ['english', '英文科', '英文教師', '英文老師']):
            score += 2
            reasons.append("✓ Title has English")
        
        job['score'] = score
        job['match_reasons'] = reasons
    
    # Sort by score, breaking ties deterministically by newest posted_date
    jobs.sort(key=lambda x: (x['score'], x.get('posted_date') or datetime.min), reverse=True)
    
    # Prefer variety: take best job from each school first
    selected = []
    schools_seen = set()
    
    for job in jobs:
        school = job.get('school', '')
        if school not in schools_seen:
            selected.append(job)
            schools_seen.add(school)
            if len(selected) >= 3:
                break
    
    # If we don't have 3 jobs from different schools, fill with remaining best jobs
    if len(selected) < 3:
        for job in jobs:
            if job not in selected:
                selected.append(job)
                if len(selected) >= 3:
                    break
    
    return selected


def escape_html(text):
    """Escape HTML special characters"""
    if not text:
        return ""
    return (text
            .replace('&', '&amp;')
            .replace('<', '&lt;')
            .replace('>', '&gt;')
            .replace('"', '&quot;'))


def format_chinese_date(date_obj):
    """Format date as 2026年4月23日"""
    if not date_obj:
        return "未知日期"
    return f"{date_obj.year}年{date_obj.month}月{date_obj.day}日"


def format_message(jobs, search_hours=24):
    """Format Telegram message in Traditional Chinese"""
    today = hkt_now().strftime("%Y年%m月%d日")
    msg = f"<b>📚 小學英文科教師職位</b>\n<i>更新日期：{today}</i>\n"
    
    if search_hours is None:
        msg += "<i>搜尋範圍：所有可用職位</i>\n\n"
    elif search_hours > 24:
        days = search_hours // 24
        msg += f"<i>搜尋範圍：過去{days}天</i>\n\n"
    else:
        msg += "\n"
    
    if not jobs:
        msg += "<i>暫無符合條件的小學英文科教師職位</i>\n\n"
        msg += "<i>來源：明報 JUMP</i>"
        return msg
    
    for i, job in enumerate(jobs, 1):
        info = job.get('school_info', {})
        title = escape_html(job['title'][:50])
        school = escape_html(job['school'])
        school_type = escape_html(info.get('type_chinese', '小學'))
        district = escape_html(info.get('district', '未知地區'))
        posted_date = format_chinese_date(job.get('posted_date'))
        
        # Add special school note
        special_note = ""
        if job.get('is_special_school'):
            special_note = " 🏷 特殊學校"

        # Mark top-up jobs that were sent in a previous run
        repeat_note = " 🔁 已發過" if job.get('already_sent') else ""

        msg += f"<b>#{i} {title}</b>{repeat_note}\n"
        msg += f"🏫 {school}{special_note}\n"
        msg += f"🏛 {school_type}\n"
        msg += f"📍 {district}\n"
        msg += f"📅 {posted_date}\n"
        msg += f"🔗 <a href='{job['url']}'>查看職位</a>\n\n"
    
    msg += "<i>來源：明報 JUMP</i>"
    return msg


# Cache of fetched job-detail pages keyed by URL (avoids re-fetching across passes)
_detail_cache = {}


def prefetch_details(jobs):
    """Fetch job-detail pages (once each) and attach content/salary to jobs.

    Sequential with a short pause when FETCH_WORKERS == 1 (mingpao rate-limits
    concurrent requests over the VPN); parallel otherwise.
    """
    to_fetch = [j for j in jobs if j['url'] not in _detail_cache]
    print(f"\n🌐 抓取 {len(to_fetch)} 個職位詳情 ({FETCH_WORKERS} worker(s))...")
    empty = {'content': '', 'salary': 'Not specified'}
    if FETCH_WORKERS <= 1:
        for j in to_fetch:
            try:
                _detail_cache[j['url']] = fetch_job_details(j['url'])
            except SourceBlockedError as e:
                print(f"   ⛔ 詳情頁被攔截，停止繼續抓取: {e}")
                break
            except Exception as e:
                print(f"   抓取失敗 {j['url']}: {e}")
                _detail_cache[j['url']] = empty
            time.sleep(DETAIL_SLEEP)
    elif to_fetch:
        with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as ex:
            future_map = {ex.submit(fetch_job_details, j['url']): j['url'] for j in to_fetch}
            for fut in as_completed(future_map):
                url = future_map[fut]
                try:
                    _detail_cache[url] = fut.result()
                except SourceBlockedError as e:
                    print(f"   ⛔ 詳情頁被攔截: {e}")
                    _detail_cache[url] = empty
                except Exception as e:
                    print(f"   抓取失敗 {url}: {e}")
                    _detail_cache[url] = empty
    failed = 0
    for j in jobs:
        d = _detail_cache.get(j['url'], empty)
        j['content'] = d['content']
        j['salary'] = d['salary']
        if j['url'] in {t['url'] for t in to_fetch} and not d['content']:
            failed += 1
    print(f"   詳情抓取失敗: {failed}/{len(to_fetch)}")


def title_prescreen(job):
    """Reject jobs whose TITLE (or school name) alone already rules them out,
    so we don't waste rate-limited detail fetches on them. Returns a reason
    string, or None if the job needs its detail page to decide."""
    title = job['title']
    school = job.get('school', '')

    is_support, kw = is_support_role(title)
    if is_support:
        return f'助理/支援職位 ({kw})'
    is_sub, sub = is_substitute_role(title)
    if is_sub:
        return f'代課職位 ({sub})'
    if is_secondary_school(title) and not is_primary_school(title):
        return '非小學 (標題屬中學/DSE)'
    name_text = f"{title} {school}"
    if is_secondary_school(name_text) and not is_primary_school(name_text):
        return '非小學'
    if school and school != 'Unknown' and is_social_service_org(school):
        return '非香港正規學校/機構'
    ok, reason = is_english_subject(title, '')
    if not ok and reason in (
        'title_is_net_teacher',
        'title_has_other_subject',
        'moi_not_english_subject',
        'non_subject_english_activity',
        'not_english_role',
    ):
        return f'非英文科 ({reason})'
    return None


def classify_jobs(jobs, sent_jobs):
    """Run each (already detail-fetched) job through the full filter pipeline ONCE.

    Returns (verified, debug_results). Network is only hit here for the district
    lookup of ACCEPTED jobs (search_school_info), so this pass is fast.
    """
    verified = []
    debug_results = []

    def reject(job_title, school, reason):
        debug_results.append({'title': job_title, 'school': school[:30],
                              'status': 'REJECTED', 'reason': reason})

    for job in jobs:
        job_title = job['title'][:50]
        content = job.get('content', '') or ''
        # Tag (don't skip) already-sent jobs, so they can be used to top up to
        # MIN_JOBS when there aren't enough brand-new ones.
        job['already_sent'] = job['url'] in sent_jobs

        # Teaching role?
        is_teaching, teaching_reason = is_teaching_role(job['title'], content)
        if not is_teaching:
            reject(job_title, job['school'], f'非教學職位 ({teaching_reason})')
            continue

        # Reject teaching-assistant / support (non-degree) roles — user wants APSM only.
        is_support, support_kw = is_support_role(job['title'])
        if is_support:
            reject(job_title, job['school'], f'助理/支援職位 ({support_kw})')
            continue

        # Reject substitute / temporary teacher roles
        is_sub, _sub_match = is_substitute_role(job['title'])
        if is_sub:
            reject(job_title, job['school'], f'代課職位 ({_sub_match})')
            continue

        # Primary school? (title is the strongest signal for APSM posts)
        if not is_confirmed_primary_school(job['school'], content, job['title']):
            reject(job_title, job['school'], '非小學')
            continue

        # Must be an actual school, not a social-service org
        if is_social_service_org(job['school']):
            reject(job_title, job['school'], '社會服務機構')
            continue

        job['is_special_school'] = is_special_school(job['school'])

        # English subject?
        is_english, english_reason = is_english_subject(job['title'], content)
        job['is_primary'] = True
        job['is_english'] = is_english

        if is_english:
            job['school_info'] = search_school_info(job['school'])
            verified.append(job)
            tag = ' (已發過)' if job['already_sent'] else ''
            debug_results.append({'title': job_title, 'school': job['school'][:30],
                                  'status': 'ACCEPTED', 'reason': english_reason + tag})
            print(f"   ✓✓✓ {job_title}{tag}  ({english_reason})")
        else:
            reject(job_title, job['school'], f'非英文科 ({english_reason})')

    return verified, debug_results


def fetch_listing_pages():
    """Fetch all listing pages (sequentially with a short pause) and return raw HTML list."""
    htmls = []
    for page in range(1, NUM_PAGES + 1):
        print(f"📄 第 {page} 頁...")
        html = fetch_page(SEARCH_URL, {'JobAreaID[]': '10-0', 'Page': page})
        htmls.append(html)
        time.sleep(PAGE_SLEEP)
    return htmls


def main():
    print("="*60)
    print("明報 JUMP 小學英文科教師職位搜尋")
    print(f"開始時間 (HKT): {hkt_now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("="*60)

    # Daily guard: any number of redundant triggers (GitHub schedule, an external
    # cron hitting the API, etc.) result in at most ONE Telegram message per HKT
    # day. Pass FORCE_SEND=true (manual "force" dispatch) to bypass for testing.
    force = os.environ.get('FORCE_SEND', '').strip().lower() == 'true'
    dry_run = os.environ.get('DRY_RUN', '').strip().lower() == 'true'
    if not force and not dry_run and already_sent_today():
        print(f"⏭ 今日 ({hkt_today()}) 已經發送過，跳過。(force=true 可強制重發)")
        return

    # 1. Fetch listing pages and pre-filter candidates (fail fast on 403/Cloudflare)
    try:
        pages = fetch_listing_pages()
    except SourceBlockedError as e:
        print(f"⛔ 源網站阻擋請求（快速終止，不重複重試 12 頁）: {e}")
        handle_source_outage(str(e), dry_run=dry_run)
        sys.exit(1)

    ok_pages = sum(1 for h in pages if h)
    if ok_pages == 0:
        reason = "所有列表頁面均無法連線 (jump.mingpao.com)"
        print(f"⚠️ {reason} — 不標記今日已發送，以非零狀態碼退出以便追蹤。")
        handle_source_outage(reason, dry_run=dry_run)
        sys.exit(1)

    all_jobs = []
    for html in pages:
        if not html:
            continue
        for job in parse_job_listings(html):
            text = f"{job['title']} {job['school']}"
            matches, _ = matches_keywords(text)
            title_lower = job['title'].lower()
            title_has_english_hint = any(
                kw in title_lower for kw in
                ['english', '英文', '英文科', '英文教師', '英文老師', 'english teacher']
            )
            if matches or is_primary_school(text) or title_has_english_hint:
                all_jobs.append(job)

    # Deduplicate candidates by URL (so each detail page is fetched at most once)
    seen_urls = set()
    unique_jobs = []
    for job in all_jobs:
        if job['url'] in seen_urls:
            continue
        seen_urls.add(job['url'])
        unique_jobs.append(job)
    print(f"\n📊 初步匹配: {len(all_jobs)} 個 (去重後 {len(unique_jobs)} 個獨立職位)")

    sent_jobs_list = load_sent_jobs_list()
    sent_jobs = set(sent_jobs_list)
    print(f"   已發送職位記錄: {len(sent_jobs_list)} 個")

    # 2. Title pre-screen (no network), then fetch detail pages only for jobs
    #    that still need their content to decide, then classify ONCE.
    prescreened = {}
    for job in unique_jobs:
        reason = title_prescreen(job)
        if reason:
            prescreened[job['url']] = reason
    need_detail = [j for j in unique_jobs if j['url'] not in prescreened]
    print(f"   標題預篩剔除 {len(prescreened)} 個，需要抓詳情 {len(need_detail)} 個")
    prefetch_details(need_detail)
    for job in unique_jobs:
        job.setdefault('content', '')
        job.setdefault('salary', 'Not specified')
    print(f"\n{'='*60}\n🔎 驗證職位...\n{'='*60}")
    verified_all, debug_results = classify_jobs(unique_jobs, sent_jobs)

    # Debug: show every English-related title and why it was accepted/rejected,
    # so "暫無符合條件" can be told apart from a scraping problem.
    print("\n--- 含『英文/English』職位處理結果 ---")
    for r in debug_results:
        if '英文' in r['title'] or 'english' in r['title'].lower():
            print(f"   [{r['status']}] {r['title'][:45]} | {r['school'][:20]} | {r['reason']}")

    accepted = sum(1 for r in debug_results if r['status'] == 'ACCEPTED')
    rejected = sum(1 for r in debug_results if r['status'] == 'REJECTED')
    new_verified = [j for j in verified_all if not j.get('already_sent')]
    sent_verified = [j for j in verified_all if j.get('already_sent')]
    print(f"\n📊 驗證結果: 共 {len(debug_results)} | ✓ {accepted} | ✗ {rejected}")
    print(f"   符合條件: {len(verified_all)} 個 (未發送 {len(new_verified)} / 已發過 {len(sent_verified)})")

    # 3. Pick NEW jobs first, widening the date window (14d, 30d) and finally
    #    falling back to all new verified jobs (incl. undated).
    selected = []
    search_hours = None
    now_hkt = hkt_now()
    for hours in SEARCH_WINDOWS:
        cutoff = now_hkt - timedelta(hours=hours)
        in_window = [j for j in new_verified if j.get('posted_date') and j['posted_date'] >= cutoff]
        print(f"📅 {hours}小時窗口: {len(in_window)} 個新職位")
        if len(in_window) >= MIN_JOBS:
            selected = in_window
            search_hours = hours
            print(f"✓ 達標 (≥{MIN_JOBS})，停止擴展")
            break
    if len(selected) < MIN_JOBS:
        selected = new_verified
        search_hours = None
        print(f"⚠ 新職位不足 {MIN_JOBS} 個，改用全部 {len(selected)} 個新職位")

    selected = deduplicate_jobs(selected)
    top_jobs = rank_jobs(selected)  # up to MIN_JOBS new jobs, school-diverse

    # 4. Top up to MIN_JOBS with the most recent already-sent (but still valid)
    #    jobs, clearly tagged so the user knows they are repeats.
    if len(top_jobs) < MIN_JOBS:
        need = MIN_JOBS - len(top_jobs)
        chosen_urls = {j['url'] for j in top_jobs}
        pool = deduplicate_jobs([j for j in sent_verified if j['url'] not in chosen_urls])
        pool.sort(key=lambda x: x.get('posted_date') or datetime.min, reverse=True)
        topups = pool[:need]
        if topups:
            search_hours = None  # mixed freshness once we include repeats
            for j in topups:
                j['already_sent'] = True
            top_jobs += topups
            print(f"🔁 用 {len(topups)} 個『已發過』職位補足至 {len(top_jobs)} 個")

    print(f"\n📤 發送 {len(top_jobs)} 個職位...")
    message = format_message(top_jobs, search_hours)
    if dry_run:
        print("🧪 DRY_RUN：唔發送、唔記錄。訊息預覽：\n" + message)
        return
    result = send_telegram_message(message)

    if result and result.get('ok'):
        print("✅ 發送成功!")
        # Only record genuinely new jobs as sent (top-ups are already recorded).
        for job in top_jobs:
            if not job.get('already_sent') and job['url'] not in sent_jobs:
                sent_jobs.add(job['url'])
                sent_jobs_list.append(job['url'])
        save_sent_jobs(sent_jobs_list)
        mark_sent_today()  # block other redundant scheduled runs today
        print(f"   已保存新職位到記錄 (總計 {len(sent_jobs_list)} 個)")
    else:
        print(f"❌ 發送失敗: {result}")
        sys.exit(1)

    print(f"\n完成時間 (HKT): {hkt_now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("="*60)


if __name__ == "__main__":
    main()
