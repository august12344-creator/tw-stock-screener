import os
import re
import glob
import json
import math
import time
import pickle
import shutil
import hashlib
import platform
import tempfile
import threading
import traceback
import datetime
import concurrent.futures
from decimal import (
    Decimal,
    ROUND_FLOOR,
    ROUND_CEILING,
    ROUND_HALF_UP,
)
import urllib3
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import numpy as np
import pandas as pd
import yfinance as yf
import streamlit as st

urllib3.disable_warnings(
    urllib3.exceptions.InsecureRequestWarning
)

# ==========================================================
# 0. 試用版控管、安全隔離與抓蟲設定（正式自用時將 TRIAL_MODE 改為 False 即可）
# ==========================================================
APP_VERSION = "v7.0-Pro-Trial"
TRIAL_MODE = True
TRIAL_PASSCODE = "VIP888"  # 設為 "" 則免密碼直接進入；亦支援 Secrets 設定 TRIAL_PASSCODE
TRIAL_EXPIRE_DATE = datetime.date(2026, 12, 31)  # 試用截止日期（台灣時間）
TRIAL_ENABLE_FUGLE_API = False  # 試用期間預設關閉富果 API，避免外部測試耗盡額度
TRIAL_DEFAULT_CASH = 500000  # 試用者預設模擬本金

# ==========================================================
# 0.5 執行緒安全 HTTP 連線池（證交所專用關閉憑證驗證；富果保留標準 TLS 驗證）
# ==========================================================
_THREAD_LOCAL = threading.local()


def get_twse_session() -> requests.Session:
    """為每個執行緒建立獨立且具備重試與連線池管理的證交所/期交所/櫃買 Session"""
    sess = getattr(_THREAD_LOCAL, "twse_session", None)
    if sess is None:
        sess = requests.Session()
        sess.verify = False
        retry_cfg = Retry(
            total=2,
            backoff_factor=0.25,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "POST"],
        )
        adapter = HTTPAdapter(
            pool_connections=16,
            pool_maxsize=16,
            max_retries=retry_cfg,
        )
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        _THREAD_LOCAL.twse_session = sess
    return sess


def get_fugle_session() -> requests.Session:
    """為每個執行緒建立富果 Fugle API 專用 Keep-Alive 連線池（標準 TLS 驗證）"""
    sess = getattr(_THREAD_LOCAL, "fugle_session", None)
    if sess is None:
        sess = requests.Session()
        sess.verify = True
        retry_cfg = Retry(
            total=2,
            backoff_factor=0.25,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
        )
        adapter = HTTPAdapter(
            pool_connections=8,
            pool_maxsize=8,
            max_retries=retry_cfg,
        )
        sess.mount("https://", adapter)
        _THREAD_LOCAL.fugle_session = sess
    return sess


