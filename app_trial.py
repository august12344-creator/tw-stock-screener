import concurrent.futures
import datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
import glob
import hashlib
import hmac
import math
import os
import pickle
import re
import threading
import time

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
import streamlit as st
import urllib3
from urllib3.util.retry import Retry
import yfinance as yf

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

### ==========================================================
### 1. 網頁基本設定與策略常數（簡易趨勢篩選版｜無帳本無下單試算）
### ==========================================================
st.set_page_config(
    page_title="台股趨勢篩選簡易版 v1.0",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

TW_TZ = datetime.timezone(datetime.timedelta(hours=8))

# 預設密碼採 SHA-256 雜湊儲存；若部署至雲端亦支援由 st.secrets 覆蓋
_DEFAULT_PW_HASH = "7624af0f53c1fe6506c25bbec0bef5f57302220f237accbfc766359bec4b56fe"

CONFIG = {
    "min_avg_vol_shares": 800000,  # 20日均量 >= 800張
    "max_bias_10ma": 0.06,         # 10MA 乖離 <= 6%
    "max_bias_60ma": 0.25,         # 60MA 乖離 <= 25%
    "min_stop_pct": 0.035,         # 停損距下限 3.5%
    "max_stop_pct": 0.08,          # 停損距上限 8.0%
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
    # ================= 擴充 100 檔（補足完整 200 檔觀察池） =================
    "6488.TWO": ("環球晶", "矽晶圓"),
    "5483.TWO": ("中美晶", "矽晶圓"),
    "6182.TWO": ("合晶", "矽晶圓"),
    "3532.TW": ("台勝科", "矽晶圓"),
    "3016.TW": ("嘉晶", "化合物半導體"),
    "3707.TWO": ("漢磊", "化合物半導體"),
    "3105.TWO": ("穩懋", "PA砷化鎵"),
    "8086.TWO": ("宏捷科", "PA砷化鎵"),
    "2455.TW": ("全新", "PA砷化鎵"),
    "3081.TWO": ("聯亞", "矽光子CPO"),
    "3163.TWO": ("波若威", "矽光子CPO"),
    "4908.TWO": ("前鼎", "矽光子CPO"),
    "6515.TW": ("穎崴", "半導體測試介面"),
    "6223.TWO": ("旺矽", "半導體測試介面"),
    "6683.TWO": ("雍智科技", "半導體測試介面"),
    "6510.TWO": ("精測", "半導體測試介面"),
    "1560.TW": ("中砂", "半導體耗材"),
    "8028.TW": ("昇陽半導體", "半導體晶圓"),
    "2404.TW": ("漢唐", "無塵室工程"),
    "6196.TW": ("帆宣", "半導體設備"),
    "6139.TW": ("亞翔", "無塵室工程"),
    "5536.TWO": ("聖暉*", "無塵室工程"),
    "6613.TWO": ("朋億*", "無塵室工程"),
    "6691.TW": ("洋基工程", "無塵室工程"),
    "5434.TW": ("崇越", "半導體通路材料"),
    "3010.TW": ("華立", "半導體通路材料"),
    "3702.TW": ("大聯大", "IC通路"),
    "3036.TW": ("文曄", "IC通路"),
    "8112.TW": ("至上", "IC通路"),
    "3211.TWO": ("順達", "BBU電池模組"),
    "6121.TWO": ("新普", "BBU電池模組"),
    "4931.TWO": ("新盛力", "BBU電池模組"),
    "6781.TW": ("AES-KY", "BBU電池模組"),
    "2059.TW": ("川湖", "AI伺服器機構"),
    "8210.TW": ("勤誠", "AI伺服器機構"),
    "3693.TWO": ("營邦", "AI伺服器機構"),
    "6117.TW": ("迎廣", "AI伺服器機構"),
    "3013.TW": ("晟銘電", "AI伺服器機構"),
    "2377.TW": ("微星", "PC與板卡"),
    "3515.TW": ("華擎", "PC與板卡"),
    "3005.TW": ("神基", "強固電腦"),
    "2395.TW": ("研華", "工業電腦"),
    "6414.TW": ("樺漢", "工業電腦"),
    "8114.TW": ("振樺電", "工業電腦"),
    "6166.TW": ("凌華", "工業電腦"),
    "3088.TWO": ("艾訊", "工業電腦"),
    "6206.TW": ("飛捷", "工業電腦"),
    "2360.TW": ("致茂", "量測與自動化"),
    "2474.TW": ("可成", "金屬機殼"),
    "2637.TW": ("慧洋-KY", "散裝航運"),
    "2354.TW": ("鴻準", "金屬機殼"),
    "4938.TW": ("和碩", "電子代工"),
    "2312.TW": ("金寶", "電子代工"),
    "2328.TW": ("廣宇", "電子零組件"),
    "2392.TW": ("正崴", "電子零組件"),
    "2492.TW": ("華新科", "被動元件"),
    "6173.TWO": ("信昌電", "被動元件"),
    "2478.TW": ("大毅", "被動元件"),
    "2428.TW": ("興勤", "被動元件"),
    "3042.TW": ("晶技", "石英元件"),
    "6271.TW": ("同欣電", "封測"),
    "6789.TW": ("采鈺", "光學感測"),
    "3374.TWO": ("精材", "封測"),
    "3264.TWO": ("欣銓", "封測"),
    "6257.TW": ("矽格", "封測"),
    "3265.TWO": ("台星科", "封測"),
    "2329.TW": ("華泰", "封測"),
    "6548.TWO": ("長科*", "導線架"),
    "2351.TW": ("順德", "導線架"),
    "5285.TW": ("界霖", "導線架"),
    "1504.TW": ("東元", "重電能源"),
    "1605.TW": ("華新", "電線電纜"),
    "9958.TW": ("世紀鋼", "離岸風電"),
    "3708.TW": ("上緯投控", "離岸風電"),
    "6472.TW": ("保瑞", "生技醫療"),
    "6869.TW": ("雲豹能源", "綠能環保"),
    "8926.TW": ("台汽電", "重電能源"),
    "1301.TW": ("台塑", "塑化"),
    "1303.TW": ("南亞", "塑化"),
    "1326.TW": ("台化", "塑化"),
    "6505.TW": ("台塑化", "塑化"),
    "2002.TW": ("中鋼", "鋼鐵"),
    "2014.TW": ("中鴻", "鋼鐵"),
    "2027.TW": ("大成鋼", "鋼鐵"),
    "1101.TW": ("台泥", "水泥"),
    "1102.TW": ("亞泥", "水泥"),
    "1216.TW": ("統一", "食品內需"),
    "2912.TW": ("統一超", "百貨零售"),
    "2207.TW": ("和泰車", "汽車"),
    "1319.TW": ("東陽", "汽車零組件"),
    "1522.TW": ("堤維西", "汽車零組件"),
    "9914.TW": ("美利達", "自行車"),
    "9921.TW": ("巨大", "自行車"),
    "1476.TW": ("儒鴻", "紡織成衣"),
    "1477.TW": ("聚陽", "紡織成衣"),
    "9904.TW": ("寶成", "製鞋"),
    "9910.TW": ("豐泰", "製鞋"),
    "2412.TW": ("中華電", "電信"),
    "3045.TW": ("台灣大", "電信"),
    "4904.TW": ("遠傳", "電信"),
}

TOTAL_UNIVERSE = len(STOCK_UNIVERSE)
OTC_UNIVERSE_CODES = {
    re.sub(r"\.TWO?$", "", k, flags=re.IGNORECASE) for k in STOCK_UNIVERSE if k.endswith(".TWO")
}
TOTAL_OTC = len(OTC_UNIVERSE_CODES)
ALL_SECTORS = sorted(list({v[1] for v in STOCK_UNIVERSE.values()}))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HIST_CACHE_PREFIX = os.path.join(BASE_DIR, ".hist_simple_cache_v2_")


def _get_universe_hash() -> str:
    joined = ",".join(sorted(STOCK_UNIVERSE.keys()))
    return hashlib.md5(joined.encode("utf-8")).hexdigest()[:8]


### ==========================================================
### 2. 介面樣式與版頭元件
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

        /* ==============================================================
           大盤儀表板 CSS 區塊（鎖定雙區網格、字級階層與 st.expander 內外邊距一致）
           ============================================================== */
        div.element-container:has(.mkt-grid-marker) {
            display: none !important;
            margin: 0 !important;
            padding: 0 !important;
        }
        div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] {
            display: grid !important;
            grid-template-columns: repeat(2, minmax(176px, 1.14fr)) repeat(4, minmax(132px, 1fr)) !important;
            gap: 10px !important;
            align-items: stretch !important;
            width: 100% !important;
            margin: 0 !important;
        }
        div.element-container:has(.mkt-grid-sub) + div[data-testid="stHorizontalBlock"] {
            margin-bottom: 10px !important;
        }
        div.element-container:has(.mkt-grid-sub) + div[data-testid="stHorizontalBlock"]:last-child {
            margin-bottom: 0 !important;
        }
        div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
            width: 100% !important;
            min-width: 0 !important;
            flex: unset !important;
            display: flex !important;
            flex-direction: column !important;
        }
        div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] div[data-testid="stMetric"] {
            height: 100% !important;
            min-height: 92px !important;
            box-sizing: border-box !important;
            padding: 11px 14px !important;
            display: flex !important;
            flex-direction: column !important;
            justify-content: center !important;
        }
        /* 左區（第 1、2 欄主卡區）與右區（第 3～6 欄均線區）視覺區隔 */
        div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(-n+2) div[data-testid="stMetric"] {
            background-color: rgba(59, 130, 246, 0.065) !important;
            border-color: rgba(59, 130, 246, 0.30) !important;
        }
        div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(2) {
            padding-right: 4px !important;
            border-right: 1px dashed rgba(148, 163, 184, 0.32) !important;
        }
        /* 字級階層鎖定（主卡區 vs 均線區，st.expander 展開內外字級完全一致） */
        div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] div[data-testid="stMetricLabel"] {
            font-size: 0.82rem !important;
            line-height: 1.3 !important;
            font-weight: 600 !important;
            opacity: 0.86 !important;
            white-space: nowrap !important;
            overflow: hidden !important;
            text-overflow: ellipsis !important;
        }
        div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(-n+2) div[data-testid="stMetricValue"] {
            font-size: 1.44rem !important;
            line-height: 1.22 !important;
            font-weight: 800 !important;
            font-variant-numeric: tabular-nums !important;
        }
        div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(n+3) div[data-testid="stMetricValue"] {
            font-size: 1.28rem !important;
            line-height: 1.25 !important;
            font-weight: 700 !important;
            font-variant-numeric: tabular-nums !important;
        }
        div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] div[data-testid="stMetricDelta"] {
            font-size: 0.82rem !important;
            line-height: 1.25 !important;
            font-weight: 600 !important;
            font-variant-numeric: tabular-nums !important;
        }
        /* st.expander 內外邊距一致化（消除展開區左右內縮落差，確保三列六欄垂直精準對齊） */
        div[data-testid="stExpander"] {
            border: 1px solid rgba(148, 163, 184, 0.25);
            border-radius: 10px;
            background-color: rgba(148, 163, 184, 0.03);
            margin-top: 10px !important;
            margin-bottom: 12px !important;
            padding: 0 !important;
        }
        div[data-testid="stExpander"] > details {
            border: none !important;
            margin: 0 !important;
            padding: 0 !important;
        }
        div[data-testid="stExpander"] > details > summary {
            padding: 10px 14px !important;
            font-size: 0.86rem !important;
            font-weight: 650 !important;
            line-height: 1.4 !important;
        }
        div[data-testid="stExpander"] div[data-testid="stExpanderDetails"],
        div[data-testid="stExpander"] > details > div {
            padding: 4px 0 6px 0 !important;
            margin: 0 !important;
        }
        @media (max-width: 1180px) {
            div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] {
                grid-template-columns: repeat(3, minmax(0, 1fr)) !important;
            }
            div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(2) {
                padding-right: 0 !important;
                border-right: none !important;
            }
        }
        @media (max-width: 680px) {
            div.element-container:has(.mkt-grid-marker) + div[data-testid="stHorizontalBlock"] {
                grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
            }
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
        .regime-defense {
            background-color: rgba(245, 158, 11, 0.10);
            border: 1px solid rgba(245, 158, 11, 0.45);
            border-left: 6px solid #f59e0b;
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
        .login-card {
            max-width: 420px;
            margin: 8vh auto 18px auto;
            padding: 28px 28px 18px 28px;
            border-radius: 16px;
            background: linear-gradient(145deg, rgba(15, 23, 42, 0.94), rgba(30, 41, 59, 0.90));
            border: 1px solid rgba(56, 189, 248, 0.30);
            box-shadow: 0 18px 40px rgba(2, 6, 23, 0.40);
            text-align: center;
            color: #f8fafc;
        }
        .login-title {
            font-size: 1.45rem;
            font-weight: 800;
            letter-spacing: 0.4px;
            margin-bottom: 6px;
        }
        .login-sub {
            font-size: 0.86rem;
            color: #cbd5e1;
            margin-bottom: 0;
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
### 3. 登入密碼保護閘門（未驗證前不發起任何網路請求或載入行情）
### ==========================================================
def _verify_app_password(input_pw: str) -> bool:
    if not input_pw:
        return False
    input_hash = hashlib.sha256(input_pw.encode("utf-8")).hexdigest()
    target_hash = _DEFAULT_PW_HASH
    try:
        if "APP_PASSWORD_HASH" in st.secrets and str(st.secrets["APP_PASSWORD_HASH"]).strip():
            target_hash = str(st.secrets["APP_PASSWORD_HASH"]).strip().lower()
        elif "APP_PASSWORD" in st.secrets and str(st.secrets["APP_PASSWORD"]).strip():
            secret_pw = str(st.secrets["APP_PASSWORD"]).strip()
            target_hash = hashlib.sha256(secret_pw.encode("utf-8")).hexdigest()
    except Exception:
        pass
    return hmac.compare_digest(input_hash, target_hash)


def _render_login_gate():
    st.markdown(
        """
        <div class="login-card">
            <div class="login-title">📈 台股趨勢篩選簡易版</div>
            <div class="login-sub">純證交所／櫃買雙軌行情 ｜ 五道技術濾網雷達 ｜ 請先驗證密碼</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    _, mid_col, _ = st.columns([1.2, 1.0, 1.2])
    with mid_col:
        with st.form("login_form", clear_on_submit=True):
            pw_input = st.text_input(
                "登入密碼",
                type="password",
                placeholder="請輸入存取密碼",
            )
            submitted = st.form_submit_button("🔓 登入系統", type="primary", width="stretch")
        if submitted:
            if _verify_app_password(pw_input):
                st.session_state["authenticated"] = True
                st.session_state.pop("_login_error", None)
                st.rerun()
            else:
                st.session_state["_login_error"] = True
        if st.session_state.get("_login_error"):
            st.error("密碼錯誤，請重新輸入。")


inject_pro_css()
if not st.session_state.get("authenticated", False):
    _render_login_gate()
    st.stop()


### ==========================================================
### 4. 台股價格升降單位與 K 線型態分類
### ==========================================================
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
    return re.sub(r"\.TWO?$", "", str(code).strip(), flags=re.IGNORECASE)


def _norm_date_str(val) -> str:
    """將日期字串或 Timestamp 正規化為 YYYY-MM-DD（供熱迴圈 O(1) 字串比較）"""
    if val is None:
        return ""
    if isinstance(val, (pd.Timestamp, datetime.datetime, datetime.date)):
        return val.strftime("%Y-%m-%d")
    s = str(val).strip().replace("/", "-")
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return s[:10] if len(s) >= 10 else s


def is_etf_code(code: str) -> bool:
    c = strip_suffix(code)
    return c.startswith("00")


CODE_TO_TICKER = {strip_suffix(k): k for k in STOCK_UNIVERSE}
UNIVERSE_NAME_MAP = {strip_suffix(k): v[0] for k, v in STOCK_UNIVERSE.items()}


def resolve_stock_name(code: str, live_map: dict = None) -> str:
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
### 5. 純證交所／櫃買雙軌引擎（加權指數＋櫃買指數＋觀察池｜快慢分離排程）
### ==========================================================
_TWSE_THREAD_LOCAL = threading.local()
_MIS_COOKIE_LOCK = threading.Lock()
_MIS_COOKIE_STATE = {"cookies": {}, "ts": 0.0}


def get_twse_session() -> requests.Session:
    sess = getattr(_TWSE_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.verify = False  # 證交所／櫃買官網專用關閉憑證驗證，避免 SSLError 靜默失敗
        retries = Retry(
            total=1,
            backoff_factor=0.15,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=("GET",),
        )
        adapter = HTTPAdapter(pool_connections=8, pool_maxsize=8, max_retries=retries)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        _TWSE_THREAD_LOCAL.session = sess
    return sess


def _get_cached_mis_cookies(headers: dict, force_refresh: bool = False) -> dict:
    """執行緒安全 MIS Cookie 預熱快取（有效 TTL 900s，失敗冷卻 60s）"""
    now_m = time.monotonic()
    with _MIS_COOKIE_LOCK:
        cached_ck = _MIS_COOKIE_STATE["cookies"]
        ttl_s = 900.0 if cached_ck else 60.0
        if (
            (not force_refresh)
            and _MIS_COOKIE_STATE["ts"] > 0
            and (now_m - _MIS_COOKIE_STATE["ts"]) < ttl_s
        ):
            return dict(cached_ck)
        try:
            resp = get_twse_session().get(
                "https://mis.twse.com.tw/stock/fibest.jsp",
                headers=headers,
                timeout=3.5,
            )
            ck = resp.cookies.get_dict() if resp.status_code == 200 else {}
        except Exception:
            ck = {}
        if ck:
            _MIS_COOKIE_STATE["cookies"] = dict(ck)
        _MIS_COOKIE_STATE["ts"] = time.monotonic()
        return dict(_MIS_COOKIE_STATE["cookies"])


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
        s = str(val).replace(",", "").replace("+", "").replace("X", "").strip()
        if not s or s in ("--", "---", "-", "N/A"):
            return None
        return float(s)
    except Exception:
        return None


def _parse_roc_date(roc_str: str):
    """同時支援民國/西元斜線或橫線日期 (115/12/14, 2026/12/14, 2026-12-14)、7碼民國年與8碼西元年"""
    try:
        s = str(roc_str).strip()
        parts = re.split(r"[/-]", s)
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            y_raw = int(parts[0])
            y = y_raw if y_raw >= 1911 else (y_raw + 1911)
            m = int(parts[1])
            d = int(parts[2])
            return pd.Timestamp(year=y, month=m, day=d)
        if len(s) == 7 and s.isdigit():
            y = int(s[:3]) + 1911
            m = int(s[3:5])
            d = int(s[5:7])
            return pd.Timestamp(year=y, month=m, day=d)
        if len(s) == 8 and s.isdigit():
            return pd.Timestamp(
                year=int(s[:4]), month=int(s[4:6]), day=int(s[6:8])
            )
    except Exception:
        pass
    return None


def _recent_month_tags(tw_now: datetime.datetime, n: int = 5) -> list:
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
        resp = get_twse_session().get(url, headers=headers, timeout=5)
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
                rows.append(
                    {
                        "Date": dt,
                        "Open": o,
                        "High": h,
                        "Low": l,
                        "Close": c,
                        "Volume": 0.0,
                    }
                )
    except Exception:
        pass
    return rows


def _extract_tpex_inx_rows(payload: dict) -> list:
    """從櫃買中心 indexInfo/inx JSON 解析 OHLC 與漲跌（相容 tables / fields+data / aaData）"""
    rows_out = []
    if not isinstance(payload, dict):
        return rows_out

    candidate_tables = []
    if isinstance(payload.get("tables"), list):
        candidate_tables.extend(payload["tables"])
    if isinstance(payload.get("fields"), list) and isinstance(payload.get("data"), list):
        candidate_tables.append({"fields": payload["fields"], "data": payload["data"]})

    for tbl in candidate_tables:
        fields = [str(x).strip() for x in tbl.get("fields", [])]
        idx_d = next((i for i, f in enumerate(fields) if "日期" in f), -1)
        idx_cl = next((i for i, f in enumerate(fields) if "收盤" in f), -1)
        if idx_d < 0 or idx_cl < 0:
            continue
        idx_o = next((i for i, f in enumerate(fields) if "開盤" in f), -1)
        idx_h = next((i for i, f in enumerate(fields) if "最高" in f), -1)
        idx_l = next((i for i, f in enumerate(fields) if "最低" in f), -1)
        idx_chg = next(
            (i for i, f in enumerate(fields) if "漲跌" in f and "%" not in f and "幅" not in f),
            -1,
        )
        for row in tbl.get("data", []):
            if len(row) <= max(idx_d, idx_cl):
                continue
            dt = _parse_roc_date(row[idx_d])
            c_px = _parse_num(row[idx_cl])
            if not dt or c_px is None:
                continue
            o_px = (_parse_num(row[idx_o]) if 0 <= idx_o < len(row) else None) or c_px
            h_px = (_parse_num(row[idx_h]) if 0 <= idx_h < len(row) else None) or c_px
            l_px = (_parse_num(row[idx_l]) if 0 <= idx_l < len(row) else None) or c_px
            chg_v = _parse_signed_change(row[idx_chg]) if 0 <= idx_chg < len(row) else None
            rows_out.append(
                {
                    "Date": dt,
                    "Open": o_px,
                    "High": max(h_px, o_px, c_px),
                    "Low": min(l_px, o_px, c_px),
                    "Close": c_px,
                    "Change": chg_v,
                    "Volume": 0.0,
                }
            )
        if rows_out:
            break

    if not rows_out and isinstance(payload.get("aaData"), list):
        for row in payload["aaData"]:
            if len(row) < 5:
                continue
            dt = _parse_roc_date(row[0])
            c_px = _parse_num(row[4])
            if not dt or c_px is None:
                continue
            o_px = _parse_num(row[1]) or c_px
            h_px = _parse_num(row[2]) or c_px
            l_px = _parse_num(row[3]) or c_px
            chg_v = _parse_signed_change(row[5]) if len(row) >= 6 else None
            rows_out.append(
                {
                    "Date": dt,
                    "Open": o_px,
                    "High": max(h_px, o_px, c_px),
                    "Low": min(l_px, o_px, c_px),
                    "Close": c_px,
                    "Change": chg_v,
                    "Volume": 0.0,
                }
            )

    rows_out.sort(key=lambda r: r["Date"])
    return rows_out


def _fetch_one_tpex_index_month(m_tag: str) -> list:
    """抓取櫃買中心單月櫃買指數日線（m_tag 格式：YYYYMM01）"""
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.tpex.org.tw/",
    }
    date_slash = f"{m_tag[:4]}/{m_tag[4:6]}/01"
    url = "https://www.tpex.org.tw/www/zh-tw/indexInfo/inx"
    try:
        resp = get_twse_session().get(
            url,
            params={"date": date_slash, "response": "json"},
            headers=headers,
            timeout=6,
        )
        if resp.status_code != 200:
            return []
        parsed = _extract_tpex_inx_rows(resp.json())
        return [
            {
                "Date": r["Date"],
                "Open": r["Open"],
                "High": r["High"],
                "Low": r["Low"],
                "Close": r["Close"],
                "Volume": 0.0,
            }
            for r in parsed
        ]
    except Exception:
        return []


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


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    d = df.copy()
    d["MA5"] = d["Close"].rolling(5, min_periods=1).mean()
    d["MA10"] = d["Close"].rolling(10, min_periods=1).mean()
    d["MA20"] = d["Close"].rolling(20, min_periods=1).mean()
    d["MA60"] = d["Close"].rolling(60, min_periods=1).mean()
    d["Prev_Close"] = d["Close"].shift(1).fillna(d["Open"])
    d["Prev_Low_20d"] = d["Low"].shift(1).rolling(20, min_periods=1).min()
    d["Vol_MA20"] = d["Volume"].rolling(20, min_periods=1).mean()
    return d


def merge_live_bar(
    hist_df: pd.DataFrame,
    live_quote: dict,
    prev_trade_date=None,
    is_index: bool = False,
) -> tuple:
    """將即時報價合併進歷史日線 DataFrame，並自動偵測與校正除息跳空缺口（指數不適用除息扣減）"""
    if hist_df is None or hist_df.empty or not live_quote:
        return hist_df, 0.0, False

    df = hist_df.copy()
    live_dt = pd.to_datetime(live_quote["date"])
    ex_div_gap = 0.0

    if live_quote.get("has_ref") and float(live_quote.get("Prev_Close", 0)) > 0:
        ref_prev = float(live_quote["Prev_Close"])
        prior_rows = df[df.index < live_dt]
        if not prior_rows.empty:
            hist_prev_c = float(prior_rows.iloc[-1]["Close"])
            if is_index:
                # 大盤指數絕無除息；若歷史日線落後 1 交易日導致前收不一致，自動補齊 T-1 昨收 K 棒確保均線與昨收精準
                if abs(hist_prev_c - ref_prev) > 0.05:
                    inferred_prev_dt = (
                        pd.to_datetime(prev_trade_date)
                        if (
                            prev_trade_date is not None
                            and pd.to_datetime(prev_trade_date) > prior_rows.index[-1]
                            and pd.to_datetime(prev_trade_date) < live_dt
                        )
                        else (live_dt - pd.tseries.offsets.BDay(1))
                    )
                    if inferred_prev_dt > prior_rows.index[-1] and inferred_prev_dt < live_dt:
                        df.loc[inferred_prev_dt] = {
                            "Open": ref_prev,
                            "High": ref_prev,
                            "Low": ref_prev,
                            "Close": ref_prev,
                            "Volume": 0.0,
                        }
                        df = df.sort_index()
            else:
                # 僅在歷史日線前一日與 prev_trade_date 連續一致時才進行除息跳空偵測，避免缺日把下跌誤扣成除息
                is_contiguous_prev = (
                    prev_trade_date is not None
                    and pd.to_datetime(prior_rows.index[-1]).normalize()
                    == pd.to_datetime(prev_trade_date).normalize()
                )
                if is_contiguous_prev:
                    diff = hist_prev_c - ref_prev
                    if hist_prev_c > 0 and diff > 0.05 and (diff / hist_prev_c) >= 0.005:
                        ex_div_gap = round(diff, 2)
                        for col in ("Open", "High", "Low", "Close"):
                            df.loc[df.index < live_dt, col] = (
                                df.loc[df.index < live_dt, col] - ex_div_gap
                            ).clip(lower=0.01)

    new_row = pd.DataFrame(
        [
            {
                "Open": float(live_quote["Open"]),
                "High": float(live_quote["High"]),
                "Low": float(live_quote["Low"]),
                "Close": float(live_quote["Close"]),
                "Volume": float(live_quote.get("Volume", 0.0)),
            }
        ],
        index=[live_dt],
    )
    if live_dt in df.index:
        df.loc[live_dt] = new_row.iloc[0]
    else:
        df = pd.concat([df, new_row]).sort_index()

    is_stale = False
    if prev_trade_date is not None and live_dt < prev_trade_date:
        is_stale = True

    return df, ex_div_gap, is_stale


def precompute_universe_snapshot_vectors(stock_hist_dict: dict) -> dict:
    """預計算 200 檔歷史基期與 2D NumPy 尾端矩陣（供盤中雙軌極速向量化掃描）"""
    codes, tickers, names, sectors, is_otc_list = [], [], [], [], []
    prev_close, ma5_sum4, ma10_sum9, ma20_sum19, ma60_sum59 = [], [], [], [], []
    ma20_5d_ago, vol_sum19, low_4d, close_20d_ago = [], [], [], []
    last_hist_date, last_hist_date_str = [], []
    close_tail_rows, low_tail_rows, vol_tail_rows = [], [], []

    for t, (nm, sec) in STOCK_UNIVERSE.items():
        cdf = stock_hist_dict.get(t)
        if cdf is None or len(cdf) < 64:
            continue
        c_arr = cdf["Close"].to_numpy(dtype=np.float64)
        l_arr = cdf["Low"].to_numpy(dtype=np.float64)
        v_arr = cdf["Volume"].to_numpy(dtype=np.float64)
        last_dt = cdf.index[-1]

        codes.append(strip_suffix(t))
        tickers.append(t)
        names.append(nm)
        sectors.append(sec)
        is_otc_list.append(t.endswith(".TWO"))
        prev_close.append(c_arr[-1])
        ma5_sum4.append(np.sum(c_arr[-4:]))
        ma10_sum9.append(np.sum(c_arr[-9:]))
        ma20_sum19.append(np.sum(c_arr[-19:]))
        ma60_sum59.append(np.sum(c_arr[-59:]))
        ma20_5d_ago.append(np.mean(c_arr[-25:-5]))
        vol_sum19.append(np.sum(v_arr[-19:]))
        low_4d.append(np.min(l_arr[-4:]))
        close_20d_ago.append(c_arr[-20])
        last_hist_date.append(last_dt)
        last_hist_date_str.append(_norm_date_str(last_dt))
        close_tail_rows.append(c_arr[-62:])
        low_tail_rows.append(l_arr[-5:])
        vol_tail_rows.append(v_arr[-21:])

    n_ok = len(codes)
    return {
        "codes": np.array(codes, dtype=object),
        "tickers": np.array(tickers, dtype=object),
        "names": np.array(names, dtype=object),
        "sectors": np.array(sectors, dtype=object),
        "is_otc": np.array(is_otc_list, dtype=bool),
        "prev_close": np.array(prev_close, dtype=np.float64),
        "ma5_sum4": np.array(ma5_sum4, dtype=np.float64),
        "ma10_sum9": np.array(ma10_sum9, dtype=np.float64),
        "ma20_sum19": np.array(ma20_sum19, dtype=np.float64),
        "ma60_sum59": np.array(ma60_sum59, dtype=np.float64),
        "ma20_5d_ago": np.array(ma20_5d_ago, dtype=np.float64),
        "vol_sum19": np.array(vol_sum19, dtype=np.float64),
        "low_4d": np.array(low_4d, dtype=np.float64),
        "close_20d_ago": np.array(close_20d_ago, dtype=np.float64),
        "last_hist_date": last_hist_date,
        "last_hist_date_str": np.array(last_hist_date_str, dtype=object),
        "close_tail": (
            np.vstack(close_tail_rows) if n_ok else np.empty((0, 62), dtype=np.float64)
        ),
        "low_tail": (
            np.vstack(low_tail_rows) if n_ok else np.empty((0, 5), dtype=np.float64)
        ),
        "vol_tail": (
            np.vstack(vol_tail_rows) if n_ok else np.empty((0, 21), dtype=np.float64)
        ),
    }


def clear_disk_hist_cache():
    for f in glob.glob(os.path.join(BASE_DIR, ".hist_simple_cache_*.pkl")):
        try:
            os.remove(f)
        except Exception:
            pass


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
        resp = get_twse_session().get(url, headers=headers, timeout=10)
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
            if "證券代號" in fields and "收盤價" in fields:
                idx_c = fields.index("證券代號")
                idx_n = fields.index("證券名稱") if "證券名稱" in fields else -1
                idx_v = fields.index("成交股數") if "成交股數" in fields else -1
                idx_o = fields.index("開盤價") if "開盤價" in fields else -1
                idx_h = fields.index("最高價") if "最高價" in fields else -1
                idx_l = fields.index("最低價") if "最低價" in fields else -1
                idx_cl = fields.index("收盤價")
                idx_chg = fields.index("漲跌價差") if "漲跌價差" in fields else -1
                idx_dir = fields.index("漲跌(+/-)") if "漲跌(+/-)" in fields else -1

                for row in tbl.get("data", []):
                    if len(row) <= idx_cl:
                        continue
                    code = str(row[idx_c]).strip()
                    close_px = _parse_num(row[idx_cl])
                    if not code or close_px is None:
                        continue
                    open_px = (_parse_num(row[idx_o]) if idx_o >= 0 else None) or close_px
                    high_px = (_parse_num(row[idx_h]) if idx_h >= 0 else None) or close_px
                    low_px = (_parse_num(row[idx_l]) if idx_l >= 0 else None) or close_px
                    vol_sh = (_parse_num(row[idx_v]) if idx_v >= 0 else None) or 0.0

                    prev_y = close_px
                    has_ref = False
                    if idx_chg >= 0:
                        chg_v = _parse_signed_change(row[idx_chg])
                        raw_dir_s = str(row[idx_dir]) if idx_dir >= 0 else ""
                        dir_s = re.sub(r"<[^>]+>", "", raw_dir_s).strip()
                        if chg_v is not None:
                            if "-" in dir_s:
                                chg_v = -abs(chg_v)
                            elif "+" in dir_s:
                                chg_v = abs(chg_v)
                            prev_y = round(close_px - chg_v, 4)
                            has_ref = True

                    part[code] = {
                        "name": str(row[idx_n]).strip() if idx_n >= 0 else "",
                        "date": dt_str,
                        "time": "13:30:00",
                        "Open": open_px,
                        "High": max(high_px, close_px, open_px),
                        "Low": min(low_px, close_px, open_px),
                        "Close": close_px,
                        "Prev_Close": prev_y,
                        "has_ref": has_ref,
                        "Volume": vol_sh,
                    }
    except Exception:
        pass
    return part


def _fetch_tpex_eod_quotes() -> dict:
    """櫃買中心每日上櫃收盤行情三端點自動切換備援（完整涵蓋股票池所有 .TWO 上櫃標的）"""
    part = {}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.tpex.org.tw/",
    }
    sess = get_twse_session()

    # 端點 1：櫃買中心新版官網每日上櫃行情 JSON API
    try:
        r1 = sess.get(
            "https://www.tpex.org.tw/www/zh-tw/afterTrading/otc?response=json",
            headers=headers,
            timeout=10,
        )
        if r1.status_code == 200:
            p1 = r1.json()
            top_dt = _parse_roc_date(p1.get("date", ""))
            for tbl in p1.get("tables", []):
                fields = [str(x).strip() for x in tbl.get("fields", [])]
                idx_c = next((i for i, f in enumerate(fields) if "代號" in f), -1)
                idx_cl = next((i for i, f in enumerate(fields) if "收盤" in f), -1)
                if idx_c < 0 or idx_cl < 0:
                    continue
                idx_n = next((i for i, f in enumerate(fields) if "名稱" in f), -1)
                idx_o = next((i for i, f in enumerate(fields) if "開盤" in f), -1)
                idx_h = next((i for i, f in enumerate(fields) if "最高" in f), -1)
                idx_l = next((i for i, f in enumerate(fields) if "最低" in f), -1)
                idx_v = next((i for i, f in enumerate(fields) if "成交股數" in f), -1)
                idx_chg = next((i for i, f in enumerate(fields) if "漲跌" in f), -1)
                dt_tbl = _parse_roc_date(tbl.get("date", "")) or top_dt
                if not dt_tbl:
                    continue
                dt_str = dt_tbl.strftime("%Y-%m-%d")

                for row in tbl.get("data", []):
                    if len(row) <= idx_cl:
                        continue
                    code = str(row[idx_c]).strip()
                    close_px = _parse_num(row[idx_cl])
                    if not code or close_px is None:
                        continue
                    open_px = (_parse_num(row[idx_o]) if idx_o >= 0 else None) or close_px
                    high_px = (_parse_num(row[idx_h]) if idx_h >= 0 else None) or close_px
                    low_px = (_parse_num(row[idx_l]) if idx_l >= 0 else None) or close_px
                    vol_sh = (_parse_num(row[idx_v]) if idx_v >= 0 else None) or 0.0
                    chg_v = _parse_signed_change(row[idx_chg]) if idx_chg >= 0 else None
                    prev_y = round(close_px - chg_v, 4) if chg_v is not None else close_px
                    part[code] = {
                        "name": str(row[idx_n]).strip() if idx_n >= 0 else "",
                        "date": dt_str,
                        "time": "13:30:00",
                        "Open": open_px,
                        "High": max(high_px, close_px, open_px),
                        "Low": min(low_px, close_px, open_px),
                        "Close": close_px,
                        "Prev_Close": prev_y,
                        "has_ref": (chg_v is not None),
                        "Volume": vol_sh,
                    }
    except Exception:
        pass

    if len(part) >= 500:
        return part

    # 端點 2：櫃買中心 OpenAPI v1
    try:
        r2 = sess.get(
            "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes",
            headers=headers,
            timeout=10,
        )
        if r2.status_code == 200:
            rows = r2.json()
            if isinstance(rows, list):
                for item in rows:
                    code = str(
                        item.get("SecuritiesCompanyCode") or item.get("Code") or ""
                    ).strip()
                    dt = _parse_roc_date(item.get("Date", ""))
                    close_px = _parse_num(item.get("Close") or item.get("ClosingPrice"))
                    if not code or not dt or close_px is None:
                        continue
                    open_px = (
                        _parse_num(item.get("Open") or item.get("OpeningPrice"))
                        or close_px
                    )
                    high_px = (
                        _parse_num(item.get("High") or item.get("HighestPrice"))
                        or close_px
                    )
                    low_px = (
                        _parse_num(item.get("Low") or item.get("LowestPrice"))
                        or close_px
                    )
                    vol_sh = (
                        _parse_num(item.get("TradingShares") or item.get("TradeVolume"))
                        or 0.0
                    )
                    chg_v = _parse_signed_change(item.get("Change"))
                    prev_y = round(close_px - chg_v, 4) if chg_v is not None else close_px
                    part[code] = {
                        "name": str(
                            item.get("CompanyName") or item.get("Name") or ""
                        ).strip(),
                        "date": dt.strftime("%Y-%m-%d"),
                        "time": "13:30:00",
                        "Open": open_px,
                        "High": max(high_px, close_px, open_px),
                        "Low": min(low_px, close_px, open_px),
                        "Close": close_px,
                        "Prev_Close": prev_y,
                        "has_ref": (chg_v is not None),
                        "Volume": vol_sh,
                    }
    except Exception:
        pass

    if len(part) >= 500:
        return part

    # 端點 3：櫃買中心經典收盤行情 JSON 接口
    try:
        r3 = sess.get(
            "https://www.tpex.org.tw/web/stock/aftertrading/otc_quotes_no1430/stk_wn1430_result.php?l=zh-tw&o=json",
            headers=headers,
            timeout=10,
        )
        if r3.status_code == 200:
            p3 = r3.json()
            dt3 = _parse_roc_date(p3.get("reportDate", ""))
            if dt3:
                dt_str = dt3.strftime("%Y-%m-%d")
                for row in p3.get("aaData", []):
                    if len(row) < 8:
                        continue
                    code = str(row[0]).strip()
                    close_px = _parse_num(row[2])
                    if not code or close_px is None:
                        continue
                    chg_v = _parse_signed_change(row[3])
                    open_px = _parse_num(row[4]) or close_px
                    high_px = _parse_num(row[5]) or close_px
                    low_px = _parse_num(row[6]) or close_px
                    vol_sh = _parse_num(row[7]) or 0.0
                    prev_y = round(close_px - chg_v, 4) if chg_v is not None else close_px
                    part[code] = {
                        "name": str(row[1]).strip(),
                        "date": dt_str,
                        "time": "13:30:00",
                        "Open": open_px,
                        "High": max(high_px, close_px, open_px),
                        "Low": min(low_px, close_px, open_px),
                        "Close": close_px,
                        "Prev_Close": prev_y,
                        "has_ref": (chg_v is not None),
                        "Volume": vol_sh,
                    }
    except Exception:
        pass

    return part


@st.cache_data(ttl=300, show_spinner=False)
def _fetch_twse_taiex_eod_official() -> dict:
    """證交所官方每日加權指數收盤與漲跌點數備援（FMTQIK + MI_5MINS_HIST 雙端點）"""
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.twse.com.tw/",
    }
    sess = get_twse_session()
    ohlc_map = {}

    # 讀取當月加權指數日線 OHLC（供與 FMTQIK 官方漲跌點數合併）
    try:
        tw_now = datetime.datetime.now(TW_TZ)
        m_tag = f"{tw_now.year:04d}{tw_now.month:02d}01"
        r2 = sess.get(
            f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_5MINS_HIST?date={m_tag}&response=json",
            headers=headers,
            timeout=6,
        )
        if r2.status_code == 200:
            p2 = r2.json()
            rows2 = p2.get("data", []) if p2.get("stat") == "OK" else []
            for idx_r, row_r in enumerate(rows2):
                dt_r = _parse_roc_date(row_r[0]) if len(row_r) >= 5 else None
                if dt_r:
                    dt_s = dt_r.strftime("%Y-%m-%d")
                    prev_r = (
                        _parse_num(rows2[idx_r - 1][4])
                        if idx_r >= 1
                        else None
                    )
                    ohlc_map[dt_s] = {
                        "Open": _parse_num(row_r[1]),
                        "High": _parse_num(row_r[2]),
                        "Low": _parse_num(row_r[3]),
                        "Close": _parse_num(row_r[4]),
                        "Prev_Close": prev_r,
                    }
    except Exception:
        pass

    # 端點 1：每日市場成交資訊（直接含收盤指數與官方漲跌點數）
    try:
        r1 = sess.get(
            "https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?response=json",
            headers=headers,
            timeout=6,
        )
        if r1.status_code == 200:
            p1 = r1.json()
            rows = p1.get("data", []) if p1.get("stat") == "OK" else []
            if rows:
                last_r = rows[-1]
                dt = _parse_roc_date(last_r[0])
                close_px = _parse_num(last_r[4])
                chg_v = _parse_signed_change(last_r[5])
                if dt and close_px is not None and chg_v is not None:
                    dt_s = dt.strftime("%Y-%m-%d")
                    prev_y = round(close_px - chg_v, 4)
                    bar = ohlc_map.get(dt_s, {})
                    o_px = bar.get("Open") or close_px
                    h_px = bar.get("High") or close_px
                    l_px = bar.get("Low") or close_px
                    return {
                        "name": "發行量加權股價指數",
                        "date": dt_s,
                        "time": "13:30:00",
                        "Open": o_px,
                        "High": max(h_px, close_px, o_px),
                        "Low": min(l_px, close_px, o_px),
                        "Close": close_px,
                        "Prev_Close": prev_y,
                        "has_ref": True,
                        "Volume": 0.0,
                    }
    except Exception:
        pass

    # 端點 2：若 FMTQIK 暫時無回應，直接回傳 MI_5MINS_HIST 最新一筆
    if ohlc_map:
        latest_s = sorted(ohlc_map.keys())[-1]
        bar = ohlc_map[latest_s]
        c_px = bar.get("Close")
        if c_px is not None:
            o_px = bar.get("Open") or c_px
            h_px = bar.get("High") or c_px
            l_px = bar.get("Low") or c_px
            prev_y = bar.get("Prev_Close")
            return {
                "name": "發行量加權股價指數",
                "date": latest_s,
                "time": "13:30:00",
                "Open": o_px,
                "High": max(h_px, c_px, o_px),
                "Low": min(l_px, c_px, o_px),
                "Close": c_px,
                "Prev_Close": prev_y or c_px,
                "has_ref": (prev_y is not None),
                "Volume": 0.0,
            }

    return {}


@st.cache_data(ttl=300, show_spinner=False)
def _fetch_tpex_index_eod_official() -> dict:
    """櫃買中心官方每日櫃買指數（TPEx Index）收盤與漲跌點數備援（indexInfo/inx + OpenAPI）"""
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.tpex.org.tw/",
    }
    sess = get_twse_session()
    tw_now = datetime.datetime.now(TW_TZ)

    # 端點 1：櫃買中心交易指數月報表（月初不足 2 列時自動補抓前月以取得昨收基準）
    month_tags = _recent_month_tags(tw_now, 2)
    collected = {}
    for m_tag in reversed(month_tags):
        date_slash = f"{m_tag[:4]}/{m_tag[4:6]}/01"
        try:
            r1 = sess.get(
                "https://www.tpex.org.tw/www/zh-tw/indexInfo/inx",
                params={"date": date_slash, "response": "json"},
                headers=headers,
                timeout=6,
            )
            if r1.status_code == 200:
                for row in _extract_tpex_inx_rows(r1.json()):
                    collected[row["Date"]] = row
        except Exception:
            pass
        if len(collected) >= 2:
            break

    if collected:
        ordered = [collected[k] for k in sorted(collected.keys())]
        last_r = ordered[-1]
        c_px = float(last_r["Close"])
        chg_v = last_r.get("Change")
        if chg_v is not None:
            prev_y = round(c_px - chg_v, 4)
            has_ref = True
        elif len(ordered) >= 2:
            prev_y = float(ordered[-2]["Close"])
            has_ref = True
        else:
            prev_y = c_px
            has_ref = False
        return {
            "name": "櫃買指數",
            "date": last_r["Date"].strftime("%Y-%m-%d"),
            "time": "13:30:00",
            "Open": float(last_r["Open"]),
            "High": float(last_r["High"]),
            "Low": float(last_r["Low"]),
            "Close": c_px,
            "Prev_Close": prev_y,
            "has_ref": has_ref,
            "Volume": 0.0,
        }

    # 端點 2：櫃買中心 OpenAPI v1 tpex_index（回傳最近 5 列）
    try:
        r2 = sess.get(
            "https://www.tpex.org.tw/openapi/v1/tpex_index",
            headers=headers,
            timeout=6,
        )
        if r2.status_code == 200 and isinstance(r2.json(), list):
            def _pick(d: dict, keys: tuple):
                low_map = {str(k).lower(): v for k, v in d.items()}
                for k in keys:
                    if k.lower() in low_map and low_map[k.lower()] not in (None, ""):
                        return low_map[k.lower()]
                return None

            parsed_api = []
            for item in r2.json():
                if not isinstance(item, dict):
                    continue
                dt = _parse_roc_date(_pick(item, ("Date",)))
                c_px = _parse_num(_pick(item, ("Close", "ClosingIndex")))
                if not dt or c_px is None:
                    continue
                o_px = _parse_num(_pick(item, ("Open", "OpeningIndex"))) or c_px
                h_px = _parse_num(_pick(item, ("High", "HighestIndex"))) or c_px
                l_px = _parse_num(_pick(item, ("Low", "LowestIndex"))) or c_px
                chg_v = _parse_signed_change(_pick(item, ("Change",)))
                parsed_api.append(
                    {
                        "Date": dt,
                        "Open": o_px,
                        "High": max(h_px, o_px, c_px),
                        "Low": min(l_px, o_px, c_px),
                        "Close": c_px,
                        "Change": chg_v,
                    }
                )
            if parsed_api:
                parsed_api.sort(key=lambda r: r["Date"])
                last_r = parsed_api[-1]
                c_px = float(last_r["Close"])
                chg_v = last_r.get("Change")
                if chg_v is not None:
                    prev_y = round(c_px - chg_v, 4)
                    has_ref = True
                elif len(parsed_api) >= 2:
                    prev_y = float(parsed_api[-2]["Close"])
                    has_ref = True
                else:
                    prev_y = c_px
                    has_ref = False
                return {
                    "name": "櫃買指數",
                    "date": last_r["Date"].strftime("%Y-%m-%d"),
                    "time": "13:30:00",
                    "Open": float(last_r["Open"]),
                    "High": float(last_r["High"]),
                    "Low": float(last_r["Low"]),
                    "Close": c_px,
                    "Prev_Close": prev_y,
                    "has_ref": has_ref,
                    "Volume": 0.0,
                }
    except Exception:
        pass

    return {}


@st.cache_data(ttl=1800, show_spinner=False)
def _fetch_all_official_eod_raw() -> dict:
    """無參數快取全市場證交所＋櫃買中心收盤快照（異動庫存時零網路重抓）"""
    eod_map = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        f_twse = ex.submit(_fetch_twse_mi_index_fallback)
        f_tpex = ex.submit(_fetch_tpex_eod_quotes)
        eod_map.update(f_twse.result())
        eod_map.update(f_tpex.result())
    return eod_map


@st.cache_data(ttl=25, show_spinner=False)
def _fetch_all_official_eod_safe() -> dict:
    """防不完整快取鎖死包裝器：必須同時包含上市＋上櫃達標才快取 30 分鐘"""
    res = _fetch_all_official_eod_raw()
    otc_hits = len(OTC_UNIVERSE_CODES & set(res.keys()))
    if len(res) < 1500 or otc_hits < int(len(OTC_UNIVERSE_CODES) * 0.85):
        _fetch_all_official_eod_raw.clear()
    return res


def fetch_official_eod_snapshot(target_codes_tuple: tuple) -> dict:
    """從無參數全市場收盤快取中記憶體過濾目標標的（耗時 < 0.1 ms）"""
    target_set = set(target_codes_tuple)
    all_eod = _fetch_all_official_eod_safe()
    return {k: v for k, v in all_eod.items() if k in target_set}


@st.cache_data(ttl=14400, show_spinner=False)
def fetch_historical_base_data():
    """分批防限流下載觀察池、加權指數與櫃買指數歷史 K 線 ＋ 上櫃官方收盤補齊 ＋ 磁碟快照快取"""
    tw_now = datetime.datetime.now(TW_TZ)
    cache_path = f"{HIST_CACHE_PREFIX}{tw_now.strftime('%Y%m%d')}_{_get_universe_hash()}.pkl"

    # 1. 優先讀取當日且無大面積落後之磁碟快取
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "rb") as f:
                cached_pkg = pickle.load(f)
            if (
                isinstance(cached_pkg, tuple)
                and len(cached_pkg) == 6
                and not cached_pkg[0].empty
                and isinstance(cached_pkg[1], pd.DataFrame)
                and len(cached_pkg[2]) >= int(TOTAL_UNIVERSE * 0.9)
            ):
                c_latest_td = cached_pkg[0].index[-1]
                c_lag_cnt = sum(
                    1
                    for df_c in cached_pkg[2].values()
                    if not df_c.empty and df_c.index[-1] < c_latest_td
                )
                # 平日 14:40 後若磁碟快取建立於當日 14:30 前，強制重建一次以確保納入當日收盤
                _cache_fresh_ok = True
                if tw_now.weekday() < 5 and (tw_now.hour * 100 + tw_now.minute) >= 1440:
                    _mtime_dt = datetime.datetime.fromtimestamp(
                        os.path.getmtime(cache_path), tz=TW_TZ
                    )
                    if (
                        _mtime_dt.date() == tw_now.date()
                        and (_mtime_dt.hour * 100 + _mtime_dt.minute) < 1430
                    ):
                        _cache_fresh_ok = False
                if c_lag_cnt <= 5 and _cache_fresh_ok:
                    if (
                        not isinstance(cached_pkg[3], dict)
                        or "close_tail" not in cached_pkg[3]
                        or "vol_tail" not in cached_pkg[3]
                        or cached_pkg[3]["vol_tail"].shape[1] < 21
                    ):
                        upgraded_vec = precompute_universe_snapshot_vectors(cached_pkg[2])
                        return (
                            cached_pkg[0],
                            cached_pkg[1],
                            cached_pkg[2],
                            upgraded_vec,
                            cached_pkg[4],
                            cached_pkg[5],
                        )
                    return cached_pkg
        except Exception:
            pass

    end_dt = (tw_now.date() + datetime.timedelta(days=2)).strftime("%Y-%m-%d")
    start_dt = (tw_now.date() - datetime.timedelta(days=180)).strftime("%Y-%m-%d")
    retry_start_dt = (tw_now.date() - datetime.timedelta(days=220)).strftime("%Y-%m-%d")

    tickers = list(STOCK_UNIVERSE.keys())
    month_tags = _recent_month_tags(tw_now, 5)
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
                elif t in batch_df.columns.get_level_values(-1):
                    sub = batch_df.xs(t, axis=1, level=-1)
            elif len(target_list) == 1:
                sub = batch_df
            cdf = clean_df(sub)
            if len(cdf) >= 64:
                stock_hist_dict[t] = cdf

    # 2. 背景啟動加權指數與櫃買指數官方日線，主執行緒同步分批下載觀察池歷史 K 線
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        fut_taiex_list = [
            ex.submit(_fetch_one_twse_taiex_month, m) for m in month_tags
        ]
        fut_otc_list = [
            ex.submit(_fetch_one_tpex_index_month, m) for m in month_tags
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
                    auto_adjust=True,
                    progress=False,
                    threads=3,
                )
                _extract_hist_batch(raw_chunk, chunk)
            except Exception:
                pass
            if idx_b + batch_size < len(tickers):
                time.sleep(0.6)

        taiex_rows = [r for f_t in fut_taiex_list for r in f_t.result()]
        otc_rows = [r for f_o in fut_otc_list for r in f_o.result()]

    if taiex_rows:
        df_t = pd.DataFrame(taiex_rows).set_index("Date")
        taiex_twse = df_t[~df_t.index.duplicated(keep="last")].sort_index()
    else:
        taiex_twse = pd.DataFrame()

    if len(taiex_twse) >= 60:
        taiex_base = taiex_twse
    else:
        taiex_raw = yf.download(
            "^TWII",
            start=start_dt,
            end=end_dt,
            auto_adjust=True,
            progress=False,
        )
        taiex_base = clean_df(taiex_raw)
        if len(taiex_base) < 60:
            try:
                tk_hist = yf.Ticker("^TWII").history(
                    start=start_dt, end=end_dt, auto_adjust=True
                )
                taiex_base = clean_df(tk_hist)
            except Exception:
                pass

    if otc_rows:
        df_o = pd.DataFrame(otc_rows).set_index("Date")
        otc_tpex = df_o[~df_o.index.duplicated(keep="last")].sort_index()
    else:
        otc_tpex = pd.DataFrame()

    if len(otc_tpex) >= 60:
        otc_base = otc_tpex
    else:
        otc_raw = yf.download(
            "^TWOII",
            start=start_dt,
            end=end_dt,
            auto_adjust=True,
            progress=False,
        )
        otc_base = clean_df(otc_raw)
        if len(otc_base) < 60:
            try:
                otc_tk = yf.Ticker("^TWOII").history(
                    start=start_dt, end=end_dt, auto_adjust=True
                )
                otc_base = clean_df(otc_tk)
            except Exception:
                pass

    # 3. 針對漏網標的執行低並發退避補抓
    retry_tickers = [t for t in tickers if t not in stock_hist_dict]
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
                    auto_adjust=True,
                    progress=False,
                    threads=False,
                )
                _extract_hist_batch(raw_retry, chunk)
            except Exception:
                pass
            if idx_c + 25 < len(retry_tickers):
                time.sleep(1.0)

    # 3.2 修正上櫃(.TWO)等歷史基期落後 1 交易日：以證交所/櫃買三端點官方收盤真實 OHLCV 補齊
    if not taiex_base.empty and stock_hist_dict:
        latest_hist_td = taiex_base.index[-1]
        lagging_tickers = [
            t
            for t, df_h in stock_hist_dict.items()
            if not df_h.empty and df_h.index[-1] < latest_hist_td
        ]
        if lagging_tickers:
            official_eod = _fetch_all_official_eod_safe()
            for t_lag in lagging_tickers:
                c_code = strip_suffix(t_lag)
                eod_bar = official_eod.get(c_code)
                if not eod_bar:
                    continue
                eod_ts = pd.to_datetime(eod_bar["date"])
                df_old = stock_hist_dict[t_lag]
                if (
                    eod_ts > df_old.index[-1]
                    and eod_ts <= latest_hist_td
                    and float(eod_bar["Close"]) > 0
                ):
                    new_row = pd.DataFrame(
                        [
                            {
                                "Open": float(eod_bar["Open"]),
                                "High": float(eod_bar["High"]),
                                "Low": float(eod_bar["Low"]),
                                "Close": float(eod_bar["Close"]),
                                "Volume": float(eod_bar["Volume"]),
                            }
                        ],
                        index=[eod_ts],
                    )
                    stock_hist_dict[t_lag] = pd.concat([df_old, new_row]).sort_index()

    universe_vectors = precompute_universe_snapshot_vectors(stock_hist_dict)
    missing_list = [
        f"{strip_suffix(t)}{STOCK_UNIVERSE[t][0]}"
        for t in tickers
        if t not in stock_hist_dict
    ]
    hist_sync_time = tw_now.strftime("%H:%M:%S")
    result_pkg = (
        taiex_base,
        otc_base,
        stock_hist_dict,
        universe_vectors,
        missing_list,
        hist_sync_time,
    )

    # 4. 寫入當日磁碟快取並清理舊快取
    try:
        for old_f in glob.glob(os.path.join(BASE_DIR, ".hist_simple_cache_*.pkl")):
            if old_f != cache_path:
                os.remove(old_f)
        tmp_pkl = f"{cache_path}.tmp"
        with open(tmp_pkl, "wb") as f:
            pickle.dump(result_pkg, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp_pkl, cache_path)
    except Exception:
        pass

    return result_pkg


_REAL_TRADE_SOURCES = {
    "MIS-成交",
    "官方日收盤",
    "MIS-指數參考",
}


def _quote_rank(q: dict) -> tuple:
    """報價優先級元組：(日期, 是否真實成交價, 時間HH:MM:SS, 是否有參考昨收)"""
    if not q:
        return ("", 0, "", 0)
    dt = _norm_date_str(q.get("date"))
    tm = str(q.get("time", "")).strip()
    src = str(q.get("source", "")).strip()
    is_real = 1 if q.get("is_real_trade", src in _REAL_TRADE_SOURCES) else 0
    has_ref = 1 if q.get("has_ref") else 0
    return (dt, is_real, tm, has_ref)


def _is_newer_or_better_quote(
    existing: dict,
    candidate: dict,
    is_off_hours: bool = False,
) -> bool:
    """判斷新報價是否應覆蓋既有快取（嚴格保護真實成交價不被五檔/試撮覆蓋，並保護盤後官方收盤）"""
    if not candidate or float(candidate.get("Close", 0) or 0) <= 0:
        return False
    if not existing or float(existing.get("Close", 0) or 0) <= 0:
        return True
    old_dt = _norm_date_str(existing.get("date"))
    new_dt = _norm_date_str(candidate.get("date"))
    if new_dt != old_dt:
        return new_dt > old_dt
    if is_off_hours:
        old_src = str(existing.get("source", "")).strip()
        new_src = str(candidate.get("source", "")).strip()
        old_is_settled = bool(
            existing.get("is_real_trade", old_src in _REAL_TRADE_SOURCES)
        )
        new_is_settled = bool(
            candidate.get("is_real_trade", new_src in _REAL_TRADE_SOURCES)
        )
        if old_is_settled and not new_is_settled:
            return False
        if new_is_settled and not old_is_settled:
            return True
        if old_src == "官方日收盤" and new_src != "官方日收盤":
            return False
        if new_src == "官方日收盤" and old_src != "官方日收盤":
            return True
        if candidate.get("has_ref") and not existing.get("has_ref"):
            return True
        if existing.get("has_ref") and not candidate.get("has_ref"):
            return False
        return str(candidate.get("time", "")).strip() > str(existing.get("time", "")).strip()
    return _quote_rank(candidate) >= _quote_rank(existing)


def _get_tw_market_clock() -> tuple:
    """回傳台灣時區目前時間與盤前試撮 / 盤後休市閘門狀態"""
    tw_now = datetime.datetime.now(TW_TZ)
    wd = tw_now.weekday()
    hhmm = tw_now.hour * 100 + tw_now.minute
    is_pre_open = (wd < 5) and (830 <= hhmm < 900)
    is_off_hours = (wd >= 5) or (hhmm < 900) or (hhmm > 1435)
    return tw_now, is_pre_open, is_off_hours


def fetch_twse_realtime_quotes_parallel(
    index_only: bool = False,
    only_codes: tuple = (),
    track_diag: dict | None = None,
) -> dict:
    """證交所／櫃買中心 MIS 即時報價（預熱 Cookie＋全批並行無阻塞＋缺漏強制重試）"""
    batch_size = 40
    priority_channels = ["tse_t00.tw", "otc_o00.tw"]
    priority_set = set(priority_channels)

    def _codes_to_channels(code_list: list) -> list:
        chs = set()
        for raw_c in code_list:
            c = str(raw_c).strip()
            if c == "^TWII":
                chs.add("tse_t00.tw")
            elif c == "^TWOII":
                chs.add("otc_o00.tw")
            else:
                cc = strip_suffix(c)
                if not cc:
                    continue
                t_sym = CODE_TO_TICKER.get(cc)
                if t_sym and t_sym.endswith(".TW"):
                    chs.add(f"tse_{cc}.tw")
                elif t_sym and t_sym.endswith(".TWO"):
                    chs.add(f"otc_{cc}.tw")
                else:
                    chs.add(f"tse_{cc}.tw")
                    chs.add(f"otc_{cc}.tw")
        return sorted(chs)

    expected_keys = set()
    if only_codes and not index_only:
        req_core = []
        req_rest = set()
        for raw_c in only_codes:
            c = str(raw_c).strip()
            if c == "^TWII":
                req_core.append("tse_t00.tw")
                expected_keys.add("^TWII")
            elif c == "^TWOII":
                req_core.append("otc_o00.tw")
                expected_keys.add("^TWOII")
            else:
                cc = strip_suffix(c)
                if not cc:
                    continue
                expected_keys.add(cc)
                t_sym = CODE_TO_TICKER.get(cc)
                if t_sym and t_sym.endswith(".TW"):
                    req_rest.add(f"tse_{cc}.tw")
                elif t_sym and t_sym.endswith(".TWO"):
                    req_rest.add(f"otc_{cc}.tw")
                else:
                    req_rest.add(f"tse_{cc}.tw")
                    req_rest.add(f"otc_{cc}.tw")
        combined_chs = list(dict.fromkeys(req_core)) + sorted(
            ch for ch in req_rest if ch not in set(req_core)
        )
        batches = [
            "|".join(combined_chs[i : i + batch_size])
            for i in range(0, len(combined_chs), batch_size)
        ]
        if not batches:
            if track_diag is not None:
                track_diag.update({"reqs": 0, "retried": 0, "hits": 0})
            return {}
    else:
        batches = ["|".join(priority_channels)]
        expected_keys.update({"^TWII", "^TWOII"})
        if not index_only:
            channels = set()
            for t in STOCK_UNIVERSE:
                c = strip_suffix(t)
                expected_keys.add(c)
                if t.endswith(".TW"):
                    channels.add(f"tse_{c}.tw")
                elif t.endswith(".TWO"):
                    channels.add(f"otc_{c}.tw")
            rest = sorted(ch for ch in channels if ch not in priority_set)
            for i in range(0, len(rest), batch_size):
                batches.append("|".join(rest[i : i + batch_size]))

    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://mis.twse.com.tw/",
    }
    base_cookies = _get_cached_mis_cookies(headers, force_refresh=False)

    def _p_px(val):
        try:
            s = str(val).replace(",", "").strip()
            if not s or s in ("-", "--", "---", "N/A"):
                return None
            v = float(s)
            return v if v > 0 else None
        except Exception:
            return None

    def _parse_msg_array(msg_list: list) -> dict:
        out = {}
        for msg in msg_list:
            code = str(msg.get("c", "")).strip()
            d_str = str(msg.get("d", "")).strip()
            stock_name = str(msg.get("n", "")).strip()
            if not code or len(d_str) != 8:
                continue

            raw_z = _p_px(msg.get("z"))
            raw_o = _p_px(msg.get("o"))
            raw_h = _p_px(msg.get("h"))
            raw_l = _p_px(msg.get("l"))
            raw_y = _p_px(msg.get("y"))
            has_open = raw_o is not None
            is_real_trade = False

            ex_str = str(msg.get("ex", "")).strip().lower()
            is_twii = (code == "t00" and ex_str != "otc")
            is_twoii = (code == "o00" or (code == "t00" and ex_str == "otc"))
            is_idx_msg = is_twii or is_twoii

            if raw_z is not None:
                last_px = raw_z
                price_src = "MIS-成交"
                is_real_trade = True
            elif is_idx_msg:
                last_px = raw_o or raw_y
                price_src = "MIS-指數參考"
                is_real_trade = raw_o is not None
            else:
                pz = _p_px(msg.get("pz"))
                bids = str(msg.get("b", "")).split("_")
                asks = str(msg.get("a", "")).split("_")
                b0 = _p_px(bids[0]) if bids else None
                a0 = _p_px(asks[0]) if asks else None
                last_px = pz or b0 or a0 or raw_o or raw_y
                price_src = (
                    "MIS-五檔/試撮" if (pz or b0 or a0) else "MIS-開盤/昨收"
                )
                is_real_trade = False

            if last_px is None:
                continue

            open_px = raw_o if raw_o is not None else last_px
            if is_real_trade:
                high_px = max(raw_h or last_px, last_px, open_px)
                low_px = min(raw_l or last_px, last_px, open_px)
            else:
                high_px = raw_h if raw_h is not None else open_px
                low_px = raw_l if raw_l is not None else open_px
            prev_y = raw_y or last_px

            try:
                vol_lots = float(str(msg.get("v", 0)).replace(",", "").strip() or 0)
            except Exception:
                vol_lots = 0.0

            dt_fmt = f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:8]}"
            if is_twii:
                k_code = "^TWII"
            elif is_twoii:
                k_code = "^TWOII"
            else:
                k_code = code

            out[k_code] = {
                "name": stock_name,
                "date": dt_fmt,
                "time": str(msg.get("t", "")),
                "Open": open_px,
                "High": high_px,
                "Low": low_px,
                "Close": last_px,
                "Prev_Close": prev_y,
                "has_ref": (raw_y is not None),
                "has_open": has_open,
                "is_real_trade": is_real_trade,
                "Volume": vol_lots if is_idx_msg else vol_lots * 1000.0,
                "source": price_src,
            }
        return out

    def _query_one_batch(
        idx_and_batch: tuple,
        retry: bool = False,
        cookies: dict | None = None,
    ) -> dict:
        b_idx, batch_str = idx_and_batch
        if b_idx > 0 and not retry:
            time.sleep(0.05 * min(b_idx, 4))
        sess = get_twse_session()
        ts_ms = int(time.time() * 1000)
        url = (
            "https://mis.twse.com.tw/stock/api/"
            f"getStockInfo.jsp?ex_ch={batch_str}&json=1&delay=0&_={ts_ms}"
        )
        try:
            resp = sess.get(
                url,
                headers=headers,
                cookies=cookies or base_cookies,
                timeout=5.5 if retry else 4.5,
            )
            if resp.status_code != 200:
                return {}
            return _parse_msg_array(resp.json().get("msgArray", []))
        except Exception:
            return {}

    live_map = {}
    req_count = len(batches)
    retried_count = 0

    if len(batches) == 1:
        live_map.update(_query_one_batch((0, batches[0]), retry=False, cookies=base_cookies))
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(batches))) as executor:
            for partial_map in executor.map(
                lambda ib: _query_one_batch(ib, retry=False, cookies=base_cookies),
                enumerate(batches),
            ):
                for k_p, v_p in partial_map.items():
                    if _is_newer_or_better_quote(live_map.get(k_p), v_p):
                        live_map[k_p] = v_p

    missing_retry_keys = sorted(k for k in expected_keys if k not in live_map)
    if missing_retry_keys:
        refreshed_cookies = _get_cached_mis_cookies(headers, force_refresh=True)
        retry_chs = _codes_to_channels(missing_retry_keys)
        retry_batches = [
            "|".join(retry_chs[i : i + batch_size])
            for i in range(0, len(retry_chs), batch_size)
        ]
        retried_count = len(retry_batches)
        req_count += retried_count
        if len(retry_batches) == 1:
            r_map = _query_one_batch((0, retry_batches[0]), retry=True, cookies=refreshed_cookies)
            for k_r, v_r in r_map.items():
                if _is_newer_or_better_quote(live_map.get(k_r), v_r):
                    live_map[k_r] = v_r
        else:
            with concurrent.futures.ThreadPoolExecutor(
                max_workers=min(2, len(retry_batches))
            ) as executor:
                for r_map in executor.map(
                    lambda ib: _query_one_batch(ib, retry=True, cookies=refreshed_cookies),
                    enumerate(retry_batches),
                ):
                    for k_r, v_r in r_map.items():
                        if _is_newer_or_better_quote(live_map.get(k_r), v_r):
                            live_map[k_r] = v_r

    if track_diag is not None:
        track_diag.update(
            {
                "reqs": req_count,
                "retried": retried_count,
                "hits": len(live_map),
            }
        )
    return live_map


@st.cache_data(ttl=5, show_spinner=False)
def fetch_core_fast_cached():
    """快軌引擎（TTL 5 秒）：盤中即時抓取加權指數 (^TWII) 與櫃買指數 (^TWOII)"""
    t_total = time.perf_counter()
    tw_now, is_pre_open, is_off_hours = _get_tw_market_clock()
    tw_now_str = tw_now.strftime("%Y-%m-%d %H:%M:%S")
    only_codes = ("^TWII", "^TWOII")

    fast_map = {}
    raw_diag = {"reqs": 0, "retried": 0, "hits": 0}
    mis_s = 0.0

    if not is_off_hours:
        t_mis = time.perf_counter()
        fast_map = fetch_twse_realtime_quotes_parallel(
            only_codes=only_codes,
            track_diag=raw_diag,
        )
        mis_s = round(time.perf_counter() - t_mis, 3)

    total_s = round(time.perf_counter() - t_total, 3)
    print(
        f"[SIMPLE][FAST] {tw_now_str} | off_hours={is_off_hours} | "
        f"hits={len(fast_map)}/{len(only_codes)} | reqs={raw_diag['reqs']} | "
        f"retry={raw_diag['retried']} | mis={mis_s:.3f}s | total={total_s:.3f}s"
    )
    fast_diag = {
        "track": "fast",
        "ts": tw_now_str,
        "mis_s": mis_s,
        "total_s": total_s,
        "reqs": raw_diag["reqs"],
        "retried": raw_diag["retried"],
        "hits": len(fast_map),
        "targets": len(only_codes),
    }
    return fast_map, tw_now_str, is_pre_open, is_off_hours, fast_diag


def _fetch_universe_slow_impl():
    """慢軌引擎核心：盤中掃描全池觀察名單；盤後沿用官方日收盤快取"""
    t_total = time.perf_counter()
    target_codes = {strip_suffix(t) for t in STOCK_UNIVERSE}
    tw_now, is_pre_open, is_off_hours = _get_tw_market_clock()
    tw_now_str = tw_now.strftime("%Y-%m-%d %H:%M:%S")

    live_map = {}
    quote_source = "證交所盤後／官方日收盤"
    raw_diag = {"reqs": 0, "retried": 0, "hits": 0}
    mis_s = 0.0
    eod_s = 0.0
    mis_core_checked = False

    if not is_off_hours:
        t_mis = time.perf_counter()
        live_map = fetch_twse_realtime_quotes_parallel(track_diag=raw_diag)
        mis_s = round(time.perf_counter() - t_mis, 3)
        if live_map:
            quote_source = "證交所／櫃買雙軌即時"

    still_missing = target_codes - set(live_map.keys())
    if still_missing and (is_off_hours or len(live_map) < int(len(target_codes) * 0.5)):
        t_eod = time.perf_counter()
        eod_map = fetch_official_eod_snapshot(tuple(sorted(target_codes)))
        eod_s += time.perf_counter() - t_eod
        filled_cnt = 0
        for k_e, v_e in eod_map.items():
            v_e_tagged = dict(v_e)
            v_e_tagged.setdefault("source", "官方日收盤")
            v_e_tagged.setdefault("is_real_trade", True)
            v_e_tagged.setdefault("has_open", True)
            if k_e not in live_map:
                live_map[k_e] = v_e_tagged
                filled_cnt += 1
        if filled_cnt > 0 and quote_source == "證交所盤後／官方日收盤":
            quote_source = "證交所／櫃買官方日收盤"

    final_missing = target_codes - set(live_map.keys())
    if is_off_hours:
        t_eod_idx = time.perf_counter()
        taiex_eod = _fetch_twse_taiex_eod_official()
        if taiex_eod:
            taiex_eod_tagged = dict(taiex_eod)
            taiex_eod_tagged.setdefault("source", "官方日收盤")
            taiex_eod_tagged.setdefault("is_real_trade", True)
            taiex_eod_tagged.setdefault("has_open", True)
            existing_twii = live_map.get("^TWII")
            if (
                not existing_twii
                or not existing_twii.get("has_ref")
                or taiex_eod_tagged["date"] > existing_twii.get("date", "")
                or (
                    taiex_eod_tagged["date"] == existing_twii.get("date", "")
                    and taiex_eod_tagged.get("has_ref")
                )
            ):
                live_map["^TWII"] = taiex_eod_tagged

        tpex_eod = _fetch_tpex_index_eod_official()
        if tpex_eod:
            tpex_eod_tagged = dict(tpex_eod)
            tpex_eod_tagged.setdefault("source", "官方日收盤")
            tpex_eod_tagged.setdefault("is_real_trade", True)
            tpex_eod_tagged.setdefault("has_open", True)
            existing_twoii = live_map.get("^TWOII")
            if (
                not existing_twoii
                or not existing_twoii.get("has_ref")
                or tpex_eod_tagged["date"] > existing_twoii.get("date", "")
                or (
                    tpex_eod_tagged["date"] == existing_twoii.get("date", "")
                    and tpex_eod_tagged.get("has_ref")
                )
            ):
                live_map["^TWOII"] = tpex_eod_tagged
        eod_s += time.perf_counter() - t_eod_idx

    missing_idx = [k for k in ("^TWII", "^TWOII") if k not in live_map]
    if is_off_hours and (not is_pre_open) and (final_missing or missing_idx):
        mis_core_checked = True
        t_mis_b = time.perf_counter()
        patch_codes = tuple(dict.fromkeys(sorted(final_missing) + missing_idx))
        mis_backup = fetch_twse_realtime_quotes_parallel(
            only_codes=patch_codes,
            track_diag=raw_diag,
        )
        mis_s += time.perf_counter() - t_mis_b
        for k_m, v_m in mis_backup.items():
            if _is_newer_or_better_quote(
                live_map.get(k_m), v_m, is_off_hours=True
            ):
                live_map[k_m] = v_m

    eod_s = round(eod_s, 3)
    mis_s = round(mis_s, 3)
    total_s = round(time.perf_counter() - t_total, 3)

    if is_pre_open:
        quote_source = "盤前試撮時段（鎖定前一交易日收盤基準）"
    elif is_off_hours and live_map:
        quote_source = "證交所／櫃買官方日收盤"

    print(
        f"[SIMPLE][SLOW] {tw_now_str} | off_hours={is_off_hours} | "
        f"hits={len(live_map)}/{len(target_codes)} | reqs={raw_diag['reqs']} | "
        f"retry={raw_diag['retried']} | mis={mis_s:.3f}s | eod={eod_s:.3f}s | "
        f"mis_core_chk={mis_core_checked} | total={total_s:.3f}s"
    )
    slow_diag = {
        "track": "slow",
        "ts": tw_now_str,
        "mis_s": mis_s,
        "eod_s": eod_s,
        "total_s": total_s,
        "reqs": raw_diag["reqs"],
        "retried": raw_diag["retried"],
        "hits": len(live_map),
        "targets": len(target_codes),
        "mis_core_checked": mis_core_checked,
    }
    return live_map, tw_now_str, quote_source, is_pre_open, is_off_hours, slow_diag


@st.cache_data(ttl=30, show_spinner=False)
def _fetch_universe_slow_30s():
    return _fetch_universe_slow_impl()


@st.cache_data(ttl=60, show_spinner=False)
def _fetch_universe_slow_60s():
    return _fetch_universe_slow_impl()


@st.cache_data(ttl=120, show_spinner=False)
def _fetch_universe_slow_120s():
    return _fetch_universe_slow_impl()


def fetch_universe_slow_cached(ttl_sec: int = 60):
    """依側邊欄設定週期（30 / 60 / 120 秒）調度慢軌全池掃描快取"""
    if ttl_sec <= 30:
        return _fetch_universe_slow_30s()
    if ttl_sec >= 120:
        return _fetch_universe_slow_120s()
    return _fetch_universe_slow_60s()


def _clear_slow_quote_caches():
    _fetch_universe_slow_30s.clear()
    _fetch_universe_slow_60s.clear()
    _fetch_universe_slow_120s.clear()


### ==========================================================
### 6. 五道技術面濾網向量化掃描（純選股觀察｜不含資金風控與下單試算）
### ==========================================================
def scan_stage2_vectorized(
    vec: dict,
    stock_hist_dict: dict,
    live_map: dict,
    latest_dt_ts: pd.Timestamp,
    prev_trade_date: pd.Timestamp,
    kw_filter: str,
    sec_filter: str,
    is_off_hours: bool = False,
) -> tuple:
    """NumPy 2D 零拷貝極速向量化掃描五道濾網（盤中防舊價偷渡＋早盤均量保護＋缺開盤/試撮防呆＋覆蓋率統計）"""
    empty_stats = {
        "total": 0,
        "synced_today": 0,
        "live_today": 0,
        "real_trade": 0,
        "stale": 0,
        "missing": 0,
        "no_open": 0,
        "min_time": "",
        "max_time": "",
        "median_time": "",
    }
    n = len(vec["codes"])
    if n == 0:
        return [], [], [], [], [], empty_stats

    if (
        "close_tail" not in vec
        or "last_hist_date_str" not in vec
        or "is_otc" not in vec
        or "vol_tail" not in vec
        or vec["vol_tail"].shape[1] < 21
    ):
        vec = precompute_universe_snapshot_vectors(stock_hist_dict)
        n = len(vec["codes"])
        if n == 0:
            return [], [], [], [], [], empty_stats

    codes = vec["codes"]
    names = vec["names"]
    sectors = vec["sectors"]
    prev_c = vec["prev_close"]
    last_h_strs = vec["last_hist_date_str"]
    close_tail = vec["close_tail"]
    low_tail = vec["low_tail"]
    vol_tail = vec["vol_tail"]

    latest_dt_str = _norm_date_str(latest_dt_ts)
    prev_td_str = _norm_date_str(prev_trade_date) if prev_trade_date is not None else ""
    stale_cutoff_str = latest_dt_str if (not is_off_hours and latest_dt_str) else prev_td_str

    open_arr = np.copy(prev_c)
    high_arr = np.copy(prev_c)
    low_arr = np.copy(prev_c)
    close_arr = np.copy(prev_c)
    vol_arr = np.zeros(n, dtype=np.float64)
    ref_prev_arr = np.copy(prev_c)
    has_open_arr = np.ones(n, dtype=bool)
    is_real_trade_arr = np.ones(n, dtype=bool)
    exclude_arr = np.zeros(n, dtype=bool)

    ma5 = np.empty(n, dtype=np.float64)
    ma10 = np.empty(n, dtype=np.float64)
    ma20 = np.empty(n, dtype=np.float64)
    ma20_5d_ago = np.empty(n, dtype=np.float64)
    ma60 = np.empty(n, dtype=np.float64)
    low_5d = np.empty(n, dtype=np.float64)
    avg_vol20 = np.empty(n, dtype=np.float64)
    roc20 = np.zeros(n, dtype=np.float64)

    stale_stocks = []
    vec_ex_div_notes = []
    gap_fill_stocks = []
    live_today_cnt = 0
    synced_today_cnt = 0
    real_trade_cnt = 0
    no_open_cnt = 0
    live_today_times = []

    for i in range(n):
        c = codes[i]
        last_h_str = str(last_h_strs[i])
        q = live_map.get(c)
        c_hist = close_tail[i]
        l_hist = low_tail[i]
        v_hist = vol_tail[i]

        has_live = False
        q_dt_str = last_h_str
        if q and float(q.get("Close", 0) or 0) > 0:
            q_dt_str = _norm_date_str(q.get("date"))
            if stale_cutoff_str and q_dt_str < stale_cutoff_str:
                stale_stocks.append(f"{c}{names[i]}")
                exclude_arr[i] = True
                ma5[i] = float(np.mean(c_hist[-5:]))
                ma10[i] = float(np.mean(c_hist[-10:]))
                ma20[i] = float(np.mean(c_hist[-20:]))
                ma20_5d_ago[i] = float(np.mean(c_hist[-25:-5]))
                ma60[i] = float(np.mean(c_hist[-60:]))
                low_5d[i] = float(np.min(l_hist[-5:]))
                avg_vol20[i] = float(np.mean(v_hist[-20:]))
                c20_ref = float(c_hist[-21])
                roc20[i] = ((close_arr[i] - c20_ref) / c20_ref * 100.0) if c20_ref > 0 else 0.0
                continue
            if is_off_hours and latest_dt_str and q_dt_str < latest_dt_str:
                # 盤後/休市若個股停在前一交易日，仍列為缺報價並排除，不假冒當日訊號
                gap_fill_stocks.append(f"{c}{names[i]}")
                exclude_arr[i] = True
            has_live = True
            open_arr[i] = float(q["Open"])
            high_arr[i] = float(q["High"])
            low_arr[i] = float(q["Low"])
            close_arr[i] = float(q["Close"])
            vol_arr[i] = float(q.get("Volume", 0.0))
            if q.get("has_ref") and float(q.get("Prev_Close", 0) or 0) > 0:
                ref_prev_arr[i] = float(q["Prev_Close"])
            q_src = str(q.get("source", "")).strip()
            q_has_open = bool(q.get("has_open", True))
            q_is_real = bool(q.get("is_real_trade", q_src in _REAL_TRADE_SOURCES))
            has_open_arr[i] = q_has_open
            is_real_trade_arr[i] = q_is_real
            if (not latest_dt_str) or q_dt_str == latest_dt_str:
                live_today_cnt += 1
                synced_today_cnt += 1
                if q_is_real:
                    real_trade_cnt += 1
                if not q_has_open:
                    no_open_cnt += 1
                q_tm = str(q.get("time", "")).strip()
                if re.match(r"^\d{2}:\d{2}:\d{2}$", q_tm):
                    live_today_times.append(q_tm)
        else:
            if latest_dt_str and last_h_str < latest_dt_str:
                gap_fill_stocks.append(f"{c}{names[i]}")
                exclude_arr[i] = True
            else:
                synced_today_cnt += 1

        is_new_bar = has_live and (q_dt_str > last_h_str)
        gap_v = 0.0
        if (
            is_new_bar
            and prev_td_str
            and last_h_str == prev_td_str
            and q.get("has_ref")
            and float(q.get("Prev_Close", 0) or 0) > 0
        ):
            diff = prev_c[i] - ref_prev_arr[i]
            if prev_c[i] > 0 and diff > 0.05 and (diff / prev_c[i]) >= 0.005:
                gap_v = round(diff, 2)
                vec_ex_div_notes.append(f"{c}(-{gap_v:.2f})")

        if is_new_bar:
            if gap_v > 0:
                c_win = np.maximum(0.01, c_hist[-60:] - gap_v)
                l_win = np.maximum(0.01, l_hist[-4:] - gap_v)
            else:
                c_win = c_hist[-60:]
                l_win = l_hist[-4:]
            cp = close_arr[i]
            ma5[i] = (float(np.sum(c_win[-4:])) + cp) / 5.0
            ma10[i] = (float(np.sum(c_win[-9:])) + cp) / 10.0
            ma20[i] = (float(np.sum(c_win[-19:])) + cp) / 20.0
            ma20_5d_ago[i] = float(np.mean(c_win[-24:-4]))
            ma60[i] = (float(np.sum(c_win[-59:])) + cp) / 60.0
            low_5d[i] = min(float(np.min(l_win)), low_arr[i])
            incl_today_vol20 = (float(np.sum(v_hist[-19:])) + vol_arr[i]) / 20.0
            if is_off_hours:
                avg_vol20[i] = incl_today_vol20
            else:
                # 盤中不讓當日未收盤部分成交量拉低 20 日均量門檻，但放量突破即時納入
                prev_vol20 = float(np.mean(v_hist[-20:]))
                avg_vol20[i] = max(prev_vol20, incl_today_vol20)
            c20_ref = float(c_win[-20])
            roc20[i] = ((cp - c20_ref) / c20_ref * 100.0) if c20_ref > 0 else 0.0
        else:
            cp = close_arr[i]
            if has_live:
                ma5[i] = (float(np.sum(c_hist[-5:-1])) + cp) / 5.0
                ma10[i] = (float(np.sum(c_hist[-10:-1])) + cp) / 10.0
                ma20[i] = (float(np.sum(c_hist[-20:-1])) + cp) / 20.0
                ma60[i] = (float(np.sum(c_hist[-60:-1])) + cp) / 60.0
                low_5d[i] = min(float(np.min(l_hist[-5:])), low_arr[i])
                if vol_arr[i] > 0:
                    incl_today_vol20 = (float(np.sum(v_hist[-20:-1])) + vol_arr[i]) / 20.0
                    if is_off_hours:
                        avg_vol20[i] = incl_today_vol20
                    else:
                        prev_vol20 = (
                            float(np.mean(v_hist[-21:-1]))
                            if len(v_hist) >= 21
                            else float(np.mean(v_hist[-20:]))
                        )
                        avg_vol20[i] = max(prev_vol20, incl_today_vol20)
                else:
                    avg_vol20[i] = (
                        float(np.mean(v_hist[-21:-1]))
                        if (not is_off_hours and len(v_hist) >= 21)
                        else float(np.mean(v_hist[-20:]))
                    )
            else:
                ma5[i] = float(np.mean(c_hist[-5:]))
                ma10[i] = float(np.mean(c_hist[-10:]))
                ma20[i] = float(np.mean(c_hist[-20:]))
                ma60[i] = float(np.mean(c_hist[-60:]))
                low_5d[i] = float(np.min(l_hist[-5:]))
                avg_vol20[i] = float(np.mean(v_hist[-20:]))
            ma20_5d_ago[i] = float(np.mean(c_hist[-25:-5]))
            c20_ref = float(c_hist[-21])
            roc20[i] = ((cp - c20_ref) / c20_ref * 100.0) if c20_ref > 0 else 0.0

    chg_pct = np.where(
        ref_prev_arr > 0,
        (close_arr - ref_prev_arr) / ref_prev_arr * 100.0,
        0.0,
    )
    bias_10 = np.where(ma10 > 0, (close_arr - ma10) / ma10, 999.0)
    bias_60 = np.where(ma60 > 0, (close_arr - ma60) / ma60, 999.0)

    cond_trend = (
        (~exclude_arr)
        & (avg_vol20 >= CONFIG["min_avg_vol_shares"])
        & (close_arr > ma5)
        & (close_arr > ma10)
        & (close_arr > ma20)
        & (close_arr > ma60)
        & (ma5 > ma10)
        & (ma20 > ma20_5d_ago)
        & (bias_10 <= CONFIG["max_bias_10ma"])
        & (bias_60 <= CONFIG["max_bias_60ma"])
    )

    raw_stop = np.maximum(low_5d, ma20)
    aligned_stop = align_tw_tick_array(raw_stop, mode="floor")
    stop_dist = np.where(close_arr > 0, (close_arr - aligned_stop) / close_arr, 0.0)

    is_black_k = (close_arr < open_arr) & has_open_arr
    cond_black_k = is_black_k & is_real_trade_arr & (chg_pct < 9.5) & (chg_pct > -9.5)
    cond_stop_ok = (stop_dist >= CONFIG["min_stop_pct"]) & (
        stop_dist <= CONFIG["max_stop_pct"]
    )
    cond_pass = cond_trend & cond_black_k & cond_stop_ok
    cond_watch = cond_trend & (~cond_pass)

    passed_entries, watch_entries = [], []
    kw_lower = kw_filter.lower()

    for i in np.where(cond_trend)[0]:
        c = codes[i]
        nm = names[i]
        sec = sectors[i]
        if kw_lower and (kw_lower not in c.lower() and kw_lower not in nm.lower()):
            continue
        if sec_filter != "全部族群" and sec != sec_filter:
            continue

        c_px = float(close_arr[i])
        stp_px = float(aligned_stop[i])
        if not bool(has_open_arr[i]):
            k_desc = "缺開盤價(待確認)"
        else:
            k_desc = classify_kline(
                float(open_arr[i]),
                float(high_arr[i]),
                float(low_arr[i]),
                c_px,
                float(ref_prev_arr[i]),
            )
        chg_v = float(chg_pct[i])
        s_dist = float(stop_dist[i])
        roc20_v = float(roc20[i])

        if cond_pass[i]:
            passed_entries.append((
                -roc20_v,
                {
                    "代號": c,
                    "名稱": nm,
                    "細分族群": sec,
                    "K線型態": k_desc,
                    "最新成交價": round(c_px, 2),
                    "漲跌幅(%)": round(chg_v, 2),
                    "20日報酬(%)": round(roc20_v, 2),
                    "10MA乖離(%)": round(float(bias_10[i]) * 100, 2),
                    "60MA乖離(%)": round(float(bias_60[i]) * 100, 2),
                    "20日均量(張)": int(avg_vol20[i] // 1000),
                    "參考停損價": stp_px,
                    "停損距離(%)": round(s_dist * 100, 2),
                },
            ))
        elif cond_watch[i]:
            reasons = []
            if not bool(is_real_trade_arr[i]):
                reasons.append("僅試撮/五檔報價(待成交確認)")
            if not bool(has_open_arr[i]):
                reasons.append("缺開盤價(待確認K線)")
            elif chg_v >= 9.5:
                reasons.append("漲停鎖死(禁追)")
            elif chg_v <= -9.5:
                reasons.append("跌停鎖死")
            elif not bool(is_black_k[i]):
                reasons.append("今日紅K/十字(等回檔黑K)")

            if s_dist < CONFIG["min_stop_pct"]:
                reasons.append("停損距過窄(<3.5%)")
            elif s_dist > CONFIG["max_stop_pct"]:
                reasons.append("停損距過寬(>8.0%)")

            watch_entries.append((
                -roc20_v,
                {
                    "代號": c,
                    "名稱": nm,
                    "細分族群": sec,
                    "K線型態": k_desc,
                    "最新成交價": round(c_px, 2),
                    "漲跌幅(%)": round(chg_v, 2),
                    "20日報酬(%)": round(roc20_v, 2),
                    "10MA乖離(%)": round(float(bias_10[i]) * 100, 2),
                    "60MA乖離(%)": round(float(bias_60[i]) * 100, 2),
                    "20日均量(張)": int(avg_vol20[i] // 1000),
                    "參考停損價": stp_px,
                    "停損距離(%)": round(s_dist * 100, 2),
                    "未通過原因(待觀察條件)": " ＋ ".join(reasons) if reasons else "待確認",
                },
            ))

    passed_rows = [item[1] for item in sorted(passed_entries, key=lambda x: x[0])]
    watch_rows = [item[1] for item in sorted(watch_entries, key=lambda x: x[0])]
    live_today_times.sort()
    fresh_stats = {
        "total": n,
        "synced_today": synced_today_cnt,
        "live_today": live_today_cnt,
        "real_trade": real_trade_cnt,
        "stale": len(stale_stocks),
        "missing": len(gap_fill_stocks),
        "no_open": no_open_cnt,
        "min_time": live_today_times[0] if live_today_times else "",
        "max_time": live_today_times[-1] if live_today_times else "",
        "median_time": live_today_times[len(live_today_times) // 2] if live_today_times else "",
    }

    return passed_rows, watch_rows, stale_stocks, vec_ex_div_notes, gap_fill_stocks, fresh_stats


### ==========================================================
### 7. 側邊欄控制面板（獨立於自動輪詢外防止中斷）
### ==========================================================
st.sidebar.markdown("### ⚡ 純證交所／櫃買雙軌行情控制")
st.sidebar.caption(
    "快軌 MIS 快取 5 秒盯加權與櫃買指數；慢軌依下方週期掃描全池觀察名單。"
)
ui_refresh_sec = st.sidebar.selectbox(
    "⚡ 盤中核心刷新週期（秒）",
    options=[5, 10],
    index=1,
    key="ui_refresh_sec_sel",
    help="控制 @st.fragment 自動重繪間隔（預設 10 秒）；快軌資料快取固定 TTL 5 秒。",
)
slow_track_ttl = st.sidebar.selectbox(
    "🐢 全池慢軌掃描週期（秒）",
    options=[30, 60, 120],
    index=1,
    key="slow_track_ttl_sel",
    help="控制全池完整掃描之快取 TTL（預設 60 秒），大幅減少 MIS 請求量。",
)
sidebar_perf_box = st.sidebar.empty()

_tw_now_ui = datetime.datetime.now(TW_TZ)
_default_auto_refresh = (
    (_tw_now_ui.weekday() < 5)
    and (900 <= (_tw_now_ui.hour * 100 + _tw_now_ui.minute) <= 1335)
)
auto_refresh_10s = st.sidebar.toggle(
    f"🔄 盤中自動刷新（核心 {ui_refresh_sec}s／全池 {slow_track_ttl}s）",
    value=_default_auto_refresh,
    key="auto_refresh_10s_toggle",
    help="平日 09:00–13:35 預設自動開啟；盤後與假日預設關閉。僅局部更新看板與雷達，不干擾搜尋輸入。",
)

if st.sidebar.button(
    "🗄️ 重載 200 檔歷史日線基期",
    width="stretch",
    help="清除記憶體與當日磁碟快照（含官方收盤快取），重新下載觀察池、加權與櫃買指數歷史 K 線。",
):
    clear_disk_hist_cache()
    fetch_historical_base_data.clear()
    fetch_core_fast_cached.clear()
    _clear_slow_quote_caches()
    _fetch_twse_taiex_eod_official.clear()
    _fetch_tpex_index_eod_official.clear()
    _fetch_all_official_eod_raw.clear()
    _fetch_all_official_eod_safe.clear()
    st.rerun()

st.sidebar.markdown("---")
if st.sidebar.button("🚪 登出", width="stretch", key="logout_btn"):
    st.session_state["authenticated"] = False
    st.session_state.pop("_login_error", None)
    st.rerun()

with st.spinner(f"正在載入 {TOTAL_UNIVERSE} 檔歷史均線基期與向量快照..."):
    (
        taiex_hist,
        otc_hist,
        stock_hist_dict,
        universe_vectors,
        missing_list,
        hist_sync_time,
    ) = fetch_historical_base_data()

if taiex_hist.empty:
    st.error("無法取得加權指數歷史數據，請點擊左側「重載 200 檔歷史日線基期」重試。")
    st.stop()


### ==========================================================
### 8. 觀察池篩選控制列（獨立於自動輪詢外防止打字中斷）
### ==========================================================
flt_c1, flt_c2 = st.columns([2, 2])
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


### ==========================================================
### 9. 局部自動刷新工作區（加權／櫃買雙列儀表板 ＋ 五道濾網選股雷達）
### ==========================================================
def format_ma_checklist(row: pd.Series) -> str:
    """輸出多空燈號逐項均線檢核明細（60MA 僅供參考，不參與 bull_switch / otc_bull 判定）"""
    c = float(row.get("Close", 0.0) or 0.0)
    ma5 = float(row.get("MA5", 0.0) or 0.0)
    ma10 = float(row.get("MA10", 0.0) or 0.0)
    ma20 = float(row.get("MA20", 0.0) or 0.0)
    ma60 = float(row.get("MA60", 0.0) or 0.0)
    return (
        f"5MA{'✓' if (ma5 > 0 and c > ma5) else '✗'}｜"
        f"10MA{'✓' if (ma10 > 0 and c > ma10) else '✗'}｜"
        f"20MA{'✓' if (ma20 > 0 and c > ma20) else '✗'}｜"
        f"5>10{'✓' if (ma5 > ma10 > 0) else '✗'}｜"
        f"60MA(參考){'✓' if (ma60 > 0 and c > ma60) else '✗'}"
    )


@st.fragment(run_every=ui_refresh_sec if auto_refresh_10s else None)
def render_live_monitoring_fragment(
    kw_filter: str,
    sec_filter: str,
):
    slow_map, slow_ts, quote_source, is_pre_open_s, is_off_hours_s, slow_diag = (
        fetch_universe_slow_cached(ttl_sec=slow_track_ttl)
    )
    fast_map, fast_ts, is_pre_open_f, is_off_hours_f, fast_diag = (
        fetch_core_fast_cached()
    )
    is_pre_open = is_pre_open_f or is_pre_open_s
    _is_off_hours_frag = is_off_hours_f and is_off_hours_s

    # 先載入慢軌全池報價，再以快軌加權與櫃買指數結果覆蓋
    live_map = dict(slow_map)
    for k_f, v_f in fast_map.items():
        if _is_newer_or_better_quote(
            live_map.get(k_f), v_f, is_off_hours=_is_off_hours_frag
        ):
            live_map[k_f] = v_f

    live_active = len(live_map) > 0 and (not _is_off_hours_frag)
    if is_pre_open:
        quote_source = "盤前試撮時段（鎖定前一交易日收盤基準）"
    elif live_active and quote_source == "證交所盤後／官方日收盤":
        quote_source = "證交所／櫃買雙軌即時"

    fetch_time = fast_ts if (live_active and fast_map) else slow_ts

    fast_hit_cache = st.session_state.get("_last_fast_ts") == fast_ts
    slow_hit_cache = st.session_state.get("_last_slow_ts") == slow_ts
    st.session_state["_last_fast_ts"] = fast_ts
    st.session_state["_last_slow_ts"] = slow_ts

    with sidebar_perf_box.container():
        with st.expander("⏱️ 雙軌耗時診斷", expanded=False):
            fast_mode_lbl = "快取命中" if fast_hit_cache else "實際抓取"
            slow_mode_lbl = "快取命中" if slow_hit_cache else "實際抓取"
            st.caption(
                f"**快軌**（TTL 5s｜{fast_mode_lbl}）\n"
                f"- 時間：`{fast_ts}`\n"
                f"- 命中：{fast_diag['hits']}/{fast_diag['targets']} 檔"
                f"（請求 {fast_diag['reqs']} 次／重試 {fast_diag['retried']} 批）\n"
                f"- 耗時：MIS `{fast_diag['mis_s']:.3f}s`｜總計 `{fast_diag['total_s']:.3f}s`"
            )
            st.caption(
                f"**慢軌**（TTL {slow_track_ttl}s｜{slow_mode_lbl}）\n"
                f"- 時間：`{slow_ts}`\n"
                f"- 命中：{slow_diag['hits']}/{slow_diag['targets']} 檔"
                f"（請求 {slow_diag['reqs']} 次／重試 {slow_diag['retried']} 批）\n"
                f"- 盤後補核：`{'是' if slow_diag.get('mis_core_checked') else '略過'}`\n"
                f"- 耗時：MIS `{slow_diag['mis_s']:.3f}s`｜EOD `{slow_diag['eod_s']:.3f}s`｜總計 `{slow_diag['total_s']:.3f}s`"
            )

    if "^TWII" not in live_map and not taiex_hist.empty:
        last_tx = taiex_hist.iloc[-1]
        prev_tx = taiex_hist.iloc[-2] if len(taiex_hist) >= 2 else last_tx
        live_map["^TWII"] = {
            "name": "發行量加權股價指數",
            "date": taiex_hist.index[-1].strftime("%Y-%m-%d"),
            "time": "13:30:00",
            "Open": float(last_tx["Open"]),
            "High": float(last_tx["High"]),
            "Low": float(last_tx["Low"]),
            "Close": float(last_tx["Close"]),
            "Prev_Close": float(prev_tx["Close"]),
            "has_ref": True,
            "has_open": True,
            "is_real_trade": True,
            "source": "歷史收盤備援",
            "Volume": float(last_tx.get("Volume", 0.0)),
        }

    taiex_base = taiex_hist.copy()
    live_taiex_dt = (
        pd.to_datetime(live_map["^TWII"]["date"])
        if "^TWII" in live_map
        else None
    )
    prev_trade_date = None
    if not taiex_base.empty:
        hist_dates = (
            taiex_base.index[taiex_base.index < live_taiex_dt]
            if live_taiex_dt is not None
            else taiex_base.index
        )
        if len(hist_dates) > 0:
            prev_trade_date = hist_dates[-1]

    if "^TWII" in live_map:
        taiex_base, _, _ = merge_live_bar(
            taiex_base, live_map["^TWII"], prev_trade_date, is_index=True
        )
    taiex = add_indicators(taiex_base)

    idx = taiex.iloc[-1]
    latest_dt_ts = taiex.index[-1]
    latest_dt = latest_dt_ts.strftime("%Y-%m-%d")
    live_tick_time = live_map.get("^TWII", {}).get("time", "")

    bull_switch = (
        (idx["Close"] > idx["MA5"])
        and (idx["Close"] > idx["MA10"])
        and (idx["Close"] > idx["MA20"])
        and (idx["MA5"] > idx["MA10"])
    )

    if "^TWOII" not in live_map and not otc_hist.empty:
        last_oc = otc_hist.iloc[-1]
        prev_oc = otc_hist.iloc[-2] if len(otc_hist) >= 2 else last_oc
        live_map["^TWOII"] = {
            "name": "櫃買指數",
            "date": otc_hist.index[-1].strftime("%Y-%m-%d"),
            "time": "13:30:00",
            "Open": float(last_oc["Open"]),
            "High": float(last_oc["High"]),
            "Low": float(last_oc["Low"]),
            "Close": float(last_oc["Close"]),
            "Prev_Close": float(prev_oc["Close"]),
            "has_ref": True,
            "has_open": True,
            "is_real_trade": True,
            "source": "歷史收盤備援",
            "Volume": float(last_oc.get("Volume", 0.0)),
        }

    otc_df = pd.DataFrame()
    otc_bull = None
    if not otc_hist.empty:
        otc_base_live = otc_hist.copy()
        live_otc_dt = (
            pd.to_datetime(live_map["^TWOII"]["date"])
            if "^TWOII" in live_map
            else None
        )
        otc_hist_dates = (
            otc_base_live.index[otc_base_live.index < live_otc_dt]
            if live_otc_dt is not None
            else otc_base_live.index
        )
        otc_prev_td = otc_hist_dates[-1] if len(otc_hist_dates) > 0 else None
        if (
            prev_trade_date is not None
            and live_otc_dt is not None
            and pd.to_datetime(prev_trade_date) < live_otc_dt
            and (otc_prev_td is None or pd.to_datetime(prev_trade_date) > otc_prev_td)
        ):
            otc_prev_td = prev_trade_date
        if "^TWOII" in live_map:
            otc_base_live, _, _ = merge_live_bar(
                otc_base_live, live_map["^TWOII"], otc_prev_td, is_index=True
            )
        otc_df = add_indicators(otc_base_live)
        if not otc_df.empty:
            _oi = otc_df.iloc[-1]
            otc_bull = (
                (_oi["Close"] > _oi["MA5"])
                and (_oi["Close"] > _oi["MA10"])
                and (_oi["Close"] > _oi["MA20"])
                and (_oi["MA5"] > _oi["MA10"])
            )

    (
        passed_rows,
        watch_rows,
        stale_stocks,
        vec_ex_div_notes,
        gap_fill_stocks,
        fresh_stats,
    ) = scan_stage2_vectorized(
        vec=universe_vectors,
        stock_hist_dict=stock_hist_dict,
        live_map=live_map,
        latest_dt_ts=latest_dt_ts,
        prev_trade_date=prev_trade_date,
        kw_filter=kw_filter,
        sec_filter=sec_filter,
        is_off_hours=_is_off_hours_frag,
    )

    pill_cls = "badge-live" if live_active else "badge-eod"
    tick_suffix = f" ({live_tick_time})" if live_tick_time else ""
    pill_txt = (
        f"🟢 {quote_source}{tick_suffix}"
        if live_active
        else f"🟡 {quote_source}"
    )
    auto_badge = (
        f" ｜ 🔄 雙軌輪詢（核心 {ui_refresh_sec}s / 全池 {slow_track_ttl}s）"
        if auto_refresh_10s
        else ""
    )
    missing_txt = (
        f" ｜ ⚠️ 暫缺：{', '.join(missing_list)}"
        if missing_list
        else ""
    )
    ex_div_txt = (
        f" ｜ ✂️ 除息基期校正：{', '.join(vec_ex_div_notes[:5])}"
        if vec_ex_div_notes
        else ""
    )

    top_c1, top_c2 = st.columns([5, 1])
    with top_c1:
        st.markdown(
            f"""
            <div class="terminal-banner">
                <div class="terminal-title">📈 台股趨勢篩選簡易版 <span style="font-size:0.95rem; color:#38bdf8;">v1.0（純證交所／櫃買雙軌）</span></div>
                <div class="terminal-sub">
                    <span class="badge-pill {pill_cls}">{pill_txt}</span>
                    基準交易日：<b>{latest_dt}</b> ｜ 載入：<b>{len(stock_hist_dict)}/{TOTAL_UNIVERSE} 檔</b> ｜ 即時更新：<b>{fetch_time}</b>（基期 {hist_sync_time}）{auto_badge}{missing_txt}{ex_div_txt}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with top_c2:
        st.markdown("<div style='height:18px'></div>", unsafe_allow_html=True)
        if st.button(
            "⚡ 立即刷新報價",
            width="stretch",
            type="primary",
            key="fast_refresh_btn",
            help="清除快軌、慢軌與官方收盤指數快取並重新抓取。",
        ):
            fetch_core_fast_cached.clear()
            _clear_slow_quote_caches()
            _fetch_twse_taiex_eod_official.clear()
            _fetch_tpex_index_eod_official.clear()
            st.rerun()

    if gap_fill_stocks:
        st.warning(
            f"🛡️ 偵測到 {len(gap_fill_stocks)} 檔個股尚未同步至基準交易日 {latest_dt}"
            f"（已排除於雷達與觀察池外，避免舊價誤導）："
            f"{', '.join(gap_fill_stocks[:12])}"
            + (" ..." if len(gap_fill_stocks) > 12 else "")
            + "。若持續未補齊，請點擊「⚡ 立即刷新報價」或左側「🗄️ 重載 200 檔歷史日線基期」。"
        )

    # 第 1 列：6 欄加權指數儀表板
    twii_live = live_map.get("^TWII", {})
    official_prev = (
        float(twii_live["Prev_Close"])
        if (
            twii_live.get("has_ref")
            and float(twii_live.get("Prev_Close", 0)) > 0
            and str(twii_live.get("date", "")).strip() == latest_dt
        )
        else float(idx["Prev_Close"])
    )
    idx_chg = float(idx["Close"]) - official_prev
    idx_chg_pct = (idx_chg / official_prev * 100.0) if official_prev > 0 else 0.0
    taiex_bias20 = (
        ((float(idx["Close"]) - float(idx["MA20"])) / float(idx["MA20"]) * 100.0)
        if float(idx["MA20"]) > 0
        else 0.0
    )

    st.markdown('<span class="mkt-grid-marker mkt-grid-sub"></span>', unsafe_allow_html=True)
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric(
        "加權指數 (TAIEX)",
        f"{idx['Close']:,.2f}",
        f"{idx_chg:+.2f} ({idx_chg_pct:+.2f}%)",
    )
    c2.metric(
        "大盤多空位階",
        "🟢 多頭綠燈" if bull_switch else "🔴 偏空紅燈",
        f"距月線 {taiex_bias20:+.2f}%",
    )
    c3.metric("5MA (週線)", f"{idx['MA5']:,.2f}")
    c4.metric("10MA (雙週線)", f"{idx['MA10']:,.2f}")
    c5.metric("20MA (月線)", f"{idx['MA20']:,.2f}")
    c6.metric("60MA (季線)", f"{idx['MA60']:,.2f}")

    # 第 2 列：6 欄櫃買指數儀表板
    st.markdown('<span class="mkt-grid-marker mkt-grid-main"></span>', unsafe_allow_html=True)
    r2_c1, r2_c2, r2_c3, r2_c4, r2_c5, r2_c6 = st.columns(6)
    twoii_live = live_map.get("^TWOII", {})
    if not otc_df.empty:
        otc_idx = otc_df.iloc[-1]
        otc_latest_dt = otc_df.index[-1].strftime("%Y-%m-%d")
        otc_official_prev = (
            float(twoii_live["Prev_Close"])
            if (
                twoii_live.get("has_ref")
                and float(twoii_live.get("Prev_Close", 0)) > 0
                and str(twoii_live.get("date", "")).strip() == otc_latest_dt
            )
            else float(otc_idx["Prev_Close"])
        )
        otc_chg = float(otc_idx["Close"]) - otc_official_prev
        otc_chg_pct = (otc_chg / otc_official_prev * 100.0) if otc_official_prev > 0 else 0.0
        otc_bias20 = (
            ((float(otc_idx["Close"]) - float(otc_idx["MA20"])) / float(otc_idx["MA20"]) * 100.0)
            if float(otc_idx["MA20"]) > 0
            else 0.0
        )
        r2_c1.metric(
            "櫃買指數 (TPEx)",
            f"{otc_idx['Close']:,.2f}",
            f"{otc_chg:+.2f} ({otc_chg_pct:+.2f}%)",
        )
        r2_c2.metric(
            "櫃買多空位階",
            "🟢 多頭綠燈" if otc_bull else "🔴 偏空紅燈",
            f"距月線 {otc_bias20:+.2f}%",
        )
        r2_c3.metric("5MA (週線)", f"{otc_idx['MA5']:,.2f}")
        r2_c4.metric("10MA (雙週線)", f"{otc_idx['MA10']:,.2f}")
        r2_c5.metric("20MA (月線)", f"{otc_idx['MA20']:,.2f}")
        r2_c6.metric("60MA (季線)", f"{otc_idx['MA60']:,.2f}")
    elif twoii_live:
        oc_c = float(twoii_live["Close"])
        oc_p = float(twoii_live.get("Prev_Close", oc_c) or oc_c)
        oc_chg = oc_c - oc_p
        oc_pct = (oc_chg / oc_p * 100.0) if oc_p > 0 else 0.0
        r2_c1.metric("櫃買指數 (TPEx)", f"{oc_c:,.2f}", f"{oc_chg:+.2f} ({oc_pct:+.2f}%)")
        r2_c2.metric("櫃買多空位階", "待補齊", "歷史均線暫缺")
        r2_c3.metric("5MA (週線)", "-")
        r2_c4.metric("10MA (雙週線)", "-")
        r2_c5.metric("20MA (月線)", "-")
        r2_c6.metric("60MA (季線)", "-")
    else:
        r2_c1.metric("櫃買指數 (TPEx)", "暫無報價", "連線逾時")
        r2_c2.metric("櫃買多空位階", "-", "待報價同步")
        r2_c3.metric("5MA (週線)", "-")
        r2_c4.metric("10MA (雙週線)", "-")
        r2_c5.metric("20MA (月線)", "-")
        r2_c6.metric("60MA (季線)", "-")

    if is_pre_open:
        st.warning(
            "⏰ **盤前模擬試撮時段（08:30–08:59）**："
            "已啟動時間閘門鎖定前一交易日收盤基準，避免試撮假單造成誤判；將於 **09:00 正式開盤**自動切換盤中即時報價。"
        )

    taiex_chk_str = format_ma_checklist(idx)
    otc_chk_line = (
        f"｜櫃買：{'🟢' if otc_bull else '🔴'} <code>{format_ma_checklist(otc_df.iloc[-1])}</code>"
        if not otc_df.empty
        else "｜櫃買：歷史均線暫缺"
    )
    if bull_switch:
        regime_tag = "大盤綠燈 多頭趨勢"
        st.markdown(
            f"""
            <div class="regime-box regime-bull">
                <b>🟢 大盤多頭綠燈（站上 5MA / 10MA / 20MA 且 5MA &gt; 10MA）</b><br>
                加權指數符合短中期多頭排列，下方顯示通過五道技術濾網之觀察名單。<br>
                <span style="font-size:0.86rem; opacity:0.92;">📊 加權檢核：<code>{taiex_chk_str}</code>{otc_chk_line}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        regime_tag = "大盤紅燈（僅供盤後觀察）"
        st.markdown(
            f"""
            <div class="regime-box regime-bear">
                <b>🔴 大盤偏空紅燈（謹慎觀望｜以下篩選名單僅供盤後觀察，嚴禁盲目追價）</b><br>
                加權指數未同時站上短中期均線或 5MA 未大於 10MA ➔ 系統仍照常列出五道濾網結果供盤後研究追蹤，<b>切勿逆勢開倉搶反彈</b>。<br>
                <span style="font-size:0.86rem; opacity:0.92;">📊 加權檢核：<code>{taiex_chk_str}</code>{otc_chk_line}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    _tw_q = live_map.get("^TWII", {})
    _tw_info = f"{_tw_q.get('date', '-')} {_tw_q.get('time', '-')}（{_tw_q.get('source', '歷史備援')}）"
    _otc_q = live_map.get("^TWOII", {})
    _otc_info = f"{_otc_q.get('date', '-')} {_otc_q.get('time', '-')}（{_otc_q.get('source', '暫缺')}）"
    _fast_tag = "快取" if fast_hit_cache else "更新"
    _slow_tag = "快取" if slow_hit_cache else "掃描"
    st.caption(
        f"🔎 核心報價核對｜加權：{_tw_info} ｜ 櫃買：{_otc_info}"
        f" ｜ 雙軌狀態：核心 {ui_refresh_sec}s (TTL 5s) `{fast_ts}` ({_fast_tag} {fast_diag['total_s']:.2f}s)"
        f" / 全池 {slow_track_ttl}s `{slow_ts}` ({_slow_tag} {slow_diag['total_s']:.2f}s)"
    )
    _tm_win = (
        f"{fresh_stats['min_time']} ~ {fresh_stats['max_time']}（中位 {fresh_stats['median_time']}）"
        if fresh_stats.get("max_time")
        else "-"
    )
    st.caption(
        f"📡 個股覆蓋率（基準 {latest_dt}）："
        f"同步當日 {fresh_stats['synced_today']}/{fresh_stats['total']} 檔"
        f"（即時命中 {fresh_stats['live_today']}｜真實成交 {fresh_stats['real_trade']}）"
        f"｜撮合時間窗：{_tm_win}"
        f"｜逾期隔離 {fresh_stats['stale']}｜缺報價 {fresh_stats['missing']}｜缺開盤 {fresh_stats['no_open']}"
    )

    render_stage_header(
        f"🎯 選股雷達：{TOTAL_UNIVERSE} 檔主流標的五道濾網掃描",
        f"強制對齊大盤交易日 ({latest_dt}) ｜ {regime_tag} ｜ 排序：近 20 日報酬率 (ROC_20)",
    )

    if stale_stocks:
        st.warning(
            f"🛡️ 已自動隔離 {len(stale_stocks)} 檔資料未同步至 {latest_dt} 之舊報價標的："
            f"{', '.join(stale_stocks[:12])}"
            + (" ..." if len(stale_stocks) > 12 else "")
        )

    radar_col_cfg = {
        "最新成交價": st.column_config.NumberColumn("最新成交價", format="%.2f"),
        "漲跌幅(%)": st.column_config.NumberColumn("漲跌幅(%)", format="%.2f"),
        "20日報酬(%)": st.column_config.NumberColumn("20日報酬(%)", format="%.2f"),
        "10MA乖離(%)": st.column_config.NumberColumn("10MA乖離(%)", format="%.2f"),
        "60MA乖離(%)": st.column_config.NumberColumn("60MA乖離(%)", format="%.2f"),
        "20日均量(張)": st.column_config.NumberColumn("20日均量(張)", format="%d"),
        "參考停損價": st.column_config.NumberColumn("參考停損價", format="%.2f"),
        "停損距離(%)": st.column_config.NumberColumn("停損距離(%)", format="%.2f"),
    }

    if not bull_switch:
        st.warning(
            "⚠️ **紅燈風險警語**：目前大盤處於偏空紅燈狀態！"
            "以下五道濾網合格股與準候選觀察池均照常顯示，**僅供盤後研究與觀察追蹤使用，嚴禁據此進場買進或逆勢搶反彈**。"
        )

    st.markdown(f"##### ✅ 完全通過五道濾網之合格個股（共 {len(passed_rows)} 檔）")
    if passed_rows:
        df_pass = pd.DataFrame(passed_rows)
        st.dataframe(
            df_pass,
            width="stretch",
            hide_index=True,
            column_config=radar_col_cfg,
            key="df_simple_pass",
        )
    else:
        st.info(
            "目前無同時符合五道濾網（含實體收黑與 3.5%~8.0% 停損距離）之標的。"
        )

    st.markdown(
        f"##### 👀 準候選觀察池（已過四均線與乖離濾網，共 {len(watch_rows)} 檔）"
    )
    if watch_rows:
        df_watch = pd.DataFrame(watch_rows)
        st.dataframe(
            df_watch,
            width="stretch",
            hide_index=True,
            column_config=radar_col_cfg,
            key="df_simple_watch",
        )
    else:
        st.caption("目前篩選條件下無準候選觀察標的。")


render_live_monitoring_fragment(
    kw_filter=kw_filter_val,
    sec_filter=sec_filter_val,
)
