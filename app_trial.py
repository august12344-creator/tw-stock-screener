import os
import re
import glob
import json
import math
import time
import pickle
import hashlib
import threading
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

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

### ==========================================================
### 0. 試用版控管與安全隔離設定
### ==========================================================
APP_VERSION = "v7.2-Pro-Lite"
TRIAL_MODE = True
TRIAL_PASSCODE = "VIP888"   # 建議於部署平台 Secrets 設定 TRIAL_PASSCODE 覆蓋此預設值
ADMIN_PASSCODE = ""         # 選填：於 Secrets 設定 ADMIN_PASSCODE 可解鎖全域快取重載按鈕
TRIAL_EXPIRE_DATE = datetime.date(2026, 12, 31)  # 試用截止日期（台灣時間）
TRIAL_DEFAULT_CASH = 500000  # 試用者預設模擬本金

### ==========================================================
### 0.5 執行緒安全 HTTP 連線池（證交所／期交所／櫃買專用）
### ==========================================================
_THREAD_LOCAL = threading.local()


def get_twse_session() -> requests.Session:
    """為每個執行緒建立獨立且具備重試與連線池管理的證交所/期交所/櫃買 Session"""
    sess = getattr(_THREAD_LOCAL, "twse_session", None)
    if sess is None:
        sess = requests.Session()
        sess.verify = False
        retry_cfg = Retry(
            total=2,
            backoff_factor=0.3,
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


### ==========================================================
### 1. 網頁基本設定與策略常數（國泰證券 2.8 折精準費率）
### ==========================================================
st.set_page_config(
    page_title="台股量化波段交易終端 v7.2 Pro [精簡試用版]",
    page_icon="🧪",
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
ALL_SECTORS = sorted(list({v[1] for v in STOCK_UNIVERSE.values()}))
HIST_CACHE_PREFIX = ".hist_base_cache_lite_"


def _get_universe_hash() -> str:
    joined = ",".join(sorted(STOCK_UNIVERSE.keys()))
    return hashlib.md5(joined.encode("utf-8")).hexdigest()[:8]


### ==========================================================
### 2. 機構級量化交易終端 UI 樣式引擎（含頂部防裁切留白）
### ==========================================================
def inject_pro_css():
    st.markdown(
        """
        <style>
        header[data-testid="stHeader"] { background: transparent; }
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
    tag_html = f'<span class="stage-header-tag">{tag}</span>' if tag else ""
    st.markdown(
        f"""
        <div class="stage-header">
            <div class="stage-header-title">{title}</div>
            {tag_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


### ==========================================================
### 2.5 試用版權限閘門與模擬庫存沙盒
### ==========================================================
def _get_secret_or_env(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    env_val = os.environ.get(key, "").strip()
    return env_val if env_val else default


def check_trial_access() -> bool:
    """驗證試用截止日與通行碼，並顯示外部測試隔離提示橫幅"""
    if not TRIAL_MODE:
        return True

    today_tw = datetime.datetime.now(TW_TZ).date()
    if today_tw > TRIAL_EXPIRE_DATE:
        st.error(
            f"⛔ 本試用版（{APP_VERSION}）已於 {TRIAL_EXPIRE_DATE} 結束測試，"
            "請聯繫開發者取得最新正式版本。"
        )
        return False

    active_pwd = _get_secret_or_env("TRIAL_PASSCODE", TRIAL_PASSCODE)
    admin_pwd = _get_secret_or_env("ADMIN_PASSCODE", ADMIN_PASSCODE)

    if active_pwd or admin_pwd:
        if not st.session_state.get("trial_authenticated", False):
            _, mid_c, _ = st.columns([1, 2, 1])
            with mid_c:
                st.markdown(
                    f"""
                    <div class="terminal-banner">
                        <div class="terminal-title">🧪 台股量化波段交易終端｜精簡試用版</div>
                        <div class="terminal-sub">
                            版本：<b>{APP_VERSION}</b> ｜ 測試截止日：<b>{TRIAL_EXPIRE_DATE}</b><br>
                            多人測試隔離模式已啟用：每位測試者擁有獨立瀏覽器暫存空間，互不覆蓋。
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
                    typed = pwd_in.strip()
                    if admin_pwd and typed == admin_pwd:
                        st.session_state["trial_authenticated"] = True
                        st.session_state["is_admin"] = True
                        st.rerun()
                    elif active_pwd and typed == active_pwd:
                        st.session_state["trial_authenticated"] = True
                        st.session_state["is_admin"] = False
                        st.rerun()
                    else:
                        st.error("❌ 通行碼錯誤，請確認大小寫後重試。")
            return False

    st.info(
        f"🧪 **精簡試用版（{APP_VERSION}｜測試期限至 {TRIAL_EXPIRE_DATE}）**："
        "您的資金與庫存僅暫存於**目前瀏覽器分頁**（可於左側匯出 JSON 備份防重整遺失），"
        "或點擊左側「🧪 試用模擬庫存沙盒」一鍵載入擬真測試庫存體驗 Stage 3 出場決策。"
    )
    return True


def build_trial_demo_portfolio(
    stock_hist_dict: dict, live_map: dict = None
) -> tuple:
    """從真實歷史 K 線擷取實際交易日與收盤價，建立 100% 擬真測試庫存"""
    demo_cash = TRIAL_DEFAULT_CASH
    holdings = []

    df_2330 = stock_hist_dict.get("2330.TW")
    if df_2330 is not None and len(df_2330) >= 15:
        idx_1 = -8
        dt_1 = df_2330.index[idx_1].strftime("%Y-%m-%d")
        p_1 = round(float(df_2330["Close"].iloc[idx_1]), 2)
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
            "買進均價": p_1,
            "目前持有股數": sh_1,
            "進場日期": dt_1,
            "初始停損價": stp_1,
            "已減碼": False,
        })

    df_2317 = stock_hist_dict.get("2317.TW")
    if df_2317 is not None and len(df_2317) >= 10:
        idx_2 = -5
        dt_2 = df_2317.index[idx_2].strftime("%Y-%m-%d")
        p_2 = round(float(df_2317["Close"].iloc[idx_2]), 2)
        sh_2 = max(100, int(105000 // p_2))
        holdings.append({
            "代號": "2317",
            "買進均價": p_2,
            "目前持有股數": sh_2,
            "進場日期": dt_2,
            "初始停損價": 0.0,
            "已減碼": False,
        })

    df_2454 = stock_hist_dict.get("2454.TW")
    if df_2454 is not None and len(df_2454) >= 15:
        idx_3 = -10
        dt_3 = df_2454.index[idx_3].strftime("%Y-%m-%d")
        p_3 = round(float(df_2454["Close"].iloc[idx_3]), 2)
        stp_3 = round(p_3 * 0.94, 2)
        sh_3 = max(10, int(95000 // p_3))
        holdings.append({
            "代號": "2454",
            "買進均價": p_3,
            "目前持有股數": sh_3,
            "進場日期": dt_3,
            "初始停損價": stp_3,
            "已減碼": True,
        })

    holdings.append({
        "代號": "2880",
        "買進均價": 26.50,
        "目前持有股數": 1000,
        "進場日期": datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d"),
        "初始停損價": 0.0,
        "已減碼": False,
    })

    return demo_cash, holdings


### ==========================================================
### 3. 台股升降單位（Tick Size）、日期標準化與國泰 2.8 折精準稅費核算
### ==========================================================
def strip_suffix(code: str) -> str:
    return re.sub(r"\.TWO?$", "", str(code).strip().upper())


UNIVERSE_NAME_MAP = {strip_suffix(k): v[0] for k, v in STOCK_UNIVERSE.items()}
UNIVERSE_NAME_MAP["0050"] = "元大台灣50"

UNIVERSE_SECTOR_MAP = {strip_suffix(k): v[1] for k, v in STOCK_UNIVERSE.items()}
UNIVERSE_SECTOR_MAP["0050"] = "市值型ETF"


def resolve_stock_name(code: str, live_map: dict = None) -> str:
    c = strip_suffix(code)
    if c in UNIVERSE_NAME_MAP:
        return UNIVERSE_NAME_MAP[c]
    if live_map and c in live_map:
        n_str = str(live_map[c].get("name", "")).strip()
        if n_str:
            return n_str
    return f"代號{c}"


def resolve_stock_sector(code: str) -> str:
    c = strip_suffix(code)
    return UNIVERSE_SECTOR_MAP.get(c, "非觀察池標的")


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
            return pd.Timestamp(year=y, month=int(parts[1]), day=int(parts[2]))
        if "-" in s:
            parts = s.split("-")
            if len(parts) != 3:
                return None
            y = int(parts[0])
            if y < 1911:
                y += 1911
            return pd.Timestamp(year=y, month=int(parts[1]), day=int(parts[2]))
        if len(s) == 7 and s.isdigit():
            y = int(s[:3]) + 1911
            return pd.Timestamp(year=y, month=int(s[3:5]), day=int(s[5:7]))
        if len(s) == 8 and s.isdigit():
            return pd.Timestamp(year=int(s[:4]), month=int(s[4:6]), day=int(s[6:8]))
        return None
    except Exception:
        return None


def normalize_date_str(raw_dt) -> str:
    """標準化西元／民國／斜線日期為 YYYY-MM-DD"""
    s = str(raw_dt or "").strip()
    if not s or s in ("None", "nan", "NaT"):
        return ""
    parsed = _parse_roc_date(s)
    if parsed is not None:
        return parsed.strftime("%Y-%m-%d")
    try:
        return pd.to_datetime(s).strftime("%Y-%m-%d")
    except Exception:
        return s


def round_tw_tick(price: float, mode: str = "floor") -> float:
    """精準對齊台股升降單位 (Decimal 防浮點誤差)"""
    if price is None or price <= 0 or math.isnan(price):
        return 0.0
    d_px = Decimal(str(price))
    if d_px < Decimal("10"):
        tick = Decimal("0.01")
    elif d_px < Decimal("50"):
        tick = Decimal("0.05")
    elif d_px < Decimal("100"):
        tick = Decimal("0.1")
    elif d_px < Decimal("500"):
        tick = Decimal("0.5")
    elif d_px < Decimal("1000"):
        tick = Decimal("1.0")
    else:
        tick = Decimal("5.0")

    ratio = d_px / tick
    if mode == "floor":
        aligned = ratio.to_integral_value(rounding=ROUND_FLOOR) * tick
    elif mode == "ceil":
        aligned = ratio.to_integral_value(rounding=ROUND_CEILING) * tick
    else:
        aligned = ratio.to_integral_value(rounding=ROUND_HALF_UP) * tick
    return float(aligned)


def align_tw_tick_array(prices: np.ndarray, mode: str = "floor") -> np.ndarray:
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


def calc_buy_detail(price: float, shares: int) -> dict:
    if price <= 0 or shares <= 0:
        return {"gross": 0, "fee": 0, "total_cost": 0}
    gross = int(
        (Decimal(str(price)) * Decimal(str(shares))).to_integral_value(
            rounding=ROUND_HALF_UP
        )
    )
    raw_fee = Decimal(str(gross)) * Decimal(str(CONFIG["fee_rate"]))
    fee = max(
        CONFIG["min_fee"],
        int(raw_fee.to_integral_value(rounding=ROUND_FLOOR)),
    )
    return {
        "gross": gross,
        "fee": fee,
        "total_cost": gross + fee,
    }


def calc_sell_detail(code: str, price: float, shares: int) -> dict:
    if price <= 0 or shares <= 0:
        return {"gross": 0, "fee": 0, "tax": 0, "net_proceeds": 0}
    c = strip_suffix(code)
    gross = int(
        (Decimal(str(price)) * Decimal(str(shares))).to_integral_value(
            rounding=ROUND_HALF_UP
        )
    )
    raw_fee = Decimal(str(gross)) * Decimal(str(CONFIG["fee_rate"]))
    fee = max(
        CONFIG["min_fee"],
        int(raw_fee.to_integral_value(rounding=ROUND_FLOOR)),
    )
    tax_rate = (
        CONFIG["etf_tax_rate"]
        if (c.startswith("00") or c == "0050")
        else CONFIG["stock_tax_rate"]
    )
    raw_tax = Decimal(str(gross)) * Decimal(str(tax_rate))
    tax = int(raw_tax.to_integral_value(rounding=ROUND_FLOOR))
    return {
        "gross": gross,
        "fee": fee,
        "tax": tax,
        "net_proceeds": gross - fee - tax,
    }


def calc_exact_breakeven(code: str, buy_price: float, shares: int) -> float:
    """精算含買賣手續費與證交稅之損益兩平價（對齊升降單位進位）"""
    if buy_price <= 0 or shares <= 0:
        return 0.0
    c = strip_suffix(code)
    buy_cost = calc_buy_detail(buy_price, shares)["total_cost"]
    tax_rate = (
        CONFIG["etf_tax_rate"]
        if (c.startswith("00") or c == "0050")
        else CONFIG["stock_tax_rate"]
    )
    denom = shares * (1.0 - CONFIG["fee_rate"] - tax_rate)
    if denom <= 0:
        return round_tw_tick(buy_price * CONFIG["breakeven_buffer"], mode="ceil")
    raw_be = buy_cost / denom
    be_tick = round_tw_tick(raw_be, mode="ceil")
    while calc_sell_detail(c, be_tick, shares)["net_proceeds"] < buy_cost:
        be_tick = round_tw_tick(be_tick + 0.01, mode="ceil")
    return be_tick


def classify_kline(
    open_p: float,
    high_p: float,
    low_p: float,
    close_p: float,
    prev_close: float,
) -> str:
    chg = (close_p - prev_close) / prev_close if prev_close > 0 else 0.0
    if chg >= 0.095:
        if abs(close_p - high_p) < 1e-4 and abs(open_p - close_p) < 1e-4:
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


### ==========================================================
### 4. Session 狀態管理（瀏覽器分頁獨立沙盒）
### ==========================================================
def normalize_holding_record(raw_item: dict) -> dict:
    code = strip_suffix(raw_item.get("代號", ""))
    raw_price = raw_item.get("買進均價", 0.0)
    try:
        price = 0.0 if pd.isna(raw_price) else float(raw_price or 0.0)
    except Exception:
        price = 0.0

    raw_sh = raw_item.get("目前持有股數", raw_item.get("持有股數", 0))
    try:
        sh = 0 if pd.isna(raw_sh) else int(float(raw_sh or 0))
    except Exception:
        sh = 0

    entry_dt = normalize_date_str(raw_item.get("進場日期", ""))
    raw_stp = raw_item.get("初始停損價", 0.0)
    try:
        init_stp = 0.0 if pd.isna(raw_stp) else float(raw_stp)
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


def _sync_base_cash_from_widget():
    st.session_state["saved_base_cash"] = int(
        st.session_state.get("base_cash_widget", TRIAL_DEFAULT_CASH)
    )


if "saved_base_cash" not in st.session_state:
    st.session_state["saved_base_cash"] = TRIAL_DEFAULT_CASH
if "saved_holdings" not in st.session_state:
    st.session_state["saved_holdings"] = []
if "editor_version" not in st.session_state:
    st.session_state["editor_version"] = 0

if "_pending_base_cash" in st.session_state:
    pending_cash = int(st.session_state.pop("_pending_base_cash"))
    st.session_state["saved_base_cash"] = pending_cash
    st.session_state["base_cash_widget"] = pending_cash
elif "base_cash_widget" not in st.session_state:
    st.session_state["base_cash_widget"] = int(
        st.session_state["saved_base_cash"]
    )


### ==========================================================
### 5. 雙引擎數據核心：磁碟快取 ＋ 多源即時／盤後補齊 ＋ NumPy 向量化掃描
### ==========================================================
def clean_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        lvl0 = set(out.columns.get_level_values(0))
        if {"Open", "High", "Low", "Close"}.issubset(lvl0):
            out.columns = out.columns.get_level_values(0)
        else:
            out.columns = out.columns.get_level_values(-1)
    needed = ["Open", "High", "Low", "Close", "Volume"]
    for col in needed:
        if col not in out.columns:
            if col == "Volume":
                out[col] = 0.0
            else:
                return pd.DataFrame()
    out = out[needed].copy()
    for col in needed:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=["Open", "High", "Low", "Close"])
    out = out[out["Close"] > 0]
    out.index = pd.to_datetime(out.index).tz_localize(None)
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out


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


def _recent_month_tags(tw_now: datetime.datetime, n: int = 4) -> list:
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
        resp = get_twse_session().get(url, headers=headers, timeout=6)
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


def _fetch_one_twse_stock_month(stock_no: str, m_tag: str) -> list:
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
        resp = get_twse_session().get(url, headers=headers, timeout=6)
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


def _build_universe_vectors(stock_hist_dict: dict) -> dict:
    """將 200 檔歷史日線預聚合為 NumPy 一維陣列供毫秒級向量化掃描（含最後一日開盤價與日期）"""
    tickers = list(stock_hist_dict.keys())
    n = len(tickers)
    codes = np.array([strip_suffix(t) for t in tickers], dtype=object)
    names = np.array([STOCK_UNIVERSE[t][0] for t in tickers], dtype=object)
    sectors = np.array([STOCK_UNIVERSE[t][1] for t in tickers], dtype=object)
    hist_dates = np.empty(n, dtype=object)

    open_arr = np.zeros(n, dtype=np.float64)
    close_arr = np.zeros(n, dtype=np.float64)
    prev_close_arr = np.zeros(n, dtype=np.float64)
    ma5_arr = np.zeros(n, dtype=np.float64)
    ma10_arr = np.zeros(n, dtype=np.float64)
    ma20_arr = np.zeros(n, dtype=np.float64)
    ma20_prev5_arr = np.zeros(n, dtype=np.float64)
    ma60_arr = np.zeros(n, dtype=np.float64)
    low5_arr = np.zeros(n, dtype=np.float64)
    roc20_arr = np.zeros(n, dtype=np.float64)
    vol20_arr = np.zeros(n, dtype=np.float64)

    for i, t in enumerate(tickers):
        df = stock_hist_dict[t]
        o = df["Open"].to_numpy(dtype=np.float64)
        c = df["Close"].to_numpy(dtype=np.float64)
        l = df["Low"].to_numpy(dtype=np.float64)
        v = df["Volume"].to_numpy(dtype=np.float64)

        hist_dates[i] = df.index[-1].strftime("%Y-%m-%d")
        open_arr[i] = float(o[-1])
        close_arr[i] = float(c[-1])
        prev_close_arr[i] = float(c[-2]) if len(c) >= 2 else float(c[-1])
        ma5_arr[i] = float(np.mean(c[-5:]))
        ma10_arr[i] = float(np.mean(c[-10:]))
        ma20_arr[i] = float(np.mean(c[-20:]))
        ma20_prev5_arr[i] = (
            float(np.mean(c[-25:-5])) if len(c) >= 25 else ma20_arr[i]
        )
        ma60_arr[i] = float(np.mean(c[-60:]))
        low5_arr[i] = float(np.min(l[-5:]))
        c20_ref = float(c[-21]) if len(c) >= 21 else float(c[0])
        roc20_arr[i] = (
            (close_arr[i] - c20_ref) / c20_ref if c20_ref > 0 else 0.0
        )
        vol20_arr[i] = float(np.mean(v[-20:]))

    return {
        "codes": codes,
        "names": names,
        "sectors": sectors,
        "hist_dates": hist_dates,
        "open": open_arr,
        "close": close_arr,
        "prev_close": prev_close_arr,
        "ma5": ma5_arr,
        "ma10": ma10_arr,
        "ma20": ma20_arr,
        "ma20_prev5": ma20_prev5_arr,
        "ma60": ma60_arr,
        "low5": low5_arr,
        "roc20": roc20_arr,
        "vol20": vol20_arr,
    }


def clear_disk_hist_cache():
    for f_path in glob.glob(f"{HIST_CACHE_PREFIX}*.pkl"):
        try:
            os.remove(f_path)
        except Exception:
            pass


@st.cache_data(ttl=14400, show_spinner=False)
def fetch_historical_base_data():
    """分批防限流抓取大盤、0050 與 200 檔觀察池歷史日線（含當日獨立磁碟快照）"""
    tw_now = datetime.datetime.now(TW_TZ)
    u_hash = _get_universe_hash()
    cache_path = f"{HIST_CACHE_PREFIX}{tw_now.strftime('%Y%m%d')}_{u_hash}.pkl"

    if os.path.exists(cache_path):
        try:
            with open(cache_path, "rb") as f:
                cached_pkg = pickle.load(f)
            if (
                isinstance(cached_pkg, tuple)
                and len(cached_pkg) == 6
                and not cached_pkg[0].empty
                and len(cached_pkg[2]) >= int(TOTAL_UNIVERSE * 0.9)
            ):
                return cached_pkg
        except Exception:
            pass

    end_dt = (tw_now.date() + datetime.timedelta(days=2)).strftime("%Y-%m-%d")
    start_dt = (tw_now.date() - datetime.timedelta(days=180)).strftime("%Y-%m-%d")
    retry_start_dt = (tw_now.date() - datetime.timedelta(days=220)).strftime(
        "%Y-%m-%d"
    )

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

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        fut_taiex_list = [
            ex.submit(_fetch_one_twse_taiex_month, m) for m in month_tags
        ]
        fut_etf_list = [
            ex.submit(_fetch_one_twse_stock_month, "0050", m)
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
                time.sleep(0.5)

        taiex_rows = [r for f_t in fut_taiex_list for r in f_t.result()]
        etf_rows = [r for f_e in fut_etf_list for r in f_e.result()]

    if taiex_rows:
        df_t = pd.DataFrame(taiex_rows).set_index("Date")
        taiex_twse = df_t[~df_t.index.duplicated(keep="last")].sort_index()
    else:
        taiex_twse = pd.DataFrame()

    if etf_rows:
        df_e = pd.DataFrame(etf_rows).set_index("Date")
        etf_twse = df_e[~df_e.index.duplicated(keep="last")].sort_index()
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

    retry_tickers = [t for t in tickers if t not in stock_hist_dict]
    if retry_tickers:
        time.sleep(1.2)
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
                time.sleep(0.8)

    universe_vectors = _build_universe_vectors(stock_hist_dict)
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

    try:
        for old_f in glob.glob(f"{HIST_CACHE_PREFIX}*.pkl"):
            if old_f != cache_path:
                os.remove(old_f)
        tmp_pkl = f"{cache_path}.tmp"
        with open(tmp_pkl, "wb") as f:
            pickle.dump(result_pkg, f, protocol=pickle.HIGHEST_PROTOCOL)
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
        resp = get_twse_session().get(url, headers=headers, timeout=15)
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
            if "證券代號" not in fields or "收盤價" not in fields:
                continue
            i_code = fields.index("證券代號")
            i_name = fields.index("證券名稱") if "證券名稱" in fields else -1
            i_vol = fields.index("成交股數") if "成交股數" in fields else -1
            i_open = fields.index("開盤價") if "開盤價" in fields else -1
            i_high = fields.index("最高價") if "最高價" in fields else -1
            i_low = fields.index("最低價") if "最低價" in fields else -1
            i_close = fields.index("收盤價")
            i_sign = fields.index("漲跌(+/-)") if "漲跌(+/-)" in fields else -1
            i_diff = fields.index("漲跌價差") if "漲跌價差" in fields else -1

            for row in tbl.get("data", []):
                if len(row) <= i_close:
                    continue
                code = str(row[i_code]).strip()
                if not code:
                    continue
                c = _parse_num(row[i_close])
                if not c or c <= 0:
                    continue
                o = (_parse_num(row[i_open]) if i_open >= 0 else None) or c
                h = (_parse_num(row[i_high]) if i_high >= 0 else None) or c
                l = (_parse_num(row[i_low]) if i_low >= 0 else None) or c
                vol = (_parse_num(row[i_vol]) if i_vol >= 0 else None) or 0.0

                prev_c = c
                if i_diff >= 0:
                    diff_abs = _parse_num(row[i_diff])
                    raw_diff_str = str(row[i_diff]).strip()
                    if raw_diff_str in ("0.00", "0", "0.0"):
                        prev_c = c
                    elif diff_abs is not None:
                        sign_txt = (
                            re.sub(r"<[^>]+>", "", str(row[i_sign])).strip()
                            if i_sign >= 0
                            else ""
                        )
                        if "-" in sign_txt:
                            prev_c = round(c + diff_abs, 4)
                        elif "+" in sign_txt:
                            prev_c = round(c - diff_abs, 4)

                part[code] = {
                    "name": str(row[i_name]).strip() if i_name >= 0 else "",
                    "date": dt_str,
                    "time": "13:30:00",
                    "open": o,
                    "high": max(h, c, o),
                    "low": min(l, c, o),
                    "price": c,
                    "prev_close": prev_c,
                    "volume": vol,
                }
            if part:
                break
    except Exception:
        pass
    return part


def _fetch_tpex_web_quotes_fallback() -> dict:
    """櫃買中心官網盤後行情 JSON 備援端點（當 OpenAPI 逾時或失敗時自動接手）"""
    part = {}
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.tpex.org.tw/",
    }
    url = (
        "https://www.tpex.org.tw/web/stock/aftertrading/"
        "daily_close_quotes/stk_quote_result.php?l=zh-tw&o=json"
    )
    try:
        resp = get_twse_session().get(url, headers=headers, timeout=15)
        if resp.status_code != 200:
            return part
        payload = resp.json()
        raw_dt = payload.get("reportDate") or payload.get("date") or ""
        dt = _parse_roc_date(raw_dt)
        if not dt:
            return part
        dt_str = dt.strftime("%Y-%m-%d")

        rows = payload.get("aaData") or []
        if not rows and isinstance(payload.get("tables"), list):
            for tbl in payload["tables"]:
                if tbl.get("data"):
                    rows = tbl["data"]
                    break

        for row in rows:
            if not isinstance(row, list) or len(row) < 8:
                continue
            code = str(row[0]).strip()
            if not code or len(code) > 6:
                continue
            c = _parse_num(row[2])
            if not c or c <= 0:
                continue
            chg_val = _parse_signed_change(row[3])
            o = _parse_num(row[4]) or c
            h = _parse_num(row[5]) or c
            l = _parse_num(row[6]) or c
            vol = _parse_num(row[7]) or 0.0
            prev_c = (
                round(c - chg_val, 4)
                if (chg_val is not None and (c - chg_val) > 0)
                else c
            )
            part[code] = {
                "name": str(row[1]).strip(),
                "date": dt_str,
                "time": "13:30:00",
                "open": o,
                "high": max(h, c, o),
                "low": min(l, c, o),
                "price": c,
                "prev_close": prev_c,
                "volume": vol,
            }
    except Exception:
        pass
    return part


@st.cache_data(ttl=1800, show_spinner=False)
def _fetch_all_official_eod_raw() -> tuple:
    """無參數快取全市場證交所＋櫃買中心官方收盤快照，並回傳 (eod_map, tse_cnt, otc_cnt)"""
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
                timeout=15,
            )
            if resp.status_code == 200:
                for row in resp.json():
                    code = str(row.get("Code", "")).strip()
                    if not code:
                        continue
                    dt = _parse_roc_date(row.get("Date", ""))
                    c = _parse_num(row.get("ClosingPrice"))
                    o = _parse_num(row.get("OpeningPrice")) or c
                    h = _parse_num(row.get("HighestPrice")) or c
                    l = _parse_num(row.get("LowestPrice")) or c
                    vol = _parse_num(row.get("TradeVolume")) or 0.0
                    chg_val = _parse_signed_change(row.get("Change"))
                    prev_c = (
                        round(c - chg_val, 4)
                        if (
                            c is not None
                            and chg_val is not None
                            and (c - chg_val) > 0
                        )
                        else c
                    )
                    if dt and c and c > 0:
                        part[code] = {
                            "name": str(row.get("Name", "")).strip(),
                            "date": dt.strftime("%Y-%m-%d"),
                            "time": "13:30:00",
                            "open": o,
                            "high": max(h, c, o),
                            "low": min(l, c, o),
                            "price": c,
                            "prev_close": prev_c,
                            "volume": vol,
                        }
        except Exception:
            pass

        if len(part) < 800:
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
                timeout=15,
            )
            if resp.status_code == 200:
                for row in resp.json():
                    code = str(row.get("SecuritiesCompanyCode", "")).strip()
                    if not code:
                        continue
                    dt = _parse_roc_date(row.get("Date", ""))
                    c = _parse_num(row.get("Close"))
                    o = _parse_num(row.get("Open")) or c
                    h = _parse_num(row.get("High")) or c
                    l = _parse_num(row.get("Low")) or c
                    vol = _parse_num(row.get("TradingShares")) or 0.0
                    chg_val = _parse_signed_change(row.get("Change"))
                    prev_c = (
                        round(c - chg_val, 4)
                        if (
                            c is not None
                            and chg_val is not None
                            and (c - chg_val) > 0
                        )
                        else c
                    )
                    if dt and c and c > 0:
                        part[code] = {
                            "name": str(row.get("CompanyName", "")).strip(),
                            "date": dt.strftime("%Y-%m-%d"),
                            "time": "13:30:00",
                            "open": o,
                            "high": max(h, c, o),
                            "low": min(l, c, o),
                            "price": c,
                            "prev_close": prev_c,
                            "volume": vol,
                        }
        except Exception:
            pass

        if len(part) < 600:
            web_part = _fetch_tpex_web_quotes_fallback()
            for k_w, v_w in web_part.items():
                if k_w not in part:
                    part[k_w] = v_w
        return part

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        f_tse = ex.submit(_fetch_twse_eod)
        f_otc = ex.submit(_fetch_tpex_eod)
        tse_map = f_tse.result()
        otc_map = f_otc.result()

    eod_map = {}
    eod_map.update(tse_map)
    eod_map.update(otc_map)
    return eod_map, len(tse_map), len(otc_map)


@st.cache_data(ttl=25, show_spinner=False)
def _fetch_all_official_eod_safe() -> dict:
    """分別驗證上市與上櫃完整度，避免單邊逾時被快取鎖死"""
    eod_map, tse_cnt, otc_cnt = _fetch_all_official_eod_raw()
    if tse_cnt < 800 or otc_cnt < 600:
        _fetch_all_official_eod_raw.clear()
    return eod_map


def fetch_official_eod_snapshot(target_codes_tuple: tuple) -> dict:
    target_set = set(target_codes_tuple)
    all_eod = _fetch_all_official_eod_safe()
    return {k: v for k, v in all_eod.items() if k in target_set}


def fetch_twse_realtime_quotes_parallel(
    extra_codes_tuple: tuple = (), index_only: bool = False
) -> dict:
    """證交所／櫃買中心 MIS 單波全並行即時盤價（每批 45 檔防逾時）"""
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
            "|".join(channels[i : i + 45])
            for i in range(0, len(channels), 45)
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
            time.sleep(0.06 * b_idx)
        res = {}
        ts_ms = int(time.time() * 1000)
        url = (
            "https://mis.twse.com.tw/stock/api/"
            f"getStockInfo.jsp?ex_ch={batch_str}&json=1&delay=0&_={ts_ms}"
        )
        sess = get_twse_session()
        try:
            resp = sess.get(url, headers=headers, timeout=7.5)
            if resp.status_code != 200:
                return res
            payload = resp.json()
            for msg in payload.get("msgArray", []):
                code = str(msg.get("c", "")).strip()
                d_str = str(msg.get("d", "")).strip()
                stock_name = str(msg.get("n", "")).strip()
                if not code or len(d_str) != 8:
                    continue

                last_px = _p_px(msg.get("z"))
                open_px = _p_px(msg.get("o"))
                raw_y = _p_px(msg.get("y"))
                if last_px is None:
                    if code == "t00":
                        last_px = open_px or raw_y
                    else:
                        bids = str(msg.get("b", "")).split("_")
                        asks = str(msg.get("a", "")).split("_")
                        last_px = (
                            (_p_px(bids[0]) if bids else None)
                            or (_p_px(asks[0]) if asks else None)
                            or open_px
                            or raw_y
                        )
                if last_px is None:
                    continue

                open_px = open_px or last_px
                high_px = _p_px(msg.get("h")) or last_px
                low_px = _p_px(msg.get("l")) or last_px
                prev_y = raw_y or last_px

                try:
                    vol_lots = float(msg.get("v", 0))
                except Exception:
                    vol_lots = 0.0

                dt_fmt = f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:8]}"
                k_code = "^TWII" if code == "t00" else code
                res[k_code] = {
                    "name": stock_name,
                    "date": dt_fmt,
                    "time": str(msg.get("t", "")),
                    "open": open_px,
                    "high": max(high_px, last_px, open_px),
                    "low": min(low_px, last_px, open_px),
                    "price": last_px,
                    "prev_close": prev_y,
                    "volume": vol_lots if code == "t00" else vol_lots * 1000.0,
                }
        except Exception:
            pass
        return res

    live_map = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        for partial_map in executor.map(_query_one_batch, enumerate(batches)):
            live_map.update(partial_map)

    return live_map


@st.cache_data(ttl=25, show_spinner=False)
def _fetch_yf_5d_backfill(missing_yf_tuple: tuple) -> dict:
    """當官方端點在雲端有少數缺漏時，使用 Yahoo Finance 5 日線做最終補洞"""
    out = {}
    if not missing_yf_tuple:
        return out
    tickers = list(missing_yf_tuple)[:80]
    try:
        raw = yf.download(
            tickers,
            period="5d",
            interval="1d",
            group_by="ticker",
            auto_adjust=False,
            progress=False,
            threads=True,
        )
        if raw is None or raw.empty:
            return out
        for t in tickers:
            sub = pd.DataFrame()
            if isinstance(raw.columns, pd.MultiIndex):
                if t in raw.columns.get_level_values(0):
                    sub = raw[t]
            elif len(tickers) == 1:
                sub = raw
            cdf = clean_df(sub)
            if cdf.empty:
                continue
            last_r = cdf.iloc[-1]
            prev_r = cdf.iloc[-2] if len(cdf) >= 2 else last_r
            c_code = strip_suffix(t)
            out[c_code] = {
                "name": UNIVERSE_NAME_MAP.get(c_code, ""),
                "date": cdf.index[-1].strftime("%Y-%m-%d"),
                "time": "13:30:00",
                "open": float(last_r["Open"]),
                "high": float(last_r["High"]),
                "low": float(last_r["Low"]),
                "price": float(last_r["Close"]),
                "prev_close": float(prev_r["Close"]),
                "volume": float(last_r["Volume"]),
            }
    except Exception:
        pass
    return out


def _merge_newer_quotes(base_map: dict, incoming_map: dict):
    """僅在 incoming 日期較新（或同日但原資料無即時時間）時覆蓋，防止舊資料蓋掉新資料"""
    for k, v in incoming_map.items():
        if not v or float(v.get("price", 0.0) or 0.0) <= 0:
            continue
        if k not in base_map:
            base_map[k] = v
            continue
        old_dt = normalize_date_str(base_map[k].get("date", ""))
        new_dt = normalize_date_str(v.get("date", ""))
        if new_dt > old_dt:
            base_map[k] = v


def fetch_taifex_txf_front_month() -> dict:
    """抓取期交所台指期近月（日盤／夜盤）即時報價"""
    tw_now = datetime.datetime.now(TW_TZ)
    wd = tw_now.weekday()
    hhmm = tw_now.hour * 100 + tw_now.minute

    if (wd == 5 and hhmm > 505) or wd == 6 or (wd == 0 and hhmm < 840):
        return {}
    if (505 < hhmm < 840) or (1346 < hhmm < 1455):
        return {}

    if hhmm >= 1455 or hhmm <= 505:
        session_order = [("1", "夜盤"), ("0", "日盤")]
    else:
        session_order = [("0", "日盤"), ("1", "夜盤")]

    url = "https://mis.taifex.com.tw/futures/api/getQuoteList"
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
            resp = sess.post(url, json=payload, headers=headers, timeout=4.0)
            if resp.status_code != 200:
                continue
            data = resp.json()
            quotes = data.get("RtData", {}).get("QuoteList", [])

            for q in quotes:
                sym_id = str(q.get("SymbolID", "")).strip()
                disp_name = str(q.get("DispCName", "")).strip()

                if (
                    not sym_id.startswith("TXF")
                    or sym_id.endswith("-S")
                    or "/" in sym_id
                    or "現貨" in disp_name
                ):
                    continue

                last_px = _p_txf_num(q.get("CLastPrice"))
                ref_px = _p_txf_num(q.get("CRefPrice"))
                diff_px = _p_txf_num(q.get("CDiff"))
                if last_px is None and ref_px is not None:
                    last_px = ref_px
                if (
                    diff_px is None
                    and last_px is not None
                    and ref_px is not None
                ):
                    diff_px = last_px - ref_px

                if last_px is not None and last_px > 0:
                    return {
                        "name": disp_name or "台指期近月",
                        "session": session_label,
                        "price": last_px,
                        "diff": diff_px or 0.0,
                        "high": _p_txf_num(q.get("CHighPrice")) or last_px,
                        "low": _p_txf_num(q.get("CLowPrice")) or last_px,
                        "vol": int(_p_txf_num(q.get("CTotalVolume")) or 0),
                        "time": str(q.get("CTime", "")).strip(),
                    }
        except Exception:
            continue

    return {}


@st.cache_data(ttl=8, show_spinner=False)
def fetch_realtime_quotes_cached(extra_codes_tuple: tuple = ()) -> tuple:
    """8 秒短快取免費多源即時／收盤報價整合引擎（日期較新者優先＋缺漏補洞）"""
    code_to_yf = {strip_suffix(t): t for t in STOCK_UNIVERSE}
    target_codes = (
        {"0050"}
        | set(code_to_yf.keys())
        | {strip_suffix(c) for c in extra_codes_tuple if c}
    )

    tw_now = datetime.datetime.now(TW_TZ)
    wd = tw_now.weekday()
    hhmm = tw_now.hour * 100 + tw_now.minute
    is_off_hours = (wd >= 5) or (hhmm < 855) or (hhmm > 1435)

    live_map = {}
    quote_mode_label = "證交所／櫃買官方收盤"

    if not is_off_hours:
        mis_live = fetch_twse_realtime_quotes_parallel(extra_codes_tuple)
        _merge_newer_quotes(live_map, mis_live)
        if live_map:
            quote_mode_label = "證交所／櫃買即時盤價"

        # 若盤中有部分批次回應較慢，先用官方收盤補位，但絕不蓋掉今日新報價
        eod_map = fetch_official_eod_snapshot(tuple(sorted(target_codes)))
        _merge_newer_quotes(live_map, eod_map)
    else:
        # 盤後／夜間／開盤前：同時比對官方 EOD 與 MIS 盤後殘留，永遠保留日期較新者
        eod_map = fetch_official_eod_snapshot(tuple(sorted(target_codes)))
        _merge_newer_quotes(live_map, eod_map)

        mis_backup = fetch_twse_realtime_quotes_parallel(
            extra_codes_tuple, index_only=False
        )
        _merge_newer_quotes(live_map, mis_backup)

    # 檢查是否有觀察池個股日期落後於全市場最新日期或完全缺漏，若有則用 Yahoo 5日線補齊
    all_dates = [
        normalize_date_str(v.get("date", ""))
        for v in live_map.values()
        if normalize_date_str(v.get("date", ""))
    ]
    freshest_dt = max(all_dates) if all_dates else ""

    stale_or_missing_yf = []
    for c_code, yf_sym in code_to_yf.items():
        q_item = live_map.get(c_code)
        q_dt = normalize_date_str(q_item.get("date", "")) if q_item else ""
        if (not q_item) or (freshest_dt and q_dt < freshest_dt):
            stale_or_missing_yf.append(yf_sym)

    if stale_or_missing_yf:
        yf_fill = _fetch_yf_5d_backfill(tuple(sorted(stale_or_missing_yf)))
        _merge_newer_quotes(live_map, yf_fill)

    return live_map, quote_mode_label


def scan_stage2_vectorized(
    vec: dict,
    stock_hist_dict: dict,
    live_map: dict,
    latest_dt_ts: pd.Timestamp,
    held_sectors: list,
    kw_filter: str,
    sec_filter: str,
    only_open_sec: bool,
    risk_1r: float,
    max_pos_amt: float,
    cash_avail: int,
) -> tuple:
    """NumPy 一維向量化掃描 200 檔六道濾網（含 3.5%~8% 停損距、開盤價 fallback 與報價日期追蹤）"""
    if (
        not isinstance(vec, dict)
        or "open" not in vec
        or "prev_close" not in vec
        or "hist_dates" not in vec
    ):
        vec = _build_universe_vectors(stock_hist_dict)

    n = len(vec["codes"])
    if n == 0:
        return [], [], 0, 0, "", 0

    codes = vec["codes"]
    names = vec["names"]
    sectors = vec["sectors"]
    hist_dates = vec["hist_dates"]

    open_arr = vec["open"].copy()
    high_arr = vec["close"].copy()
    low_arr = vec["close"].copy()
    close_arr = vec["close"].copy()
    prev_arr = vec["prev_close"].copy()
    quote_dt_arr = hist_dates.copy()

    latest_date_str = latest_dt_ts.strftime("%Y-%m-%d")
    ma5_arr = vec["ma5"].copy()
    ma10_arr = vec["ma10"].copy()
    ma20_arr = vec["ma20"].copy()
    ma20_p5_arr = vec["ma20_prev5"].copy()
    ma60_arr = vec["ma60"].copy()
    low5_arr = vec["low5"].copy()
    roc20_arr = vec["roc20"].copy()

    for i in range(n):
        c_str = codes[i]
        q = live_map.get(c_str)
        if not q:
            continue
        p_now = float(q.get("price", 0.0) or 0.0)
        if p_now <= 0:
            continue

        q_dt = normalize_date_str(q.get("date", ""))
        h_dt = str(hist_dates[i])
        # 若 live_map 日期比歷史 K 線最後一日還舊，不以舊價覆蓋新歷史價
        if q_dt and h_dt and q_dt < h_dt:
            continue

        raw_o = float(q.get("open", 0.0) or 0.0)
        o_now = (
            raw_o
            if raw_o > 0
            else (open_arr[i] if open_arr[i] > 0 else p_now)
        )
        h_now = float(q.get("high", p_now) or p_now)
        l_now = float(q.get("low", p_now) or p_now)
        pc_now = float(q.get("prev_close", prev_arr[i]) or prev_arr[i])

        open_arr[i] = o_now
        high_arr[i] = max(h_now, p_now, o_now)
        low_arr[i] = min(l_now, p_now, o_now)
        close_arr[i] = p_now
        if pc_now > 0:
            prev_arr[i] = pc_now
        if q_dt:
            quote_dt_arr[i] = q_dt

        yf_sym = (
            f"{c_str}.TW"
            if f"{c_str}.TW" in stock_hist_dict
            else f"{c_str}.TWO"
        )
        df_s = stock_hist_dict.get(yf_sym)
        if df_s is not None and len(df_s) >= 62:
            c_hist = df_s["Close"].to_numpy(dtype=np.float64)
            l_hist = df_s["Low"].to_numpy(dtype=np.float64)
            if q_dt and q_dt > latest_date_str:
                c_ext = np.append(c_hist, p_now)
                l_ext = np.append(l_hist, low_arr[i])
            else:
                c_ext = c_hist.copy()
                l_ext = l_hist.copy()
                c_ext[-1] = p_now
                l_ext[-1] = min(l_ext[-1], low_arr[i])
            ma5_arr[i] = float(np.mean(c_ext[-5:]))
            ma10_arr[i] = float(np.mean(c_ext[-10:]))
            ma20_arr[i] = float(np.mean(c_ext[-20:]))
            ma20_p5_arr[i] = float(np.mean(c_ext[-25:-5]))
            ma60_arr[i] = float(np.mean(c_ext[-60:]))
            low5_arr[i] = float(np.min(l_ext[-5:]))
            c20_ref = (
                float(c_ext[-21]) if len(c_ext) >= 21 else float(c_ext[0])
            )
            roc20_arr[i] = (
                (p_now - c20_ref) / c20_ref if c20_ref > 0 else 0.0
            )

    freshest_universe_dt = max(str(d) for d in quote_dt_arr if d)
    fresh_count = sum(
        1 for d in quote_dt_arr if str(d) == freshest_universe_dt
    )

    # 濾網 1：站穩四線多頭 (Close > 5MA, 10MA, 20MA, 60MA 且 5MA > 10MA)
    f1_trend = (
        (close_arr > ma5_arr)
        & (close_arr > ma10_arr)
        & (close_arr > ma20_arr)
        & (close_arr > ma60_arr)
        & (ma5_arr > ma10_arr)
    )
    # 濾網 2：月線翻揚 (20MA > 5日前20MA)
    f2_slope = ma20_arr > ma20_p5_arr
    # 濾網 3：流動性 (20日均量 >= 800張)
    f3_vol = vec["vol20"] >= CONFIG["min_avg_vol_shares"]
    # 濾網 4：乖離率控管 (10MA <= 6%, 60MA <= 25%)
    bias10 = np.where(ma10_arr > 0, (close_arr - ma10_arr) / ma10_arr, 9.9)
    bias60 = np.where(ma60_arr > 0, (close_arr - ma60_arr) / ma60_arr, 9.9)
    f4_bias = (bias10 <= CONFIG["max_bias_10ma"]) & (
        bias60 <= CONFIG["max_bias_60ma"]
    )
    # 濾網 5：尾盤買黑不追高、非漲停/跌停鎖死
    chg_pct = np.where(prev_arr > 0, (close_arr - prev_arr) / prev_arr, 0.0)
    is_black_k = close_arr < open_arr
    not_limit_locked = (chg_pct < 0.095) & (chg_pct > -0.095)
    f5_entry = is_black_k & not_limit_locked

    # 濾網 6：初始停損價 max(5日低, 20MA) 且停損距離強制落在 3.5% ~ 8.0%
    raw_stop = np.maximum(low5_arr, ma20_arr)
    aligned_stop = align_tw_tick_array(raw_stop, mode="floor")
    stop_dist = np.where(
        close_arr > 0, (close_arr - aligned_stop) / close_arr, 0.0
    )
    f_stop_ok = (stop_dist >= CONFIG["min_stop_pct"]) & (
        stop_dist <= CONFIG["max_stop_pct"]
    )

    pass_all_mask = (
        f1_trend & f2_slope & f3_vol & f4_bias & f5_entry & f_stop_ok
    )
    core_ok_mask = f1_trend & f2_slope & f3_vol & f4_bias
    watch_mask = core_ok_mask & (~pass_all_mask)
    raw_pass_count = int(np.sum(pass_all_mask))

    held_sec_set = set(held_sectors)
    candidates = []
    watch_list = []
    excluded_sec_cnt = 0

    for idx in np.where(pass_all_mask)[0]:
        c_str = str(codes[idx])
        nm_str = str(names[idx])
        sec_str = str(sectors[idx])
        dt_short = str(quote_dt_arr[idx])[5:]

        is_sec_locked = sec_str in held_sec_set
        if is_sec_locked:
            excluded_sec_cnt += 1
            if only_open_sec:
                continue

        if sec_filter != "全部族群" and sec_str != sec_filter:
            continue
        if (
            kw_filter
            and (kw_filter.upper() not in c_str)
            and (kw_filter not in nm_str)
        ):
            continue

        px = float(close_arr[idx])
        stp = float(aligned_stop[idx])
        s_dist_pct = float(stop_dist[idx] * 100)
        per_share_risk = max(
            0.01, (px - stp) + px * CONFIG["tax_fee_buffer"]
        )

        sh_by_risk = int(math.floor(risk_1r / per_share_risk))
        actual_cap = min(max_pos_amt, max(0, cash_avail))
        sh_by_cap = int(
            math.floor(actual_cap / (px * (1.0 + CONFIG["fee_rate"])))
        )
        rec_shares = max(0, min(sh_by_risk, sh_by_cap))
        est_cost = (
            calc_buy_detail(px, rec_shares)["total_cost"]
            if rec_shares > 0
            else 0
        )

        candidates.append({
            "狀態": "🔒同族群已持倉" if is_sec_locked else "✅可開倉",
            "報價日期": dt_short,
            "代號": c_str,
            "名稱": nm_str,
            "細分族群": sec_str,
            "現價": round(px, 2),
            "漲跌幅(%)": round(float(chg_pct[idx] * 100), 2),
            "K線型態": classify_kline(
                float(open_arr[idx]),
                float(high_arr[idx]),
                float(low_arr[idx]),
                px,
                float(prev_arr[idx]),
            ),
            "10MA乖離(%)": round(float(bias10[idx] * 100), 2),
            "60MA乖離(%)": round(float(bias60[idx] * 100), 2),
            "20日漲幅(%)": round(float(roc20_arr[idx] * 100), 2),
            "建議停損價": stp,
            "停損距(%)": round(s_dist_pct, 2),
            "建議股數": rec_shares,
            "預估投入(元)": est_cost,
            "_roc20_raw": float(roc20_arr[idx]),
            "_locked": is_sec_locked,
        })

    for idx in np.where(watch_mask)[0]:
        c_str = str(codes[idx])
        nm_str = str(names[idx])
        sec_str = str(sectors[idx])
        dt_short = str(quote_dt_arr[idx])[5:]

        is_sec_locked = sec_str in held_sec_set
        if is_sec_locked and only_open_sec:
            continue
        if sec_filter != "全部族群" and sec_str != sec_filter:
            continue
        if (
            kw_filter
            and (kw_filter.upper() not in c_str)
            and (kw_filter not in nm_str)
        ):
            continue

        reasons = []
        chg_v = float(chg_pct[idx])
        if chg_v >= 0.095:
            reasons.append("漲停鎖死(禁追)")
        elif chg_v <= -0.095:
            reasons.append("跌停鎖死")
        elif not bool(is_black_k[idx]):
            reasons.append("今日紅K/十字(等回檔黑K)")

        s_dist = float(stop_dist[idx])
        if s_dist < CONFIG["min_stop_pct"]:
            reasons.append("停損距過窄(<3.5%)")
        elif s_dist > CONFIG["max_stop_pct"]:
            reasons.append("停損距過寬(>8.0%)")

        px = float(close_arr[idx])
        watch_list.append({
            "狀態": "🔒同族群已持倉" if is_sec_locked else "👀準候選觀察",
            "報價日期": dt_short,
            "代號": c_str,
            "名稱": nm_str,
            "細分族群": sec_str,
            "現價": round(px, 2),
            "漲跌幅(%)": round(chg_v * 100, 2),
            "K線型態": classify_kline(
                float(open_arr[idx]),
                float(high_arr[idx]),
                float(low_arr[idx]),
                px,
                float(prev_arr[idx]),
            ),
            "10MA乖離(%)": round(float(bias10[idx] * 100), 2),
            "60MA乖離(%)": round(float(bias60[idx] * 100), 2),
            "20日漲幅(%)": round(float(roc20_arr[idx] * 100), 2),
            "參考停損價": float(aligned_stop[idx]),
            "停損距(%)": round(s_dist * 100, 2),
            "未通過原因(待觀察條件)": (
                " ＋ ".join(reasons) if reasons else "待確認"
            ),
            "_roc20_raw": float(roc20_arr[idx]),
            "_locked": is_sec_locked,
        })

    candidates.sort(key=lambda r: (r["_locked"], -r["_roc20_raw"]))
    watch_list.sort(key=lambda r: (r["_locked"], -r["_roc20_raw"]))
    return (
        candidates,
        watch_list,
        raw_pass_count,
        excluded_sec_cnt,
        freshest_universe_dt,
        fresh_count,
    )


def compute_initial_stop_for_holding(
    code: str,
    buy_p: float,
    entry_dt_str: str,
    stock_df_map: dict,
    etf_df: pd.DataFrame,
) -> tuple:
    """根據進場日期與買進價自動計算並對齊台股跳動單位 (標準化日期字串, 初始停損價)"""
    norm_in_dt = normalize_date_str(entry_dt_str)
    if code == "0050" and not etf_df.empty:
        low_e = round_tw_tick(
            float(etf_df.tail(15)["Low"].min()), mode="floor"
        )
        dt_e = (
            norm_in_dt
            if norm_in_dt
            else etf_df.index[-1].strftime("%Y-%m-%d")
        )
        return dt_e, low_e

    matched_t = next(
        (t for t in stock_df_map if strip_suffix(t) == code), None
    )
    if matched_t is None:
        dt_fb = (
            norm_in_dt
            if norm_in_dt
            else datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d")
        )
        return dt_fb, round_tw_tick(buy_p * 0.95, mode="floor")

    sdf = stock_df_map[matched_t].copy()
    sdf["Low_5d"] = sdf["Low"].rolling(5).min()
    sdf["MA20"] = sdf["Close"].rolling(20).mean()

    target_dt = None
    if norm_in_dt:
        try:
            ts_in = pd.to_datetime(norm_in_dt)
            valid_idx = sdf.index[sdf.index <= ts_in]
            if not valid_idx.empty:
                target_dt = valid_idx[-1]
        except Exception:
            target_dt = None

    if target_dt is None:
        recent_sdf = sdf.tail(60)
        in_rng = recent_sdf[
            (recent_sdf["Low"] <= buy_p) & (recent_sdf["High"] >= buy_p)
        ]
        if not in_rng.empty:
            target_dt = in_rng.index[-1]
        else:
            target_dt = (recent_sdf["Close"] - buy_p).abs().idxmin()

    entry_row = sdf.loc[target_dt]
    raw_stop = max(float(entry_row["Low_5d"]), float(entry_row["MA20"]))
    if pd.isna(raw_stop) or raw_stop >= buy_p * 0.985:
        init_stp = round_tw_tick(buy_p * 0.95, mode="floor")
    else:
        init_stp = round_tw_tick(raw_stop, mode="floor")

    final_dt_str = (
        norm_in_dt if norm_in_dt else target_dt.strftime("%Y-%m-%d")
    )
    return final_dt_str, init_stp


### ==========================================================
### 6. 套用專業 CSS、試用通行驗證與側邊欄基礎設定
### ==========================================================
inject_pro_css()

if not check_trial_access():
    st.stop()

st.sidebar.markdown("### ⚡ 即時行情引擎控制")
auto_refresh_10s = st.sidebar.toggle(
    "🔄 盤中自動刷新（每 10 秒）",
    value=False,
    help="自動更新大盤行情、Stage 1/2 雷達與 Stage 3 即時出場決策監控，不干擾搜尋欄與庫存表格輸入。",
)

if (not TRIAL_MODE) or st.session_state.get("is_admin", False):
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
        _fetch_yf_5d_backfill.clear()
        st.rerun()
else:
    st.sidebar.caption("🔒 多人測試模式已鎖定全域快取重置（避免影響其他在線用戶）")

st.sidebar.markdown("---")
st.sidebar.markdown("### 🏦 國泰證券交割與風控中心")
st.sidebar.number_input(
    "帳戶原始總資金（固定本金）",
    min_value=0,
    step=1000,
    key="base_cash_widget",
    on_change=_sync_base_cash_from_widget,
    help="設定您的波段交易總資金基準，系統自動計算單筆 1R (1.25%) 與單檔上限 (33%)。",
)

try:
    with st.spinner(f"正在載入 {TOTAL_UNIVERSE} 檔歷史均線基期與向量快照..."):
        (
            taiex_hist,
            etf_hist,
            stock_hist_dict,
            universe_vectors,
            missing_list,
            hist_sync_time,
        ) = fetch_historical_base_data()
except Exception as hist_exc:
    st.error(f"⚠️ 歷史日線基期載入異常：{hist_exc}")
    st.stop()

if taiex_hist.empty:
    st.error("無法取得加權指數歷史數據，請稍後重試。")
    st.stop()

if st.session_state.get("pending_toast"):
    st.toast(st.session_state.pop("pending_toast"))


### ==========================================================
### 7. 觀察池篩選控制列（獨立於 10 秒自動輪詢外防止打字中斷）
### ==========================================================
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


### ==========================================================
### 8. 局部自動刷新工作區（大盤行情 ＋ Stage 1/2/3 ＋ 側邊欄即時資金）
### ==========================================================
@st.fragment(run_every=10 if auto_refresh_10s else None)
def render_live_monitoring_fragment(
    kw_filter: str,
    sec_filter: str,
    only_open_sec: bool,
):
    try:
        held_codes_set = set()
        for item in st.session_state["saved_holdings"]:
            if item.get("代號"):
                held_codes_set.add(strip_suffix(item["代號"]))

        extra_codes_tuple = tuple(sorted(held_codes_set))
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex_live:
            fut_quotes = ex_live.submit(
                fetch_realtime_quotes_cached, extra_codes_tuple
            )
            fut_txf = ex_live.submit(fetch_taifex_txf_front_month)
            live_map, quote_mode_label = fut_quotes.result()
            txf_info = fut_txf.result()

        if "^TWII" not in live_map and not taiex_hist.empty:
            last_tx = taiex_hist.iloc[-1]
            prev_tx = (
                taiex_hist.iloc[-2] if len(taiex_hist) >= 2 else last_tx
            )
            live_map["^TWII"] = {
                "name": "發行量加權股價指數",
                "date": taiex_hist.index[-1].strftime("%Y-%m-%d"),
                "time": "13:30:00",
                "open": float(last_tx["Open"]),
                "high": float(last_tx["High"]),
                "low": float(last_tx["Low"]),
                "price": float(last_tx["Close"]),
                "prev_close": float(prev_tx["Close"]),
                "volume": float(last_tx.get("Volume", 0.0)),
            }

        st.session_state["latest_live_map"] = live_map

        # ----------------------------------------------------------
        # 計算庫存損益、有效防守價與 Stage 3 出場決策指令
        # ----------------------------------------------------------
        base_cash = int(st.session_state["saved_base_cash"])
        holdings = st.session_state["saved_holdings"]

        total_buy_cost = 0
        calc_net_stock_val = 0
        auto_held_sectors = []
        stage3_rows = []

        for h in holdings:
            c_h = strip_suffix(h.get("代號", ""))
            buy_p = float(h.get("買進均價", 0.0))
            sh = int(h.get("目前持有股數", 0))
            if not c_h or buy_p <= 0 or sh <= 0:
                continue

            nm_h = resolve_stock_name(c_h, live_map)
            sec_h = resolve_stock_sector(c_h)
            if (
                sec_h not in ("非觀察池標的", "市值型ETF")
                and sec_h not in auto_held_sectors
            ):
                auto_held_sectors.append(sec_h)

            entry_dt_h = normalize_date_str(h.get("進場日期", ""))
            init_stp = float(h.get("初始停損價", 0.0))
            if init_stp <= 0:
                _, init_stp = compute_initial_stop_for_holding(
                    c_h, buy_p, entry_dt_h, stock_hist_dict, etf_hist
                )
            halved = bool(h.get("已減碼", False))

            q_h = live_map.get(c_h)
            matched_t = next(
                (t for t in stock_hist_dict if strip_suffix(t) == c_h), None
            )
            df_h = (
                etf_hist
                if c_h == "0050"
                else (stock_hist_dict.get(matched_t) if matched_t else None)
            )

            if q_h and float(q_h.get("price", 0.0)) > 0:
                cur_p = float(q_h["price"])
                day_hi = float(q_h.get("high", cur_p))
            elif df_h is not None and not df_h.empty:
                cur_p = float(df_h["Close"].iloc[-1])
                day_hi = float(df_h["High"].iloc[-1])
            else:
                cur_p = buy_p
                day_hi = buy_p

            if df_h is not None and len(df_h) >= 20:
                c_arr = df_h["Close"].to_numpy(dtype=np.float64).copy()
                c_arr[-1] = cur_p
                ma20_h = round_tw_tick(float(np.mean(c_arr[-20:])), mode="floor")
                if entry_dt_h:
                    sub_since = df_h[df_h.index >= pd.to_datetime(entry_dt_h)]
                    hi_since = (
                        max(float(sub_since["High"].max()), day_hi, buy_p)
                        if not sub_since.empty
                        else max(day_hi, buy_p)
                    )
                else:
                    hi_since = max(day_hi, buy_p)
            else:
                ma20_h = 0.0
                hi_since = max(day_hi, buy_p)

            b_info = calc_buy_detail(buy_p, sh)
            s_info = calc_sell_detail(c_h, cur_p, sh)
            total_buy_cost += b_info["total_cost"]
            calc_net_stock_val += s_info["net_proceeds"]
            unreal_pnl = s_info["net_proceeds"] - b_info["total_cost"]
            unreal_roi = (
                (unreal_pnl / b_info["total_cost"] * 100)
                if b_info["total_cost"] > 0
                else 0.0
            )

            be_px = calc_exact_breakeven(c_h, buy_p, sh)
            one_r_unit = max(
                0.01, (buy_p - init_stp) + buy_p * CONFIG["tax_fee_buffer"]
            )
            r_mult = (cur_p - buy_p) / one_r_unit
            max_r_mult = (hi_since - buy_p) / one_r_unit
            trailing_20ma_active = halved and (max_r_mult >= 2.0) and (ma20_h > 0)

            if trailing_20ma_active:
                eff_stop = max(init_stp, be_px, ma20_h)
            elif halved:
                eff_stop = max(init_stp, be_px)
            else:
                eff_stop = init_stp

            dist_stop_pct = (
                ((cur_p - eff_stop) / cur_p * 100) if cur_p > 0 else 0.0
            )

            if cur_p <= eff_stop:
                if trailing_20ma_active and eff_stop == ma20_h:
                    action_cmd = "💰 +2R 跌破 20MA 移動停利（立即全數獲利了結）"
                else:
                    action_cmd = "🚨 觸及防守停損線（立即市價全出）"
            elif (not halved) and r_mult >= 1.0:
                sell_half_sh = max(1, sh // 2)
                action_cmd = f"🎯 達 +1R 獲利（建議賣出 {sell_half_sh:,} 股鎖利，剩餘設保本單）"
            elif trailing_20ma_active:
                action_cmd = f"🚀 +2R 移動停利啟動中（守 20MA {eff_stop:.2f}）"
            elif halved:
                action_cmd = f"🛡️ 已減碼保本防守中（守保本價 {eff_stop:.2f}）"
            else:
                action_cmd = f"⏳ 續抱觀察（距防守線 {dist_stop_pct:.1f}%）"

            stage3_rows.append({
                "代號": c_h,
                "名稱": nm_h,
                "細分族群": sec_h,
                "進場日期": entry_dt_h or "未填寫",
                "買進均價": round(buy_p, 2),
                "現價": round(cur_p, 2),
                "持有股數": sh,
                "含稅保本價": be_px,
                "初始停損價": init_stp,
                "有效防守價": eff_stop,
                "進場後最高": round(hi_since, 2),
                "目前R倍數": round(r_mult, 2),
                "最高R倍數": round(max_r_mult, 2),
                "預估損益(稅後)": unreal_pnl,
                "報酬率(%)": round(unreal_roi, 2),
                "即時出場決策指令": action_cmd,
            })

        calc_unrealized_net_pnl = calc_net_stock_val - total_buy_cost
        cash_avail = max(0, base_cash - total_buy_cost)
        total_equity = (base_cash - total_buy_cost) + calc_net_stock_val
        risk_1r = max(0.0, total_equity * CONFIG["risk_per_trade_pct"])
        max_pos_amt = max(0.0, total_equity * CONFIG["max_pos_pct"])

        with st.sidebar:
            c_s1, c_s2 = st.columns(2)
            c_s1.metric("可動用現金", f"{cash_avail:,}")
            c_s2.metric("庫存淨現值", f"{calc_net_stock_val:,}")
            st.metric(
                "帳戶預估總淨值（稅後）",
                f"{total_equity:,} 元",
                delta=f"庫存未實現 {calc_unrealized_net_pnl:+,} 元",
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
            if auto_held_sectors:
                sec_str = "、".join(auto_held_sectors)
                st.warning(f"🔒 已持倉自動排除：{sec_str}")

        # ----------------------------------------------------------
        # 先執行 Stage 2 向量化掃描以取得最新報價日期與覆蓋率
        # ----------------------------------------------------------
        latest_dt_ts = taiex_hist.index[-1]
        (
            candidates,
            watch_list,
            raw_pass_cnt,
            excl_sec_cnt,
            freshest_u_dt,
            fresh_u_cnt,
        ) = scan_stage2_vectorized(
            vec=universe_vectors,
            stock_hist_dict=stock_hist_dict,
            live_map=live_map,
            latest_dt_ts=latest_dt_ts,
            held_sectors=auto_held_sectors,
            kw_filter=kw_filter,
            sec_filter=sec_filter,
            only_open_sec=only_open_sec,
            risk_1r=risk_1r,
            max_pos_amt=max_pos_amt,
            cash_avail=cash_avail,
        )

        # ----------------------------------------------------------
        # A. 終端頂部狀態橫幅
        # ----------------------------------------------------------
        tw_now_str = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S")
        is_live_badge = "即時" in quote_mode_label
        badge_cls = "badge-live" if is_live_badge else "badge-eod"

        top_b1, top_b2 = st.columns([5, 1])
        with top_b1:
            st.markdown(
                f"""
                <div class="terminal-banner">
                    <div class="terminal-title">📈 台股量化波段交易終端 {APP_VERSION}</div>
                    <div class="terminal-sub">
                        <span class="badge-pill {badge_cls}">● {quote_mode_label}</span>
                        最新報價日：<b>{freshest_u_dt}</b>（已更新 <b>{fresh_u_cnt}/{len(stock_hist_dict)}</b> 檔）
                        ｜ 系統查詢：<b>{tw_now_str}</b>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with top_b2:
            st.write("")
            if st.button("⚡ 立即刷新報價", width="stretch", key="manual_refresh_btn"):
                fetch_realtime_quotes_cached.clear()
                _fetch_all_official_eod_raw.clear()
                _fetch_all_official_eod_safe.clear()
                _fetch_yf_5d_backfill.clear()
                st.rerun()

        # ----------------------------------------------------------
        # B. 大盤行情儀表（加權指數 ＋ 日夜盤台指期近月）
        # ----------------------------------------------------------
        taiex_q = live_map.get("^TWII", {})
        tx_close = float(
            taiex_q.get("price", float(taiex_hist["Close"].iloc[-1]))
        )
        tx_prev = float(
            taiex_q.get(
                "prev_close",
                float(taiex_hist["Close"].iloc[-2])
                if len(taiex_hist) >= 2
                else tx_close,
            )
        )
        tx_diff = tx_close - tx_prev
        tx_pct = (tx_diff / tx_prev * 100) if tx_prev > 0 else 0.0
        tx_time = str(taiex_q.get("time", "")).strip()

        tx_c_arr = taiex_hist["Close"].to_numpy(dtype=np.float64).copy()
        q_tx_dt = normalize_date_str(taiex_q.get("date", ""))
        latest_hist_dt = taiex_hist.index[-1].strftime("%Y-%m-%d")
        if q_tx_dt and q_tx_dt > latest_hist_dt:
            tx_c_arr = np.append(tx_c_arr, tx_close)
        else:
            tx_c_arr[-1] = tx_close

        tx_ma60 = float(np.mean(tx_c_arr[-60:]))
        tx_ma20 = float(np.mean(tx_c_arr[-20:]))
        tx_ma10 = float(np.mean(tx_c_arr[-10:]))
        tx_ma5 = float(np.mean(tx_c_arr[-5:]))
        tx_bias60 = ((tx_close - tx_ma60) / tx_ma60 * 100) if tx_ma60 > 0 else 0.0
        is_bull_regime = tx_close > tx_ma60
        short_trend_ok = (
            (tx_close > tx_ma5)
            and (tx_close > tx_ma10)
            and (tx_close > tx_ma20)
            and (tx_ma5 > tx_ma10)
        )

        m_c1, m_c2, m_c3, m_c4 = st.columns(4)
        m_c1.metric(
            f"加權指數 ({tx_time or '收盤'})",
            f"{tx_close:,.2f}",
            delta=f"{tx_diff:+.2f} ({tx_pct:+.2f}%)",
        )
        m_c2.metric(
            "大盤季線 (60MA) 基準",
            f"{tx_ma60:,.2f}",
            delta=f"季線乖離 {tx_bias60:+.2f}%（月線 {tx_ma20:,.0f}）",
        )

        if txf_info:
            f_px = float(txf_info["price"])
            f_diff = float(txf_info["diff"])
            f_sess = txf_info["session"]
            f_time = txf_info["time"]
            spread = f_px - tx_close
            m_c3.metric(
                f"台指期近月 [{f_sess}] ({f_time})",
                f"{f_px:,.0f}",
                delta=f"{f_diff:+.0f} 點",
            )
            m_c4.metric(
                "期現貨正逆價差",
                f"{spread:+.0f} 點",
                delta="正價差偏多" if spread >= 0 else "逆價差避險",
            )
        else:
            m_c3.metric("台指期近月（日／夜盤）", "休市空窗", delta="非交易時段")
            m_c4.metric("期現貨正逆價差", "--", delta="等待開盤報價")

        short_trend_badge = (
            f"短均多頭共振（5MA {tx_ma5:,.0f} ＞ 10MA {tx_ma10:,.0f}）"
            if short_trend_ok
            else f"短均整理中（5MA {tx_ma5:,.0f} / 10MA {tx_ma10:,.0f}，建議控管倉位節奏）"
        )

        if is_bull_regime:
            st.markdown(
                f"""
                <div class="regime-box regime-bull">
                    🟢 <b>多頭主升體制（加權指數 {tx_close:,.2f} ＞ 季線 {tx_ma60:,.2f}｜{short_trend_badge}）</b>：<br>
                    大盤站穩 60MA 之上，關閉 Stage 1 0050 防禦代打，全力執行 <b>Stage 2 主流強勢股濾網掃描</b>（每日 13:15 尾盤確認實體黑 K ＋ 3.5%~8% 停損距進場）。
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f"""
                <div class="regime-box regime-bear">
                    🔴 <b>空頭防禦體制（加權指數 {tx_close:,.2f} ≦ 季線 {tx_ma60:,.2f}）</b>：<br>
                    大盤跌破 60MA，暫停個股追高開倉，啟動 <b>Stage 1 空頭破底翻 0050 代打檢核</b>。
                </div>
                """,
                unsafe_allow_html=True,
            )

        # ----------------------------------------------------------
        # C. 第一階段（Stage 1）：空頭破底翻 0050 代打檢核
        # ----------------------------------------------------------
        render_stage_header(
            "🛡️ 第一階段（Stage 1）：空頭破底翻 0050 代打檢核",
            "僅於大盤跌破 60MA 時啟動",
        )

        q_0050 = live_map.get("0050", {})
        if not etf_hist.empty:
            e_close = float(
                q_0050.get("price", float(etf_hist["Close"].iloc[-1]))
            )
            e_low = float(q_0050.get("low", float(etf_hist["Low"].iloc[-1])))
            e_c_arr = etf_hist["Close"].to_numpy(dtype=np.float64).copy()
            e_l_arr = etf_hist["Low"].to_numpy(dtype=np.float64).copy()
            q_e_dt = normalize_date_str(q_0050.get("date", ""))
            if q_e_dt and q_e_dt > etf_hist.index[-1].strftime("%Y-%m-%d"):
                e_c_arr = np.append(e_c_arr, e_close)
                e_l_arr = np.append(e_l_arr, e_low)
            else:
                e_c_arr[-1] = e_close
                e_l_arr[-1] = min(e_l_arr[-1], e_low)

            e_ma20 = float(np.mean(e_c_arr[-20:]))
            e_ma20_p5 = (
                float(np.mean(e_c_arr[-25:-5]))
                if len(e_c_arr) >= 25
                else e_ma20
            )
            e_stop = round_tw_tick(float(np.min(e_l_arr[-15:])), mode="floor")
            e_stop_dist = (
                ((e_close - e_stop) / e_close) if e_close > 0 else 0.0
            )
            e_rebound_ok = (
                (not is_bull_regime)
                and (e_close > e_ma20)
                and (e_ma20 > e_ma20_p5)
            )

            if e_stop_dist > CONFIG["etf_max_stop_pct"] and e_stop_dist > 0:
                eff_alloc = min(
                    CONFIG["etf_target_alloc_pct"],
                    CONFIG["etf_target_alloc_pct"]
                    * (CONFIG["etf_max_stop_pct"] / e_stop_dist),
                )
            else:
                eff_alloc = CONFIG["etf_target_alloc_pct"]

            target_etf_amt = min(total_equity * eff_alloc, cash_avail)
            rec_etf_sh = (
                int(
                    math.floor(
                        target_etf_amt / (e_close * (1.0 + CONFIG["fee_rate"]))
                    )
                )
                if e_close > 0
                else 0
            )

            s1_c1, s1_c2, s1_c3, s1_c4 = st.columns(4)
            s1_c1.metric(
                "0050 現價 / 月線",
                f"{e_close:.2f} / {e_ma20:.2f}",
                delta="站上月線且翻揚" if (e_close > e_ma20 and e_ma20 > e_ma20_p5) else "未達破底翻條件",
            )
            s1_c2.metric(
                "0050 15日低點停損",
                f"{e_stop:.2f} 元",
                delta=f"停損距 {e_stop_dist * 100:.2f}%",
            )
            s1_c3.metric(
                "風控動態配置上限",
                f"{eff_alloc * 100:.1f}%",
                delta="標準 80% 配置" if eff_alloc >= 0.799 else "停損距 >5% 自動降載",
            )
            s1_c4.metric(
                "Stage 1 狀態與建議股數",
                f"{rec_etf_sh:,} 股" if e_rebound_ok else "待機未觸發",
                delta="✅ 符合空頭破底翻代打" if e_rebound_ok else "多頭格局或條件未滿",
            )

        # ----------------------------------------------------------
        # D. 第二階段（Stage 2）：200 檔主流標的濾網掃描 ＋ 準候選觀察池
        # ----------------------------------------------------------
        render_stage_header(
            f"🎯 第二階段（Stage 2）：{TOTAL_UNIVERSE} 檔主流標的濾網掃描",
            "四線多頭 ＋ 月線上揚 ＋ 均量≧800張 ＋ 乖離控管 ＋ 尾盤黑K ＋ 3.5%~8%停損距",
        )

        today_str = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d")
        opened_today_list = [
            f"{strip_suffix(h['代號'])}{resolve_stock_name(h['代號'], live_map)}"
            for h in holdings
            if normalize_date_str(h.get("進場日期", "")) == today_str
        ]
        if opened_today_list:
            st.warning(
                f"⛔ **每日限新開 1 倉風控鎖定**：今日（{today_str}）已登記進場 "
                f"**{'、'.join(opened_today_list)}**，今日原則上不再新增其他波段部位。"
            )

        st.caption(
            f"掃描摘要：最新資料日期 **{freshest_u_dt}**（覆蓋 **{fresh_u_cnt}/{len(stock_hist_dict)}** 檔）"
            f"｜通過六道技術與停損距濾網共 **{raw_pass_cnt}** 檔"
            f"（其中同族群已持倉鎖定 **{excl_sec_cnt}** 檔）｜目前顯示 **{len(candidates)}** 檔"
        )

        if candidates:
            df_cands = pd.DataFrame(candidates)
            show_cols = [
                "狀態",
                "報價日期",
                "代號",
                "名稱",
                "細分族群",
                "現價",
                "漲跌幅(%)",
                "K線型態",
                "10MA乖離(%)",
                "60MA乖離(%)",
                "20日漲幅(%)",
                "建議停損價",
                "停損距(%)",
                "建議股數",
                "預估投入(元)",
            ]
            st.dataframe(
                df_cands[show_cols],
                width="stretch",
                hide_index=True,
                key="df_stage2_radar",
            )
        else:
            st.info(
                "目前篩選條件下，無同時通過六道技術濾網（含尾盤實體黑 K 與 3.5%~8% 停損距）的標的。"
            )

        with st.expander(
            f"🔭 準候選觀察池（已站穩四線多頭且月線上揚，僅差黑K或停損距：共 {len(watch_list)} 檔）",
            expanded=True,
        ):
            if watch_list:
                watch_cols = [
                    "狀態",
                    "報價日期",
                    "代號",
                    "名稱",
                    "細分族群",
                    "現價",
                    "漲跌幅(%)",
                    "K線型態",
                    "10MA乖離(%)",
                    "60MA乖離(%)",
                    "20日漲幅(%)",
                    "參考停損價",
                    "停損距(%)",
                    "未通過原因(待觀察條件)",
                ]
                st.dataframe(
                    pd.DataFrame(watch_list)[watch_cols],
                    width="stretch",
                    hide_index=True,
                    key="df_stage2_watchlist",
                )
            else:
                st.caption("目前篩選條件下，無其他符合四線多頭的準候選觀察標的。")

        # ----------------------------------------------------------
        # E. 第三階段（Stage 3）：庫存即時出場決策監控
        # ----------------------------------------------------------
        render_stage_header(
            "📡 第三階段（Stage 3）：庫存即時出場決策監控",
            "停損防守 ＋ +1R 減碼保本 ＋ +2R 月線移動停利",
        )

        if stage3_rows:
            st.dataframe(
                pd.DataFrame(stage3_rows),
                width="stretch",
                hide_index=True,
                key="df_stage3_monitor",
            )
        else:
            st.info(
                "目前無持倉部位。可於下方「📝 庫存登記與停損鎖定表」輸入持股，"
                "或點擊左側「🧪 試用模擬庫存沙盒 → 📥 載入模擬庫存」立即測試出場決策。"
            )

    except Exception as e:
        st.error(f"⚠️ 即時監控模組發生異常：{type(e).__name__}: {e}")


render_live_monitoring_fragment(
    kw_filter_val, sec_filter_val, only_open_sec_val
)


### ==========================================================
### 9. 庫存登記表（獨立於 10 秒自動輪詢外，確保打字輸入零中斷）
### ==========================================================
st.markdown("---")
st.markdown(
    "##### 📝 庫存登記與停損鎖定（初始停損填 0 將自動依進場日計算並鎖定；勾選「已減碼」自動上移保本／+2R 移動停利）"
)

with st.form("stage3_lite_holdings_form"):
    editor_rows = (
        st.session_state["saved_holdings"]
        if st.session_state["saved_holdings"]
        else [
            {
                "代號": "",
                "買進均價": 0.0,
                "目前持有股數": 0,
                "進場日期": datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d"),
                "初始停損價": 0.0,
                "已減碼": False,
            }
        ]
    )
    edited_holdings = st.data_editor(
        pd.DataFrame(editor_rows),
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        column_config={
            "代號": st.column_config.TextColumn("代號", required=False),
            "買進均價": st.column_config.NumberColumn(
                "買進均價", min_value=0.0, format="%.2f"
            ),
            "目前持有股數": st.column_config.NumberColumn(
                "持有股數", min_value=0, step=1
            ),
            "進場日期": st.column_config.TextColumn(
                "進場日期 (YYYY-MM-DD)", required=False
            ),
            "初始停損價": st.column_config.NumberColumn(
                "鎖定停損 (0=自動)", min_value=0.0, format="%.2f"
            ),
            "已減碼": st.column_config.CheckboxColumn("已減碼", default=False),
        },
        key=f"s3_lite_ed_{st.session_state['editor_version']}",
    )

    submitted_lite = st.form_submit_button(
        "💾 儲存庫存並更新 Stage 3 出場決策",
        width="stretch",
        type="primary",
    )

if submitted_lite:
    cleaned = []
    for _, hrow in edited_holdings.iterrows():
        raw_v = hrow.get("代號")
        raw_code = "" if pd.isna(raw_v) else strip_suffix(raw_v)
        bp_v = hrow.get("買進均價")
        buy_p = 0.0 if pd.isna(bp_v) else float(bp_v)
        sh_v = hrow.get("目前持有股數")
        shares = 0 if pd.isna(sh_v) else int(float(sh_v))
        dt_v = hrow.get("進場日期")
        in_dt = "" if pd.isna(dt_v) else normalize_date_str(dt_v)
        stp_v = hrow.get("初始停損價")
        in_stp = 0.0 if pd.isna(stp_v) else float(stp_v)
        hv_v = hrow.get("已減碼")
        in_hv = False if pd.isna(hv_v) else bool(hv_v)

        if raw_code and buy_p > 0 and shares > 0:
            if not in_dt or in_stp <= 0:
                auto_dt, auto_stp = compute_initial_stop_for_holding(
                    raw_code, buy_p, in_dt, stock_hist_dict, etf_hist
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
                "初始停損價": round_tw_tick(in_stp, mode="floor"),
                "已減碼": in_hv,
            })

    st.session_state["saved_holdings"] = cleaned
    st.session_state["editor_version"] += 1
    st.session_state["pending_toast"] = (
        f"✅ 已更新 {len(cleaned)} 檔庫存並鎖定風控參數！"
    )
    st.rerun()


### ==========================================================
### 10. 渲染側邊欄「試用模擬庫存沙盒」與 JSON 備份還原
### ==========================================================
if TRIAL_MODE:
    with st.sidebar:
        st.markdown("---")
        with st.expander("🧪 試用模擬庫存沙盒", expanded=True):
            c_demo1, c_demo2 = st.columns(2)
            if c_demo1.button(
                "📥 載入模擬庫存",
                width="stretch",
                help="一鍵填入含零股、未鎖停損、已減碼保本與非觀察池個股的測試資料",
                key="trial_load_demo_btn",
            ):
                cur_live = st.session_state.get("latest_live_map", {})
                d_cash, d_hold = build_trial_demo_portfolio(
                    stock_hist_dict, cur_live
                )
                st.session_state["saved_base_cash"] = d_cash
                st.session_state["_pending_base_cash"] = d_cash
                st.session_state["saved_holdings"] = d_hold
                st.session_state["editor_version"] += 1
                st.session_state["pending_toast"] = (
                    "✅ 已載入模擬測試庫存（50萬本金＋4檔測試部位）！"
                )
                st.rerun()

            if c_demo2.button(
                "🗑️ 清空重設空手",
                width="stretch",
                help="重置為 50 萬完全空手狀態（可測試 Stage 1 0050 偵測）",
                key="trial_reset_demo_btn",
            ):
                st.session_state["saved_base_cash"] = TRIAL_DEFAULT_CASH
                st.session_state["_pending_base_cash"] = TRIAL_DEFAULT_CASH
                st.session_state["saved_holdings"] = []
                st.session_state["editor_version"] += 1
                st.session_state["pending_toast"] = (
                    "🔄 已重置為 500,000 元空手測試環境！"
                )
                st.rerun()

            backup_payload = json.dumps(
                {
                    "app_version": APP_VERSION,
                    "saved_at": datetime.datetime.now(TW_TZ).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                    "base_cash": int(st.session_state["saved_base_cash"]),
                    "holdings": st.session_state["saved_holdings"],
                },
                ensure_ascii=False,
                indent=2,
            )
            st.download_button(
                "📤 匯出庫存備份 (JSON)",
                data=backup_payload.encode("utf-8"),
                file_name=f"tw_swing_trial_{datetime.datetime.now(TW_TZ).strftime('%Y%m%d_%H%M')}.json",
                mime="application/json",
                width="stretch",
                key="trial_export_json_btn",
            )

            uploaded_backup = st.file_uploader(
                "📂 匯入庫存備份 (JSON)",
                type=["json"],
                key="trial_import_json_uploader",
            )
            if uploaded_backup is not None:
                raw_bytes = uploaded_backup.getvalue()
                file_sig = hashlib.md5(raw_bytes).hexdigest()
                if st.session_state.get("last_imported_json_sig") != file_sig:
                    try:
                        parsed_bk = json.loads(raw_bytes.decode("utf-8"))
                        imp_cash = int(
                            parsed_bk.get("base_cash", TRIAL_DEFAULT_CASH)
                        )
                        imp_holds = [
                            normalize_holding_record(x)
                            for x in parsed_bk.get("holdings", [])
                            if strip_suffix(x.get("代號", ""))
                        ]
                        st.session_state["last_imported_json_sig"] = file_sig
                        st.session_state["saved_base_cash"] = imp_cash
                        st.session_state["_pending_base_cash"] = imp_cash
                        st.session_state["saved_holdings"] = imp_holds
                        st.session_state["editor_version"] += 1
                        st.session_state["pending_toast"] = (
                            f"✅ 已從 JSON 還原 {len(imp_holds)} 檔庫存！"
                        )
                        st.rerun()
                    except Exception as imp_err:
                        st.error(f"❌ 備份檔格式錯誤：{imp_err}")

            st.caption(
                "💡 載入模擬庫存後，可於 Stage 3 檢視 **2330 零股**、**2317 自動計算停損**、"
                "**2454 已減碼保本／+2R 移動停利** 與 **2880 非觀察池即時市價**。"
            )