# ==========================================================
# 1. 網頁基本設定與策略常數（國泰證券 2.8 折精準費率）
# ==========================================================
page_title_txt = (
    "台股量化波段交易終端 v7.0 Pro [試用抓蟲版]"
    if TRIAL_MODE
    else "台股量化波段交易終端 v7.0 Pro"
)
st.set_page_config(
    page_title=page_title_txt,
    page_icon="🧪" if TRIAL_MODE else "📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

TW_TZ = datetime.timezone(datetime.timedelta(hours=8))

CONFIG = {
    "etf_ticker": "0050.TW",
    "fee_rate": 0.001425 * 0.28,   # 國泰電子下單 2.8 折
    "min_fee": 1,                  # 最低手續費 1 元
    "stock_tax_rate": 0.003,       # 一般個股證交稅 0.3%
    "etf_tax_rate": 0.001,         # ETF 證交稅 0.1%
    "risk_per_trade_pct": 0.0125,  # 單筆最大風險 1R = 1.25%
    "max_pos_pct": 0.33,           # 單檔資金上限 33%
    "min_avg_vol_shares": 800000,  # 20日均量 >= 800張
    "max_bias_10ma": 0.06,         # 10MA 乖離 <= 6%
    "max_bias_60ma": 0.25,         # 60MA 乖離 <= 25%
    "min_stop_pct": 0.035,         # 停損距下限 3.5%
    "max_stop_pct": 0.08,          # 停損距上限 8.0%
    "tax_fee_buffer": 0.0038,      # 雙邊稅費緩衝 0.38%
    "etf_target_alloc_pct": 0.80,  # 0050 標準配置 80%
    "etf_max_stop_pct": 0.05,      # 0050 停損降載門檻 5%
    "breakeven_buffer": 1.005,     # +0.5% 含稅保本線
}

STOCK_UNIVERSE = {
    # ================= 原有 100 檔 =================
    "2330.TW": ("台積電", "半導體晶圓"),
    "2303.TW": ("聯電", "半導體晶圓"),
    "2344.TW": ("華邦電", "記憶體"),
    "2408.TW": ("南亞科", "記憶體"),
    "3260.TWO": ("威剛", "記憶體"),
    "2337.TW": ("旺宏", "記憶體"),
    "4967.TW": ("十銓", "記憶體"),
    "3711.TW": ("日月光投控", "封測"),
    "2449.TW": ("京元電子", "封測"),
    "2441.TW": ("超豐", "封測"),
    "6239.TW": ("力成", "封測"),
    "8150.TW": ("南茂", "封測"),
    "3583.TW": ("辛耘", "半導體設備"),
    "2464.TW": ("盟立", "半導體設備"),
    "3131.TWO": ("弘塑", "半導體設備"),
    "6187.TWO": ("萬潤", "半導體設備"),
    "3413.TW": ("京鼎", "半導體設備"),
    "3680.TWO": ("家登", "半導體設備"),
    "3363.TWO": ("上詮", "矽光子CPO"),
    "3450.TW": ("聯鈞", "矽光子CPO"),
    "4979.TWO": ("華星光", "矽光子CPO"),
    "6442.TW": ("光聖", "矽光子CPO"),
    "2454.TW": ("聯發科", "IC設計"),
    "3034.TW": ("聯詠", "IC設計"),
    "2379.TW": ("瑞昱", "IC設計"),
    "3443.TW": ("創意", "IC設計"),
    "3661.TW": ("世芯-KY", "IC設計"),
    "8299.TWO": ("群聯", "IC設計"),
    "2388.TW": ("威盛", "IC設計"),
    "4966.TWO": ("譜瑞-KY", "IC設計"),
    "5269.TW": ("祥碩", "IC設計"),
    "6415.TW": ("矽力*-KY", "IC設計"),
    "2317.TW": ("鴻海", "AI伺服器ODM"),
    "2382.TW": ("廣達", "AI伺服器ODM"),
    "3231.TW": ("緯創", "AI伺服器ODM"),
    "6669.TW": ("緯穎", "AI伺服器ODM"),
    "2356.TW": ("英業達", "AI伺服器ODM"),
    "2376.TW": ("技嘉", "AI伺服器ODM"),
    "2357.TW": ("華碩", "PC品牌"),
    "2324.TW": ("仁寶", "PC品牌"),
    "3017.TW": ("奇鋐", "散熱"),
    "3324.TWO": ("雙鴻", "散熱"),
    "2421.TW": ("建準", "散熱"),
    "3653.TW": ("健策", "散熱"),
    "3483.TWO": ("力致", "散熱"),
    "6230.TW": ("尼得科超眾", "散熱"),
    "2308.TW": ("台達電", "電源管理"),
    "2301.TW": ("光寶科", "電源管理"),
    "3037.TW": ("欣興", "ABF載板"),
    "8046.TW": ("南電", "ABF載板"),
    "3189.TW": ("景碩", "ABF載板"),
    "2383.TW": ("台光電", "銅箔基板CCL"),
    "6274.TWO": ("台燿", "銅箔基板CCL"),
    "2368.TW": ("金像電", "PCB硬板"),
    "3044.TW": ("健鼎", "PCB硬板"),
    "2313.TW": ("華通", "PCB硬板"),
    "4958.TW": ("臻鼎-KY", "PCB硬板"),
    "8358.TWO": ("金居", "玻纖銅箔"),
    "1815.TWO": ("富喬", "玻纖銅箔"),
    "1802.TW": ("台玻", "玻纖銅箔"),
    "3533.TW": ("嘉澤", "電子零組件"),
    "3023.TW": ("信邦", "電子零組件"),
    "2327.TW": ("國巨", "電子零組件"),
    "3665.TW": ("貿聯-KY", "電子零組件"),
    "3008.TW": ("大立光", "光學鏡頭"),
    "3406.TW": ("玉晶光", "光學鏡頭"),
    "2484.TW": ("希華", "石英元件"),
    "2409.TW": ("友達", "面板光電"),
    "3481.TW": ("群創", "面板光電"),
    "8069.TWO": ("元太", "面板光電"),
    "1519.TW": ("華城", "重電能源"),
    "1513.TW": ("中興電", "重電能源"),
    "1503.TW": ("士電", "重電能源"),
    "1514.TW": ("亞力", "重電能源"),
    "1609.TW": ("大亞", "電線電纜"),
    "2049.TW": ("上銀", "機器人自動化"),
    "2359.TW": ("所羅門", "機器人自動化"),
    "4576.TW": ("大銀微系統", "機器人自動化"),
    "6215.TW": ("和椿", "機器人自動化"),
    "2634.TW": ("漢翔", "航太軍工"),
    "8033.TW": ("雷虎", "航太軍工"),
    "3004.TW": ("豐達科", "航太軍工"),
    "2345.TW": ("智邦", "網通"),
    "5388.TW": ("中磊", "網通"),
    "6285.TW": ("啟碁", "網通"),
    "3596.TW": ("智易", "網通"),
    "4906.TW": ("正文", "網通"),
    "3029.TW": ("零壹", "資訊軟體"),
    "6214.TW": ("精誠", "資訊軟體"),
    "2453.TW": ("凌群", "資訊軟體"),
    "2603.TW": ("長榮", "航運"),
    "2609.TW": ("陽明", "航運"),
    "2618.TW": ("長榮航", "航運"),
    "2615.TW": ("萬海", "航運"),
    "2610.TW": ("華航", "航運"),
    "2881.TW": ("富邦金", "金控"),
    "2882.TW": ("國泰金", "金控"),
    "2891.TW": ("中信金", "金控"),
    "2886.TW": ("兆豐金", "金控"),
    "2884.TW": ("玉山金", "金控"),

    # ================= 新增 100 檔 =================
    "5347.TWO": ("世界", "半導體晶圓"),
    "6770.TW": ("力積電", "半導體晶圓"),
    "6488.TWO": ("環球晶", "矽晶圓"),
    "5483.TWO": ("中美晶", "矽晶圓"),
    "3532.TW": ("台勝科", "矽晶圓"),
    "6182.TWO": ("合晶", "矽晶圓"),
    "8088.TWO": ("品安", "記憶體"),
    "8271.TW": ("宇瞻", "記憶體"),
    "3006.TW": ("晶豪科", "記憶體"),
    "6147.TWO": ("頎邦", "封測"),
    "3374.TWO": ("精材", "封測"),
    "6515.TW": ("穎崴", "封測"),
    "6640.TWO": ("均華", "半導體設備"),
    "5443.TWO": ("均豪", "半導體設備"),
    "3402.TWO": ("漢科", "半導體設備"),
    "2404.TW": ("漢唐", "半導體設備"),
    "6196.TW": ("帆宣", "半導體設備"),
    "2467.TW": ("志聖", "半導體設備"),
    "1717.TW": ("長興", "特用化學"),
    "4755.TW": ("三福化", "特用化學"),
    "1722.TW": ("台肥", "特用化學"),
    "4763.TW": ("材料-KY", "特用化學"),
    "3081.TWO": ("聯亞", "矽光子CPO"),
    "3163.TWO": ("波若威", "矽光子CPO"),
    "4908.TWO": ("前鼎", "矽光子CPO"),
    "6451.TW": ("訊芯-KY", "矽光子CPO"),
    "3234.TWO": ("光環", "矽光子CPO"),
    "2455.TW": ("全新", "PA功率放大器"),
    "3105.TWO": ("穩懋", "PA功率放大器"),
    "8086.TWO": ("宏捷科", "PA功率放大器"),
    "3529.TWO": ("力旺", "IP矽智財"),
    "6643.TWO": ("M31", "IP矽智財"),
    "6531.TW": ("愛普*", "IP矽智財"),
    "3035.TW": ("智原", "IP矽智財"),
    "6533.TW": ("晶心科", "IP矽智財"),
    "2458.TW": ("義隆", "IC設計"),
    "3545.TW": ("敦泰", "IC設計"),
    "8016.TW": ("矽創", "IC設計"),
    "4919.TW": ("新唐", "IC設計"),
    "3227.TWO": ("原相", "IC設計"),
    "6104.TWO": ("創惟", "IC設計"),
    "5274.TWO": ("信驊", "IC設計"),
    "4938.TW": ("和碩", "AI伺服器ODM"),
    "2352.TW": ("佳世達", "PC品牌"),
    "2353.TW": ("宏碁", "PC品牌"),
    "2377.TW": ("微星", "PC品牌"),
    "2395.TW": ("研華", "工業電腦IPC"),
    "6414.TW": ("樺漢", "工業電腦IPC"),
    "6166.TW": ("凌華", "工業電腦IPC"),
    "8050.TWO": ("廣積", "工業電腦IPC"),
    "3022.TW": ("威強電", "工業電腦IPC"),
    "5284.TW": ("jpp-KY", "AI機構件"),
    "8996.TW": ("高力", "散熱"),
    "3013.TW": ("晟銘電", "伺服器機殼"),
    "8210.TW": ("勤誠", "伺服器機殼"),
    "6117.TW": ("迎廣", "伺服器機殼"),
    "2059.TW": ("川湖", "伺服器導軌"),
    "6805.TW": ("富世達", "軸承樞紐"),
    "3376.TW": ("新日興", "軸承樞紐"),
    "3548.TWO": ("兆利", "軸承樞紐"),
    "6282.TW": ("康舒", "電源管理"),
    "2420.TW": ("新巨", "電源管理"),
    "6191.TW": ("精成科", "PCB硬板"),
    "2355.TW": ("敬鵬", "PCB硬板"),
    "2367.TW": ("燿華", "PCB硬板"),
    "4927.TW": ("泰鼎-KY", "PCB硬板"),
    "6213.TW": ("聯茂", "銅箔基板CCL"),
    "2492.TW": ("華新科", "被動元件"),
    "6173.TWO": ("信昌電", "被動元件"),
    "2472.TW": ("立隆電", "被動元件"),
    "3026.TW": ("禾伸堂", "被動元件"),
    "3211.TWO": ("順達", "BBU電池模組"),
    "6121.TWO": ("新普", "BBU電池模組"),
    "4931.TWO": ("新盛力", "BBU電池模組"),
    "3504.TW": ("揚明光", "光學鏡頭"),
    "3019.TW": ("亞光", "光學鏡頭"),
    "6176.TW": ("瑞儀", "面板光電"),
    "2393.TW": ("億光", "面板光電"),
    "3704.TW": ("合勤控", "網通"),
    "3380.TW": ("明泰", "網通"),
    "5203.TW": ("訊連", "資訊軟體"),
    "6112.TW": ("邁達特", "資訊軟體"),
    "1504.TW": ("東元", "重電能源"),
    "6869.TW": ("雲豹能源", "綠能環保"),
    "9958.TW": ("世紀鋼", "綠能環保"),
    "1605.TW": ("華新", "電線電纜"),
    "1608.TW": ("華榮", "電線電纜"),
    "1590.TW": ("亞德客-KY", "機器人自動化"),
    "2374.TW": ("佳能", "機器人視覺"),
    "3059.TW": ("華晶科", "機器人視覺"),
    "2208.TW": ("台船", "航太軍工"),
    "2645.TW": ("長榮航太", "航太軍工"),
    "1301.TW": ("台塑", "塑化原物料"),
    "1303.TW": ("南亞", "塑化原物料"),
    "2002.TW": ("中鋼", "鋼鐵"),
    "2014.TW": ("中鴻", "鋼鐵"),
    "2542.TW": ("興富發", "營建地產"),
    "1216.TW": ("統一", "食品內需"),
    "2912.TW": ("統一超", "百貨零售"),
    "6446.TW": ("藥華藥", "生技醫療"),
}

TOTAL_UNIVERSE = len(STOCK_UNIVERSE)
ALL_SECTORS = sorted(
    list({v[1] for v in STOCK_UNIVERSE.values()})
)
DATA_FILE = "portfolio_data.json"
HIST_CACHE_PREFIX = ".hist_base_cache_"


def _get_universe_hash() -> str:
    joined = ",".join(sorted(STOCK_UNIVERSE.keys()))
    return hashlib.md5(joined.encode("utf-8")).hexdigest()[:8]


# ==========================================================
# 2. 機構級量化交易終端 UI 樣式引擎（含頂部防裁切留白）
# ==========================================================
def inject_pro_css():
    st.markdown(
        """
        <style>
        header[data-testid="stHeader"] {
            background: transparent;
        }
        .block-container {
            padding-top: 3.6rem;
            padding-bottom: 2.5rem;
            max-width: 1480px;
        }
        div[data-testid="stMetric"] {
            background-color: rgba(148, 163, 184, 0.06);
            border: 1px solid rgba(148, 163, 184, 0.22);
            border-radius: 10px;
            padding: 12px 16px;
            box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
            transition: border-color 0.2s ease;
        }
        div[data-testid="stMetric"]:hover {
            border-color: rgba(59, 130, 246, 0.55);
        }
        div[data-testid="stMetricValue"] {
            font-variant-numeric: tabular-nums;
            font-weight: 700;
            font-size: 1.42rem;
        }
        div[data-testid="stMetricLabel"] {
            font-size: 0.84rem;
            opacity: 0.85;
            font-weight: 600;
        }
        .terminal-banner {
            background: linear-gradient(135deg, #0f172a 0%, #1e293b 65%, #0f2942 100%);
            border: 1px solid rgba(56, 189, 248, 0.28);
            border-radius: 12px;
            padding: 16px 22px;
            margin-bottom: 14px;
            color: #f8fafc;
        }
        .terminal-title {
            font-size: 1.48rem;
            font-weight: 800;
            letter-spacing: 0.4px;
            margin: 0;
            color: #ffffff;
        }
        .terminal-sub {
            font-size: 0.85rem;
            color: #cbd5e1;
            margin-top: 6px;
            line-height: 1.5;
        }
        .badge-pill {
            display: inline-block;
            padding: 2px 10px;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 700;
            margin-right: 8px;
            vertical-align: middle;
        }
        .badge-live {
            background-color: rgba(16, 185, 129, 0.2);
            color: #34d399;
            border: 1px solid rgba(16, 185, 129, 0.45);
        }
        .badge-eod {
            background-color: rgba(245, 158, 11, 0.2);
            color: #fbbf24;
            border: 1px solid rgba(245, 158, 11, 0.45);
        }
        .regime-box {
            border-radius: 10px;
            padding: 13px 18px;
            margin-top: 10px;
            margin-bottom: 14px;
            font-size: 0.94rem;
            line-height: 1.55;
        }
        .regime-bull {
            background-color: rgba(16, 185, 129, 0.10);
            border: 1px solid rgba(16, 185, 129, 0.40);
            border-left: 6px solid #10b981;
        }
        .regime-bear {
            background-color: rgba(239, 68, 68, 0.10);
            border: 1px solid rgba(239, 68, 68, 0.40);
            border-left: 6px solid #ef4444;
        }
        .stage-header {
            display: flex;
            align-items: center;
            justify-content: space-between;
            border-left: 5px solid #3b82f6;
            background-color: rgba(59, 130, 246, 0.06);
            padding: 10px 16px;
            border-radius: 0 8px 8px 0;
            margin: 14px 0 14px 0;
        }
        .stage-header-title {
            font-size: 1.18rem;
            font-weight: 750;
            margin: 0;
            letter-spacing: 0.3px;
        }
        .stage-header-tag {
            font-size: 0.80rem;
            font-weight: 600;
            opacity: 0.80;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_stage_header(title: str, tag: str = ""):
    tag_html = (
        f'<span class="stage-header-tag">{tag}</span>'
        if tag
        else ""
    )
    st.markdown(
        f"""
        <div class="stage-header">
            <div class="stage-header-title">{title}</div>
            {tag_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


# ==========================================================
# 2.5 試用版權限閘門、例外捕捉與 Bug 抓蟲回報器
# ==========================================================
def _get_effective_passcode() -> str:
    try:
        if "TRIAL_PASSCODE" in st.secrets:
            return str(st.secrets["TRIAL_PASSCODE"]).strip()
    except Exception:
        pass
    env_code = os.environ.get("TRIAL_PASSCODE", "").strip()
    return env_code if env_code else TRIAL_PASSCODE


def check_trial_access() -> bool:
    """驗證試用截止日與通行碼，並顯示外部測試隔離提示橫幅"""
    if not TRIAL_MODE:
        return True

    today_tw = datetime.datetime.now(TW_TZ).date()
    if today_tw > TRIAL_EXPIRE_DATE:
        st.error(
            f"⛔ 本外部試用版（{APP_VERSION}）已於 {TRIAL_EXPIRE_DATE} 結束測試，"
            "請聯繫開發者取得最新正式版本。"
        )
        return False

    active_pwd = _get_effective_passcode()
    if active_pwd:
        if not st.session_state.get("trial_authenticated", False):
            _, mid_c, _ = st.columns([1, 2, 1])
            with mid_c:
                st.markdown(
                    f"""
                    <div class="terminal-banner">
                        <div class="terminal-title">🧪 台股量化波段交易終端｜外部封閉測試版</div>
                        <div class="terminal-sub">
                            版本：<b>{APP_VERSION}</b> ｜ 測試截止日：<b>{TRIAL_EXPIRE_DATE}</b><br>
                            多人測試隔離模式已啟用：每位測試者擁有獨立瀏覽器暫存帳本，互不覆蓋。
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                with st.form("trial_login_form"):
                    pwd_in = st.text_input(
                        "🔐 請輸入試用邀請通行碼：",
                        type="password",
                        placeholder="請輸入開發者提供之通行碼",
                    )
                    ok_btn = st.form_submit_button(
                        "🚀 驗證並進入試用系統",
                        width="stretch",
                        type="primary",
                    )
                if ok_btn:
                    if pwd_in.strip() == active_pwd:
                        st.session_state["trial_authenticated"] = True
                        st.rerun()
                    else:
                        st.error("❌ 通行碼錯誤，請確認大小寫後重試。")
            return False

    st.info(
        f"🧪 **外部測試試用版（{APP_VERSION}｜測試期限至 {TRIAL_EXPIRE_DATE}）**："
        "多人測試隔離已開啟，您的資金與庫存僅暫存於**目前瀏覽器分頁**（重整或關閉分頁會重置，可用左側「買賣資料備份」下載 `.json`）。"
        "若遇到計算異常或報錯，請至左側 **「🐛 Bug 抓蟲回報器」** 一鍵下載診斷包回傳！"
    )
    return True


def record_bug_error(context_name: str, exc: Exception) -> None:
    """捕捉執行期例外並存入 session_state，避免整個畫面潰散並保留完整現場"""
    tw_ts = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S")
    err_entry = {
        "time_tw": tw_ts,
        "context": context_name,
        "error_type": type(exc).__name__,
        "error_msg": str(exc),
        "traceback": traceback.format_exc(),
    }
    logs = st.session_state.setdefault("trial_error_logs", [])
    # 避免自動輪詢重複洗版相同錯誤
    if (
        not logs
        or logs[-1]["context"] != context_name
        or logs[-1]["error_msg"] != str(exc)
    ):
        logs.append(err_entry)
    st.error(
        f"⚠️ 模組【{context_name}】發生異常（已自動記錄至左側「🐛 Bug 抓蟲回報器」）：`{type(exc).__name__}: {exc}`"
    )


def build_trial_demo_portfolio(
    stock_hist_dict: dict, live_map: dict = None
) -> tuple:
    """從真實歷史 K 線擷取實際交易日與收盤價，建立 100% 擬真測試帳本"""
    demo_cash = TRIAL_DEFAULT_CASH
    holdings = []
    history = []

    # 1. 台積電 (2330)：取 8 個交易日前的真實收盤價進場（已鎖停損、含零股）
    df_2330 = stock_hist_dict.get("2330.TW")
    if df_2330 is not None and len(df_2330) >= 15:
        idx_1 = -8
        dt_1 = df_2330.index[idx_1].strftime("%Y-%m-%d")
        p_1 = round(float(df_2330["Close"].iloc[idx_1]), 2)
        hi_1 = round(float(df_2330["High"].iloc[idx_1:].max()), 2)
        if live_map and "2330" in live_map:
            live_hi = live_map["2330"].get(
                "High", live_map["2330"].get("high", hi_1)
            )
            hi_1 = max(hi_1, float(live_hi))
        raw_stp_1 = max(
            float(df_2330["Low"].iloc[idx_1 - 4 : idx_1 + 1].min()),
            float(df_2330["Close"].iloc[idx_1 - 19 : idx_1 + 1].mean()),
        )
        stp_1 = (
            round(p_1 * 0.95, 2)
            if (pd.isna(raw_stp_1) or raw_stp_1 >= p_1 * 0.985)
            else round(raw_stp_1, 2)
        )
        sh_1 = max(10, int(115000 // p_1))
        holdings.append({
            "代號": "2330",
            "名稱": "台積電",
            "進場日期": dt_1,
            "買進均價": p_1,
            "目前持有股數": sh_1,
            "初始停損價": stp_1,
            "已減碼": False,
            "進場後最高價": hi_1,
        })

    # 2. 鴻海 (2317)：取 5 個交易日前真實收盤價，刻意將初始停損設為 0 測試自動補算
    df_2317 = stock_hist_dict.get("2317.TW")
    if df_2317 is not None and len(df_2317) >= 10:
        idx_2 = -5
        dt_2 = df_2317.index[idx_2].strftime("%Y-%m-%d")
        p_2 = round(float(df_2317["Close"].iloc[idx_2]), 2)
        hi_2 = round(float(df_2317["High"].iloc[idx_2:].max()), 2)
        sh_2 = max(100, int(105000 // p_2))
        holdings.append({
            "代號": "2317",
            "名稱": "鴻海",
            "進場日期": dt_2,
            "買進均價": p_2,
            "目前持有股數": sh_2,
            "初始停損價": 0.0,
            "已減碼": False,
            "進場後最高價": hi_2,
        })

    # 3. 聯發科 (2454)：取 10 個交易日前真實收盤價（模擬已減碼一半、啟動保本單）
    df_2454 = stock_hist_dict.get("2454.TW")
    if df_2454 is not None and len(df_2454) >= 15:
        idx_3 = -10
        dt_3 = df_2454.index[idx_3].strftime("%Y-%m-%d")
        p_3 = round(float(df_2454["Close"].iloc[idx_3]), 2)
        hi_3 = round(float(df_2454["High"].iloc[idx_3:].max()), 2)
        stp_3 = round(p_3 * 0.94, 2)
        sh_3 = max(10, int(95000 // p_3))
        holdings.append({
            "代號": "2454",
            "名稱": "聯發科",
            "進場日期": dt_3,
            "買進均價": p_3,
            "目前持有股數": sh_3,
            "初始停損價": stp_3,
            "已減碼": True,
            "進場後最高價": hi_3,
        })

    # 4. 歷史已平倉紀錄（同樣採用真實歷史收盤價與日期計算稅費，對齊 Stage 4 帳本欄位）
    if df_2330 is not None and len(df_2330) >= 22:
        b_dt = df_2330.index[-20].strftime("%Y-%m-%d")
        s_dt = df_2330.index[-13].strftime("%Y-%m-%d")
        b_p = round(float(df_2330["Close"].iloc[-20]), 2)
        s_p = round(float(df_2330["Close"].iloc[-13]), 2)
        h_sh = 50
        b_det = calc_buy_detail(b_p, h_sh)
        s_det = calc_sell_detail("2330", s_p, h_sh)
        realized = s_det["net_proceeds"] - b_det["total_cost"]
        r_roi = (
            round((realized / b_det["total_cost"] * 100), 2)
            if b_det["total_cost"] > 0
            else 0.0
        )
        history.extend([
            {
                "交易日期": b_dt,
                "類別": "買進",
                "代號": "2330",
                "名稱": "台積電",
                "成交價": b_p,
                "股數": h_sh,
                "成交價金": b_det["gross"],
                "手續費": b_det["fee"],
                "證交稅": 0,
                "收付淨額": -b_det["total_cost"],
                "買進成本": b_det["total_cost"],
                "稅後已實現損益": 0,
                "報酬率(%)": 0.0,
                "備註": "模擬歷史建倉",
            },
            {
                "交易日期": s_dt,
                "類別": "賣出",
                "代號": "2330",
                "名稱": "台積電",
                "成交價": s_p,
                "股數": h_sh,
                "成交價金": s_det["gross"],
                "手續費": s_det["fee"],
                "證交稅": s_det["tax"],
                "收付淨額": s_det["net_proceeds"],
                "買進成本": b_det["total_cost"],
                "稅後已實現損益": realized,
                "報酬率(%)": r_roi,
                "備註": "模擬歷史平倉結算",
            },
        ])

    return demo_cash, holdings, history

# ==========================================================
# 3. 台股跳動單位對齊、股名解析、K線判讀與國泰證券稅費核算模組
# ==========================================================
def round_tw_tick(
    price: float, mode: str = "nearest"
) -> float:
    """依台股證交所／櫃買中心升降單位（Tick Size）精準對齊價格"""
    if price <= 0 or math.isnan(price):
        return 0.0
    if price < 10:
        tick = "0.01"
    elif price < 50:
        tick = "0.05"
    elif price < 100:
        tick = "0.1"
    elif price < 500:
        tick = "0.5"
    elif price < 1000:
        tick = "1.0"
    else:
        tick = "5.0"

    d_px = Decimal(str(price))
    d_tk = Decimal(tick)
    rounding_map = {
        "floor": ROUND_FLOOR,
        "ceil": ROUND_CEILING,
        "nearest": ROUND_HALF_UP,
    }
    mode_sel = rounding_map.get(mode, ROUND_HALF_UP)
    aligned = (
        d_px / d_tk
    ).to_integral_value(rounding=mode_sel) * d_tk
    return float(aligned)


def align_tw_tick_array(
    prices: np.ndarray, mode: str = "floor"
) -> np.ndarray:
    """向量化對齊台股升降單位陣列"""
    arr = np.asarray(prices, dtype=np.float64)
    ticks = np.select(
        [
            arr < 10.0,
            arr < 50.0,
            arr < 100.0,
            arr < 500.0,
            arr < 1000.0,
        ],
        [0.01, 0.05, 0.1, 0.5, 1.0],
        default=5.0,
    )
    scaled = arr / ticks
    if mode == "floor":
        aligned = np.floor(scaled + 1e-9) * ticks
    elif mode == "ceil":
        aligned = np.ceil(scaled - 1e-9) * ticks
    else:
        aligned = np.round(scaled) * ticks
    return np.round(aligned, 2)


def strip_suffix(code: str) -> str:
    return re.sub(r"\.TWO?$", "", str(code).strip())


UNIVERSE_NAME_MAP = {
    strip_suffix(k): v[0] for k, v in STOCK_UNIVERSE.items()
}
UNIVERSE_NAME_MAP["0050"] = "元大台灣50"


def resolve_stock_name(
    code: str, live_map: dict = None
) -> str:
    c = strip_suffix(code)
    if c in UNIVERSE_NAME_MAP:
        return UNIVERSE_NAME_MAP[c]
    if live_map and c in live_map:
        n_str = str(live_map[c].get("name", "")).strip()
        if n_str:
            return n_str
    return f"代號{c}"


def classify_kline(
    open_p: float,
    high_p: float,
    low_p: float,
    close_p: float,
    prev_close: float,
) -> str:
    chg = (
        (close_p - prev_close) / prev_close
        if prev_close > 0
        else 0.0
    )
    if chg >= 0.095:
        if (
            abs(close_p - high_p) < 1e-4
            and abs(open_p - close_p) < 1e-4
        ):
            return "漲停鎖死(一字)"
        if abs(close_p - high_p) < 1e-4:
            return "漲停鎖死(紅K)"
        return "漲停打開(留上影)"
    if chg <= -0.095:
        if abs(close_p - low_p) < 1e-4:
            return "跌停鎖死"
        return "觸及跌停"
    if close_p < open_p:
        return "實體黑K(符合)"
    if close_p > open_p:
        return "實體紅K"
    return "十字線(開收同價)"


def is_etf_code(code: str) -> bool:
    return strip_suffix(code).startswith("00")


def calc_buy_detail(price: float, shares: int) -> dict:
    if price <= 0 or shares <= 0:
        return {"gross": 0, "fee": 0, "total_cost": 0}
    gross = int(math.floor(price * shares + 1e-6))
    fee = max(
        CONFIG["min_fee"],
        int(math.floor(gross * CONFIG["fee_rate"])),
    )
    return {
        "gross": gross,
        "fee": fee,
        "total_cost": gross + fee,
    }


def calc_sell_detail(
    code: str, price: float, shares: int
) -> dict:
    if price <= 0 or shares <= 0:
        return {
            "gross": 0,
            "fee": 0,
            "tax": 0,
            "total_deduct": 0,
            "net_proceeds": 0,
        }
    gross = int(math.floor(price * shares + 1e-6))
    fee = max(
        CONFIG["min_fee"],
        int(math.floor(gross * CONFIG["fee_rate"])),
    )
    tax_rate = (
        CONFIG["etf_tax_rate"]
        if is_etf_code(code)
        else CONFIG["stock_tax_rate"]
    )
    tax = int(math.floor(gross * tax_rate))
    deduct = fee + tax
    return {
        "gross": gross,
        "fee": fee,
        "tax": tax,
        "total_deduct": deduct,
        "net_proceeds": max(0, gross - deduct),
    }


def calc_exact_breakeven(
    code: str, buy_price: float, shares: int
) -> float:
    if buy_price <= 0 or shares <= 0:
        return 0.0
    cost = calc_buy_detail(buy_price, shares)["total_cost"]
    tax_rate = (
        CONFIG["etf_tax_rate"]
        if is_etf_code(code)
        else CONFIG["stock_tax_rate"]
    )
    denom = shares * (
        1.0 - CONFIG["fee_rate"] - tax_rate
    )
    raw_be = (cost + 2) / denom
    return round_tw_tick(raw_be, mode="ceil")


# ==========================================================
# 4. 本地原子持久化存檔（試用模式下自動隔離至瀏覽器 Session，不碰觸本地真實帳本）
# ==========================================================
def normalize_holding_record(raw_item: dict) -> dict:
    code = strip_suffix(raw_item.get("代號", ""))
    raw_price = raw_item.get("買進均價", 0.0)
    try:
        price = (
            0.0
            if pd.isna(raw_price)
            else float(raw_price or 0.0)
        )
    except Exception:
        price = 0.0

    raw_sh = raw_item.get(
        "目前持有股數", raw_item.get("持有股數", 0)
    )
    try:
        sh = (
            0
            if pd.isna(raw_sh)
            else int(float(raw_sh or 0))
        )
    except Exception:
        sh = 0

    entry_dt = str(raw_item.get("進場日期", "")).strip()
    if entry_dt in ("None", "nan", "NaT"):
        entry_dt = ""
    raw_stp = raw_item.get("初始停損價", 0.0)
    try:
        init_stp = (
            0.0 if pd.isna(raw_stp) else float(raw_stp)
        )
    except Exception:
        init_stp = 0.0
    halved = bool(raw_item.get("已減碼", False))
    return {
        "代號": code,
        "買進均價": round(price, 2),
        "目前持有股數": sh,
        "進場日期": entry_dt,
        "初始停損價": round(init_stp, 2),
        "已減碼": halved,
    }


def _read_json_file(path: str):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    default_cash = int(data.get("base_cash", 306564))
    holdings = []
    for item in data.get("holdings", []):
        norm = normalize_holding_record(item)
        if (
            norm["代號"]
            and norm["買進均價"] > 0
            and norm["目前持有股數"] > 0
        ):
            holdings.append(norm)
    raw_hist = data.get("trade_history", [])
    trade_history = (
        raw_hist if isinstance(raw_hist, list) else []
    )
    return default_cash, holdings, trade_history


def load_saved_state():
    # 試用版模式下禁止讀取伺服器本地真實帳本，確保每位外部試用者從乾淨沙盒開始
    if TRIAL_MODE:
        return TRIAL_DEFAULT_CASH, [], []

    for candidate in (DATA_FILE, f"{DATA_FILE}.bak"):
        if os.path.exists(candidate):
            try:
                return _read_json_file(candidate)
            except Exception:
                continue
    return 306564, [], []


def persist_state(
    base_cash: int,
    holdings: list,
    trade_history: list = None,
):
    """原子寫入 JSON 並自動保留前一份備份檔（試用模式下僅保留於瀏覽器 Session，不寫入伺服器硬碟）"""
    if TRIAL_MODE:
        return

    if trade_history is None:
        trade_history = st.session_state.get(
            "trade_history", []
        )
    clean_h = []
    for h in holdings:
        norm = normalize_holding_record(h)
        if (
            norm["代號"]
            and norm["買進均價"] > 0
            and norm["目前持有股數"] > 0
        ):
            clean_h.append(norm)
    payload = {
        "base_cash": int(base_cash),
        "holdings": clean_h,
        "trade_history": trade_history,
    }
    try:
        target_dir = (
            os.path.dirname(os.path.abspath(DATA_FILE))
            or "."
        )
        if os.path.exists(DATA_FILE):
            shutil.copy2(DATA_FILE, f"{DATA_FILE}.bak")

        fd, tmp_path = tempfile.mkstemp(
            dir=target_dir,
            prefix=".tmp_portfolio_",
            suffix=".json",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(
                    payload,
                    f,
                    ensure_ascii=False,
                    indent=2,
                )
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, DATA_FILE)
        except Exception:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise
    except Exception as err:
        st.session_state["pending_toast"] = (
            f"⚠️ 本地存檔異常：{err}"
        )


if "saved_base_cash" not in st.session_state:
    c0, h0, t0 = load_saved_state()
    st.session_state["saved_base_cash"] = c0
    st.session_state["saved_holdings"] = h0
    st.session_state["trade_history"] = t0
if "trade_history" not in st.session_state:
    st.session_state["trade_history"] = []
if "editor_version" not in st.session_state:
    st.session_state["editor_version"] = 0
if "base_cash_widget" not in st.session_state:
    st.session_state["base_cash_widget"] = int(
        st.session_state["saved_base_cash"]
    )
if (
    "pending_toast" in st.session_state
    and st.session_state["pending_toast"]
):
    st.toast(st.session_state.pop("pending_toast"))


def _sync_base_cash_from_widget():
    val = int(st.session_state["base_cash_widget"])
    st.session_state["saved_base_cash"] = val
    persist_state(
        val,
        st.session_state["saved_holdings"],
        st.session_state["trade_history"],
    )


# ==========================================================
# 5. 極致效能雙引擎：分批防限流磁碟快取 (4hr) ＋ NumPy 向量化掃描 (5sec)
# ==========================================================
def get_fugle_api_key() -> str:
    if TRIAL_MODE and not TRIAL_ENABLE_FUGLE_API:
        return ""
    try:
        if "FUGLE_API_KEY" in st.secrets:
            return str(st.secrets["FUGLE_API_KEY"]).strip()
    except Exception:
        pass
    return os.environ.get("FUGLE_API_KEY", "").strip()


def clean_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    cols = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in df.columns for c in cols):
        return pd.DataFrame()
    df = df[cols].dropna().copy()
    df.index = pd.to_datetime(df.index).tz_localize(None)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


def _parse_roc_date(roc_str: str):
    """兼容民國年 (115/12/11、1151211) 與西元年 (2026/12/11、2026-12-11、20261211)"""
    try:
        s = str(roc_str).strip()
        if not s:
            return None
        if "/" in s:
            parts = s.split("/")
            if len(parts) != 3:
                return None
            y = int(parts[0])
            if y < 1911:
                y += 1911
            return pd.Timestamp(
                year=y, month=int(parts[1]), day=int(parts[2])
            )
        if "-" in s:
            parts = s.split("-")
            if len(parts) != 3:
                return None
            y = int(parts[0])
            if y < 1911:
                y += 1911
            return pd.Timestamp(
                year=y, month=int(parts[1]), day=int(parts[2])
            )
        if len(s) == 7 and s.isdigit():
            y = int(s[:3]) + 1911
            return pd.Timestamp(
                year=y, month=int(s[3:5]), day=int(s[5:7])
            )
        if len(s) == 8 and s.isdigit():
            return pd.Timestamp(
                year=int(s[:4]),
                month=int(s[4:6]),
                day=int(s[6:8]),
            )
        return None
    except Exception:
        return None


def _parse_num(val):
    try:
        s = str(val).replace(",", "").strip()
        if not s or s in ("--", "---", "-", "X", "N/A"):
            return None
        v = float(s)
        return v if v > 0 else None
    except Exception:
        return None


def _parse_signed_change(val):
    """解析帶正負號或除權息 X 標記的官方漲跌價差"""
    try:
        s = (
            str(val)
            .replace(",", "")
            .replace("+", "")
            .replace("X", "")
            .strip()
        )
        if not s or s in ("--", "---", "-", "N/A"):
            return None
        return float(s)
    except Exception:
        return None


def _recent_month_tags(
    tw_now: datetime.datetime, n: int = 4
) -> list:
    tags = []
    y, m = tw_now.year, tw_now.month
    for _ in range(n):
        tags.append(f"{y:04d}{m:02d}01")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    return sorted(tags)


def _fetch_one_twse_taiex_month(m_tag: str) -> list:
    rows = []
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.twse.com.tw/",
    }
    url = (
        "https://www.twse.com.tw/rwd/zh/afterTrading/"
        f"MI_5MINS_HIST?date={m_tag}&response=json"
    )
    try:
        resp = get_twse_session().get(
            url, headers=headers, timeout=5
        )
        if resp.status_code != 200:
            return rows
        payload = resp.json()
        if payload.get("stat") != "OK":
            return rows
        for item in payload.get("data", []):
            if len(item) < 5:
                continue
            dt = _parse_roc_date(item[0])
            o = _parse_num(item[1])
            h = _parse_num(item[2])
            l = _parse_num(item[3])
            c = _parse_num(item[4])
            if dt and o and h and l and c:
                rows.append({
                    "Date": dt,
                    "Open": o,
                    "High": h,
                    "Low": l,
                    "Close": c,
                    "Volume": 0.0,
                })
    except Exception:
        pass
    return rows


def _fetch_one_twse_stock_month(
    stock_no: str, m_tag: str
) -> list:
    rows = []
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.twse.com.tw/",
    }
    url = (
        "https://www.twse.com.tw/rwd/zh/afterTrading/"
        f"STOCK_DAY?date={m_tag}&stockNo={stock_no}&response=json"
    )
    try:
        resp = get_twse_session().get(
            url, headers=headers, timeout=5
        )
        if resp.status_code != 200:
            return rows
        payload = resp.json()
        if payload.get("stat") != "OK":
            return rows
        for item in payload.get("data", []):
            if len(item) < 7:
                continue
            dt = _parse_roc_date(item[0])
            vol = _parse_num(item[1]) or 0.0
            o = _parse_num(item[3])
            h = _parse_num(item[4])
            l = _parse_num(item[5])
            c = _parse_num(item[6])
            if dt and o and h and l and c:
                rows.append({
                    "Date": dt,
                    "Open": o,
                    "High": h,
                    "Low": l,
                    "Close": c,
                    "Volume": vol,
                })
    except Exception:
        pass
    return rows


def precompute_universe_snapshot_vectors(
    stock_hist_dict: dict,
) -> dict:
    """預聚合 200 檔歷史窗口為 NumPy 一維陣列（支援跨日新增與同日覆寫雙模式）"""
    tickers = list(stock_hist_dict.keys())
    n = len(tickers)
    codes = np.array(
        [strip_suffix(t) for t in tickers], dtype=object
    )
    names = np.array(
        [STOCK_UNIVERSE[t][0] for t in tickers],
        dtype=object,
    )
    sectors = np.array(
        [STOCK_UNIVERSE[t][1] for t in tickers],
        dtype=object,
    )

    last_dates = np.empty(n, dtype="datetime64[D]")
    last_open = np.zeros(n, dtype=np.float64)
    last_high = np.zeros(n, dtype=np.float64)
    last_low = np.zeros(n, dtype=np.float64)
    last_close = np.zeros(n, dtype=np.float64)
    last_vol = np.zeros(n, dtype=np.float64)
    prev_close_hist = np.zeros(n, dtype=np.float64)

    # 跨日新增模式（即時報價日期 > 歷史基期最後日期）
    sum_c4_new = np.zeros(n, dtype=np.float64)
    sum_c9_new = np.zeros(n, dtype=np.float64)
    sum_c19_new = np.zeros(n, dtype=np.float64)
    sum_c59_new = np.zeros(n, dtype=np.float64)
    sum_v19_new = np.zeros(n, dtype=np.float64)
    low_4d_new = np.zeros(n, dtype=np.float64)
    close_20_ago_new = np.zeros(n, dtype=np.float64)
    ma20_5d_ago_new = np.zeros(n, dtype=np.float64)

    # 同日更新模式（即時報價日期 == 歷史基期最後日期）
    sum_c4_same = np.zeros(n, dtype=np.float64)
    sum_c9_same = np.zeros(n, dtype=np.float64)
    sum_c19_same = np.zeros(n, dtype=np.float64)
    sum_c59_same = np.zeros(n, dtype=np.float64)
    sum_v19_same = np.zeros(n, dtype=np.float64)
    low_4d_same = np.zeros(n, dtype=np.float64)
    close_20_ago_same = np.zeros(n, dtype=np.float64)
    ma20_5d_ago_same = np.zeros(n, dtype=np.float64)

    for i, t in enumerate(tickers):
        df = stock_hist_dict[t]
        o = df["Open"].to_numpy(dtype=np.float64)
        h = df["High"].to_numpy(dtype=np.float64)
        l = df["Low"].to_numpy(dtype=np.float64)
        c = df["Close"].to_numpy(dtype=np.float64)
        v = df["Volume"].to_numpy(dtype=np.float64)

        last_dates[i] = np.datetime64(
            df.index[-1].strftime("%Y-%m-%d"), "D"
        )
        last_open[i] = o[-1]
        last_high[i] = h[-1]
        last_low[i] = l[-1]
        last_close[i] = c[-1]
        last_vol[i] = v[-1]
        prev_close_hist[i] = c[-2]

        # 跨日新增窗口
        sum_c4_new[i] = c[-4:].sum()
        sum_c9_new[i] = c[-9:].sum()
        sum_c19_new[i] = c[-19:].sum()
        sum_c59_new[i] = c[-59:].sum()
        sum_v19_new[i] = v[-19:].sum()
        low_4d_new[i] = l[-4:].min()
        close_20_ago_new[i] = c[-20]
        ma20_5d_ago_new[i] = c[-24:-4].mean()

        # 同日更新窗口
        sum_c4_same[i] = c[-5:-1].sum()
        sum_c9_same[i] = c[-10:-1].sum()
        sum_c19_same[i] = c[-20:-1].sum()
        sum_c59_same[i] = c[-60:-1].sum()
        sum_v19_same[i] = v[-20:-1].sum()
        low_4d_same[i] = l[-5:-1].min()
        close_20_ago_same[i] = c[-21]
        ma20_5d_ago_same[i] = c[-25:-5].mean()

    return {
        "tickers": tickers,
        "codes": codes,
        "names": names,
        "sectors": sectors,
        "last_dates": last_dates,
        "last_open": last_open,
        "last_high": last_high,
        "last_low": last_low,
        "last_close": last_close,
        "last_vol": last_vol,
        "prev_close_hist": prev_close_hist,
        "sum_c4_new": sum_c4_new,
        "sum_c9_new": sum_c9_new,
        "sum_c19_new": sum_c19_new,
        "sum_c59_new": sum_c59_new,
        "sum_v19_new": sum_v19_new,
        "low_4d_new": low_4d_new,
        "close_20_ago_new": close_20_ago_new,
        "ma20_5d_ago_new": ma20_5d_ago_new,
        "sum_c4_same": sum_c4_same,
        "sum_c9_same": sum_c9_same,
        "sum_c19_same": sum_c19_same,
        "sum_c59_same": sum_c59_same,
        "sum_v19_same": sum_v19_same,
        "low_4d_same": low_4d_same,
        "close_20_ago_same": close_20_ago_same,
        "ma20_5d_ago_same": ma20_5d_ago_same,
    }


def clear_disk_hist_cache():
    for old_f in glob.glob(f"{HIST_CACHE_PREFIX}*.pkl"):
        try:
            os.remove(old_f)
        except Exception:
            pass


@st.cache_data(ttl=14400, show_spinner=False)
def fetch_historical_base_data():
    """歷史日線基期引擎（分批防 Yahoo 429 限流 ＋ 並行指數抓取 ＋ 雜湊指紋磁碟快照）"""
    tw_now = datetime.datetime.now(TW_TZ)
    today_tag = tw_now.strftime("%Y%m%d")
    u_hash = _get_universe_hash()
    cache_path = (
        f"{HIST_CACHE_PREFIX}{today_tag}_{u_hash}.pkl"
    )

    # 1. 優先讀取當日且符合目前觀察池指紋的磁碟快取（完整度 >= 90% 即 0.1 秒秒開）
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "rb") as f:
                cached_pkg = pickle.load(f)
            if (
                isinstance(cached_pkg, tuple)
                and len(cached_pkg) == 6
                and not cached_pkg[0].empty
                and len(cached_pkg[2])
                >= int(TOTAL_UNIVERSE * 0.9)
            ):
                return cached_pkg
        except Exception:
            pass

    end_dt = (
        tw_now.date() + datetime.timedelta(days=2)
    ).strftime("%Y-%m-%d")
    start_dt = (
        tw_now.date() - datetime.timedelta(days=180)
    ).strftime("%Y-%m-%d")
    retry_start_dt = (
        tw_now.date() - datetime.timedelta(days=220)
    ).strftime("%Y-%m-%d")

    tickers = list(STOCK_UNIVERSE.keys())
    month_tags = _recent_month_tags(tw_now, 4)

    stock_hist_dict = {}

    def _extract_hist_batch(batch_df, target_list):
        if batch_df is None or batch_df.empty:
            return
        for t in target_list:
            if t in stock_hist_dict:
                continue
            sub = pd.DataFrame()
            if isinstance(batch_df.columns, pd.MultiIndex):
                if t in batch_df.columns.get_level_values(0):
                    sub = batch_df[t]
            elif len(target_list) == 1:
                sub = batch_df
            cdf = clean_df(sub)
            if len(cdf) >= 64:
                stock_hist_dict[t] = cdf

    # 2. 背景啟動大盤與 0050 官方月線，主執行緒同步執行分批低併發下載（避開 Yahoo 429 限流）
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=6
    ) as ex:
        fut_taiex_list = [
            ex.submit(_fetch_one_twse_taiex_month, m)
            for m in month_tags
        ]
        fut_etf_list = [
            ex.submit(
                _fetch_one_twse_stock_month, "0050", m
            )
            for m in month_tags
        ]

        batch_size = 50
        for idx_b in range(0, len(tickers), batch_size):
            chunk = tickers[idx_b : idx_b + batch_size]
            try:
                raw_chunk = yf.download(
                    chunk,
                    start=start_dt,
                    end=end_dt,
                    group_by="ticker",
                    auto_adjust=False,
                    progress=False,
                    threads=3,
                )
                _extract_hist_batch(raw_chunk, chunk)
            except Exception:
                pass
            if idx_b + batch_size < len(tickers):
                time.sleep(0.6)

        taiex_rows = [
            r for f_t in fut_taiex_list for r in f_t.result()
        ]
        etf_rows = [
            r for f_e in fut_etf_list for r in f_e.result()
        ]

    if taiex_rows:
        df_t = pd.DataFrame(taiex_rows).set_index("Date")
        taiex_twse = df_t[
            ~df_t.index.duplicated(keep="last")
        ].sort_index()
    else:
        taiex_twse = pd.DataFrame()

    if etf_rows:
        df_e = pd.DataFrame(etf_rows).set_index("Date")
        etf_twse = df_e[
            ~df_e.index.duplicated(keep="last")
        ].sort_index()
    else:
        etf_twse = pd.DataFrame()

    if len(taiex_twse) >= 60:
        taiex_base = taiex_twse
    else:
        taiex_raw = yf.download(
            "^TWII",
            start=start_dt,
            end=end_dt,
            auto_adjust=False,
            progress=False,
        )
        taiex_base = clean_df(taiex_raw)

    if len(etf_twse) >= 60:
        etf_base = etf_twse
    else:
        etf_raw = yf.download(
            CONFIG["etf_ticker"],
            start=start_dt,
            end=end_dt,
            auto_adjust=False,
            progress=False,
        )
        etf_base = clean_df(etf_raw)

    # 3. 針對少數漏網標的執行低並發退避補抓，確保完整入庫
    retry_tickers = [
        t for t in tickers if t not in stock_hist_dict
    ]
    if retry_tickers:
        time.sleep(1.5)
        for idx_c in range(0, len(retry_tickers), 25):
            chunk = retry_tickers[idx_c : idx_c + 25]
            try:
                raw_retry = yf.download(
                    chunk,
                    start=retry_start_dt,
                    end=end_dt,
                    group_by="ticker",
                    auto_adjust=False,
                    progress=False,
                    threads=False,
                )
                _extract_hist_batch(raw_retry, chunk)
            except Exception:
                pass
            if idx_c + 25 < len(retry_tickers):
                time.sleep(1.0)

    universe_vectors = precompute_universe_snapshot_vectors(
        stock_hist_dict
    )

    missing_list = [
        f"{strip_suffix(t)}{STOCK_UNIVERSE[t][0]}"
        for t in tickers
        if t not in stock_hist_dict
    ]
    hist_sync_time = tw_now.strftime("%H:%M:%S")
    result_pkg = (
        taiex_base,
        etf_base,
        stock_hist_dict,
        universe_vectors,
        missing_list,
        hist_sync_time,
    )

    # 4. 寫入當日磁碟快取並清理舊快取
    try:
        for old_f in glob.glob(f"{HIST_CACHE_PREFIX}*.pkl"):
            if old_f != cache_path:
                os.remove(old_f)
        tmp_pkl = f"{cache_path}.tmp"
        with open(tmp_pkl, "wb") as f:
            pickle.dump(
                result_pkg,
                f,
                protocol=pickle.HIGHEST_PROTOCOL,
            )
        os.replace(tmp_pkl, cache_path)
    except Exception:
        pass

    return result_pkg


def _fetch_twse_mi_index_fallback() -> dict:
    """證交所官網主力每日收盤行情表單 (MI_INDEX ALLBUT0999) 全市場備援"""
    part = {}
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.twse.com.tw/",
    }
    url = (
        "https://www.twse.com.tw/rwd/zh/afterTrading/"
        "MI_INDEX?response=json&type=ALLBUT0999"
    )
    try:
        resp = get_twse_session().get(
            url, headers=headers, timeout=10
        )
        if resp.status_code != 200:
            return part
        payload = resp.json()
        if payload.get("stat") != "OK":
            return part
        dt = _parse_roc_date(payload.get("date", ""))
        if not dt:
            return part
        dt_str = dt.strftime("%Y-%m-%d")

        for tbl in payload.get("tables", []):
            fields = tbl.get("fields", [])
            if (
                "證券代號" not in fields
                or "收盤價" not in fields
            ):
                continue
            i_code = fields.index("證券代號")
            i_name = (
                fields.index("證券名稱")
                if "證券名稱" in fields
                else -1
            )
            i_vol = (
                fields.index("成交股數")
                if "成交股數" in fields
                else -1
            )
            i_open = (
                fields.index("開盤價")
                if "開盤價" in fields
                else -1
            )
            i_high = (
                fields.index("最高價")
                if "最高價" in fields
                else -1
            )
            i_low = (
                fields.index("最低價")
                if "最低價" in fields
                else -1
            )
            i_close = fields.index("收盤價")
            i_sign = (
                fields.index("漲跌(+/-)")
                if "漲跌(+/-)" in fields
                else -1
            )
            i_diff = (
                fields.index("漲跌價差")
                if "漲跌價差" in fields
                else -1
            )

            for row in tbl.get("data", []):
                if len(row) <= i_close:
                    continue
                code = str(row[i_code]).strip()
                if not code:
                    continue
                c = _parse_num(row[i_close])
                if not c or c <= 0:
                    continue
                o = (
                    _parse_num(row[i_open])
                    if i_open >= 0
                    else None
                ) or c
                h = (
                    _parse_num(row[i_high])
                    if i_high >= 0
                    else None
                ) or c
                l = (
                    _parse_num(row[i_low])
                    if i_low >= 0
                    else None
                ) or c
                vol = (
                    _parse_num(row[i_vol])
                    if i_vol >= 0
                    else None
                ) or 0.0

                prev_c = None
                if i_diff >= 0:
                    diff_abs = _parse_num(row[i_diff])
                    raw_diff_str = str(row[i_diff]).strip()
                    if raw_diff_str in (
                        "0.00",
                        "0",
                        "0.0",
                    ):
                        prev_c = c
                    elif diff_abs is not None:
                        sign_txt = (
                            re.sub(
                                r"<[^>]+>",
                                "",
                                str(row[i_sign]),
                            ).strip()
                            if i_sign >= 0
                            else ""
                        )
                        if "-" in sign_txt:
                            prev_c = round(c + diff_abs, 4)
                        elif "+" in sign_txt:
                            prev_c = round(c - diff_abs, 4)

                part[code] = {
                    "name": (
                        str(row[i_name]).strip()
                        if i_name >= 0
                        else ""
                    ),
                    "date": dt_str,
                    "time": "13:30:00",
                    "Open": o,
                    "High": max(h, c, o),
                    "Low": min(l, c, o),
                    "Close": c,
                    "Prev_Close": prev_c,
                    "has_ref": (
                        prev_c is not None and prev_c > 0
                    ),
                    "Volume": vol,
                }
            if part:
                break
    except Exception:
        pass
    return part


@st.cache_data(ttl=1800, show_spinner=False)
def _fetch_all_official_eod_raw() -> dict:
    """無參數快取全市場證交所＋櫃買中心收盤快照（異動庫存時零網路重抓）"""
    eod_map = {}
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.twse.com.tw/",
    }

    def _fetch_twse_eod():
        part = {}
        try:
            resp = get_twse_session().get(
                "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL",
                headers=headers,
                timeout=10,
            )
            if resp.status_code == 200:
                for row in resp.json():
                    code = str(row.get("Code", "")).strip()
                    if not code:
                        continue
                    dt = _parse_roc_date(
                        row.get("Date", "")
                    )
                    c = _parse_num(
                        row.get("ClosingPrice")
                    )
                    o = (
                        _parse_num(
                            row.get("OpeningPrice")
                        )
                        or c
                    )
                    h = (
                        _parse_num(
                            row.get("HighestPrice")
                        )
                        or c
                    )
                    l = (
                        _parse_num(row.get("LowestPrice"))
                        or c
                    )
                    vol = (
                        _parse_num(row.get("TradeVolume"))
                        or 0.0
                    )
                    chg_val = _parse_signed_change(
                        row.get("Change")
                    )
                    prev_c = (
                        round(c - chg_val, 4)
                        if (
                            c is not None
                            and chg_val is not None
                            and (c - chg_val) > 0
                        )
                        else None
                    )
                    if dt and c and c > 0:
                        part[code] = {
                            "name": str(
                                row.get("Name", "")
                            ).strip(),
                            "date": dt.strftime(
                                "%Y-%m-%d"
                            ),
                            "time": "13:30:00",
                            "Open": o,
                            "High": max(h, c, o),
                            "Low": min(l, c, o),
                            "Close": c,
                            "Prev_Close": prev_c,
                            "has_ref": (
                                prev_c is not None
                            ),
                            "Volume": vol,
                        }
        except Exception:
            pass

        if len(part) < 500:
            mi_part = _fetch_twse_mi_index_fallback()
            for k_m, v_m in mi_part.items():
                if k_m not in part:
                    part[k_m] = v_m
        return part

    def _fetch_tpex_eod():
        part = {}
        try:
            resp = get_twse_session().get(
                "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes",
                headers=headers,
                timeout=10,
            )
            if resp.status_code != 200:
                return part
            for row in resp.json():
                code = str(
                    row.get("SecuritiesCompanyCode", "")
                ).strip()
                if not code:
                    continue
                dt = _parse_roc_date(row.get("Date", ""))
                c = _parse_num(row.get("Close"))
                o = _parse_num(row.get("Open")) or c
                h = _parse_num(row.get("High")) or c
                l = _parse_num(row.get("Low")) or c
                vol = (
                    _parse_num(row.get("TradingShares"))
                    or 0.0
                )
                chg_val = _parse_signed_change(
                    row.get("Change")
                )
                prev_c = (
                    round(c - chg_val, 4)
                    if (
                        c is not None
                        and chg_val is not None
                        and (c - chg_val) > 0
                    )
                    else None
                )
                if dt and c and c > 0:
                    part[code] = {
                        "name": str(
                            row.get("CompanyName", "")
                        ).strip(),
                        "date": dt.strftime("%Y-%m-%d"),
                        "time": "13:30:00",
                        "Open": o,
                        "High": max(h, c, o),
                        "Low": min(l, c, o),
                        "Close": c,
                        "Prev_Close": prev_c,
                        "has_ref": (prev_c is not None),
                        "Volume": vol,
                    }
        except Exception:
            pass
        return part

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=2
    ) as ex:
        f_tse = ex.submit(_fetch_twse_eod)
        f_otc = ex.submit(_fetch_tpex_eod)
        eod_map.update(f_tse.result())
        eod_map.update(f_otc.result())

    return eod_map


@st.cache_data(ttl=25, show_spinner=False)
def _fetch_all_official_eod_safe() -> dict:
    """防不完整快取鎖死包裝器：全市場快取 30 分鐘，異常不完整僅緩衝 25 秒即自動重試"""
    res = _fetch_all_official_eod_raw()
    if len(res) < 1000:
        _fetch_all_official_eod_raw.clear()
    return res


def fetch_official_eod_snapshot(
    target_codes_tuple: tuple,
) -> dict:
    """從無參數全市場收盤快取中記憶體過濾目標標的（耗時 < 0.1 ms）"""
    target_set = set(target_codes_tuple)
    all_eod = _fetch_all_official_eod_safe()
    return {
        k: v for k, v in all_eod.items() if k in target_set
    }


def fetch_taifex_txf_front_month() -> dict:
    """抓取期交所台指期近月即時報價（非交易空窗自動略過減少等待）"""
    tw_now = datetime.datetime.now(TW_TZ)
    wd = tw_now.weekday()
    hhmm = tw_now.hour * 100 + tw_now.minute

    if (
        (wd == 5 and hhmm > 505)
        or wd == 6
        or (wd == 0 and hhmm < 840)
    ):
        return {}
    if (505 < hhmm < 840) or (1346 < hhmm < 1455):
        return {}

    if hhmm >= 1455 or hhmm <= 505:
        session_order = [("1", "夜盤"), ("0", "日盤")]
    else:
        session_order = [("0", "日盤"), ("1", "夜盤")]

    url = (
        "https://mis.taifex.com.tw/futures/api/"
        "getQuoteList"
    )
    referer_url = (
        "https://mis.taifex.com.tw/futures/"
        "RegularSession/EquityIndices/FuturesDomestic/"
    )
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Content-Type": "application/json;charset=UTF-8",
        "Referer": referer_url,
    }

    def _p_txf_num(val):
        try:
            s = str(val).replace(",", "").strip()
            if s in ("", "-", "--"):
                return None
            return float(s)
        except Exception:
            return None

    sess = get_twse_session()
    for m_type, session_label in session_order:
        payload = {
            "MarketType": m_type,
            "SymbolType": "F",
            "KindID": "1",
            "CID": "TXF",
            "ExpireMonth": "",
            "RowSize": "全部",
            "PageNo": "",
            "SortColumn": "",
            "AscDesc": "A",
        }
        try:
            resp = sess.post(
                url,
                json=payload,
                headers=headers,
                timeout=3.5,
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            quotes = data.get("RtData", {}).get(
                "QuoteList", []
            )

            for q in quotes:
                sym_id = str(
                    q.get("SymbolID", "")
                ).strip()
                disp_name = str(
                    q.get("DispCName", "")
                ).strip()

                if (
                    not sym_id.startswith("TXF")
                    or sym_id.endswith("-S")
                    or "/" in sym_id
                    or "現貨" in disp_name
                ):
                    continue

                last_px = _p_txf_num(
                    q.get("CLastPrice")
                )
                ref_px = _p_txf_num(
                    q.get("CRefPrice")
                )
                diff_px = _p_txf_num(q.get("CDiff"))
                if (
                    last_px is None
                    and ref_px is not None
                ):
                    last_px = ref_px
                if (
                    diff_px is None
                    and last_px is not None
                    and ref_px is not None
                ):
                    diff_px = last_px - ref_px

                if (
                    last_px is not None
                    and last_px > 0
                ):
                    return {
                        "name": (
                            disp_name or "台指期近月"
                        ),
                        "session": session_label,
                        "price": last_px,
                        "diff": diff_px or 0.0,
                        "high": (
                            _p_txf_num(
                                q.get("CHighPrice")
                            )
                            or last_px
                        ),
                        "low": (
                            _p_txf_num(
                                q.get("CLowPrice")
                            )
                            or last_px
                        ),
                        "vol": int(
                            _p_txf_num(
                                q.get("CTotalVolume")
                            )
                            or 0
                        ),
                        "time": str(
                            q.get("CTime", "")
                        ).strip(),
                    }
        except Exception:
            continue

    return {}


def fetch_fugle_realtime_quotes(
    api_key: str, target_codes: set
) -> dict:
    """富果 Fugle MarketData v1.0 全市場快照（Keep-Alive 連線池 + 盤前試撮保護）"""
    if not api_key:
        return {}

    headers = {
        "X-API-KEY": api_key,
        "Accept": "application/json",
    }
    endpoints = [
        (
            "https://api.fugle.tw/marketdata/v1.0/stock/"
            "snapshot/quotes/TSE?type=ALLBUT0999"
        ),
        (
            "https://api.fugle.tw/marketdata/v1.0/stock/"
            "snapshot/quotes/OTC?type=ALLBUT0999"
        ),
        (
            "https://api.fugle.tw/marketdata/v1.0/stock/"
            "snapshot/quotes/TSE?type=INDEX"
        ),
    ]

    tw_now = datetime.datetime.now(TW_TZ)
    fallback_dt = tw_now.strftime("%Y-%m-%d")
    fallback_tm = tw_now.strftime("%H:%M:%S")
    sess = get_fugle_session()

    def _query_fugle_endpoint(url: str) -> dict:
        part = {}
        try:
            resp = sess.get(
                url, headers=headers, timeout=4.5
            )
            if resp.status_code != 200:
                return part
            payload = resp.json()
            dt_fmt = str(
                payload.get("date") or fallback_dt
            ).strip()

            for item in payload.get("data", []):
                sym = str(item.get("symbol", "")).strip()
                if sym == "IX0001":
                    k_code = "^TWII"
                elif sym in target_codes:
                    k_code = sym
                else:
                    continue

                raw_c = item.get("closePrice")
                is_trial_only = False
                if raw_c is None:
                    raw_c = item.get("lastPrice")
                    is_trial_only = True
                if raw_c is None or float(raw_c) <= 0:
                    continue

                close_px = float(raw_c)
                open_px = float(
                    item.get("openPrice") or close_px
                )
                high_px = float(
                    item.get("highPrice") or close_px
                )
                low_px = float(
                    item.get("lowPrice") or close_px
                )

                raw_prev = (
                    item.get("previousClose")
                    or item.get("referencePrice")
                )
                raw_chg = item.get("change")
                if raw_prev is not None and float(raw_prev) > 0:
                    prev_y = float(raw_prev)
                    has_ref = True
                elif (
                    not is_trial_only
                    and raw_chg is not None
                ):
                    prev_y = round(
                        close_px - float(raw_chg), 4
                    )
                    has_ref = True
                else:
                    prev_y = None
                    has_ref = False

                vol_raw = float(
                    item.get("tradeVolume") or 0.0
                )
                vol_val = (
                    vol_raw
                    if sym == "IX0001"
                    else vol_raw * 1000.0
                )

                tick_tm = fallback_tm
                lu = item.get("lastUpdated")
                if isinstance(lu, (int, float)) and lu > 1e12:
                    lu_dt = datetime.datetime.fromtimestamp(
                        lu / 1_000_000, tz=TW_TZ
                    )
                    tick_tm = lu_dt.strftime("%H:%M:%S")
                    dt_fmt = lu_dt.strftime("%Y-%m-%d")

                part[k_code] = {
                    "name": str(
                        item.get("name", "")
                    ).strip(),
                    "date": dt_fmt,
                    "time": tick_tm,
                    "Open": open_px,
                    "High": max(high_px, close_px, open_px),
                    "Low": min(low_px, close_px, open_px),
                    "Close": close_px,
                    "Prev_Close": prev_y,
                    "has_ref": has_ref,
                    "Volume": vol_val,
                }
        except Exception:
            pass
        return part

    live_map = {}
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=3
    ) as ex:
        for partial in ex.map(
            _query_fugle_endpoint, endpoints
        ):
            live_map.update(partial)

    return live_map


def fetch_twse_realtime_quotes_parallel(
    extra_codes_tuple: tuple = (),
    index_only: bool = False,
) -> dict:
    """證交所／櫃買中心 MIS 單波全並行即時盤價（70檔/批 × 3執行緒微錯峰 ＋ 漲跌停委買賣補齊）"""
    if index_only:
        batches = ["tse_t00.tw"]
    else:
        channels = ["tse_t00.tw", "tse_0050.tw"]
        known_codes = {"0050"}
        for t in STOCK_UNIVERSE:
            c = strip_suffix(t)
            known_codes.add(c)
            if t.endswith(".TW"):
                channels.append(f"tse_{c}.tw")
            elif t.endswith(".TWO"):
                channels.append(f"otc_{c}.two")

        if extra_codes_tuple:
            for raw_c in extra_codes_tuple:
                c = strip_suffix(raw_c)
                if c and c not in known_codes:
                    channels.append(f"tse_{c}.tw")
                    channels.append(f"otc_{c}.two")

        channels = sorted(list(set(channels)))
        batches = [
            "|".join(channels[i : i + 70])
            for i in range(0, len(channels), 70)
        ]

    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://mis.twse.com.tw/",
    }

    def _p_px(val):
        try:
            v = float(val)
            return v if v > 0 else None
        except Exception:
            return None

    def _query_one_batch(idx_and_batch: tuple) -> dict:
        b_idx, batch_str = idx_and_batch
        if b_idx > 0:
            time.sleep(0.08 * b_idx)
        res = {}
        url = (
            "https://mis.twse.com.tw/stock/api/"
            f"getStockInfo.jsp?ex_ch={batch_str}&json=1&delay=0"
        )
        sess = get_twse_session()
        try:
            resp = sess.get(
                url, headers=headers, timeout=4.5
            )
            if resp.status_code != 200:
                return res
            payload = resp.json()
            for msg in payload.get("msgArray", []):
                code = str(msg.get("c", "")).strip()
                d_str = str(msg.get("d", "")).strip()
                stock_name = str(
                    msg.get("n", "")
                ).strip()
                if not code or len(d_str) != 8:
                    continue

                last_px = _p_px(msg.get("z"))
                open_px = _p_px(msg.get("o"))
                if last_px is None:
                    bids = str(
                        msg.get("b", "")
                    ).split("_")
                    asks = str(
                        msg.get("a", "")
                    ).split("_")
                    last_px = (
                        (_p_px(bids[0]) if bids else None)
                        or (_p_px(asks[0]) if asks else None)
                        or open_px
                    )
                if last_px is None:
                    continue

                open_px = open_px or last_px
                high_px = _p_px(msg.get("h")) or last_px
                low_px = _p_px(msg.get("l")) or last_px
                raw_y = _p_px(msg.get("y"))
                prev_y = raw_y or last_px

                try:
                    vol_lots = float(msg.get("v", 0))
                except Exception:
                    vol_lots = 0.0

                dt_fmt = (
                    f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:8]}"
                )
                k_code = (
                    "^TWII"
                    if code == "t00"
                    else code
                )
                res[k_code] = {
                    "name": stock_name,
                    "date": dt_fmt,
                    "time": str(msg.get("t", "")),
                    "Open": open_px,
                    "High": max(
                        high_px, last_px, open_px
                    ),
                    "Low": min(
                        low_px, last_px, open_px
                    ),
                    "Close": last_px,
                    "Prev_Close": prev_y,
                    "has_ref": (raw_y is not None),
                    "Volume": (
                        vol_lots
                        if code == "t00"
                        else vol_lots * 1000.0
                    ),
                }
        except Exception:
            pass
        return res

    live_map = {}
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=3
    ) as executor:
        for partial_map in executor.map(
            _query_one_batch, enumerate(batches)
        ):
            live_map.update(partial_map)

    return live_map


@st.cache_data(ttl=5, show_spinner=False)
def fetch_realtime_quotes_cached(
    extra_codes_tuple: tuple = (),
    fugle_key: str = "",
    prefer_fugle: bool = False,
):
    """Fugle ＋ 證交所 MIS ＋ 官方日收盤 ＋ 期交所台指期四重備援引擎"""
    target_codes = (
        {"0050"}
        | {strip_suffix(t) for t in STOCK_UNIVERSE}
        | {
            strip_suffix(c)
            for c in extra_codes_tuple
            if c
        }
    )

    tw_now = datetime.datetime.now(TW_TZ)
    wd = tw_now.weekday()
    hhmm = tw_now.hour * 100 + tw_now.minute
    is_off_hours = (wd >= 5) or (hhmm < 855) or (hhmm > 1435)

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=2
    ) as ex_txf:
        fut_txf = ex_txf.submit(
            fetch_taifex_txf_front_month
        )

        live_map = {}
        quote_source = "證交所盤後／官方日收盤"

        if prefer_fugle and fugle_key:
            live_map = fetch_fugle_realtime_quotes(
                fugle_key, target_codes
            )
            if live_map:
                quote_source = "富果 Fugle 即時專線"

        if not live_map and not is_off_hours:
            live_map = fetch_twse_realtime_quotes_parallel(
                extra_codes_tuple
            )
            if live_map:
                quote_source = "證交所／櫃買即時"

        missing_after_mis = target_codes - set(
            live_map.keys()
        )
        if (
            (missing_after_mis or "^TWII" not in live_map)
            and fugle_key
            and not prefer_fugle
        ):
            fugle_map = fetch_fugle_realtime_quotes(
                fugle_key, target_codes
            )
            for k_f, v_f in fugle_map.items():
                if k_f not in live_map:
                    live_map[k_f] = v_f
            if fugle_map:
                quote_source = (
                    "富果盤後快照"
                    if is_off_hours
                    else "證交所＋富果備援補齊"
                )

        still_missing = target_codes - set(live_map.keys())
        if still_missing:
            eod_map = fetch_official_eod_snapshot(
                tuple(sorted(target_codes))
            )
            filled_cnt = 0
            for k_e, v_e in eod_map.items():
                if k_e not in live_map:
                    live_map[k_e] = v_e
                    filled_cnt += 1
            if (
                filled_cnt > 0
                and quote_source == "證交所盤後／官方日收盤"
            ):
                quote_source = "證交所／櫃買官方日收盤"

        # 若盤後官方收盤仍有缺漏標的（或缺少大盤 ^TWII），自動向證交所 MIS 補抓最後收盤快取
        final_missing = target_codes - set(live_map.keys())
        if is_off_hours and (
            final_missing or "^TWII" not in live_map
        ):
            mis_backup = fetch_twse_realtime_quotes_parallel(
                extra_codes_tuple,
                index_only=(len(final_missing) == 0),
            )
            for k_m, v_m in mis_backup.items():
                if k_m not in live_map:
                    live_map[k_m] = v_m

        txf_info = fut_txf.result()

    tw_now_str = tw_now.strftime("%Y-%m-%d %H:%M:%S")
    live_ok = len(live_map) > 0 and not is_off_hours
    return (
        live_map,
        tw_now_str,
        quote_source,
        live_ok,
        txf_info,
    )


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    existing_prev = (
        df["Prev_Close"].copy()
        if "Prev_Close" in df.columns
        else pd.Series(index=df.index, dtype=float)
    )
    df["MA5"] = df["Close"].rolling(5).mean()
    df["MA10"] = df["Close"].rolling(10).mean()
    df["MA20"] = df["Close"].rolling(20).mean()
    df["MA60"] = df["Close"].rolling(60).mean()
    df["MA20_5d_ago"] = df["MA20"].shift(5)
    df["Vol_MA20"] = df["Volume"].rolling(20).mean()
    df["Low_5d"] = df["Low"].rolling(5).min()
    df["Low_20d"] = df["Low"].rolling(20).min()
    df["Prev_Low_20d"] = df["Low_20d"].shift(1)
    shifted_prev = df["Close"].shift(1)
    df["Prev_Close"] = existing_prev.combine_first(
        shifted_prev
    )
    df["ROC_20"] = df["Close"].pct_change(20)
    df["Bias_10"] = (df["Close"] - df["MA10"]) / df["MA10"]
    df["Bias_60"] = (df["Close"] - df["MA60"]) / df["MA60"]
    return df


def merge_live_bar(
    df: pd.DataFrame,
    live_info: dict,
    prev_trade_date: pd.Timestamp = None,
) -> tuple:
    """合成即時/最新收盤 K 棒（僅用於大盤、0050 與庫存持有個股）"""
    if df.empty or not live_info:
        return df, 0.0, False
    df = df.copy()
    if "Prev_Close" not in df.columns:
        df["Prev_Close"] = np.nan

    live_ts = pd.to_datetime(live_info["date"])
    last_ts = df.index[-1]
    if live_ts < last_ts:
        return df, 0.0, False

    prior_bars = df[df.index < live_ts]
    hist_prev_close = (
        float(prior_bars.iloc[-1]["Close"])
        if not prior_bars.empty
        else None
    )

    api_prev = live_info.get("Prev_Close")
    has_ref = bool(live_info.get("has_ref", False))
    div_gap = 0.0
    did_gap_fill = False

    if (
        has_ref
        and api_prev is not None
        and api_prev > 0
        and hist_prev_close is not None
        and hist_prev_close > 0
    ):
        raw_gap = hist_prev_close - float(api_prev)
        if (
            raw_gap >= 0.05
            and (raw_gap / hist_prev_close) < 0.15
        ):
            div_gap = round(raw_gap, 4)
            mask_prior = df.index < live_ts
            for col in ("Open", "High", "Low", "Close"):
                df.loc[mask_prior, col] = (
                    df.loc[mask_prior, col] - div_gap
                ).clip(lower=0.01)

    if has_ref and api_prev is not None and api_prev > 0:
        final_prev_close = float(api_prev)
    elif hist_prev_close is not None and hist_prev_close > 0:
        final_prev_close = hist_prev_close
    else:
        final_prev_close = float(live_info["Close"])

    if (
        prev_trade_date is not None
        and last_ts < prev_trade_date < live_ts
        and final_prev_close > 0
    ):
        fill_row = {
            "Open": final_prev_close,
            "High": final_prev_close,
            "Low": final_prev_close,
            "Close": final_prev_close,
            "Volume": float(df.iloc[-1]["Volume"]),
            "Prev_Close": np.nan,
        }
        df = pd.concat(
            [
                df,
                pd.DataFrame(
                    [fill_row], index=[prev_trade_date]
                ),
            ]
        )
        last_ts = prev_trade_date
        did_gap_fill = True

    vol_val = (
        float(live_info["Volume"])
        if live_info["Volume"] > 0
        else float(df.iloc[-1]["Volume"])
    )
    new_row = {
        "Open": float(live_info["Open"]),
        "High": float(live_info["High"]),
        "Low": float(live_info["Low"]),
        "Close": float(live_info["Close"]),
        "Volume": vol_val,
        "Prev_Close": final_prev_close,
    }

    if live_ts == last_ts:
        df.loc[live_ts, "Open"] = new_row["Open"]
        df.loc[live_ts, "High"] = max(
            float(df.loc[live_ts, "High"]), new_row["High"]
        )
        df.loc[live_ts, "Low"] = min(
            float(df.loc[live_ts, "Low"]), new_row["Low"]
        )
        df.loc[live_ts, "Close"] = new_row["Close"]
        if live_info["Volume"] > 0:
            df.loc[live_ts, "Volume"] = new_row["Volume"]
        df.loc[live_ts, "Prev_Close"] = final_prev_close
    else:
        add_df = pd.DataFrame([new_row], index=[live_ts])
        df = pd.concat([df, add_df])

    return df, div_gap, did_gap_fill


def scan_stage2_vectorized(
    vec: dict,
    stock_hist_dict: dict,
    live_map: dict,
    latest_dt_ts: pd.Timestamp,
    prev_trade_date: pd.Timestamp,
    held_sectors: list,
    kw_filter: str,
    sec_filter: str,
    only_open_sec: bool,
    risk_1r: float,
    max_pos_amt: float,
    cash_avail: int,
) -> tuple:
    """NumPy 一維向量化極速掃描 200 檔五道濾網（耗時 < 2 ms ＋ 台股升降單位對齊）"""
    n = len(vec["codes"])
    if n == 0:
        return [], [], [], [], []

    open_px = vec["last_open"].copy()
    high_px = vec["last_high"].copy()
    low_px = vec["last_low"].copy()
    close_px = vec["last_close"].copy()
    vol_px = vec["last_vol"].copy()
    prev_close = vec["prev_close_hist"].copy()
    bar_dates = vec["last_dates"].copy()
    is_new_day = np.zeros(n, dtype=bool)
    div_gap = np.zeros(n, dtype=np.float64)

    ex_div_notes = []
    gap_fill_stocks = []
    patch_map = {}
    prev_td64 = (
        np.datetime64(
            prev_trade_date.strftime("%Y-%m-%d"), "D"
        )
        if prev_trade_date is not None
        else None
    )

    for i, c in enumerate(vec["codes"]):
        info = live_map.get(c)
        if not info:
            continue
        live_d = np.datetime64(info["date"], "D")
        orig_d = vec["last_dates"][i]
        if live_d < orig_d:
            continue

        # 偵測歷史基期落後一個交易日，對該單一標的執行補洞同步
        if (
            prev_td64 is not None
            and orig_d < prev_td64 < live_d
        ):
            t_key = vec["tickers"][i]
            m_df, g_val, filled = merge_live_bar(
                stock_hist_dict[t_key], info, prev_trade_date
            )
            if filled:
                gap_fill_stocks.append(
                    f"{c}{vec['names'][i]}"
                )
            if g_val > 0:
                ex_div_notes.append(
                    f"{c}{vec['names'][i]}(-{g_val:.2f})"
                )
            bar_dates[i] = live_d
            open_px[i] = float(m_df.iloc[-1]["Open"])
            high_px[i] = float(m_df.iloc[-1]["High"])
            low_px[i] = float(m_df.iloc[-1]["Low"])
            close_px[i] = float(m_df.iloc[-1]["Close"])
            vol_px[i] = float(m_df.iloc[-1]["Volume"])
            prev_close[i] = float(
                m_df.iloc[-1]["Prev_Close"]
            )
            c_arr = m_df["Close"].to_numpy(dtype=np.float64)
            l_arr = m_df["Low"].to_numpy(dtype=np.float64)
            v_arr = m_df["Volume"].to_numpy(dtype=np.float64)
            patch_map[i] = (
                c_arr[-5:-1].sum(),
                c_arr[-10:-1].sum(),
                c_arr[-20:-1].sum(),
                c_arr[-60:-1].sum(),
                v_arr[-20:-1].sum(),
                l_arr[-5:-1].min(),
                c_arr[-21],
                c_arr[-25:-5].mean(),
            )
            continue

        api_prev = info.get("Prev_Close")
        has_ref = bool(info.get("has_ref", False))

        if live_d > orig_d:
            is_new_day[i] = True
            open_px[i] = float(info["Open"])
            high_px[i] = float(info["High"])
            low_px[i] = float(info["Low"])
            close_px[i] = float(info["Close"])
            if info["Volume"] > 0:
                vol_px[i] = float(info["Volume"])
            hist_prev = vec["last_close"][i]
        else:
            open_px[i] = float(info["Open"])
            high_px[i] = max(
                vec["last_high"][i], float(info["High"])
            )
            low_px[i] = min(
                vec["last_low"][i], float(info["Low"])
            )
            close_px[i] = float(info["Close"])
            if info["Volume"] > 0:
                vol_px[i] = float(info["Volume"])
            hist_prev = vec["prev_close_hist"][i]

        if (
            has_ref
            and api_prev is not None
            and api_prev > 0
            and hist_prev > 0
        ):
            raw_gap = hist_prev - float(api_prev)
            if (
                raw_gap >= 0.05
                and (raw_gap / hist_prev) < 0.15
            ):
                g_round = round(raw_gap, 4)
                div_gap[i] = g_round
                ex_div_notes.append(
                    f"{c}{vec['names'][i]}(-{g_round:.2f})"
                )

        if has_ref and api_prev is not None and api_prev > 0:
            prev_close[i] = float(api_prev)
        elif hist_prev > 0:
            prev_close[i] = hist_prev
        else:
            prev_close[i] = close_px[i]

        bar_dates[i] = live_d

    # 依同日更新或跨日新增選擇對應窗口
    sum_c4 = np.where(
        is_new_day, vec["sum_c4_new"], vec["sum_c4_same"]
    )
    sum_c9 = np.where(
        is_new_day, vec["sum_c9_new"], vec["sum_c9_same"]
    )
    sum_c19 = np.where(
        is_new_day, vec["sum_c19_new"], vec["sum_c19_same"]
    )
    sum_c59 = np.where(
        is_new_day, vec["sum_c59_new"], vec["sum_c59_same"]
    )
    sum_v19 = np.where(
        is_new_day, vec["sum_v19_new"], vec["sum_v19_same"]
    )
    low_4d = np.where(
        is_new_day, vec["low_4d_new"], vec["low_4d_same"]
    )
    close_20_ago = np.where(
        is_new_day,
        vec["close_20_ago_new"],
        vec["close_20_ago_same"],
    )
    ma20_5d_ago_base = np.where(
        is_new_day,
        vec["ma20_5d_ago_new"],
        vec["ma20_5d_ago_same"],
    )

    if patch_map:
        sum_c4 = sum_c4.copy()
        sum_c9 = sum_c9.copy()
        sum_c19 = sum_c19.copy()
        sum_c59 = sum_c59.copy()
        sum_v19 = sum_v19.copy()
        low_4d = low_4d.copy()
        close_20_ago = close_20_ago.copy()
        ma20_5d_ago_base = ma20_5d_ago_base.copy()
        for p_idx, p_vals in patch_map.items():
            (
                sum_c4[p_idx],
                sum_c9[p_idx],
                sum_c19[p_idx],
                sum_c59[p_idx],
                sum_v19[p_idx],
                low_4d[p_idx],
                close_20_ago[p_idx],
                ma20_5d_ago_base[p_idx],
            ) = p_vals

    # 向量化安全計算所有技術指標（防除零與 NaN）
    ma5 = ((sum_c4 - 4.0 * div_gap) + close_px) / 5.0
    ma10 = ((sum_c9 - 9.0 * div_gap) + close_px) / 10.0
    ma20 = ((sum_c19 - 19.0 * div_gap) + close_px) / 20.0
    ma60 = ((sum_c59 - 59.0 * div_gap) + close_px) / 60.0
    ma20_5d_ago = ma20_5d_ago_base - div_gap
    vol_ma20 = (sum_v19 + vol_px) / 20.0
    low_5d = np.minimum(low_4d - div_gap, low_px)
    adj_c20 = np.maximum(0.01, close_20_ago - div_gap)
    roc_20 = (close_px - adj_c20) / adj_c20
    bias_10 = np.where(
        ma10 > 0, (close_px - ma10) / ma10, np.nan
    )
    bias_60 = np.where(
        ma60 > 0, (close_px - ma60) / ma60, np.nan
    )
    daily_chg = np.where(
        prev_close > 0,
        (close_px - prev_close) / prev_close,
        0.0,
    )

    latest_td64 = np.datetime64(
        latest_dt_ts.strftime("%Y-%m-%d"), "D"
    )
    is_synced = bar_dates >= latest_td64

    stale_indices = np.where(~is_synced)[0]
    stale_stocks = [
        f"{vec['codes'][idx_s]}{vec['names'][idx_s]}({str(bar_dates[idx_s])})"
        for idx_s in stale_indices
    ]

    # 使用者介面篩選遮罩
    ui_mask = is_synced.copy()
    if kw_filter:
        kw_mask = np.array(
            [
                (kw_filter in c) or (kw_filter in nm)
                for c, nm in zip(vec["codes"], vec["names"])
            ],
            dtype=bool,
        )
        ui_mask &= kw_mask
    if sec_filter != "全部族群":
        ui_mask &= vec["sectors"] == sec_filter

    held_sec_set = set(held_sectors)
    sec_blocked_arr = np.array(
        [s in held_sec_set for s in vec["sectors"]],
        dtype=bool,
    )
    if only_open_sec:
        ui_mask &= ~sec_blocked_arr

    # 五道量化濾網向量化布林遮罩
    finite_ok = (
        np.isfinite(ma60)
        & np.isfinite(ma20_5d_ago)
        & np.isfinite(bias_10)
        & np.isfinite(bias_60)
    )
    f1 = (
        (close_px > ma60)
        & (close_px > ma5)
        & (close_px > ma10)
        & (close_px > ma20)
    )
    f2 = ma20 > ma20_5d_ago
    f3 = vol_ma20 >= CONFIG["min_avg_vol_shares"]
    f4 = (
        (bias_10 >= 0.0)
        & (bias_10 <= CONFIG["max_bias_10ma"])
        & (bias_60 >= 0.0)
        & (bias_60 <= CONFIG["max_bias_60ma"])
    )
    base_watch_mask = ui_mask & finite_ok & f1 & f2 & f3 & f4

    is_black_k = (close_px < open_px) & (
        daily_chg > -0.095
    )
    not_limit_move = (daily_chg > -0.095) & (
        daily_chg < 0.095
    )
    # 停損價依台股升降單位無條件捨去對齊（不墊高風險）
    init_stop = align_tw_tick_array(
        np.maximum(low_5d, ma20), mode="floor"
    )
    stop_dist_pct = np.where(
        close_px > 0,
        (close_px - init_stop) / close_px,
        np.nan,
    )
    valid_stop = (
        (stop_dist_pct >= CONFIG["min_stop_pct"])
        & (stop_dist_pct <= CONFIG["max_stop_pct"])
        & (close_px >= init_stop)
    )

    pass_mask = (
        base_watch_mask
        & is_black_k
        & not_limit_move
        & valid_stop
    )
    watch_only_mask = base_watch_mask & (~pass_mask)

    def _build_rows_from_indices(
        indices_arr, include_fail_reason: bool = False
    ) -> list:
        rows = []
        for idx_r in indices_arr:
            c_px = float(close_px[idx_r])
            stp_px = round_tw_tick(
                float(init_stop[idx_r]), mode="floor"
            )
            rps = c_px - stp_px
            buf_risk = rps + (
                c_px * CONFIG["tax_fee_buffer"]
            )
            raw_sh = (
                math.floor(risk_1r / buf_risk)
                if buf_risk > 0
                else 0
            )
            cap_sh = (
                math.floor(max_pos_amt / c_px)
                if c_px > 0
                else 0
            )
            cash_sh = math.floor(
                max(0.0, cash_avail - 1.0)
                / (c_px * (1.0 + CONFIG["fee_rate"]))
            )
            buy_sh = min(raw_sh, cap_sh, cash_sh)
            while (
                buy_sh > 0
                and calc_buy_detail(c_px, buy_sh)[
                    "total_cost"
                ]
                > cash_avail
            ):
                buy_sh -= 1

            b_info = calc_buy_detail(c_px, buy_sh)
            k_lbl = classify_kline(
                float(open_px[idx_r]),
                float(high_px[idx_r]),
                float(low_px[idx_r]),
                c_px,
                float(prev_close[idx_r]),
            )

            row_dict = {
                "報價日期": str(bar_dates[idx_r]),
                "代號": str(vec["codes"][idx_r]),
                "名稱": str(vec["names"][idx_r]),
                "所屬族群": str(vec["sectors"][idx_r]),
                "族群風控": (
                    "⛔已持有"
                    if sec_blocked_arr[idx_r]
                    else "✅可開倉"
                ),
                "最新成交價": round(c_px, 2),
                "漲跌幅(%)": round(
                    float(daily_chg[idx_r]) * 100.0, 2
                ),
                "當日K線型態": k_lbl,
            }

            if include_fail_reason:
                reasons = []
                if not not_limit_move[idx_r]:
                    reasons.append("漲跌停鎖死/限制")
                elif not is_black_k[idx_r]:
                    reasons.append("非實體黑K")
                if c_px < stp_px:
                    reasons.append("跌破初始停損")
                elif (
                    stop_dist_pct[idx_r]
                    < CONFIG["min_stop_pct"]
                ):
                    reasons.append(
                        f"停損距<{CONFIG['min_stop_pct']*100:.1f}%"
                    )
                elif (
                    stop_dist_pct[idx_r]
                    > CONFIG["max_stop_pct"]
                ):
                    reasons.append(
                        f"停損距>{CONFIG['max_stop_pct']*100:.1f}%"
                    )
                row_dict["未通過原因"] = (
                    "、".join(reasons) if reasons else "未達標"
                )

            row_dict.update({
                "20日報酬(%)": round(
                    float(roc_20[idx_r]) * 100.0, 2
                ),
                "10MA乖離(%)": round(
                    float(bias_10[idx_r]) * 100.0, 2
                ),
                "60MA乖離(%)": round(
                    float(bias_60[idx_r]) * 100.0, 2
                ),
                "20日均量(張)": int(
                    vol_ma20[idx_r] // 1000
                ),
                "初始停損價": stp_px,
                "停損距離(%)": round(
                    float(stop_dist_pct[idx_r]) * 100.0, 2
                ),
                "建議股數": int(buy_sh),
                "預估手續費": int(b_info["fee"]),
                "含費總扣款": int(b_info["total_cost"]),
            })
            rows.append(row_dict)
        return rows

    passed_rows = _build_rows_from_indices(
        np.where(pass_mask)[0], include_fail_reason=False
    )
    watch_rows = _build_rows_from_indices(
        np.where(watch_only_mask)[0], include_fail_reason=True
    )

    return (
        passed_rows,
        watch_rows,
        stale_stocks,
        ex_div_notes,
        gap_fill_stocks,
    )


def compute_initial_stop_for_holding(
    code: str,
    buy_p: float,
    entry_dt_str: str,
    stock_df_map: dict,
    etf_df: pd.DataFrame,
) -> tuple:
    """根據進場日期與買進價自動計算並對齊台股跳動單位 (鎖定進場日字串, 初始停損價)"""
    if code == "0050" and not etf_df.empty:
        low_e = round_tw_tick(
            float(etf_df.tail(15)["Low"].min()),
            mode="floor",
        )
        dt_e = (
            entry_dt_str
            if entry_dt_str
            else etf_df.index[-1].strftime("%Y-%m-%d")
        )
        return dt_e, low_e

    matched_t = next(
        (
            t
            for t in stock_df_map
            if strip_suffix(t) == code
        ),
        None,
    )
    if matched_t is None:
        dt_fb = (
            entry_dt_str
            if entry_dt_str
            else datetime.datetime.now(TW_TZ).strftime(
                "%Y-%m-%d"
            )
        )
        return dt_fb, round_tw_tick(
            buy_p * 0.95, mode="floor"
        )

    sdf = stock_df_map[matched_t]
    if "Low_5d" not in sdf.columns:
        sdf = add_indicators(sdf)

    target_dt = None
    if entry_dt_str:
        try:
            ts_in = pd.to_datetime(entry_dt_str)
            valid_idx = sdf.index[sdf.index <= ts_in]
            if not valid_idx.empty:
                target_dt = valid_idx[-1]
        except Exception:
            target_dt = None

    if target_dt is None:
        recent_sdf = sdf.tail(60)
        in_rng = recent_sdf[
            (recent_sdf["Low"] <= buy_p)
            & (recent_sdf["High"] >= buy_p)
        ]
        if not in_rng.empty:
            target_dt = in_rng.index[-1]
        else:
            target_dt = (
                (recent_sdf["Close"] - buy_p)
                .abs()
                .idxmin()
            )

    entry_row = sdf.loc[target_dt]
    raw_stop = max(
        float(entry_row["Low_5d"]),
        float(entry_row["MA20"]),
    )
    if pd.isna(raw_stop) or raw_stop >= buy_p * 0.985:
        init_stp = round_tw_tick(
            buy_p * 0.95, mode="floor"
        )
    else:
        init_stp = round_tw_tick(raw_stop, mode="floor")

    final_dt_str = (
        entry_dt_str
        if entry_dt_str
        else target_dt.strftime("%Y-%m-%d")
    )
    return final_dt_str, init_stp


# ==========================================================
# 6. 套用專業 CSS、試用通行驗證與側邊欄控制面板
# ==========================================================
inject_pro_css()

if not check_trial_access():
    st.stop()

fugle_api_key = get_fugle_api_key()

st.sidebar.markdown("### ⚡ 即時行情引擎控制")
prefer_fugle_mode = st.sidebar.toggle(
    "🚀 優先使用富果 Fugle 即時專線",
    value=bool(fugle_api_key),
    disabled=(not bool(fugle_api_key)),
    help=(
        "開啟後直接透過富果 API 抓取 200 檔全市場快照；"
        "試用版預設關閉富果專線並改用證交所即時／官方收盤報價。"
    ),
)
if not fugle_api_key:
    caption_api = (
        "🧪 試用版已鎖定使用免費證交所／櫃買報價源（保護開發者 API 額度）。"
        if TRIAL_MODE
        else "💡 尚未偵測到 Secrets 中的 `FUGLE_API_KEY`，目前以證交所即時與官方收盤為主。"
    )
    st.sidebar.caption(caption_api)

auto_refresh_10s = st.sidebar.toggle(
    "🔄 盤中自動刷新（每 10 秒）",
    value=False,
    help="自動更新行情看板、Stage 1/2 選股雷達與 Stage 3 即時出場決策總表，不干擾搜尋輸入與下方庫存帳本編輯。",
)
if st.sidebar.button(
    "🗄️ 重載 200 檔歷史日線基期",
    width="stretch",
    help="清除記憶體與當日磁碟快照，重新下載 200 檔歷史 K 線。",
):
    clear_disk_hist_cache()
    fetch_historical_base_data.clear()
    fetch_realtime_quotes_cached.clear()
    _fetch_all_official_eod_raw.clear()
    _fetch_all_official_eod_safe.clear()
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.markdown("### 🏦 國泰證券交割與風控中心")
st.sidebar.number_input(
    "帳戶原始總資金（固定本金｜不隨漲跌或平倉變動）",
    min_value=0,
    step=1000,
    key="base_cash_widget",
    on_change=_sync_base_cash_from_widget,
    help="固定記錄您的初始投入本金；已實現損益將由帳本自動累計，不會改動此欄位。",
)

sidebar_metrics_box = st.sidebar.empty()

st.sidebar.markdown("---")
st.sidebar.markdown("### 🛡️ 倉位與族群風控鎖定")
sidebar_sector_lock_box = st.sidebar.empty()

manual_held_sectors = st.sidebar.multiselect(
    "額外手動排除細分族群",
    options=ALL_SECTORS,
    default=[],
    key="sidebar_manual_sectors",
)

has_holdings_init = (
    len(st.session_state["saved_holdings"]) > 0
)
if has_holdings_init:
    st.session_state["sidebar_empty_acct_chk"] = False

is_empty_account_chk = st.sidebar.checkbox(
    "帳戶完全空手（啟用 Stage 1 0050 偵測）",
    value=(not has_holdings_init),
    disabled=has_holdings_init,
    key="sidebar_empty_acct_chk",
)
is_empty_account = (
    False if has_holdings_init else is_empty_account_chk
)

st.sidebar.markdown("---")
with st.sidebar.expander(
    "💾 買賣資料備份與還原", expanded=False
):
    backup_payload = json.dumps(
        {
            "base_cash": int(
                st.session_state["saved_base_cash"]
            ),
            "holdings": st.session_state["saved_holdings"],
            "trade_history": st.session_state[
                "trade_history"
            ],
        },
        ensure_ascii=False,
        indent=2,
    )
    st.download_button(
        "📥 下載完整帳務備份 (.json)",
        data=backup_payload.encode("utf-8"),
        file_name=f"portfolio_backup_{datetime.datetime.now(TW_TZ).strftime('%Y%m%d')}.json",
        mime="application/json",
        width="stretch",
        key="dl_json_btn",
    )

    if st.session_state["trade_history"]:
        csv_bytes = (
            pd.DataFrame(st.session_state["trade_history"])
            .to_csv(index=False)
            .encode("utf-8-sig")
        )
        st.download_button(
            "📊 匯出買賣損益明細 (.csv)",
            data=csv_bytes,
            file_name=f"trade_pnl_{datetime.datetime.now(TW_TZ).strftime('%Y%m%d')}.csv",
            mime="text/csv",
            width="stretch",
            key="dl_csv_btn",
        )

    uploaded_backup = st.file_uploader(
        "📤 上傳備份檔 (.json) 還原",
        type=["json"],
        key="restore_json_uploader",
    )
    if uploaded_backup is not None:
        if st.button(
            "✅ 確認覆蓋還原資料",
            width="stretch",
            key="confirm_restore_btn",
        ):
            try:
                restored = json.loads(
                    uploaded_backup.getvalue().decode(
                        "utf-8"
                    )
                )
                r_cash = int(
                    restored.get("base_cash", 306564)
                )
                r_hold = [
                    normalize_holding_record(x)
                    for x in restored.get("holdings", [])
                ]
                r_hist = restored.get("trade_history", [])
                st.session_state["saved_base_cash"] = r_cash
                st.session_state["base_cash_widget"] = r_cash
                st.session_state["saved_holdings"] = r_hold
                st.session_state["trade_history"] = r_hist
                st.session_state["editor_version"] += 1
                persist_state(r_cash, r_hold, r_hist)
                st.rerun()
            except Exception as err:
                record_bug_error("備份檔還原", err)

# 試用版側邊欄抓蟲占位框（主畫面執行完畢後填入最新狀態快照）
sidebar_trial_box = st.sidebar.empty()

try:
    with st.spinner(
        f"正在載入 {TOTAL_UNIVERSE} 檔歷史均線基期與向量快照..."
    ):
        (
            taiex_hist,
            etf_hist,
            stock_hist_dict,
            universe_vectors,
            missing_list,
            hist_sync_time,
        ) = fetch_historical_base_data()
except Exception as hist_exc:
    record_bug_error("歷史日線基期載入", hist_exc)
    st.stop()

if taiex_hist.empty:
    st.error("無法取得加權指數歷史數據，請點擊左側「重載歷史日線基期」重試。")
    st.stop()


# ==========================================================
# 7. 觀察池篩選控制列（獨立於 10 秒自動輪詢外防止打字中斷）
# ==========================================================
flt_c1, flt_c2, flt_c3 = st.columns([2, 2, 2])
kw_filter_val = flt_c1.text_input(
    "🔍 搜尋股票代號或名稱",
    placeholder="例如：2330 或 台積電",
    key="radar_kw_input",
).strip()
sec_filter_val = flt_c2.selectbox(
    "🏭 篩選細分族群",
    options=["全部族群"] + ALL_SECTORS,
    key="radar_sec_sel",
)
only_open_sec_val = flt_c3.checkbox(
    "✅ 僅顯示可開倉族群（排除已持有族群）",
    value=False,
    key="radar_open_only_chk",
)


# ==========================================================
# 8. 局部自動刷新工作區（大盤儀表 ＋ Stage 1/2 向量雷達 ＋ Stage 3 出場監控）
# ==========================================================
@st.fragment(run_every=10 if auto_refresh_10s else None)
def render_live_monitoring_fragment(
    kw_filter: str,
    sec_filter: str,
    only_open_sec: bool,
):
    try:
        extra_codes_set = set()
        held_codes_set = set()
        for item in st.session_state["saved_holdings"]:
            if item.get("代號"):
                c_h = strip_suffix(item["代號"])
                extra_codes_set.add(c_h)
                held_codes_set.add(c_h)
        for tr in st.session_state["trade_history"]:
            if tr.get("代號"):
                extra_codes_set.add(strip_suffix(tr["代號"]))

        (
            live_map,
            fetch_time,
            quote_source,
            live_active,
            txf_info,
        ) = fetch_realtime_quotes_cached(
            tuple(sorted(extra_codes_set)),
            fugle_key=fugle_api_key,
            prefer_fugle=prefer_fugle_mode,
        )

        # 1. 僅對大盤、0050 與實際庫存股合成完整歷史 DataFrame
        taiex_base = taiex_hist.copy()
        live_taiex_dt = (
            pd.to_datetime(live_map["^TWII"]["date"])
            if "^TWII" in live_map
            else None
        )
        prev_trade_date = None
        if not taiex_base.empty:
            hist_dates = (
                taiex_base.index[
                    taiex_base.index < live_taiex_dt
                ]
                if live_taiex_dt is not None
                else taiex_base.index
            )
            if len(hist_dates) > 0:
                prev_trade_date = hist_dates[-1]

        if "^TWII" in live_map:
            taiex_base, _, _ = merge_live_bar(
                taiex_base, live_map["^TWII"], prev_trade_date
            )
        taiex = add_indicators(taiex_base)

        etf_base = etf_hist.copy()
        ex_div_notes = []
        if "0050" in live_map:
            etf_base, etf_gap, _ = merge_live_bar(
                etf_base, live_map["0050"], prev_trade_date
            )
            if etf_gap > 0:
                ex_div_notes.append(f"0050(-{etf_gap:.2f})")
        etf_df = add_indicators(etf_base)

        held_stock_dfs = {}
        for t_key, cdf in stock_hist_dict.items():
            c_code = strip_suffix(t_key)
            if c_code in held_codes_set:
                if c_code in live_map:
                    m_c, _, _ = merge_live_bar(
                        cdf, live_map[c_code], prev_trade_date
                    )
                else:
                    m_c = cdf
                held_stock_dfs[t_key] = add_indicators(m_c)

        # 自動補齊並鎖定尚未填寫進場日或初始停損價的庫存紀錄
        holdings_locked_updated = False
        for h_it in st.session_state["saved_holdings"]:
            if (
                not h_it.get("進場日期")
                or float(h_it.get("初始停損價", 0.0)) <= 0
            ):
                lk_dt, lk_stp = (
                    compute_initial_stop_for_holding(
                        h_it["代號"],
                        float(h_it["買進均價"]),
                        h_it.get("進場日期", ""),
                        held_stock_dfs,
                        etf_df,
                    )
                )
                if not h_it.get("進場日期"):
                    h_it["進場日期"] = lk_dt
                    holdings_locked_updated = True
                if float(h_it.get("初始停損價", 0.0)) <= 0:
                    h_it["初始停損價"] = lk_stp
                    holdings_locked_updated = True

        hist_name_updated = False
        for tr in st.session_state["trade_history"]:
            c_tr = strip_suffix(tr.get("代號", ""))
            old_nm = str(tr.get("名稱", "")).strip()
            if c_tr and (
                not old_nm
                or old_nm.startswith("代號")
                or old_nm.startswith("非")
            ):
                new_nm = resolve_stock_name(c_tr, live_map)
                if new_nm != old_nm:
                    tr["名稱"] = new_nm
                    hist_name_updated = True

        if holdings_locked_updated or hist_name_updated:
            persist_state(
                st.session_state["saved_base_cash"],
                st.session_state["saved_holdings"],
                st.session_state["trade_history"],
            )

        # 計算最新庫存估值與未實現損益
        total_buy_cost = 0
        calc_net_stock_val = 0
        calc_unrealized_net_pnl = 0
        auto_held_sectors = []
        unrealized_rows = []

        for item in st.session_state["saved_holdings"]:
            code = item["代號"]
            buy_p = float(item["買進均價"])
            sh = int(item["目前持有股數"])
            if code and buy_p > 0 and sh > 0:
                b_det = calc_buy_detail(buy_p, sh)
                total_buy_cost += b_det["total_cost"]
                s_name = resolve_stock_name(code, live_map)

                matched_t = next(
                    (
                        t
                        for t in held_stock_dfs
                        if strip_suffix(t) == code
                    ),
                    None,
                )
                if matched_t:
                    latest_px = float(
                        held_stock_dfs[matched_t].iloc[-1][
                            "Close"
                        ]
                    )
                    sec = STOCK_UNIVERSE[matched_t][1]
                    if sec not in auto_held_sectors:
                        auto_held_sectors.append(sec)
                elif code == "0050" and not etf_df.empty:
                    latest_px = float(etf_df.iloc[-1]["Close"])
                elif (
                    code in live_map
                    and live_map[code]["Close"] > 0
                ):
                    latest_px = float(live_map[code]["Close"])
                else:
                    latest_px = buy_p

                s_det = calc_sell_detail(code, latest_px, sh)
                u_pnl = (
                    s_det["net_proceeds"] - b_det["total_cost"]
                )
                u_roi = (
                    (u_pnl / b_det["total_cost"] * 100)
                    if b_det["total_cost"] > 0
                    else 0.0
                )

                calc_net_stock_val += s_det["net_proceeds"]
                calc_unrealized_net_pnl += u_pnl

                unrealized_rows.append({
                    "代號": code,
                    "名稱": s_name,
                    "進場日期": item.get("進場日期", "-"),
                    "持有股數": sh,
                    "買進均價": round(buy_p, 2),
                    "買進總成本": b_det["total_cost"],
                    "最新市價": round(latest_px, 2),
                    "預估賣出稅費": s_det["total_deduct"],
                    "預估稅後淨現值": s_det["net_proceeds"],
                    "稅後未實現損益": u_pnl,
                    "稅後報酬率(%)": round(u_roi, 2),
                })

        fixed_base_cash = int(
            st.session_state["saved_base_cash"]
        )
        total_realized_pnl = sum(
            int(x.get("稅後已實現損益", 0))
            for x in st.session_state["trade_history"]
            if x.get("類別") == "賣出"
        )
        realized_account_capital = (
            fixed_base_cash + total_realized_pnl
        )
        cash_avail = max(
            0, realized_account_capital - total_buy_cost
        )
        total_equity = cash_avail + calc_net_stock_val
        risk_1r = total_equity * CONFIG["risk_per_trade_pct"]
        max_pos_amt = total_equity * CONFIG["max_pos_pct"]

        held_sectors = sorted(
            list(
                set(auto_held_sectors)
                | set(manual_held_sectors)
            )
        )

        st.session_state["live_snapshot"] = {
            "etf_df": etf_df,
            "held_stock_dfs": held_stock_dfs,
            "live_map": live_map,
            "prev_trade_date": prev_trade_date,
            "total_buy_cost": total_buy_cost,
            "calc_unrealized_net_pnl": calc_unrealized_net_pnl,
            "unrealized_rows": unrealized_rows,
            "quote_source": quote_source,
            "fetch_time": fetch_time,
        }
      # 更新側邊欄動態指標
        with sidebar_metrics_box.container():
            c_s1, c_s2 = st.columns(2)
            c_s1.metric("可動用現金", f"{cash_avail:,}")
            c_s2.metric("庫存淨現值", f"{calc_net_stock_val:,}")
            st.metric(
                "帳戶預估總淨值（稅後）",
                f"{total_equity:,} 元",
                delta=(
                    f"已實現 {total_realized_pnl:+,} ｜ 未實現 {calc_unrealized_net_pnl:+,}"
                ),
            )
            c_r1, c_r2 = st.columns(2)
            c_r1.metric("單筆 1R (1.25%)", f"{risk_1r:,.0f}")
            c_r2.metric("單檔上限 (33%)", f"{max_pos_amt:,.0f}")
            actual_buy_cap = min(max_pos_amt, cash_avail)
            cap_note = (
                "（受限於剩餘現金）"
                if cash_avail < max_pos_amt
                else "（現金可買滿 33%）"
            )
            st.caption(
                f"💡 目前單檔實際可買上限：**{actual_buy_cap:,.0f} 元**{cap_note}"
            )
            with sidebar_sector_lock_box.container():
                if auto_held_sectors:
                    sec_str = "、".join(auto_held_sectors)
                    st.warning(f"🔒 已持倉自動排除：{sec_str}")

            latest_dt_ts = taiex.index[-1]
            latest_dt = latest_dt_ts.strftime("%Y-%m-%d")
            idx = taiex.iloc[-1]
            live_tick_time = live_map.get("^TWII", {}).get(
            "time", ""
        )
        # 2. 執行 NumPy 一維向量化選股掃描（< 2 ms）
        (
            passed_rows,
            watch_rows,
            stale_stocks,
            vec_ex_div_notes,
            gap_fill_stocks,
        ) = scan_stage2_vectorized(
            vec=universe_vectors,
            stock_hist_dict=stock_hist_dict,
            live_map=live_map,
            latest_dt_ts=latest_dt_ts,
            prev_trade_date=prev_trade_date,
            held_sectors=held_sectors,
            kw_filter=kw_filter,
            sec_filter=sec_filter,
            only_open_sec=only_open_sec,
            risk_1r=risk_1r,
            max_pos_amt=max_pos_amt,
            cash_avail=cash_avail,
        )
        ex_div_notes.extend(vec_ex_div_notes)

        pill_cls = "badge-live" if live_active else "badge-eod"
        tick_suffix = (
            f" ({live_tick_time})" if live_tick_time else ""
        )
        pill_txt = (
            f"🟢 {quote_source}{tick_suffix}"
            if live_active
            else f"🟡 {quote_source}"
        )
        auto_badge = (
            " ｜ 🔄 10秒自動輪詢中" if auto_refresh_10s else ""
        )
        missing_txt = (
            f" ｜ ⚠️ 暫缺：{', '.join(missing_list)}"
            if missing_list
            else ""
        )
        ex_div_txt = (
            f" ｜ ✂️ 除息基期校正：{', '.join(ex_div_notes[:5])}"
            if ex_div_notes
            else ""
        )
        ver_tag = (
            f"{APP_VERSION} 試用抓蟲版"
            if TRIAL_MODE
            else "v7.0 Pro 極致效能版"
        )

        top_c1, top_c2 = st.columns([5, 1])
        with top_c1:
            st.markdown(
                f"""
                <div class="terminal-banner">
                    <div class="terminal-title">📈 台股雙段順勢波段量化終端 <span style="font-size:0.95rem; color:#38bdf8;">{ver_tag}</span></div>
                    <div class="terminal-sub">
                        <span class="badge-pill {pill_cls}">{pill_txt}</span>
                        基準交易日：<b>{latest_dt}</b> ｜ 載入：<b>{len(stock_hist_dict)}/{TOTAL_UNIVERSE} 檔</b> ｜ 即時更新：<b>{fetch_time}</b>（基期 {hist_sync_time}）{auto_badge}{missing_txt}{ex_div_txt}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with top_c2:
            st.markdown(
                "<div style='height:18px'></div>",
                unsafe_allow_html=True,
            )
            if st.button(
                "⚡ 立即刷新報價",
                width="stretch",
                type="primary",
                key="fast_refresh_btn",
            ):
                fetch_realtime_quotes_cached.clear()
                _fetch_all_official_eod_raw.clear()
                _fetch_all_official_eod_safe.clear()
                st.rerun()

        if len(gap_fill_stocks) >= 5:
            st.info(
                f"ℹ️ 偵測到 {len(gap_fill_stocks)} 檔個股歷史基期落後一個交易日已自動平盤補齊，"
                "建議點擊左側「🗄️ 重載 200 檔歷史日線基期」以確保 5 日低點完全精準。"
            )

        bull_switch = (
            (idx["Close"] > idx["MA5"])
            and (idx["Close"] > idx["MA10"])
            and (idx["Close"] > idx["MA20"])
            and (idx["MA5"] > idx["MA10"])
        )

        idx_chg = float(idx["Close"] - idx["Prev_Close"])
        idx_chg_pct = (
            (idx_chg / float(idx["Prev_Close"]) * 100)
            if float(idx["Prev_Close"]) > 0
            else 0.0
        )

        col1, col2, col3, col4, col5, col6 = st.columns(6)
        col1.metric(
            "加權指數 (TAIEX)",
            f"{idx['Close']:,.2f}",
            f"{idx_chg:+.2f} ({idx_chg_pct:+.2f}%)",
        )
        if txf_info:
            spread = txf_info["price"] - float(idx["Close"])
            col2.metric(
                f"{txf_info['name']} ({txf_info['session']})",
                f"{txf_info['price']:,.0f}",
                f"{txf_info['diff']:+.0f} (價差 {spread:+.0f})",
            )
        else:
            col2.metric(
                "台指期近月", "暫無報價", "非交易時段或連線逾時"
            )

        col3.metric("5MA (週線)", f"{idx['MA5']:,.2f}")
        col4.metric("10MA (雙週線)", f"{idx['MA10']:,.2f}")
        col5.metric("20MA (月線)", f"{idx['MA20']:,.2f}")
        col6.metric("60MA (季線)", f"{idx['MA60']:,.2f}")

        if bull_switch:
            st.markdown(
                """
                <div class="regime-box regime-bull">
                    <b>🟢 大盤多頭綠燈開啟（允許右側個股開倉）</b><br>
                    指數同時站上 5MA / 10MA / 20MA 且 5MA &gt; 10MA ➔ 開放第二階段主流個股選股（每日限新開 1 倉、同細分族群限持 1 檔）。
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                """
                <div class="regime-box regime-bear">
                    <b>🔴 大盤多頭開關關閉（全面禁止新開個股倉位）</b><br>
                    指數未同時站上短中期均線或 5MA 未大於 10MA ➔ 嚴禁買進任何個股；僅在完全空手且觸發破底翻時啟用第一階段 0050 代打。
                </div>
                """,
                unsafe_allow_html=True,
            )

        # ------------------------------------------------------
        # 第一階段（Stage 1）：空頭破底翻 0050 代打檢核
        # ------------------------------------------------------
        render_stage_header(
            "🛡️ 第一階段（Stage 1）：空頭破底翻 0050 代打檢核",
            "適用條件：大盤紅燈 ＋ 帳戶完全空手",
        )

        if not etf_df.empty:
            etf_last = etf_df.iloc[-1]
            recent_taiex = taiex.tail(15)
            min_pos = int(recent_taiex["Low"].argmin())
            wave_low_idx = float(
                recent_taiex["Low"].iloc[min_pos]
            )
            wave_low_dt = recent_taiex.index[min_pos]
            wave_low_etf = round_tw_tick(
                float(etf_df.tail(15)["Low"].min()),
                mode="floor",
            )

            prior_hist = taiex.loc[:wave_low_dt].iloc[:-1]
            if len(prior_hist) >= 5:
                pre_break_20d_low = float(
                    prior_hist.tail(20)["Low"].min()
                )
                pre_break_10d_low = float(
                    prior_hist.tail(10)["Low"].min()
                )
            else:
                pre_break_20d_low = float(
                    idx["Prev_Low_20d"]
                )
                pre_break_10d_low = pre_break_20d_low

            bars_after_low = taiex.loc[wave_low_dt:].iloc[1:]
            no_new_low = len(bars_after_low)
            did_break_20d = wave_low_idx < pre_break_20d_low

            sig_a = (
                did_break_20d
                and (no_new_low <= 3)
                and (idx["Close"] > idx["Open"])
                and (idx["Close"] > pre_break_20d_low)
            )
            sig_b = (
                did_break_20d
                and (no_new_low >= 2)
                and (idx["Close"] > idx["MA5"])
            )

            c1, c2, c3, c4 = st.columns(4)
            c1.metric(
                "0050 最新成交價",
                f"{etf_last['Close']:.2f} 元",
            )
            c2.metric(
                "0050 本波最低 (停損點)",
                f"{wave_low_etf:.2f} 元",
            )
            c3.metric(
                "破底前 20 日低點",
                f"{pre_break_20d_low:,.2f}",
                f"10日頸線 {pre_break_10d_low:,.2f}",
            )
            c4.metric(
                "波段底後不破低天數",
                f"{no_new_low} 天",
                f"波段底 {wave_low_idx:,.2f}",
            )

            stop_dist_etf = (
                (etf_last["Close"] - wave_low_etf)
                / etf_last["Close"]
            )
            alloc_pct = CONFIG["etf_target_alloc_pct"]
            budget = total_equity * alloc_pct
            if stop_dist_etf > CONFIG["etf_max_stop_pct"]:
                budget = min(
                    total_equity * 0.48,
                    (2 * risk_1r) / max(0.01, stop_dist_etf),
                )
                note = (
                    f"⚠️ 停損距離 {stop_dist_etf*100:.2f}% "
                    "超過 5%，已自動啟動降載"
                )
            else:
                note = (
                    f"✅ 停損距離 {stop_dist_etf*100:.2f}% "
                    "（標準 80% 配置）"
                )

            denom_etf = etf_last["Close"] * (
                1.0 + CONFIG["fee_rate"]
            )
            etf_shares = (
                math.floor(min(budget, cash_avail) / denom_etf)
                if denom_etf > 0
                else 0
            )
            while (
                etf_shares > 0
                and calc_buy_detail(
                    etf_last["Close"], etf_shares
                )["total_cost"]
                > cash_avail
            ):
                etf_shares -= 1
            etf_buy = calc_buy_detail(
                etf_last["Close"], etf_shares
            )

            if (
                (sig_a or sig_b)
                and is_empty_account
                and not bull_switch
            ):
                st.warning(
                    f"""⚡ **觸發第一階段買進訊號！**
                    （訊號A={sig_a} / 訊號B={sig_b}）｜ {note}"""
                )
                st.info(
                    f"""👉 **下單指令**：買進 **0050 共 {etf_shares:,} 股**
                    （{etf_shares // 1000} 張 {etf_shares % 1000} 股），
                    成交價金 {etf_buy['gross']:,} 元＋買進手續費
                    {etf_buy['fee']:,} 元＝**總扣款 {etf_buy['total_cost']:,} 元**，
                    停損智慧單設 **{wave_low_etf:.2f} 元**。"""
                )
            else:
                st.caption(
                    f"檢核狀態：破20日低前提 = `{did_break_20d}` ｜ "
                    f"訊號 A（破底翻站回） = `{sig_a}` ｜ "
                    f"訊號 B（連2日不破低站上5MA） = `{sig_b}`"
                )

        # ------------------------------------------------------
        # 第二階段（Stage 2）：200 檔主流標的五道濾網掃描（向量化極速結果）
        # ------------------------------------------------------
        render_stage_header(
            f"🎯 第二階段（Stage 2）：{TOTAL_UNIVERSE} 檔主流標的五道濾網掃描",
            f"強制對齊大盤交易日 ({latest_dt}) ｜ 排序：近 20 日報酬率 (ROC_20)",
        )

        today_str = datetime.datetime.now(TW_TZ).strftime(
            "%Y-%m-%d"
        )
        opened_today = sorted(
            list(
                {
                    f"{h['代號']} {resolve_stock_name(h['代號'], live_map)}"
                    for h in st.session_state["saved_holdings"]
                    if str(h.get("進場日期", "")).strip()
                    == today_str
                }
                | {
                    f"{t['代號']} {resolve_stock_name(t['代號'], live_map)}"
                    for t in st.session_state["trade_history"]
                    if str(t.get("交易日期", "")).strip()
                    == today_str
                    and t.get("類別") == "買進"
                }
            )
        )
        if opened_today:
            st.error(
                f"🛑 **今日開倉額度已用罄（已進場：{', '.join(opened_today)}）**"
                " ➔ 依交易紀律（每日限新開 1 倉），今日禁止再開第 2 倉！"
            )

        if stale_stocks:
            st.warning(
                f"🛡️ 已自動隔離 {len(stale_stocks)} 檔資料未同步至 {latest_dt} 之舊報價標的："
                f"{', '.join(stale_stocks[:12])}"
                + (" ..." if len(stale_stocks) > 12 else "")
            )

        stage2_col_cfg = {
            "最新成交價": st.column_config.NumberColumn(
                "最新成交價", format="%.2f"
            ),
            "漲跌幅(%)": st.column_config.NumberColumn(
                "漲跌幅(%)", format="%.2f"
            ),
            "20日報酬(%)": st.column_config.NumberColumn(
                "20日報酬(%)", format="%.2f"
            ),
            "10MA乖離(%)": st.column_config.NumberColumn(
                "10MA乖離(%)", format="%.2f"
            ),
            "60MA乖離(%)": st.column_config.NumberColumn(
                "60MA乖離(%)", format="%.2f"
            ),
            "20日均量(張)": st.column_config.NumberColumn(
                "20日均量(張)", format="%d"
            ),
            "初始停損價": st.column_config.NumberColumn(
                "初始停損價", format="%.2f"
            ),
            "停損距離(%)": st.column_config.NumberColumn(
                "停損距離(%)", format="%.2f"
            ),
            "建議股數": st.column_config.NumberColumn(
                "建議股數", format="%d"
            ),
            "預估手續費": st.column_config.NumberColumn(
                "預估手續費", format="%d"
            ),
            "含費總扣款": st.column_config.NumberColumn(
                "含費總扣款", format="%d"
            ),
        }

        st.markdown(
            f"##### ✅ 完全通過五道濾網之合格候選股（共 {len(passed_rows)} 檔）"
        )
        if passed_rows:
            df_pass = pd.DataFrame(passed_rows).sort_values(
                by="20日報酬(%)", ascending=False
            )
            if not bull_switch:
                st.warning(
                    "⚠️ 目前大盤為紅燈關閉狀態，以下標的僅供列入觀察，嚴禁下單買進！"
                )
            st.dataframe(
                df_pass,
                width="stretch",
                hide_index=True,
                column_config=stage2_col_cfg,
                key="df_stage2_pass",
            )
        else:
            st.info(
                "目前無同時符合五道濾網（含實體收黑與 3.5%~8.0% 停損距離）之標的。"
            )

        st.markdown(
            f"##### 👀 準候選觀察池（已過四均線與乖離濾網，共 {len(watch_rows)} 檔）"
        )
        if watch_rows:
            df_watch = pd.DataFrame(watch_rows).sort_values(
                by="20日報酬(%)", ascending=False
            )
            st.dataframe(
                df_watch,
                width="stretch",
                hide_index=True,
                column_config=stage2_col_cfg,
                key="df_stage2_watch",
            )
        else:
            st.caption("目前篩選條件下無準候選觀察標的。")

        # ------------------------------------------------------
        # 第三階段（Stage 3）：庫存即時出場決策監控（隨盤中自動同步刷新）
        # ------------------------------------------------------
        render_stage_header(
            "⚖️ 第三階段（Stage 3）：庫存即時出場決策監控",
            "13:15 尾盤決策優先順序：先執行出場，再評估開新倉（隨盤中同步更新）",
        )

        h_m1, h_m2, h_m3, h_m4 = st.columns(4)
        h_m1.metric(
            "目前持有檔數",
            f"{len(st.session_state['saved_holdings'])} 檔",
        )
        h_m2.metric("庫存投入總成本", f"{total_buy_cost:,} 元")
        h_m3.metric(
            "庫存稅後淨現值", f"{calc_net_stock_val:,} 元"
        )
        h_m4.metric(
            "庫存稅後未實現損益",
            f"{calc_unrealized_net_pnl:+,} 元",
        )

        exit_results = []
        for item in st.session_state["saved_holdings"]:
            raw_code = item["代號"]
            buy_p = float(item["買進均價"])
            shares = int(item["目前持有股數"])
            entry_dt_str = str(item.get("進場日期", "")).strip()
            locked_stp = float(item.get("初始停損價", 0.0))
            is_halved = bool(item.get("已減碼", False))

            b_det = calc_buy_detail(buy_p, shares)
            exact_be = calc_exact_breakeven(
                raw_code, buy_p, shares
            )
            disp_name = resolve_stock_name(raw_code, live_map)

            if raw_code == "0050" and not etf_df.empty:
                er = etf_df.iloc[-1]
                curr_c = float(er["Close"])
                ma20_e = float(er["MA20"])
                low_e = round_tw_tick(
                    locked_stp
                    if locked_stp > 0
                    else float(etf_df.tail(15)["Low"].min()),
                    mode="floor",
                )
                s_det = calc_sell_detail(
                    "0050", curr_c, shares
                )
                net_pnl = (
                    s_det["net_proceeds"] - b_det["total_cost"]
                )
                net_roi = (
                    (net_pnl / b_det["total_cost"] * 100)
                    if b_det["total_cost"] > 0
                    else 0.0
                )

                if (
                    idx["Close"] > idx["MA60"]
                    and idx["MA20"] > idx["MA60"]
                ):
                    action = (
                        "🔄 大盤站穩季線且月線黃金交叉："
                        f"13:15 全數出清 {shares} 股切換至 Stage 2 個股"
                    )
                elif curr_c < low_e:
                    action = (
                        f"🚨 跌破鎖定破底停損（{low_e:.2f}）："
                        f"全數賣出 {shares} 股"
                    )
                elif (
                    curr_c < ma20_e
                    and idx["Close"] > idx["MA20"]
                ):
                    action = (
                        f"🚨 跌破 20MA（{ma20_e:.2f}）："
                        "13:15 轉弱全數出清"
                    )
                else:
                    action = (
                        f"🟢 代打續抱：盤前掛 {low_e:.2f} 元停損單，"
                        "觀察大盤季線切換"
                    )

                exit_results.append({
                    "代號": "0050",
                    "名稱": disp_name,
                    "進場日期": entry_dt_str or "-",
                    "持有股數": shares,
                    "買進均價": round(buy_p, 2),
                    "最新成交價": round(curr_c, 2),
                    "稅後未實現損益": (
                        f"{net_pnl:+,} ({net_roi:+.2f}%)"
                    ),
                    "鎖定初始停損": low_e,
                    "含稅損益兩平價": exact_be,
                    "目前有效防守價": low_e,
                    "尾盤決策指令(13:15)": action,
                })
                continue

            matched_t = next(
                (
                    t
                    for t in held_stock_dfs
                    if strip_suffix(t) == raw_code
                ),
                None,
            )
            if matched_t is None:
                fb_stop = round_tw_tick(
                    locked_stp
                    if locked_stp > 0
                    else buy_p * 0.95,
                    mode="floor",
                )
                live_c = (
                    float(live_map[raw_code]["Close"])
                    if raw_code in live_map
                    and live_map[raw_code]["Close"] > 0
                    else None
                )
                eval_px = live_c if live_c else buy_p
                s_det = calc_sell_detail(
                    raw_code, eval_px, shares
                )
                net_pnl = (
                    s_det["net_proceeds"] - b_det["total_cost"]
                )
                net_roi = (
                    (net_pnl / b_det["total_cost"] * 100)
                    if b_det["total_cost"] > 0
                    else 0.0
                )
                exit_results.append({
                    "代號": raw_code,
                    "名稱": disp_name,
                    "進場日期": entry_dt_str or "-",
                    "持有股數": shares,
                    "買進均價": round(buy_p, 2),
                    "最新成交價": (
                        round(live_c, 2) if live_c else "-"
                    ),
                    "稅後未實現損益": (
                        f"{net_pnl:+,} ({net_roi:+.2f}%)"
                        if live_c
                        else "-"
                    ),
                    "鎖定初始停損": fb_stop,
                    "含稅損益兩平價": exact_be,
                    "目前有效防守價": fb_stop,
                    "尾盤決策指令(13:15)": (
                        "⚠️ 非觀察池標的（已抓即時市價），請核對均線"
                    ),
                })
                continue

            s_name, _ = STOCK_UNIVERSE[matched_t]
            sdf = held_stock_dfs[matched_t]
            sr = sdf.iloc[-1]
            curr_c = float(sr["Close"])
            ma5 = float(sr["MA5"])
            ma10 = float(sr["MA10"])
            ma20 = float(sr["MA20"])

            s_det = calc_sell_detail(raw_code, curr_c, shares)
            net_pnl = (
                s_det["net_proceeds"] - b_det["total_cost"]
            )
            net_roi = (
                (net_pnl / b_det["total_cost"] * 100)
                if b_det["total_cost"] > 0
                else 0.0
            )

            if locked_stp > 0:
                init_stp = round_tw_tick(
                    locked_stp, mode="floor"
                )
            else:
                _, init_stp = compute_initial_stop_for_holding(
                    raw_code,
                    buy_p,
                    entry_dt_str,
                    held_stock_dfs,
                    etf_df,
                )

            if entry_dt_str:
                try:
                    post_df = sdf.loc[
                        pd.to_datetime(entry_dt_str):
                    ]
                    if post_df.empty:
                        post_df = sdf.tail(1)
                except Exception:
                    post_df = sdf.tail(1)
            else:
                post_df = sdf.tail(1)

            peak_p = max(
                float(post_df["High"].max()),
                float(post_df["Close"].max()),
                curr_c,
            )
            rps = buy_p - init_stp
            max_r = (peak_p - buy_p) / rps if rps > 0 else 0.0
            be_price = max(
                exact_be,
                round_tw_tick(
                    buy_p * CONFIG["breakeven_buffer"],
                    mode="ceil",
                ),
            )

            if not is_halved:
                eff_defense = init_stp
                if curr_c < init_stp:
                    action = (
                        f"🚨 觸發鎖定停損（跌破 {init_stp:.2f}）："
                        f"13:15 全數賣出 {shares} 股"
                    )
                elif max_r >= 1.0 and curr_c < ma10:
                    action = (
                        f"🚨 達 +1R 且破 10MA（{ma10:.2f}）："
                        f"13:15 全數賣出 {shares} 股"
                    )
                elif (
                    max_r >= 1.0
                    and curr_c < ma5
                    and shares >= 2
                ):
                    s_half = shares // 2
                    r_sh = shares - s_half
                    action = (
                        f"⚡ 達 +1R 且破 5MA（{ma5:.2f}）："
                        f"13:15 出一半 {s_half} 股；剩 {r_sh} 股"
                        f"明掛 {be_price:.2f} 元保本單"
                    )
                elif max_r >= 1.0:
                    action = (
                        f"🟢 已達 +{max_r:.2f}R（未破 5MA）："
                        f"全倉續抱，破 5MA（{ma5:.2f}）再出一半"
                    )
                else:
                    action = (
                        f"🛡️ 初始防守（最高 +{max_r:.2f}R）："
                        f"13:15 嚴守停損 {init_stp:.2f} 元"
                    )
            else:
                fl_px = max(init_stp, be_price)
                trail_ma = ma20 if max_r >= 2.0 else ma10
                trail_lbl = (
                    "20MA(+2R移動停利)"
                    if max_r >= 2.0
                    else "10MA"
                )
                eff_defense = max(
                    fl_px,
                    round_tw_tick(trail_ma, mode="floor"),
                )
                if curr_c < fl_px:
                    action = (
                        f"🚨 觸及保本底線（{fl_px:.2f}）："
                        f"剩餘 {shares} 股全出"
                    )
                elif curr_c < trail_ma:
                    action = (
                        f"🚨 跌破 {trail_lbl}（{trail_ma:.2f}）："
                        f"13:15 剩餘 {shares} 股全出"
                    )
                else:
                    action = (
                        f"🟢 半倉鎖利續抱（最高 +{max_r:.2f}R）："
                        f"盤前掛 {fl_px:.2f} 保本單，守 {trail_lbl}（{trail_ma:.2f}）"
                    )

            exit_results.append({
                "代號": raw_code,
                "名稱": s_name,
                "進場日期": entry_dt_str or "-",
                "持有股數": shares,
                "買進均價": round(buy_p, 2),
                "最新成交價": round(curr_c, 2),
                "稅後未實現損益": (
                    f"{net_pnl:+,} ({net_roi:+.2f}%)"
                ),
                "鎖定初始停損": init_stp,
                "含稅損益兩平價": be_price,
                "目前有效防守價": eff_defense,
                "尾盤決策指令(13:15)": action,
            })

        if exit_results:
            df_exit = pd.DataFrame(exit_results)

            def _highlight_exit_row(row):
                cmd = str(row.get("尾盤決策指令(13:15)", ""))
                if "🚨" in cmd:
                    return [
                        "background-color: rgba(239, 68, 68, 0.16)"
                    ] * len(row)
                if "⚡" in cmd:
                    return [
                        "background-color: rgba(245, 158, 11, 0.16)"
                    ] * len(row)
                return [""] * len(row)

            styled_exit = df_exit.style.apply(
                _highlight_exit_row, axis=1
            ).format(
                {
                    "買進均價": "{:.2f}",
                    "鎖定初始停損": "{:.2f}",
                    "含稅損益兩平價": "{:.2f}",
                    "目前有效防守價": "{:.2f}",
                }
            )
            st.dataframe(
                styled_exit,
                width="stretch",
                hide_index=True,
                key="df_stage3_exit",
            )
        else:
            st.info(
                "目前帳戶空手，尚無持有部位需要出場檢核。"
            )
    except Exception as frag_exc:
        record_bug_error("即時行情與選股掃描模組", frag_exc)


render_live_monitoring_fragment(
    kw_filter_val, sec_filter_val, only_open_sec_val
)


# ==========================================================
# 9. 互動編輯與帳本工作區（獨立於 10 秒自動輪詢外，確保打字輸入零中斷）
# ==========================================================
snap = st.session_state.get("live_snapshot")
if not snap:
    st.warning(
        "⚠️ 尚未取得即時行情快照，請點擊上方「⚡ 立即刷新報價」或展開左側「🐛 Bug 抓蟲回報器」檢視錯誤資訊。"
    )
else:
    etf_df = snap["etf_df"]
    held_stock_dfs = snap["held_stock_dfs"]
    live_map = snap["live_map"]
    prev_trade_date = snap["prev_trade_date"]
    total_buy_cost = snap["total_buy_cost"]
    calc_unrealized_net_pnl = snap["calc_unrealized_net_pnl"]
    unrealized_rows = snap["unrealized_rows"]

    tab_hold, tab_pnl, tab_spec = st.tabs([
        "📝 庫存登記與平倉執行（Stage 3 操作）",
        "📊 帳戶損益與帳本（Stage 4）",
        "📘 策略風控與費率規格",
    ])

    # ----------------------------------------------------------
    # 分頁一：Stage 3 庫存編輯與賣出平倉結算
    # ----------------------------------------------------------
    with tab_hold:
        ed_col, sell_col = st.columns([3, 2])

        with ed_col:
            st.markdown(
                "##### 📝 庫存登記與停損鎖定（初始停損填 0 將自動帶入並鎖定）"
            )
            with st.form("stage3_holdings_form"):
                editor_rows = (
                    st.session_state["saved_holdings"]
                    if st.session_state["saved_holdings"]
                    else [
                        {
                            "代號": "",
                            "買進均價": 0.0,
                            "目前持有股數": 0,
                            "進場日期": datetime.datetime.now(
                                TW_TZ
                            ).strftime("%Y-%m-%d"),
                            "初始停損價": 0.0,
                            "已減碼": False,
                        }
                    ]
                )
                default_holdings = pd.DataFrame(editor_rows)

                edited_holdings = st.data_editor(
                    default_holdings,
                    num_rows="dynamic",
                    width="stretch",
                    hide_index=True,
                    column_config={
                        "代號": st.column_config.TextColumn(
                            "代號", required=False
                        ),
                        "買進均價": st.column_config.NumberColumn(
                            "買進均價",
                            min_value=0.0,
                            format="%.2f",
                        ),
                        "目前持有股數": st.column_config.NumberColumn(
                            "持有股數", min_value=0, step=1
                        ),
                        "進場日期": st.column_config.TextColumn(
                            "進場日期 (YYYY-MM-DD)",
                            required=False,
                        ),
                        "初始停損價": st.column_config.NumberColumn(
                            "鎖定停損 (0=自動)",
                            min_value=0.0,
                            format="%.2f",
                        ),
                        "已減碼": st.column_config.CheckboxColumn(
                            "已減碼", default=False
                        ),
                    },
                    key=f"s3_ed_{st.session_state['editor_version']}",
                )

                auto_log_buy = st.checkbox(
                    "新增／加碼股數自動寫入買進交易紀錄（依表格進場日期入帳）",
                    value=True,
                )
                submitted = st.form_submit_button(
                    "💾 儲存庫存並鎖定風控參數",
                    width="stretch",
                    type="primary",
                )

            if submitted:
                try:
                    old_holdings = st.session_state[
                        "saved_holdings"
                    ]
                    old_qty_map = {}
                    old_cost_map = {}
                    for oh in old_holdings:
                        oc = strip_suffix(oh["代號"])
                        osh = int(oh["目前持有股數"])
                        opx = float(oh["買進均價"])
                        old_qty_map[oc] = (
                            old_qty_map.get(oc, 0) + osh
                        )
                        old_cost_map[oc] = (
                            old_cost_map.get(oc, 0.0) + opx * osh
                        )

                    cleaned = []
                    new_qty_map = {}
                    new_cost_map = {}
                    entry_date_map = {}
                    scaled_in_codes = []

                    for _, hrow in edited_holdings.iterrows():
                        raw_v = hrow.get("代號")
                        raw_code = (
                            ""
                            if pd.isna(raw_v)
                            else strip_suffix(raw_v)
                        )
                        bp_v = hrow.get("買進均價")
                        buy_p = (
                            0.0 if pd.isna(bp_v) else float(bp_v)
                        )
                        sh_v = hrow.get("目前持有股數")
                        shares = (
                            0
                            if pd.isna(sh_v)
                            else int(float(sh_v))
                        )
                        dt_v = hrow.get("進場日期")
                        in_dt = (
                            ""
                            if pd.isna(dt_v)
                            else str(dt_v).strip()
                        )
                        stp_v = hrow.get("初始停損價")
                        in_stp = (
                            0.0 if pd.isna(stp_v) else float(stp_v)
                        )
                        hv_v = hrow.get("已減碼")
                        in_hv = (
                            False if pd.isna(hv_v) else bool(hv_v)
                        )

                        if raw_code and buy_p > 0 and shares > 0:
                            if not in_dt or in_stp <= 0:
                                auto_dt, auto_stp = (
                                    compute_initial_stop_for_holding(
                                        raw_code,
                                        buy_p,
                                        in_dt,
                                        stock_hist_dict,
                                        etf_df,
                                    )
                                )
                                if not in_dt:
                                    in_dt = auto_dt
                                if in_stp <= 0:
                                    in_stp = auto_stp

                            cleaned.append({
                                "代號": raw_code,
                                "買進均價": round(buy_p, 2),
                                "目前持有股數": shares,
                                "進場日期": in_dt,
                                "初始停損價": round_tw_tick(
                                    in_stp, mode="floor"
                                ),
                                "已減碼": in_hv,
                            })
                            new_qty_map[raw_code] = (
                                new_qty_map.get(raw_code, 0)
                                + shares
                            )
                            new_cost_map[raw_code] = (
                                new_cost_map.get(raw_code, 0.0)
                                + buy_p * shares
                            )
                            entry_date_map[raw_code] = in_dt

                    scaled_in_set = {
                        c_chk
                        for c_chk, q_chk in new_qty_map.items()
                        if old_qty_map.get(c_chk, 0) > 0
                        and q_chk > old_qty_map[c_chk]
                    }
                    if scaled_in_set:
                        for c_item in cleaned:
                            if c_item["代號"] in scaled_in_set:
                                c_item["已減碼"] = False

                    today_str = datetime.datetime.now(
                        TW_TZ
                    ).strftime("%Y-%m-%d")

                    for n_code, n_sh in new_qty_map.items():
                        o_sh = old_qty_map.get(n_code, 0)
                        if o_sh > 0 and n_sh > o_sh:
                            scaled_in_codes.append(
                                f"{n_code}{resolve_stock_name(n_code, live_map)}"
                            )
                        if auto_log_buy and n_sh > o_sh:
                            add_sh = n_sh - o_sh
                            diff_val = (
                                new_cost_map[n_code]
                                - old_cost_map.get(n_code, 0.0)
                            )
                            est_px = (
                                round(diff_val / add_sh, 2)
                                if diff_val > 0
                                else round(
                                    new_cost_map[n_code] / n_sh,
                                    2,
                                )
                            )
                            b_rec = calc_buy_detail(est_px, add_sh)
                            log_dt = (
                                entry_date_map.get(n_code)
                                or today_str
                            )
                            st.session_state[
                                "trade_history"
                            ].append({
                                "交易日期": log_dt,
                                "類別": "買進",
                                "代號": n_code,
                                "名稱": resolve_stock_name(
                                    n_code, live_map
                                ),
                                "成交價": est_px,
                                "股數": add_sh,
                                "成交價金": b_rec["gross"],
                                "手續費": b_rec["fee"],
                                "證交稅": 0,
                                "收付淨額": -b_rec["total_cost"],
                                "買進成本": b_rec["total_cost"],
                                "稅後已實現損益": 0,
                                "報酬率(%)": 0.0,
                                "備註": (
                                    "庫存加碼自動記帳"
                                    if o_sh > 0
                                    else "庫存新增自動記帳"
                                ),
                            })

                    if scaled_in_codes:
                        st.session_state["pending_toast"] = (
                            f"⚠️ 偵測到加碼（{', '.join(scaled_in_codes)}），已自動重設「已減碼」狀態，"
                            "請確認「鎖定停損」是否需同步上移以控制單筆風險 <= 1R！"
                        )

                    st.session_state["saved_holdings"] = cleaned
                    st.session_state["editor_version"] += 1
                    persist_state(
                        st.session_state["saved_base_cash"],
                        cleaned,
                        st.session_state["trade_history"],
                    )
                    st.rerun()
                except Exception as hold_exc:
                    record_bug_error("庫存登記與停損鎖定", hold_exc)

        with sell_col:
            st.markdown("##### 💰 賣出平倉入帳結算")
            if st.session_state["saved_holdings"]:
                hold_opts = [
                    f"{h['代號']} {resolve_stock_name(h['代號'], live_map)} "
                    f"({h['目前持有股數']}股 @ {h['買進均價']})"
                    for h in st.session_state["saved_holdings"]
                ]
                sel_i = st.selectbox(
                    "選擇賣出庫存",
                    options=list(range(len(hold_opts))),
                    format_func=lambda i: hold_opts[i],
                    key="settle_sel_idx",
                )
                tgt_h = st.session_state["saved_holdings"][
                    sel_i
                ]

                with st.form("settle_sell_form"):
                    sell_sh_in = st.number_input(
                        "賣出股數",
                        min_value=1,
                        max_value=int(tgt_h["目前持有股數"]),
                        value=int(tgt_h["目前持有股數"]),
                        step=1,
                    )
                    sell_px_in = st.number_input(
                        "實際賣出成交價",
                        min_value=0.01,
                        value=float(tgt_h["買進均價"]),
                        step=0.05,
                        format="%.2f",
                    )
                    raise_stop_on_partial = st.checkbox(
                        "部分減碼後自動將鎖定停損上移至含稅保本價",
                        value=True,
                    )
                    settle_btn = st.form_submit_button(
                        "✅ 確認賣出並入帳現金",
                        width="stretch",
                    )

                if settle_btn:
                    try:
                        c_sold = tgt_h["代號"]
                        o_buy = float(tgt_h["買進均價"])
                        o_sh = int(tgt_h["目前持有股數"])
                        s_nm = resolve_stock_name(
                            c_sold, live_map
                        )

                        s_info = calc_sell_detail(
                            c_sold, sell_px_in, sell_sh_in
                        )
                        b_cost = calc_buy_detail(
                            o_buy, sell_sh_in
                        )["total_cost"]
                        r_pnl = s_info["net_proceeds"] - b_cost
                        r_roi = (
                            round((r_pnl / b_cost * 100), 2)
                            if b_cost > 0
                            else 0.0
                        )

                        upd_list = []
                        for idx_h, h_it in enumerate(
                            st.session_state["saved_holdings"]
                        ):
                            if idx_h == sel_i:
                                rem = o_sh - int(sell_sh_in)
                                if rem > 0:
                                    old_stp = float(
                                        h_it.get("初始停損價", 0.0)
                                    )
                                    new_stp = old_stp
                                    if raise_stop_on_partial:
                                        rem_be = max(
                                            calc_exact_breakeven(
                                                c_sold, o_buy, rem
                                            ),
                                            round_tw_tick(
                                                o_buy
                                                * CONFIG[
                                                    "breakeven_buffer"
                                                ],
                                                mode="ceil",
                                            ),
                                        )
                                        new_stp = max(
                                            old_stp, rem_be
                                        )
                                        st.session_state[
                                            "pending_toast"
                                        ] = (
                                            f"🛡️ {c_sold}{s_nm} 已減碼剩餘 {rem} 股，"
                                            f"鎖定停損已同步上移至保本價 {new_stp:.2f} 元！"
                                        )
                                    upd_list.append({
                                        "代號": c_sold,
                                        "買進均價": o_buy,
                                        "目前持有股數": rem,
                                        "進場日期": h_it.get(
                                            "進場日期", ""
                                        ),
                                        "初始停損價": new_stp,
                                        "已減碼": True,
                                    })
                            else:
                                upd_list.append(h_it)

                        st.session_state["trade_history"].append({
                            "交易日期": datetime.datetime.now(
                                TW_TZ
                            ).strftime("%Y-%m-%d"),
                            "類別": "賣出",
                            "代號": c_sold,
                            "名稱": s_nm,
                            "成交價": round(
                                float(sell_px_in), 2
                            ),
                            "股數": int(sell_sh_in),
                            "成交價金": s_info["gross"],
                            "手續費": s_info["fee"],
                            "證交稅": s_info["tax"],
                            "收付淨額": s_info["net_proceeds"],
                            "買進成本": b_cost,
                            "稅後已實現損益": r_pnl,
                            "報酬率(%)": r_roi,
                            "備註": f"平倉結算(買均 {o_buy:.2f})",
                        })

                        st.session_state[
                            "saved_holdings"
                        ] = upd_list
                        st.session_state["editor_version"] += 1
                        persist_state(
                            st.session_state["saved_base_cash"],
                            upd_list,
                            st.session_state["trade_history"],
                        )
                        st.rerun()
                    except Exception as sell_exc:
                        record_bug_error("賣出平倉入帳結算", sell_exc)
            else:
                st.caption("尚無庫存可執行賣出平倉。")

    # ----------------------------------------------------------
    # 分頁二：Stage 4 帳戶損益總表與買賣交易帳本
    # ----------------------------------------------------------
    with tab_pnl:
        render_stage_header(
            "📊 第四階段（Stage 4）：帳戶損益總表與買賣交易帳本",
            "完整核算國泰 2.8 折手續費與證交稅",
        )

        hist_list = st.session_state["trade_history"]
        sell_records = [
            x for x in hist_list if x.get("類別") == "賣出"
        ]
        total_realized_pnl = sum(
            int(x.get("稅後已實現損益", 0))
            for x in sell_records
        )
        win_trades = sum(
            1
            for x in sell_records
            if int(x.get("稅後已實現損益", 0)) > 0
        )
        win_rate_pct = (
            (win_trades / len(sell_records) * 100)
            if sell_records
            else 0.0
        )
        unrealized_roi_pct = (
            (calc_unrealized_net_pnl / total_buy_cost * 100)
            if total_buy_cost > 0
            else 0.0
        )
        total_cum_pnl = (
            calc_unrealized_net_pnl + total_realized_pnl
        )

        p_c1, p_c2, p_c3, p_c4 = st.columns(4)
        p_c1.metric(
            "庫存未實現淨損益（稅後）",
            f"{calc_unrealized_net_pnl:+,} 元",
            f"{unrealized_roi_pct:+.2f}%"
            if total_buy_cost > 0
            else "無庫存",
        )
        p_c2.metric(
            "累計已實現淨損益（稅後）",
            f"{total_realized_pnl:+,} 元",
            f"共 {len(sell_records)} 筆平倉",
        )
        p_c3.metric(
            "帳戶總累計淨損益",
            f"{total_cum_pnl:+,} 元",
        )
        p_c4.metric(
            "已平倉勝率",
            f"{win_rate_pct:.1f}%",
            f"{win_trades} 勝 / {len(sell_records) - win_trades} 負"
            if sell_records
            else "尚無平倉",
        )

        if sell_records:
            st.markdown("##### 📈 累計已實現淨損益成長曲線")
            df_chart = pd.DataFrame(sell_records).copy()
            df_chart["筆數序號"] = range(1, len(df_chart) + 1)
            df_chart["累計已實現損益(元)"] = df_chart[
                "稅後已實現損益"
            ].cumsum()
            st.area_chart(
                df_chart.set_index("筆數序號")[
                    "累計已實現損益(元)"
                ],
                height=220,
            )

        sub_unr, sub_real, sub_ledger = st.tabs([
            "📈 未實現損益表（目前庫存）",
            "💰 已實現損益表（平倉結算）",
            "📒 完整買進／賣出交易明細帳本",
        ])

        with sub_unr:
            if unrealized_rows:
                st.dataframe(
                    pd.DataFrame(unrealized_rows),
                    width="stretch",
                    hide_index=True,
                    key="df_stage4_unr",
                )
            else:
                st.info("目前帳戶空手，尚無未實現損益庫存。")

        with sub_real:
            if sell_records:
                df_real = pd.DataFrame(sell_records)[
                    [
                        "交易日期",
                        "代號",
                        "名稱",
                        "股數",
                        "買進成本",
                        "成交價",
                        "手續費",
                        "證交稅",
                        "收付淨額",
                        "稅後已實現損益",
                        "報酬率(%)",
                        "備註",
                    ]
                ].rename(
                    columns={
                        "股數": "賣出股數",
                        "成交價": "賣出成交價",
                        "收付淨額": "賣出淨入帳",
                    }
                )
                st.dataframe(
                    df_real.iloc[::-1],
                    width="stretch",
                    hide_index=True,
                    key="df_stage4_real",
                )
            else:
                st.info(
                    "尚無已實現損益紀錄；執行「賣出平倉入帳」或手動補登後將自動彙整於此。"
                )

        with sub_ledger:
            if hist_list:
                df_hist = pd.DataFrame(hist_list)
                st.dataframe(
                    df_hist.iloc[::-1],
                    width="stretch",
                    hide_index=True,
                    key="df_stage4_ledger",
                )
            else:
                st.info("目前尚無任何買進或賣出歷史紀錄。")

            with st.expander("➕ 手動補登歷史買進／賣出紀錄"):
                with st.form("manual_trade_log_form"):
                    mc1, mc2, mc3, mc4 = st.columns(4)
                    m_date = mc1.date_input(
                        "交易日期",
                        value=datetime.datetime.now(
                            TW_TZ
                        ).date(),
                    )
                    m_type = mc2.selectbox(
                        "交易類別", options=["買進", "賣出"]
                    )
                    m_code = mc3.text_input(
                        "股票代號 (如 2330)"
                    )
                    m_shares = mc4.number_input(
                        "成交股數",
                        min_value=1,
                        value=100,
                        step=1,
                    )

                    mc5, mc6, mc7 = st.columns([2, 2, 3])
                    m_price = mc5.number_input(
                        "成交單價",
                        min_value=0.01,
                        value=100.0,
                        step=0.05,
                        format="%.2f",
                    )
                    m_buy_avg = mc6.number_input(
                        "原買進均價（僅賣出需填）",
                        min_value=0.0,
                        value=0.0,
                        step=0.05,
                        format="%.2f",
                    )
                    m_note = mc7.text_input(
                        "備註說明", value="手動補登紀錄"
                    )

                    m_submit = st.form_submit_button(
                        "💾 寫入交易明細帳本",
                        width="stretch",
                    )

                if m_submit:
                    try:
                        c_clean = strip_suffix(m_code)
                        if c_clean:
                            nm_clean = resolve_stock_name(
                                c_clean, live_map
                            )
                            if m_type == "買進":
                                bd = calc_buy_detail(
                                    m_price, m_shares
                                )
                                rec_item = {
                                    "交易日期": m_date.strftime(
                                        "%Y-%m-%d"
                                    ),
                                    "類別": "買進",
                                    "代號": c_clean,
                                    "名稱": nm_clean,
                                    "成交價": round(
                                        float(m_price), 2
                                    ),
                                    "股數": int(m_shares),
                                    "成交價金": bd["gross"],
                                    "手續費": bd["fee"],
                                    "證交稅": 0,
                                    "收付淨額": -bd["total_cost"],
                                    "買進成本": bd["total_cost"],
                                    "稅後已實現損益": 0,
                                    "報酬率(%)": 0.0,
                                    "備註": m_note,
                                }
                            else:
                                sd = calc_sell_detail(
                                    c_clean, m_price, m_shares
                                )
                                ref_buy = (
                                    m_buy_avg
                                    if m_buy_avg > 0
                                    else m_price
                                )
                                bc = calc_buy_detail(
                                    ref_buy, m_shares
                                )["total_cost"]
                                rpnl = sd["net_proceeds"] - bc
                                rroi = (
                                    round((rpnl / bc * 100), 2)
                                    if bc > 0
                                    else 0.0
                                )
                                rec_item = {
                                    "交易日期": m_date.strftime(
                                        "%Y-%m-%d"
                                    ),
                                    "類別": "賣出",
                                    "代號": c_clean,
                                    "名稱": nm_clean,
                                    "成交價": round(
                                        float(m_price), 2
                                    ),
                                    "股數": int(m_shares),
                                    "成交價金": sd["gross"],
                                    "手續費": sd["fee"],
                                    "證交稅": sd["tax"],
                                    "收付淨額": sd[
                                        "net_proceeds"
                                    ],
                                    "買進成本": bc,
                                    "稅後已實現損益": rpnl,
                                    "報酬率(%)": rroi,
                                    "備註": m_note,
                                }

                            st.session_state[
                                "trade_history"
                            ].append(rec_item)
                            persist_state(
                                st.session_state["saved_base_cash"],
                                st.session_state["saved_holdings"],
                                st.session_state["trade_history"],
                            )
                            st.rerun()
                    except Exception as log_exc:
                        record_bug_error("手動補登歷史紀錄", log_exc)

            if hist_list:
                with st.expander("🗑️ 刪除誤記之單筆交易紀錄"):
                    del_opts = [
                        f"#{i+1} | {r['交易日期']} | {r['類別']} | "
                        f"{r['代號']} {r['名稱']} | {r['股數']}股 @ {r['成交價']}"
                        for i, r in enumerate(hist_list)
                    ]
                    del_idx = st.selectbox(
                        "選擇要刪除的紀錄",
                        options=list(range(len(del_opts))),
                        format_func=lambda i: del_opts[i],
                        key="del_hist_idx",
                    )
                    if st.button("確認刪除此筆紀錄"):
                        try:
                            st.session_state[
                                "trade_history"
                            ].pop(del_idx)
                            persist_state(
                                st.session_state["saved_base_cash"],
                                st.session_state["saved_holdings"],
                                st.session_state["trade_history"],
                            )
                            st.rerun()
                        except Exception as del_exc:
                            record_bug_error("刪除歷史紀錄", del_exc)

    # ----------------------------------------------------------
    # 分頁三：策略風控與費率規格速查
    # ----------------------------------------------------------
    with tab_spec:
        render_stage_header(
            "📘 策略風控參數與國泰證券費率規格表",
            "系統內建風控常數與每日 13:15 尾盤執行紀律",
        )
        sp_c1, sp_c2 = st.columns(2)
        with sp_c1:
            st.markdown("##### 🛡️ 資金風控與濾網參數")
            st.table(
                pd.DataFrame([
                    {"參數項目": "單筆最大風險 (1R)", "系統設定值": "帳戶總淨值 × 1.25%"},
                    {"參數項目": "單檔資金上限", "系統設定值": "帳戶總淨值 × 33.0%（最多約 3~4 檔）"},
                    {"參數項目": "開倉與分散鐵律", "系統設定值": "每日限新開 1 倉 ＋ 同細分族群限持 1 檔"},
                    {"參數項目": "20日均量流動性門檻", "系統設定值": ">= 800 張（800,000 股）"},
                    {"參數項目": "均線乖離率上限", "系統設定值": "10MA 乖離 <= 6.0% ｜ 60MA 乖離 <= 25.0%"},
                    {"參數項目": "初始停損距離區間", "系統設定值": "3.5% ～ 8.0%（進場時鎖定 max(5日低點, 20MA)）"},
                ])
            )
        with sp_c2:
            st.markdown("##### 💳 國泰證券 2.8 折交易稅費規格")
            st.table(
                pd.DataFrame([
                    {"費用項目": "電子下單手續費率", "系統設定值": "0.1425% × 2.8 折（約 0.0399%，最低 1 元）"},
                    {"費用項目": "一般個股證交稅", "系統設定值": "0.3%（賣出時無條件捨去至整數元）"},
                    {"費用項目": "ETF 證交稅 (0050)", "系統設定值": "0.1%（賣出時無條件捨去至整數元）"},
                    {"費用項目": "雙邊稅費風險緩衝", "系統設定值": "買進價 × 0.38%（預先納入 1R 股數計算）"},
                    {"參數項目": "保本智慧單基準", "系統設定值": "max(含稅損益兩平價, 買進均價 × 1.005)"},
                    {"費用項目": "Stage 1 0050 配置", "系統設定值": "標準 80%（停損距 > 5% 自動降載至 <= 48%）"},
                ])
            )


# ==========================================================
# 10. 渲染側邊欄「試用模擬沙盒 ＋ 🐛 Bug 抓蟲回報器」
# ==========================================================
if TRIAL_MODE:
    with sidebar_trial_box.container():
        st.markdown("---")
        err_logs = st.session_state.get("trial_error_logs", [])
        exp_title = (
            f"🐛 Bug 抓蟲回報器（已捕獲 {len(err_logs)} 個異常）"
            if err_logs
            else "🧪 試用沙盒與 🐛 Bug 回報器"
        )
        with st.expander(exp_title, expanded=True):
            c_demo1, c_demo2 = st.columns(2)
            if c_demo1.button(
                "📥 載入模擬帳本",
                width="stretch",
                help="一鍵填入含零股、未鎖停損股、非觀察池個股與歷史損益的測試資料",
                key="trial_load_demo_btn",
            ):
                cur_live = snap.get("live_map", {}) if snap else {}
                d_cash, d_hold, d_hist = build_trial_demo_portfolio(
                    stock_hist_dict, cur_live
                )
                st.session_state["saved_base_cash"] = d_cash
                st.session_state["_pending_base_cash"] = d_cash
                st.session_state["saved_holdings"] = d_hold
                st.session_state["trade_history"] = d_hist
                st.session_state["editor_version"] += 1
                st.session_state["pending_toast"] = (
                    "✅ 已載入動態模擬測試帳本（50萬本金＋3檔測試庫存＋4筆歷史紀錄）！"
                )
                st.rerun()

            if c_demo2.button(
                "🗑️ 清空重設沙盒",
                width="stretch",
                help="重置為 50 萬完全空手狀態（可測試 Stage 1 0050 偵測）",
                key="trial_reset_demo_btn",
            ):
                st.session_state["saved_base_cash"] = TRIAL_DEFAULT_CASH
                st.session_state["_pending_base_cash"] = TRIAL_DEFAULT_CASH
                st.session_state["saved_holdings"] = []
                st.session_state["trade_history"] = []
                st.session_state["trial_error_logs"] = []
                st.session_state["editor_version"] += 1
                st.session_state["pending_toast"] = (
                    "🔄 已重置為 500,000 元空手測試環境！"
                )
                st.rerun()

            st.caption(
                "📋 **建議測試項目**：① 載入模擬帳本看 Stage 3 出場指令 → "
                "② 測試「部分減碼」自動上移保本停損 → "
                "③ 新增非 200 檔冷門股 → ④ 測試手動補登賣出與備份還原。"
            )

            bug_note = st.text_area(
                "發現錯誤或計算異常？請描述操作步驟：",
                placeholder="例如：在 Stage 3 執行部分減碼後，有效防守價沒有同步更新...",
                height=85,
                key="trial_bug_desc_input",
            )

            diag_payload = {
                "app_version": APP_VERSION,
                "report_time_tw": datetime.datetime.now(TW_TZ).strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
                "env_info": {
                    "python": platform.python_version(),
                    "streamlit": st.__version__,
                    "pandas": pd.__version__,
                    "numpy": np.__version__,
                },
                "tester_description": bug_note,
                "runtime_status": {
                    "universe_loaded": f"{len(stock_hist_dict)}/{TOTAL_UNIVERSE}",
                    "missing_stocks": missing_list,
                    "quote_source": snap.get("quote_source") if snap else "N/A",
                    "last_fetch_time": snap.get("fetch_time") if snap else "N/A",
                    "active_filters": {
                        "keyword": kw_filter_val,
                        "sector": sec_filter_val,
                        "only_open_sector": only_open_sec_val,
                        "auto_refresh_10s": auto_refresh_10s,
                    },
                },
                "error_count": len(err_logs),
                "error_logs": err_logs,
                "session_ledger_snapshot": {
                    "base_cash": st.session_state.get("saved_base_cash"),
                    "holdings": st.session_state.get("saved_holdings", []),
                    "trade_history_count": len(
                        st.session_state.get("trade_history", [])
                    ),
                    "trade_history": st.session_state.get("trade_history", []),
                },
            }
            diag_json_str = json.dumps(
                diag_payload, ensure_ascii=False, indent=2
            )

            st.download_button(
                label="🐛 下載 Bug 診斷報告 (.json)",
                data=diag_json_str.encode("utf-8"),
                file_name=f"bug_report_{datetime.datetime.now(TW_TZ).strftime('%Y%m%d_%H%M%S')}.json",
                mime="application/json",
                width="stretch",
                type="primary" if err_logs else "secondary",
                key="download_bug_report_btn",
            )
