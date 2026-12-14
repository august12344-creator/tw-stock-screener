import os
import re
import glob
import math
import time
import pickle
import hashlib
import datetime
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING, ROUND_HALF_UP

import urllib3
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import numpy as np
import pandas as pd
import yfinance as yf
import streamlit as st

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ==========================================================
# 0. 試用版控管與執行緒安全 HTTP 連線池
# ==========================================================
APP_VERSION = "v7.0-Pro-Lite"
TRIAL_MODE = True
TRIAL_PASSCODE = "VIP888"  # 設為 "" 則免密碼直接進入；亦支援 Secrets 設定 TRIAL_PASSCODE
TRIAL_EXPIRE_DATE = datetime.date(2026, 12, 31)  # 試用截止日期（台灣時間）
TRIAL_DEFAULT_CASH = 500000  # 試用者預設模擬本金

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


# ==========================================================
# 1. 網頁基本設定與策略常數（國泰證券 2.8 折精準費率）
# ==========================================================
page_title_txt = (
    "台股量化波段交易終端 v7.0 Pro [精簡試用版]"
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
ALL_SECTORS = sorted(list({v[1] for v in STOCK_UNIVERSE.values()}))
HIST_CACHE_PREFIX = ".hist_base_cache_"


def _get_universe_hash() -> str:
    joined = ",".join(sorted(STOCK_UNIVERSE.keys()))
    return hashlib.md5(joined.encode("utf-8")).hexdigest()[:8]


# ==========================================================
# 2. 機構級量化交易終端 UI 樣式引擎與試用通行碼閘門
# ==========================================================
def inject_pro_css():
    st.markdown(
        """
        <style>
        header[data-testid="stHeader"] { background: transparent; }
        .block-container {
            padding-top: 3.4rem;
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
            font-size: 1.40rem;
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
            font-size: 1.45rem;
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
            font-size: 1.16rem;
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


def _get_effective_passcode() -> str:
    try:
        if "TRIAL_PASSCODE" in st.secrets:
            return str(st.secrets["TRIAL_PASSCODE"]).strip()
    except Exception:
        pass
    env_code = os.environ.get("TRIAL_PASSCODE", "").strip()
    return env_code if env_code else TRIAL_PASSCODE


def check_trial_access() -> bool:
    """驗證試用截止日與通行碼（VIP888）"""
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
    if active_pwd and not st.session_state.get("trial_authenticated", False):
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
                if pwd_in.strip() == active_pwd:
                    st.session_state["trial_authenticated"] = True
                    st.rerun()
                else:
                    st.error("❌ 通行碼錯誤，請確認大小寫後重試。")
        return False

    st.info(
        f"🧪 **外部測試精簡版（{APP_VERSION}｜測試期限至 {TRIAL_EXPIRE_DATE}）**："
        "您的資金與庫存僅暫存於**目前瀏覽器分頁**（互不干擾），可隨時至左側「🧪 試用模擬庫存沙盒」一鍵載入或清空測試部位。"
    )
    return True


# ==========================================================
# 3. 台股跳動單位對齊、日期標準化、稅費核算與模擬庫存
# ==========================================================
def round_tw_tick(price: float, mode: str = "nearest") -> float:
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
    aligned = (d_px / d_tk).to_integral_value(rounding=mode_sel) * d_tk
    return float(aligned)


def align_tw_tick_array(prices: np.ndarray, mode: str = "floor") -> np.ndarray:
    """向量化對齊台股升降單位陣列"""
    arr = np.asarray(prices, dtype=np.float64)
    ticks = np.select(
        [arr < 10.0, arr < 50.0, arr < 100.0, arr < 500.0, arr < 1000.0],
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


def _parse_roc_date(raw_str: str):
    """解析民國年（如 115/12/14 或 1151214）或西元年日期"""
    s = str(raw_str or "").strip()
    m = re.match(r"^(\d{2,3})[/-](\d{1,2})[/-](\d{1,2})$", s)
    if m:
        yr = int(m.group(1))
        if yr < 1911:
            yr += 1911
        try:
            return datetime.date(yr, int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m8 = re.match(r"^(\d{4})(\d{2})(\d{2})$", s)
    if m8:
        try:
            return datetime.date(int(m8.group(1)), int(m8.group(2)), int(m8.group(3)))
        except ValueError:
            return None
    return None


def normalize_date_str(raw_dt) -> str:
    """將斜線、民國年或標準日期統一標準化為 YYYY-MM-DD"""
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


def strip_suffix(code: str) -> str:
    return re.sub(r"\.TWO?$", "", str(code).strip().upper())


UNIVERSE_NAME_MAP = {strip_suffix(k): v[0] for k, v in STOCK_UNIVERSE.items()}
UNIVERSE_NAME_MAP["0050"] = "元大台灣50"

UNIVERSE_SECTOR_MAP = {strip_suffix(k): v[1] for k, v in STOCK_UNIVERSE.items()}
UNIVERSE_SECTOR_MAP["0050"] = "指數型ETF"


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
    return UNIVERSE_SECTOR_MAP.get(c, "觀察池外個股")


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


def calc_buy_detail(price: float, shares: int) -> dict:
    gross = int(math.floor(price * shares + 0.5))
    fee = max(CONFIG["min_fee"], int(math.floor(gross * CONFIG["fee_rate"]))) if gross > 0 else 0
    return {"gross": gross, "fee": fee, "total_cost": gross + fee}


def calc_sell_detail(code: str, price: float, shares: int) -> dict:
    c = strip_suffix(code)
    gross = int(math.floor(price * shares + 0.5))
    fee = max(CONFIG["min_fee"], int(math.floor(gross * CONFIG["fee_rate"]))) if gross > 0 else 0
    tax_rate = CONFIG["etf_tax_rate"] if c == "0050" else CONFIG["stock_tax_rate"]
    tax = int(math.floor(gross * tax_rate)) if gross > 0 else 0
    return {
        "gross": gross,
        "fee": fee,
        "tax": tax,
        "net_proceeds": gross - fee - tax,
    }


def calc_exact_breakeven(code: str, buy_price: float, shares: int) -> float:
    """精準計算含雙邊手續費與證交稅的損益兩平價（並對齊台股最小跳動單位）"""
    if buy_price <= 0 or shares <= 0:
        return 0.0
    b_cost = calc_buy_detail(buy_price, shares)["total_cost"]
    c = strip_suffix(code)
    tax_rate = CONFIG["etf_tax_rate"] if c == "0050" else CONFIG["stock_tax_rate"]
    denom = max(0.90, 1.0 - CONFIG["fee_rate"] - tax_rate)
    raw_be = (b_cost / shares) / denom
    cand = round_tw_tick(raw_be, mode="ceil")
    for _ in range(10):
        if calc_sell_detail(c, cand, shares)["net_proceeds"] >= b_cost:
            return cand
        cand = round_tw_tick(cand * 1.002 + 0.01, mode="ceil")
    return cand


def compute_initial_stop_for_holding(
    code: str,
    buy_price: float,
    entry_date_str: str,
    stock_hist_dict: dict,
    etf_df: pd.DataFrame,
) -> tuple:
    """當庫存初始停損為 0 時，依策略規則自動回推並鎖定停損價"""
    c = strip_suffix(code)
    today_str = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d")
    dt_clean = normalize_date_str(entry_date_str) or today_str

    if c == "0050":
        if etf_df is not None and not etf_df.empty:
            low_recent = float(etf_df["Low"].tail(10).min())
            if 0 < low_recent < buy_price:
                return dt_clean, round_tw_tick(low_recent, mode="floor")
        return dt_clean, round_tw_tick(buy_price * 0.96, mode="floor")

    df_s = stock_hist_dict.get(f"{c}.TW")
    if df_s is None:
        df_s = stock_hist_dict.get(f"{c}.TWO")

    if df_s is not None and len(df_s) >= 20:
        sub = df_s[df_s.index.strftime("%Y-%m-%d") <= dt_clean]
        if len(sub) < 5:
            sub = df_s
        low5 = float(sub["Low"].tail(5).min())
        ma20 = float(sub["Close"].tail(20).mean())
        raw_stp = max(low5, ma20)
        min_stp = buy_price * (1.0 - CONFIG["max_stop_pct"])
        max_stp = buy_price * (1.0 - CONFIG["min_stop_pct"])
        clamped = min(max(raw_stp, min_stp), max_stp)
        return dt_clean, round_tw_tick(clamped, mode="floor")

    return dt_clean, round_tw_tick(buy_price * 0.95, mode="floor")


def normalize_holding_record(item: dict) -> dict:
    c = strip_suffix(item.get("代號", ""))
    bp = round(float(item.get("買進均價", 0.0) or 0.0), 2)
    sh = int(float(item.get("目前持有股數", 0) or 0))
    dt = normalize_date_str(item.get("進場日期", ""))
    stp = round_tw_tick(float(item.get("初始停損價", 0.0) or 0.0), mode="floor")
    hv = bool(item.get("已減碼", False))
    hi = round(float(item.get("進場後最高價", bp) or bp), 2)
    return {
        "代號": c,
        "買進均價": bp,
        "目前持有股數": sh,
        "進場日期": dt,
        "初始停損價": stp,
        "已減碼": hv,
        "進場後最高價": max(bp, hi),
    }


def build_trial_demo_portfolio(stock_hist_dict: dict, live_map: dict) -> tuple:
    """建立試用模擬庫存（含零股、未鎖停損股、已減碼股與非觀察池個股）"""
    demo_cash = TRIAL_DEFAULT_CASH
    holdings = []

    # 1. 台積電 (2330)：8 個交易日前真實收盤價進場（已鎖停損、含零股）
    df_2330 = stock_hist_dict.get("2330.TW")
    if df_2330 is not None and len(df_2330) >= 15:
        idx_1 = -8
        dt_1 = df_2330.index[idx_1].strftime("%Y-%m-%d")
        p_1 = round(float(df_2330["Close"].iloc[idx_1]), 2)
        hi_1 = round(float(df_2330["High"].iloc[idx_1:].max()), 2)
        if live_map and "2330" in live_map:
            hi_1 = max(hi_1, float(live_map["2330"].get("high", hi_1)))
        raw_stp_1 = max(
            float(df_2330["Low"].iloc[idx_1 - 4 : idx_1 + 1].min()),
            float(df_2330["Close"].iloc[idx_1 - 19 : idx_1 + 1].mean()),
        )
        stp_1 = (
            round_tw_tick(p_1 * 0.95, mode="floor")
            if (pd.isna(raw_stp_1) or raw_stp_1 >= p_1 * 0.985)
            else round_tw_tick(raw_stp_1, mode="floor")
        )
        sh_1 = max(10, int(115000 // p_1))
        holdings.append({
            "代號": "2330",
            "買進均價": p_1,
            "目前持有股數": sh_1,
            "進場日期": dt_1,
            "初始停損價": stp_1,
            "已減碼": False,
            "進場後最高價": hi_1,
        })

    # 2. 鴻海 (2317)：5 個交易日前真實收盤價，初始停損設 0 測試自動補算鎖定
    df_2317 = stock_hist_dict.get("2317.TW")
    if df_2317 is not None and len(df_2317) >= 10:
        idx_2 = -5
        dt_2 = df_2317.index[idx_2].strftime("%Y-%m-%d")
        p_2 = round(float(df_2317["Close"].iloc[idx_2]), 2)
        hi_2 = round(float(df_2317["High"].iloc[idx_2:].max()), 2)
        sh_2 = max(100, int(105000 // p_2))
        holdings.append({
            "代號": "2317",
            "買進均價": p_2,
            "目前持有股數": sh_2,
            "進場日期": dt_2,
            "初始停損價": 0.0,
            "已減碼": False,
            "進場後最高價": hi_2,
        })

    # 3. 聯發科 (2454)：10 個交易日前真實收盤價（模擬已減碼一半、啟動保本單）
    df_2454 = stock_hist_dict.get("2454.TW")
    if df_2454 is not None and len(df_2454) >= 15:
        idx_3 = -10
        dt_3 = df_2454.index[idx_3].strftime("%Y-%m-%d")
        p_3 = round(float(df_2454["Close"].iloc[idx_3]), 2)
        hi_3 = round(float(df_2454["High"].iloc[idx_3:].max()), 2)
        stp_3 = round_tw_tick(p_3 * 0.94, mode="floor")
        sh_3 = max(10, int(95000 // p_3))
        holdings.append({
            "代號": "2454",
            "買進均價": p_3,
            "目前持有股數": sh_3,
            "進場日期": dt_3,
            "初始停損價": stp_3,
            "已減碼": True,
            "進場後最高價": hi_3,
        })

    # 4. 非觀察池測試標的：華南金 (2880) 驗證觀察池外即時市價抓取與停損邏輯
    holdings.append({
        "代號": "2880",
        "買進均價": 26.50,
        "目前持有股數": 1000,
        "進場日期": datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d"),
        "初始停損價": 0.0,
        "已減碼": False,
        "進場後最高價": 26.50,
    })

    return demo_cash, holdings


# ==========================================================
# 4. 瀏覽器隔離 Session State 初始化（整合本金輸入框同步修復）
# ==========================================================
if "saved_base_cash" not in st.session_state:
    st.session_state["saved_base_cash"] = TRIAL_DEFAULT_CASH
if "saved_holdings" not in st.session_state:
    st.session_state["saved_holdings"] = []
if "editor_version" not in st.session_state:
    st.session_state["editor_version"] = 0
if "live_snapshot" not in st.session_state:
    st.session_state["live_snapshot"] = None
if "pending_toast" not in st.session_state:
    st.session_state["pending_toast"] = ""

if "_pending_base_cash" in st.session_state:
    pending_cash = int(st.session_state.pop("_pending_base_cash"))
    st.session_state["saved_base_cash"] = pending_cash
    st.session_state["base_cash_widget"] = pending_cash
elif "base_cash_widget" not in st.session_state:
    st.session_state["base_cash_widget"] = int(st.session_state["saved_base_cash"])


def _sync_base_cash_from_widget():
    st.session_state["saved_base_cash"] = int(st.session_state["base_cash_widget"])


# ==========================================================
# 5. 雙引擎數據抓取：4hr 磁碟快照 ＋ 免費多源報價 ＋ NumPy 向量化掃描
# ==========================================================
def clear_disk_hist_cache():
    for old_f in glob.glob(f"{HIST_CACHE_PREFIX}*.pkl"):
        try:
            os.remove(old_f)
        except Exception:
            pass


def _build_universe_vectors(stock_hist_dict: dict) -> dict:
    """將 200 檔觀察池歷史日線預編譯為一維 NumPy 向量，使盤中掃描耗時 < 2 ms"""
    codes, names, sectors = [], [], []
    closes, prev_closes = [], []
    ma5s, ma10s, ma20s, ma20_prev5s, ma60s = [], [], [], [], []
    vol20s, low5s, roc20s = [], [], []

    for yf_sym, (nm, sec) in STOCK_UNIVERSE.items():
        df = stock_hist_dict.get(yf_sym)
        if df is None or len(df) < 62:
            continue
        c_arr = df["Close"].to_numpy(dtype=np.float64)
        l_arr = df["Low"].to_numpy(dtype=np.float64)
        v_arr = df["Volume"].to_numpy(dtype=np.float64)

        codes.append(strip_suffix(yf_sym))
        names.append(nm)
        sectors.append(sec)
        closes.append(float(c_arr[-1]))
        prev_closes.append(float(c_arr[-2]))
        ma5s.append(float(np.mean(c_arr[-5:])))
        ma10s.append(float(np.mean(c_arr[-10:])))
        ma20_now = float(np.mean(c_arr[-20:]))
        ma20_p5 = float(np.mean(c_arr[-25:-5]))
        ma20s.append(ma20_now)
        ma20_prev5s.append(ma20_p5)
        ma60s.append(float(np.mean(c_arr[-60:])))
        vol20s.append(float(np.mean(v_arr[-20:])))
        low5s.append(float(np.min(l_arr[-5:])))
        c_20ago = float(c_arr[-21]) if len(c_arr) >= 21 else float(c_arr[0])
        roc20s.append((float(c_arr[-1]) - c_20ago) / c_20ago if c_20ago > 0 else 0.0)

    return {
        "codes": np.array(codes, dtype=object),
        "names": np.array(names, dtype=object),
        "sectors": np.array(sectors, dtype=object),
        "close": np.array(closes, dtype=np.float64),
        "prev_close": np.array(prev_closes, dtype=np.float64),
        "ma5": np.array(ma5s, dtype=np.float64),
        "ma10": np.array(ma10s, dtype=np.float64),
        "ma20": np.array(ma20s, dtype=np.float64),
        "ma20_prev5": np.array(ma20_prev5s, dtype=np.float64),
        "ma60": np.array(ma60s, dtype=np.float64),
        "vol20": np.array(vol20s, dtype=np.float64),
        "low5": np.array(low5s, dtype=np.float64),
        "roc20": np.array(roc20s, dtype=np.float64),
    }


def _clean_yf_ohlcv(df_raw: pd.DataFrame) -> pd.DataFrame:
    if df_raw is None or df_raw.empty:
        return pd.DataFrame()
    df = df_raw.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    req_cols = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in df.columns for c in req_cols):
        return pd.DataFrame()
    df = df[req_cols].dropna(subset=["Close"])
    df.index = pd.to_datetime(df.index).tz_localize(None)
    return df[~df.index.duplicated(keep="last")].sort_index()


@st.cache_data(ttl=14400, show_spinner=False)
def fetch_historical_base_data():
    """歷史日線基期引擎（分批防 Yahoo 429 限流 ＋ 雜湊指紋磁碟快照）"""
    tw_now = datetime.datetime.now(TW_TZ)
    today_tag = tw_now.strftime("%Y%m%d")
    u_hash = _get_universe_hash()
    cache_path = f"{HIST_CACHE_PREFIX}{today_tag}_{u_hash}.pkl"

    if os.path.exists(cache_path):
        try:
            with open(cache_path, "rb") as f:
                cached_obj = pickle.load(f)
            if (
                isinstance(cached_obj, tuple)
                and len(cached_obj) == 6
                and not cached_obj[0].empty
            ):
                return cached_obj
        except Exception:
            pass

    taiex_hist = pd.DataFrame()
    etf_hist = pd.DataFrame()
    stock_hist_dict = {}

    def _dl_single(sym: str):
        try:
            raw = yf.download(
                sym,
                period="6mo",
                interval="1d",
                progress=False,
                auto_adjust=False,
                threads=False,
            )
            return sym, _clean_yf_ohlcv(raw)
        except Exception:
            return sym, pd.DataFrame()

    with ThreadPoolExecutor(max_workers=4) as ex:
        f_idx = ex.submit(_dl_single, "^TWII")
        f_etf = ex.submit(_dl_single, CONFIG["etf_ticker"])
        _, taiex_hist = f_idx.result()
        _, etf_hist = f_etf.result()

    all_syms = list(STOCK_UNIVERSE.keys())
    batch_size = 50
    for i in range(0, len(all_syms), batch_size):
        chunk = all_syms[i : i + batch_size]
        try:
            bulk = yf.download(
                chunk,
                period="6mo",
                interval="1d",
                group_by="ticker",
                progress=False,
                auto_adjust=False,
                threads=True,
            )
            if isinstance(bulk.columns, pd.MultiIndex):
                lvl0 = set(bulk.columns.get_level_values(0))
                for sym in chunk:
                    if sym in lvl0:
                        cleaned = _clean_yf_ohlcv(bulk[sym])
                        if len(cleaned) >= 20:
                            stock_hist_dict[sym] = cleaned
            elif len(chunk) == 1:
                cleaned = _clean_yf_ohlcv(bulk)
                if len(cleaned) >= 20:
                    stock_hist_dict[chunk[0]] = cleaned
        except Exception:
            pass
        if i + batch_size < len(all_syms):
            time.sleep(0.25)

    missing_syms = [s for s in all_syms if s not in stock_hist_dict]
    if missing_syms:
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(_dl_single, s) for s in missing_syms[:40]]
            for fu in as_completed(futs):
                s_k, df_k = fu.result()
                if len(df_k) >= 20:
                    stock_hist_dict[s_k] = df_k

    still_missing = [
        f"{strip_suffix(s)}({STOCK_UNIVERSE[s][0]})"
        for s in all_syms
        if s not in stock_hist_dict
    ]
    universe_vectors = _build_universe_vectors(stock_hist_dict)
    sync_ts = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S")
    result_pack = (
        taiex_hist,
        etf_hist,
        stock_hist_dict,
        universe_vectors,
        still_missing,
        sync_ts,
    )

    if not taiex_hist.empty and len(stock_hist_dict) >= 120:
        for old_f in glob.glob(f"{HIST_CACHE_PREFIX}*.pkl"):
            if old_f != cache_path:
                try:
                    os.remove(old_f)
                except Exception:
                    pass
        try:
            with open(cache_path, "wb") as f:
                pickle.dump(result_pack, f)
        except Exception:
            pass

    return result_pack


def _to_float_safe(val, default: float = 0.0) -> float:
    if val is None:
        return default
    s = str(val).replace(",", "").strip()
    if not s or s in ("-", "--", "---", "N/A", "nan", "None"):
        return default
    try:
        v = float(s)
        return default if math.isnan(v) else v
    except ValueError:
        return default


@st.cache_data(ttl=1800, show_spinner=False)
def _fetch_all_official_eod_raw() -> dict:
    """無參數快取全市場證交所＋櫃買中心官方收盤快照"""
    eod_map = {}
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.twse.com.tw/",
    }
    sess = get_twse_session()

    # 1. 上市個股日收盤 (STOCK_DAY_ALL)
    try:
        r_twse = sess.get(
            "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY_ALL?response=json",
            headers=headers,
            timeout=10,
        )
        if r_twse.status_code == 200:
            js = r_twse.json()
            dt_obj = _parse_roc_date(js.get("date", ""))
            dt_str = dt_obj.strftime("%Y-%m-%d") if dt_obj else ""
            for row in js.get("data", []):
                if len(row) >= 9:
                    code = str(row[0]).strip()
                    close_p = _to_float_safe(row[7])
                    if close_p > 0:
                        chg_v = _to_float_safe(row[8])
                        eod_map[code] = {
                            "name": str(row[1]).strip(),
                            "open": _to_float_safe(row[4], close_p),
                            "high": _to_float_safe(row[5], close_p),
                            "low": _to_float_safe(row[6], close_p),
                            "price": close_p,
                            "prev_close": round(close_p - chg_v, 4),
                            "volume": int(_to_float_safe(row[2])),
                            "date": dt_str,
                            "source": "TWSE官方收盤",
                        }
    except Exception:
        pass

    # 2. 上櫃個股日收盤 (TPEx)
    try:
        r_tpex = sess.get(
            "https://www.tpex.org.tw/web/stock/aftertrading/daily_close_quotes/stk_quote_result.php?l=zh-tw&o=json",
            headers=headers,
            timeout=10,
        )
        if r_tpex.status_code == 200:
            js = r_tpex.json()
            dt_obj = _parse_roc_date(js.get("date", ""))
            dt_str = dt_obj.strftime("%Y-%m-%d") if dt_obj else ""
            rows = js.get("aaData", [])
            if not rows and "tables" in js and js["tables"]:
                rows = js["tables"][0].get("data", [])
            for row in rows:
                if len(row) >= 8:
                    code = str(row[0]).strip()
                    close_p = _to_float_safe(row[2])
                    if close_p > 0:
                        chg_v = _to_float_safe(row[3])
                        eod_map[code] = {
                            "name": str(row[1]).strip(),
                            "open": _to_float_safe(row[4], close_p),
                            "high": _to_float_safe(row[5], close_p),
                            "low": _to_float_safe(row[6], close_p),
                            "price": close_p,
                            "prev_close": round(close_p - chg_v, 4),
                            "volume": int(_to_float_safe(row[7])),
                            "date": dt_str,
                            "source": "TPEx官方收盤",
                        }
    except Exception:
        pass

    return eod_map


@st.cache_data(ttl=25, show_spinner=False)
def _fetch_all_official_eod_safe() -> dict:
    res = _fetch_all_official_eod_raw()
    if len(res) < 800:
        _fetch_all_official_eod_raw.clear()
    return res


def _fetch_twse_mis_batch(codes_list: list) -> dict:
    """透過證交所 MIS 基本市況報導批量抓取盤中即時報價（含 ^TWII 與上市櫃個股）"""
    result = {}
    sess = get_twse_session()
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://mis.twse.com.tw/stock/fibest.jsp",
    }

    ex_channels = ["tse_t00.tw", "tse_0050.tw"]
    otc_set = {
        strip_suffix(k) for k in STOCK_UNIVERSE.keys() if k.endswith(".TWO")
    }
    for c in codes_list:
        c_clean = strip_suffix(c)
        if c_clean in ("^TWII", "T00", "0050"):
            continue
        prefix = "otc" if c_clean in otc_set else "tse"
        ex_channels.append(f"{prefix}_{c_clean}.tw")

    # 去除重複並分批請求
    ex_channels = list(dict.fromkeys(ex_channels))
    for i in range(0, len(ex_channels), 80):
        chunk_str = "|".join(ex_channels[i : i + 80])
        url = f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch={chunk_str}&json=1&delay=0"
        try:
            resp = sess.get(url, headers=headers, timeout=6)
            if resp.status_code != 200:
                continue
            msg_arr = resp.json().get("msgArray", [])
            for item in msg_arr:
                code_raw = str(item.get("c", "")).strip()
                if not code_raw:
                    continue
                key = "^TWII" if code_raw == "t00" else code_raw
                y_prev = _to_float_safe(item.get("y"))
                z_last = _to_float_safe(item.get("z"))
                if z_last <= 0:
                    # 試撮或無最新成交時，取最佳買賣一檔或昨收
                    b_first = _to_float_safe(str(item.get("b", "")).split("_")[0])
                    a_first = _to_float_safe(str(item.get("a", "")).split("_")[0])
                    z_last = b_first if b_first > 0 else (a_first if a_first > 0 else y_prev)
                if z_last > 0:
                    o_p = _to_float_safe(item.get("o"), z_last)
                    h_p = max(_to_float_safe(item.get("h"), z_last), z_last)
                    l_p = _to_float_safe(item.get("l"), z_last)
                    if l_p <= 0:
                        l_p = z_last
                    l_p = min(l_p, z_last)
                    vol_lots = _to_float_safe(item.get("v"))
                    result[key] = {
                        "name": str(item.get("n", "")).strip(),
                        "open": o_p,
                        "high": h_p,
                        "low": l_p,
                        "price": z_last,
                        "prev_close": y_prev if y_prev > 0 else z_last,
                        "volume": int(vol_lots * 1000) if key != "^TWII" else int(vol_lots),
                        "date": str(item.get("d", "")).strip(),
                        "time": str(item.get("t", "")).strip(),
                        "source": "證交所MIS即時",
                    }
        except Exception:
            pass
    return result


@st.cache_data(ttl=8, show_spinner=False)
def fetch_realtime_quotes_cached(target_codes_tuple: tuple) -> tuple:
    """整合官方日收盤 ＋ 證交所 MIS 即時報價 ＋ 非觀察池補抓"""
    tw_now = datetime.datetime.now(TW_TZ)
    wd = tw_now.weekday()
    hhmm = tw_now.hour * 100 + tw_now.minute
    is_live_session = (wd < 5) and (855 <= hhmm <= 1335)

    merged = {}
    all_eod = _fetch_all_official_eod_safe()
    for c in target_codes_tuple:
        if c in all_eod:
            merged[c] = dict(all_eod[c])

    mis_map = _fetch_twse_mis_batch(list(target_codes_tuple))
    for k, v in mis_map.items():
        if is_live_session or k not in merged or k == "^TWII":
            merged[k] = v

    # 若有非觀察池上櫃個股不在 MIS 內，從 EOD 或 yfinance 補齊
    for c in target_codes_tuple:
        if c in merged or c == "^TWII":
            continue
        if c in all_eod:
            merged[c] = dict(all_eod[c])
            continue
        for suffix in (".TW", ".TWO"):
            try:
                tk = yf.Ticker(f"{c}{suffix}")
                hist_1d = tk.history(period="5d", interval="1d")
                if not hist_1d.empty:
                    last_r = hist_1d.iloc[-1]
                    prev_c = float(hist_1d["Close"].iloc[-2]) if len(hist_1d) >= 2 else float(last_r["Close"])
                    merged[c] = {
                        "name": resolve_stock_name(c),
                        "open": float(last_r["Open"]),
                        "high": float(last_r["High"]),
                        "low": float(last_r["Low"]),
                        "price": float(last_r["Close"]),
                        "prev_close": prev_c,
                        "volume": int(last_r["Volume"]),
                        "date": hist_1d.index[-1].strftime("%Y-%m-%d"),
                        "time": "",
                        "source": "Yahoo補援報價",
                    }
                    break
            except Exception:
                pass

    mode_label = "盤中即時連線" if is_live_session else "盤後官方基準"
    return merged, mode_label


@st.cache_data(ttl=8, show_spinner=False)
def fetch_taifex_txf_front_month() -> dict:
    """抓取期交所台指期近月（日盤／夜盤）即時報價"""
    tw_now = datetime.datetime.now(TW_TZ)
    hhmm = tw_now.hour * 100 + tw_now.minute
    is_night = (hhmm >= 1500) or (hhmm <= 505)
    session_tag = "夜盤時段 (15:00~05:00)" if is_night else "日盤時段 (08:45~13:45)"

    sess = get_twse_session()
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://mis.taifex.com.tw/futures/",
    }
    url = "https://mis.taifex.com.tw/futures/api/getQuoteList"
    payload = {
        "MarketType": "1" if is_night else "0",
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
        resp = sess.post(url, json=payload, headers=headers, timeout=6)
        if resp.status_code == 200:
            q_list = resp.json().get("RtData", {}).get("QuoteList", [])
            for item in q_list:
                sym_id = str(item.get("SymbolID", ""))
                disp_name = str(item.get("DispCName", ""))
                # 篩選台指期近月主合約（排除價差單 "/" 與小台 MXF）
                if sym_id.startswith("TXF") and "/" not in sym_id and "現貨" not in disp_name:
                    last_p = _to_float_safe(item.get("CLastPrice"))
                    ref_p = _to_float_safe(item.get("CRefPrice"))
                    if last_p > 0:
                        chg = last_p - ref_p if ref_p > 0 else 0.0
                        chg_pct = (chg / ref_p * 100) if ref_p > 0 else 0.0
                        return {
                            "ok": True,
                            "symbol": disp_name or sym_id,
                            "price": last_p,
                            "ref_price": ref_p,
                            "change": chg,
                            "change_pct": chg_pct,
                            "high": _to_float_safe(item.get("CHighPrice"), last_p),
                            "low": _to_float_safe(item.get("CLowPrice"), last_p),
                            "volume": int(_to_float_safe(item.get("CTotalVolume"))),
                            "time": str(item.get("CTime", "")),
                            "session": session_tag,
                        }
    except Exception:
        pass

    return {"ok": False, "session": session_tag}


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
    """NumPy 一維向量化極速掃描 200 檔五道濾網（耗時 < 2 ms ＋ 台股升降單位對齊）"""
    n = len(vec["codes"])
    if n == 0:
        return [], 0, 0

    codes = vec["codes"]
    names = vec["names"]
    sectors = vec["sectors"]

    open_arr = vec["prev_close"].copy()
    high_arr = vec["close"].copy()
    low_arr = vec["close"].copy()
    close_arr = vec["close"].copy()
    prev_arr = vec["prev_close"].copy()

    # 若今日盤中或官方收盤已更新至比歷史基期更新的日期，即時重算當日 MA5/MA10/MA20/MA60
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
        p_now = float(q.get("price", 0.0))
        if p_now <= 0:
            continue
        o_now = float(q.get("open", p_now))
        h_now = float(q.get("high", p_now))
        l_now = float(q.get("low", p_now))
        pc_now = float(q.get("prev_close", prev_arr[i]))
        q_dt = normalize_date_str(q.get("date", ""))

        open_arr[i] = o_now
        high_arr[i] = h_now
        low_arr[i] = l_now
        close_arr[i] = p_now
        if pc_now > 0:
            prev_arr[i] = pc_now

        # 若 live_map 日期與歷史基期最後一日相同，替換最後一根收盤重算均線；若為新交易日則追加計算
        yf_sym = f"{c_str}.TW" if f"{c_str}.TW" in stock_hist_dict else f"{c_str}.TWO"
        df_s = stock_hist_dict.get(yf_sym)
        if df_s is not None and len(df_s) >= 62:
            c_hist = df_s["Close"].to_numpy(dtype=np.float64)
            l_hist = df_s["Low"].to_numpy(dtype=np.float64)
            if q_dt and q_dt > latest_date_str:
                c_ext = np.append(c_hist, p_now)
                l_ext = np.append(l_hist, l_now)
            else:
                c_ext = c_hist.copy()
                l_ext = l_hist.copy()
                c_ext[-1] = p_now
                l_ext[-1] = min(l_ext[-1], l_now)
            ma5_arr[i] = float(np.mean(c_ext[-5:]))
            ma10_arr[i] = float(np.mean(c_ext[-10:]))
            ma20_arr[i] = float(np.mean(c_ext[-20:]))
            ma20_p5_arr[i] = float(np.mean(c_ext[-25:-5]))
            ma60_arr[i] = float(np.mean(c_ext[-60:]))
            low5_arr[i] = float(np.min(l_ext[-5:]))
            c20_ref = float(c_ext[-21]) if len(c_ext) >= 21 else float(c_ext[0])
            roc20_arr[i] = (p_now - c20_ref) / c20_ref if c20_ref > 0 else 0.0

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
    f4_bias = (bias10 <= CONFIG["max_bias_10ma"]) & (bias60 <= CONFIG["max_bias_60ma"])
    # 濾網 5：尾盤買黑不追高、非漲停/跌停鎖死、不破 20MA
    chg_pct = np.where(prev_arr > 0, (close_arr - prev_arr) / prev_arr, 0.0)
    is_black_k = close_arr < open_arr
    not_limit_locked = (chg_pct < 0.095) & (chg_pct > -0.095)
    f5_entry = is_black_k & not_limit_locked

    # 計算初始停損價與停損距離 (3.5% ~ 8.0%)
    raw_stop = np.maximum(low5_arr, ma20_arr)
    aligned_stop = align_tw_tick_array(raw_stop, mode="floor")
    stop_dist = np.where(close_arr > 0, (close_arr - aligned_stop) / close_arr, 0.0)
    f_stop_ok = (stop_dist >= CONFIG["min_stop_pct"]) & (stop_dist <= CONFIG["max_stop_pct"])

    pass_all_mask = f1_trend & f2_slope & f3_vol & f4_bias & f5_entry & f_stop_ok
    raw_pass_count = int(np.sum(pass_all_mask))

    held_sec_set = set(held_sectors)
    candidates = []
    excluded_sec_cnt = 0

    for idx in np.where(pass_all_mask)[0]:
        c_str = str(codes[idx])
        nm_str = str(names[idx])
        sec_str = str(sectors[idx])

        is_sec_locked = sec_str in held_sec_set
        if is_sec_locked:
            excluded_sec_cnt += 1
            if only_open_sec:
                continue

        if sec_filter != "全部族群" and sec_str != sec_filter:
            continue
        if kw_filter and (kw_filter.upper() not in c_str) and (kw_filter not in nm_str):
            continue

        px = float(close_arr[idx])
        stp = float(aligned_stop[idx])
        s_dist_pct = float(stop_dist[idx] * 100)
        per_share_risk = max(0.01, (px - stp) + px * CONFIG["tax_fee_buffer"])

        sh_by_risk = int(math.floor(risk_1r / per_share_risk))
        actual_cap = min(max_pos_amt, max(0, cash_avail))
        sh_by_cap = int(math.floor(actual_cap / (px * (1.0 + CONFIG["fee_rate"]))))
        rec_shares = max(0, min(sh_by_risk, sh_by_cap))
        est_cost = calc_buy_detail(px, rec_shares)["total_cost"] if rec_shares > 0 else 0

        candidates.append({
            "狀態": "🔒同族群已持倉" if is_sec_locked else "✅可開倉",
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

    # 依可開倉優先、近 20 日漲幅（動能強弱）由高至低排序
    candidates.sort(key=lambda r: (r["_locked"], -r["_roc20_raw"]))
    return candidates, raw_pass_count, excluded_sec_cnt


# ==========================================================
# 6. 套用專業 CSS、試用通行驗證與側邊欄控制面板
# ==========================================================
inject_pro_css()

if not check_trial_access():
    st.stop()

st.sidebar.markdown("### ⚡ 即時行情引擎控制")
auto_refresh_10s = st.sidebar.toggle(
    "🔄 盤中自動刷新（每 10 秒）",
    value=False,
    help="自動更新大盤行情、Stage 1/2 雷達與 Stage 3 即時出場決策監控，不干擾搜尋欄與庫存表格輸入。",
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
    "帳戶原始總資金（固定本金）",
    min_value=0,
    step=1000,
    key="base_cash_widget",
    on_change=_sync_base_cash_from_widget,
    help="設定您的波段交易總資金基準，系統自動計算單筆 1R (1.25%) 與單檔上限 (33%)。",
)

sidebar_metrics_box = st.sidebar.empty()
sidebar_sector_lock_box = st.sidebar.empty()
sidebar_trial_box = st.sidebar.empty()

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
    st.error("無法取得加權指數歷史數據，請點擊左側「重載 200 檔歷史日線基期」重試。")
    st.stop()

if st.session_state.get("pending_toast"):
    st.toast(st.session_state.pop("pending_toast"))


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
# 8. 局部自動刷新工作區（大盤行情 ＋ Stage 1/2/3 ＋ 左側資金計算）
# ==========================================================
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

        target_codes = tuple(
            sorted(
                {"^TWII", "0050"}
                | {strip_suffix(k) for k in STOCK_UNIVERSE.keys()}
                | held_codes_set
            )
        )
        live_map, quote_mode_label = fetch_realtime_quotes_cached(target_codes)
        txf_quote = fetch_taifex_txf_front_month()

        # ------------------------------------------------------
        # A. 計算左側資金水位與庫存稅後淨現值
        # ------------------------------------------------------
        base_cash = int(st.session_state["saved_base_cash"])
        total_buy_cost = 0
        calc_net_stock_val = 0
        calc_unrealized_net_pnl = 0
        auto_held_sectors = []
        stage3_rows = []
        holdings_updated = False

        for h_item in st.session_state["saved_holdings"]:
            c_h = strip_suffix(h_item.get("代號", ""))
            sh_h = int(h_item.get("目前持有股數", 0))
            bp_h = float(h_item.get("買進均價", 0.0))
            if not c_h or sh_h <= 0 or bp_h <= 0:
                continue

            sec_h = resolve_stock_sector(c_h)
            if c_h != "0050" and sec_h not in auto_held_sectors:
                auto_held_sectors.append(sec_h)

            b_detail = calc_buy_detail(bp_h, sh_h)
            total_buy_cost += b_detail["total_cost"]

            # 取得最新市價與今日高點
            q_h = live_map.get(c_h, {})
            cur_p = float(q_h.get("price", 0.0))
            day_hi = float(q_h.get("high", cur_p))

            yf_s = f"{c_h}.TW" if f"{c_h}.TW" in stock_hist_dict else f"{c_h}.TWO"
            df_h = etf_hist if c_h == "0050" else stock_hist_dict.get(yf_s)
            if cur_p <= 0 and df_h is not None and not df_h.empty:
                cur_p = float(df_h["Close"].iloc[-1])
                day_hi = float(df_h["High"].iloc[-1])
            if cur_p <= 0:
                cur_p = bp_h
                day_hi = bp_h

            # 更新進場後最高價
            prev_hi = float(h_item.get("進場後最高價", bp_h))
            new_hi = max(prev_hi, cur_p, day_hi)
            if new_hi > prev_hi + 1e-4:
                h_item["進場後最高價"] = round(new_hi, 2)
                holdings_updated = True

            # 計算當前 20MA（月線）
            ma20_val = 0.0
            if df_h is not None and len(df_h) >= 20:
                c_series = df_h["Close"].to_numpy(dtype=np.float64).copy()
                c_series[-1] = cur_p
                ma20_val = round(float(np.mean(c_series[-20:])), 2)

            s_detail = calc_sell_detail(c_h, cur_p, sh_h)
            net_val = s_detail["net_proceeds"]
            unr_pnl = net_val - b_detail["total_cost"]
            unr_roi = (unr_pnl / b_detail["total_cost"] * 100) if b_detail["total_cost"] > 0 else 0.0

            calc_net_stock_val += net_val
            calc_unrealized_net_pnl += unr_pnl

            # Stage 3 出場決策引擎
            init_stp = float(h_item.get("初始停損價", 0.0))
            if init_stp <= 0:
                _, init_stp = compute_initial_stop_for_holding(
                    c_h, bp_h, h_item.get("進場日期", ""), stock_hist_dict, etf_hist
                )
                h_item["初始停損價"] = init_stp
                holdings_updated = True

            unit_risk = max(0.01, (bp_h - init_stp) + bp_h * CONFIG["tax_fee_buffer"])
            peak_r = (new_hi - bp_h) / unit_risk
            cur_r = (cur_p - bp_h) / unit_risk
            is_reduced = bool(h_item.get("已減碼", False))

            be_price = max(
                calc_exact_breakeven(c_h, bp_h, sh_h),
                round_tw_tick(bp_h * CONFIG["breakeven_buffer"], mode="ceil"),
            )

            eff_stop = init_stp
            defense_mode = "初始硬停損"
            if peak_r >= 2.0 and ma20_val > 0:
                eff_stop = max(init_stp, be_price, round_tw_tick(ma20_val, mode="floor"))
                defense_mode = "+2R 月線移動停利"
            elif peak_r >= 1.0 or is_reduced:
                eff_stop = max(init_stp, be_price)
                defense_mode = "+1R 含稅保本防守"

            if cur_p <= eff_stop:
                action_cmd = f"🚨 跌破防守價 ({eff_stop:.2f})｜無條件出清"
            elif peak_r >= 1.0 and not is_reduced:
                half_sh = max(1, sh_h // 2)
                action_cmd = f"💰 觸及 +1R｜減碼 {half_sh} 股並設保本單 ({be_price:.2f})"
            elif peak_r >= 2.0:
                action_cmd = f"📈 達 +2R 趨勢單｜守 20MA ({ma20_val:.2f})"
            else:
                action_cmd = f"🛡️ {defense_mode}｜續抱觀察"

            stage3_rows.append({
                "代號": c_h,
                "名稱": resolve_stock_name(c_h, live_map),
                "族群": sec_h,
                "股數": sh_h,
                "買進均價": round(bp_h, 2),
                "現價": round(cur_p, 2),
                "20MA月線": ma20_val if ma20_val > 0 else None,
                "有效防守價": round(eff_stop, 2),
                "波段最高價": round(new_hi, 2),
                "當前R倍數": round(cur_r, 2),
                "稅後未實現(元)": unr_pnl,
                "報酬率(%)": round(unr_roi, 2),
                "即時出場決策指令": action_cmd,
            })

        if holdings_updated:
            st.session_state["editor_version"] += 1

        cash_avail = base_cash - total_buy_cost
        total_equity = cash_avail + calc_net_stock_val
        risk_1r = total_equity * CONFIG["risk_per_trade_pct"]
        max_pos_amt = total_equity * CONFIG["max_pos_pct"]

        # 更新側邊欄動態資金指標
        with sidebar_metrics_box.container():
            c_s1, c_s2 = st.columns(2)
            c_s1.metric("可動用現金", f"{cash_avail:,}")
            c_s2.metric("庫存淨現值", f"{calc_net_stock_val:,}")
            st.metric(
                "帳戶預估總淨值（稅後）",
                f"{total_equity:,} 元",
                delta=f"未實現損益 {calc_unrealized_net_pnl:+,} 元",
            )
            c_r1, c_r2 = st.columns(2)
            c_r1.metric("單筆 1R (1.25%)", f"{risk_1r:,.0f}")
            c_r2.metric("單檔上限 (33%)", f"{max_pos_amt:,.0f}")
            actual_buy_cap = min(max_pos_amt, max(0, cash_avail))
            cap_note = (
                "（受限於剩餘現金）"
                if cash_avail < max_pos_amt
                else "（現金可買滿 33%）"
            )
            st.caption(f"💡 目前單檔實際可買上限：**{actual_buy_cap:,.0f} 元**{cap_note}")

        with sidebar_sector_lock_box.container():
            if auto_held_sectors:
                st.warning(f"🔒 已持倉自動排除族群：{'、'.join(auto_held_sectors)}")

        # ------------------------------------------------------
        # B. 大盤行情儀表板（加權指數 TAIEX ＋ 日夜盤台指期 TXF）
        # ------------------------------------------------------
        taiex_df = taiex_hist.copy()
        q_twii = live_map.get("^TWII", {})
        twii_live_p = float(q_twii.get("price", 0.0))
        latest_dt_ts = taiex_df.index[-1]
        latest_dt = latest_dt_ts.strftime("%Y-%m-%d")

        if twii_live_p > 0:
            q_dt_twii = normalize_date_str(q_twii.get("date", ""))
            o_tw = float(q_twii.get("open", twii_live_p))
            h_tw = float(q_twii.get("high", twii_live_p))
            l_tw = float(q_twii.get("low", twii_live_p))
            if q_dt_twii and q_dt_twii > latest_dt:
                new_row = pd.DataFrame(
                    {"Open": [o_tw], "High": [h_tw], "Low": [l_tw], "Close": [twii_live_p], "Volume": [0]},
                    index=[pd.to_datetime(q_dt_twii)],
                )
                taiex_df = pd.concat([taiex_df, new_row])
                latest_dt_ts = taiex_df.index[-1]
                latest_dt = q_dt_twii
            else:
                taiex_df.iloc[-1, taiex_df.columns.get_loc("Open")] = o_tw
                taiex_df.iloc[-1, taiex_df.columns.get_loc("High")] = max(float(taiex_df["High"].iloc[-1]), h_tw)
                taiex_df.iloc[-1, taiex_df.columns.get_loc("Low")] = min(float(taiex_df["Low"].iloc[-1]), l_tw)
                taiex_df.iloc[-1, taiex_df.columns.get_loc("Close")] = twii_live_p

        taiex_df["MA5"] = taiex_df["Close"].rolling(5).mean()
        taiex_df["MA10"] = taiex_df["Close"].rolling(10).mean()
        taiex_df["MA20"] = taiex_df["Close"].rolling(20).mean()
        taiex_df["MA60"] = taiex_df["Close"].rolling(60).mean()

        idx = taiex_df.iloc[-1]
        prev_idx = taiex_df.iloc[-2] if len(taiex_df) >= 2 else idx
        twii_close = float(idx["Close"])
        twii_open = float(idx["Open"])
        twii_low = float(idx["Low"])
        twii_prev = float(q_twii.get("prev_close", 0.0)) or float(prev_idx["Close"])
        twii_chg = twii_close - twii_prev
        twii_chg_pct = (twii_chg / twii_prev * 100) if twii_prev > 0 else 0.0

        ma5_v = float(idx["MA5"])
        ma10_v = float(idx["MA10"])
        ma20_v = float(idx["MA20"])
        ma60_v = float(idx["MA60"])

        is_bull_regime = (
            (twii_close > ma5_v)
            and (twii_close > ma10_v)
            and (twii_close > ma20_v)
            and (ma5_v > ma10_v)
        )

        badge_cls = "badge-live" if "即時" in quote_mode_label else "badge-eod"
        tick_t_str = q_twii.get("time", "")
        sync_clock = datetime.datetime.now(TW_TZ).strftime("%H:%M:%S")

        st.markdown(
            f"""
            <div class="terminal-banner">
                <div class="terminal-title">
                    <span class="badge-pill {badge_cls}">{quote_mode_label}</span>
                    台股量化波段交易終端 {APP_VERSION}
                </div>
                <div class="terminal-sub">
                    行情基準日：<b>{latest_dt}</b> {f'({tick_t_str})' if tick_t_str else ''} ｜
                    畫面更新時間：<b>{sync_clock}</b> ｜
                    觀察池規模：<b>{len(stock_hist_dict)}/{TOTAL_UNIVERSE} 檔</b>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        m_c1, m_c2, m_c3, m_c4 = st.columns([1.3, 1.3, 1.2, 1.2])
        m_c1.metric(
            "🇹🇼 加權指數（TAIEX）",
            f"{twii_close:,.2f}",
            f"{twii_chg:+.2f} ({twii_chg_pct:+.2f}%)",
        )

        if txf_quote.get("ok"):
            txf_p = txf_quote["price"]
            txf_chg = txf_quote["change"]
            txf_pct = txf_quote["change_pct"]
            spread = txf_p - twii_close
            spread_tag = "正價差" if spread >= 0 else "逆價差"
            m_c2.metric(
                f"⚡ 台指期近月（{txf_quote['session'][:4]}）",
                f"{txf_p:,.0f}",
                f"{txf_chg:+.0f} ({txf_pct:+.2f}%) ｜ {spread_tag} {spread:+.0f}",
            )
        else:
            m_c2.metric(
                f"⚡ 台指期近月（{txf_quote['session'][:4]}）",
                "休市／無報價",
                txf_quote["session"],
            )

        m_c3.metric(
            "短中期均線 (5MA / 10MA / 20MA)",
            f"{ma5_v:,.0f} / {ma10_v:,.0f}",
            f"月線 20MA：{ma20_v:,.0f}",
        )
        m_c4.metric(
            "中期生命線 (60MA 季線)",
            f"{ma60_v:,.0f}",
            "站上季線" if twii_close > ma60_v else "位於季線之下",
        )

        if is_bull_regime:
            st.markdown(
                f"""
                <div class="regime-box regime-bull">
                    🟢 <b>【大盤多頭總開關：開啟】</b> 指數（{twii_close:,.2f}）同時站上 5MA（{ma5_v:,.0f}）、10MA（{ma10_v:,.0f}）、20MA（{ma20_v:,.0f}），且 5MA &gt; 10MA。
                    <b>第二階段右側強勢股掃描已啟動</b>（每日限新開 1 倉、同細分族群限持 1 檔）。
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f"""
                <div class="regime-box regime-bear">
                    🔴 <b>【大盤多頭總開關：關閉（空頭防禦模式）】</b> 指數（{twii_close:,.2f}）尚未同時站穩 5/10/20MA 多頭排列，<b>嚴禁買進任何個股</b>。
                    請檢視下方「第一階段：0050 空頭破底翻代打」是否觸發買點，否則維持 100% 現金觀望。
                </div>
                """,
                unsafe_allow_html=True,
            )

        # ------------------------------------------------------
        # C. 第一階段（Stage 1）：空頭破底翻 0050 代打檢核
        # ------------------------------------------------------
        render_stage_header(
            "🛡️ 第一階段（Stage 1）：空頭破底翻 0050 代打檢核",
            "大盤偏空且空手時啟動｜80% 標準配置（停損距 > 5% 自動降載）",
        )

        etf_df = etf_hist.copy()
        q_0050 = live_map.get("0050", {})
        p_0050 = float(q_0050.get("price", 0.0))
        if p_0050 > 0 and not etf_df.empty:
            etf_latest_str = etf_df.index[-1].strftime("%Y-%m-%d")
            q_dt_50 = normalize_date_str(q_0050.get("date", ""))
            o_50 = float(q_0050.get("open", p_0050))
            h_50 = float(q_0050.get("high", p_0050))
            l_50 = float(q_0050.get("low", p_0050))
            if q_dt_50 and q_dt_50 > etf_latest_str:
                etf_df = pd.concat([
                    etf_df,
                    pd.DataFrame(
                        {"Open": [o_50], "High": [h_50], "Low": [l_50], "Close": [p_0050], "Volume": [0]},
                        index=[pd.to_datetime(q_dt_50)],
                    ),
                ])
            else:
                etf_df.iloc[-1, etf_df.columns.get_loc("Open")] = o_50
                etf_df.iloc[-1, etf_df.columns.get_loc("High")] = max(float(etf_df["High"].iloc[-1]), h_50)
                etf_df.iloc[-1, etf_df.columns.get_loc("Low")] = min(float(etf_df["Low"].iloc[-1]), l_50)
                etf_df.iloc[-1, etf_df.columns.get_loc("Close")] = p_0050

        etf_close = float(etf_df["Close"].iloc[-1]) if not etf_df.empty else p_0050
        etf_ma20 = float(etf_df["Close"].tail(20).mean()) if len(etf_df) >= 20 else etf_close
        etf_wave_low = float(etf_df["Low"].tail(10).min()) if not etf_df.empty else round(etf_close * 0.96, 2)
        etf_stop = round_tw_tick(etf_wave_low, mode="floor")

        # 檢核加權指數近 20 日破底結構
        prev_20d_low = float(taiex_df["Low"].iloc[-21:-1].min()) if len(taiex_df) >= 21 else float(taiex_df["Low"].min())
        recent_5_lows = taiex_df["Low"].tail(5)
        broke_prev_low = bool((recent_5_lows < prev_20d_low).any())
        sig_a = broke_prev_low and (twii_close > prev_20d_low) and (twii_close > twii_open)
        no_new_low_2d = (
            len(taiex_df) >= 3
            and float(taiex_df["Low"].iloc[-1]) >= float(taiex_df["Low"].iloc[-2])
            and float(taiex_df["Low"].iloc[-2]) >= float(taiex_df["Low"].iloc[-3])
        )
        sig_b = broke_prev_low and no_new_low_2d and (twii_close > ma5_v)

        etf_stop_dist = ((etf_close - etf_stop) / etf_close) if etf_close > 0 else 0.0
        is_de_risk = etf_stop_dist > CONFIG["etf_max_stop_pct"]
        alloc_pct = 0.48 if is_de_risk else CONFIG["etf_target_alloc_pct"]
        etf_budget = min(total_equity * alloc_pct, max(0, cash_avail))
        etf_shares = int(math.floor(etf_budget / (etf_close * (1.0 + CONFIG["fee_rate"])))) if etf_close > 0 else 0
        etf_cost = calc_buy_detail(etf_close, etf_shares)["total_cost"] if etf_shares > 0 else 0

        s1_c1, s1_c2, s1_c3, s1_c4 = st.columns(4)
        s1_c1.metric("破底前 20 日低點基準", f"{prev_20d_low:,.2f}", f"今日最低：{twii_low:,.2f}")
        s1_c2.metric("0050 現價 / 20MA", f"{etf_close:.2f} 元", f"月線：{etf_ma20:.2f} 元")
        s1_c3.metric(
            "0050 停損線（本波低點）",
            f"{etf_stop:.2f} 元",
            f"停損距 {etf_stop_dist*100:.2f}%（{'⚠️超過5%已降載' if is_de_risk else '標準80%配置'}）",
        )
        s1_c4.metric(
            "建議配置股數（含零股）",
            f"{etf_shares:,} 股",
            f"預估價金含費：{etf_cost:,} 元",
        )

        is_empty_hand = len(st.session_state["saved_holdings"]) == 0
        if is_bull_regime:
            st.caption("ℹ️ 目前大盤已開啟多頭綠燈，優先執行第二階段右側強勢個股掃描。")
        elif not is_empty_hand:
            st.caption("ℹ️ 目前帳上已有持倉部位，Stage 1 0050 代打僅在完全空手且大盤偏空時啟動。")
        elif sig_a or sig_b:
            sig_name = "訊號 A（破底後收紅 K 站回）" if sig_a else "訊號 B（止跌連 2 日不破低且站上 5MA）"
            st.success(
                f"🚀 **觸發第一階段 {sig_name}！** 建議 13:15 尾盤買進 **0050 共 {etf_shares:,} 股**"
                f"（{etf_shares // 1000} 張 ＋ {etf_shares % 1000} 股零股），並於隔日盤前設定 **{etf_stop:.2f} 元** 觸價停損智慧單。"
            )
        else:
            st.info(
                f"⏳ **Stage 1 待機中**：尚未同時滿足「跌破前低（{prev_20d_low:,.2f}）後收紅站回（訊號 A）」"
                f"或「止跌連 2 日不破低且站上 5MA（{ma5_v:,.0f}，訊號 B）」，目前維持 100% 現金觀望。"
            )

        # ------------------------------------------------------
        # D. 第二階段（Stage 2）：200 檔主流標的五道濾網掃描
        # ------------------------------------------------------
        render_stage_header(
            "🎯 第二階段（Stage 2）：200 檔主流標的五道濾網掃描",
            "NumPy 向量化極速掃描｜尾盤買黑不追高、1R 部位自動核算",
        )

        today_tw_str = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d")
        opened_today = any(
            normalize_date_str(h.get("進場日期", "")) == today_tw_str
            for h in st.session_state["saved_holdings"]
        )
        if opened_today:
            st.warning("⚠️ **今日開倉額度已用畢**：帳上已有今日進場之部位，依「每日限新開 1 倉」鐵律，今日不再新增買進。")

        candidates, raw_pass_cnt, excl_sec_cnt = scan_stage2_vectorized(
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

        if not is_bull_regime:
            st.caption(
                f"🔒 目前大盤總開關為【紅燈關閉】，以下僅供盤中強勢結構觀察參考"
                f"（符合個股五道濾網共 {raw_pass_cnt} 檔，其中 {excl_sec_cnt} 檔屬已持有族群）："
            )
        else:
            st.caption(
                f"✅ 200 檔向量化掃描完成：共 **{raw_pass_cnt} 檔** 通過五道技術濾網"
                f"（已自動標記 {excl_sec_cnt} 檔同族群部位，依 20 日動能強弱排序）："
            )

        if candidates:
            disp_cols = [
                "狀態",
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
            df_cand = pd.DataFrame(candidates)[disp_cols]
            st.dataframe(
                df_cand,
                width="stretch",
                hide_index=True,
                key="df_stage2_radar",
            )
        else:
            st.info("目前篩選條件下，無同時通過五道技術濾網與停損區間（3.5%～8.0%）的回測黑 K 標的。")

        # ------------------------------------------------------
        # E. 第三階段（Stage 3）：庫存即時出場決策監控
        # ------------------------------------------------------
        render_stage_header(
            "📡 第三階段（Stage 3）：庫存即時出場決策監控",
            "+1R 減碼設含稅保本單 ｜ +2R 啟動 20MA 月線移動停利",
        )

        if stage3_rows:
            st.dataframe(
                pd.DataFrame(stage3_rows),
                width="stretch",
                hide_index=True,
                key="df_stage3_monitor",
            )
        else:
            st.info("目前帳戶空手，無持倉部位；可於下方表格新增庫存，或點擊左側「📥 載入模擬庫存」一鍵測試。")

        st.session_state["live_snapshot"] = {
            "etf_df": etf_df,
            "live_map": live_map,
            "quote_source": quote_mode_label,
            "fetch_time": sync_clock,
        }

    except Exception as frag_exc:
        st.error(f"⚠️ 即時監控模組執行異常：{type(frag_exc).__name__}: {frag_exc}")


render_live_monitoring_fragment(kw_filter_val, sec_filter_val, only_open_sec_val)


# ==========================================================
# 9. 精簡版庫存編輯工作區（獨立於 10 秒輪詢外，確保打字零中斷）
# ==========================================================
snap = st.session_state.get("live_snapshot")
etf_df_cur = snap["etf_df"] if snap else etf_hist

st.markdown("---")
st.markdown("##### 📝 庫存部位設定與停損鎖定（初始停損填 0 將自動依策略計算並鎖定）")

with st.form("stage3_holdings_form"):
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
    default_holdings = pd.DataFrame(editor_rows)[
        ["代號", "買進均價", "目前持有股數", "進場日期", "初始停損價", "已減碼"]
    ]

    edited_holdings = st.data_editor(
        default_holdings,
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        column_config={
            "代號": st.column_config.TextColumn("代號", required=False),
            "買進均價": st.column_config.NumberColumn("買進均價", min_value=0.0, format="%.2f"),
            "目前持有股數": st.column_config.NumberColumn("持有股數", min_value=0, step=1),
            "進場日期": st.column_config.TextColumn("進場日期 (YYYY-MM-DD)", required=False),
            "初始停損價": st.column_config.NumberColumn("鎖定停損 (0=自動)", min_value=0.0, format="%.2f"),
            "已減碼": st.column_config.CheckboxColumn("已減碼", default=False),
        },
        key=f"s3_ed_{st.session_state['editor_version']}",
    )

    submitted = st.form_submit_button(
        "💾 儲存庫存並鎖定風控參數",
        width="stretch",
        type="primary",
    )

if submitted:
    old_map = {
        strip_suffix(h["代號"]): h
        for h in st.session_state["saved_holdings"]
        if h.get("代號")
    }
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
                    raw_code, buy_p, in_dt, stock_hist_dict, etf_df_cur
                )
                if not in_dt:
                    in_dt = auto_dt
                if in_stp <= 0:
                    in_stp = auto_stp

            prev_rec = old_map.get(raw_code, {})
            prev_hi = float(prev_rec.get("進場後最高價", buy_p))
            cleaned.append({
                "代號": raw_code,
                "買進均價": round(buy_p, 2),
                "目前持有股數": shares,
                "進場日期": in_dt,
                "初始停損價": round_tw_tick(in_stp, mode="floor"),
                "已減碼": in_hv,
                "進場後最高價": max(round(buy_p, 2), prev_hi),
            })

    st.session_state["saved_holdings"] = cleaned
    st.session_state["editor_version"] += 1
    st.session_state["pending_toast"] = f"✅ 已更新庫存並鎖定風控參數（共 {len(cleaned)} 檔）！"
    st.rerun()


# ==========================================================
# 10. 側邊欄「試用模擬庫存沙盒」（已移除 Bug 診斷報告下載器）
# ==========================================================
if TRIAL_MODE:
    with sidebar_trial_box.container():
        st.markdown("---")
        st.markdown("### 🧪 試用模擬庫存沙盒")
        c_demo1, c_demo2 = st.columns(2)
        if c_demo1.button(
            "📥 載入模擬庫存",
            width="stretch",
            help="一鍵填入含零股、未鎖停損股、已減碼股與非觀察池個股的測試部位",
            key="trial_load_demo_btn",
        ):
            cur_live = snap.get("live_map", {}) if snap else {}
            d_cash, d_hold = build_trial_demo_portfolio(stock_hist_dict, cur_live)
            st.session_state["saved_base_cash"] = d_cash
            st.session_state["_pending_base_cash"] = d_cash
            st.session_state["saved_holdings"] = d_hold
            st.session_state["editor_version"] += 1
            st.session_state["pending_toast"] = (
                "✅ 已載入動態模擬庫存（50萬本金＋4檔測試部位）！"
            )
            st.rerun()

        if c_demo2.button(
            "🗑️ 清空重設空手",
            width="stretch",
            help="重置為 50 萬完全空手狀態（可測試 Stage 1 0050 代打偵測）",
            key="trial_reset_demo_btn",
        ):
            st.session_state["saved_base_cash"] = TRIAL_DEFAULT_CASH
            st.session_state["_pending_base_cash"] = TRIAL_DEFAULT_CASH
            st.session_state["saved_holdings"] = []
            st.session_state["editor_version"] += 1
            st.session_state["pending_toast"] = "🔄 已重置為 500,000 元空手測試環境！"
            st.rerun()
