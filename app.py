import concurrent.futures
import datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
import glob
import hashlib
import json
import math
import os
import pickle
import re
import shutil
import threading
import time
import uuid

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
### 1. 網頁基本設定與策略常數（國泰證券 2.8 折精準費率）
### ==========================================================
st.set_page_config(
    page_title="台股量化波段交易終端 v7.4 Pro",
    page_icon="📈",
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
    "breakeven_buffer": 1.005,     # +0.5% 含稅保本線（v5.1 階段二保本基準）
}

STOCK_UNIVERSE = {
    # ================= 原有 101 檔 =================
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
    "4555.TW": ("氣立", "機器人自動化"),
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
    # ================= 擴充 100 檔（補足完整 201 檔觀察池） =================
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
DATA_FILE = os.path.join(BASE_DIR, "portfolio_data.json")
BACKUP_DIR = os.path.join(BASE_DIR, "backups")
HIST_CACHE_PREFIX = os.path.join(BASE_DIR, ".hist_base_cache_v74_")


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
### 3. 台股跳動單位對齊、股名解析、K線判讀與國泰證券稅費核算模組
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
    return c.startswith("00") or c == "0050"


CODE_TO_TICKER = {strip_suffix(k): k for k in STOCK_UNIVERSE}
UNIVERSE_NAME_MAP = {strip_suffix(k): v[0] for k, v in STOCK_UNIVERSE.items()}
UNIVERSE_NAME_MAP["0050"] = "元大台灣50"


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


def calc_buy_detail(buy_price: float, shares: int) -> dict:
    if buy_price <= 0 or shares <= 0:
        return {"gross": 0, "fee": 0, "total_cost": 0}
    gross = int(round(buy_price * shares))
    fee = max(CONFIG["min_fee"], math.floor(gross * CONFIG["fee_rate"]))
    return {"gross": gross, "fee": fee, "total_cost": gross + fee}


def calc_sell_detail(code: str, sell_price: float, shares: int) -> dict:
    if sell_price <= 0 or shares <= 0:
        return {"gross": 0, "fee": 0, "tax": 0, "total_deduct": 0, "net_proceeds": 0}
    gross = int(round(sell_price * shares))
    fee = max(CONFIG["min_fee"], math.floor(gross * CONFIG["fee_rate"]))
    tax_rate = (
        CONFIG["etf_tax_rate"] if is_etf_code(code) else CONFIG["stock_tax_rate"]
    )
    tax = math.floor(gross * tax_rate)
    total_deduct = fee + tax
    return {
        "gross": gross,
        "fee": fee,
        "tax": tax,
        "total_deduct": total_deduct,
        "net_proceeds": max(0, gross - total_deduct),
    }


def _tw_tick_step(price: float) -> float:
    """回傳台股該價位對應之最小升降單位 (Tick Size)"""
    p = max(0.0, float(price))
    if p < 10:
        return 0.01
    if p < 50:
        return 0.05
    if p < 100:
        return 0.1
    if p < 500:
        return 0.5
    if p < 1000:
        return 1.0
    return 5.0


def calc_exact_breakeven(
    code: str,
    buy_price: float,
    shares: int,
    exact_cost: int | None = None,
) -> float:
    if shares <= 0:
        return 0.0
    if exact_cost is not None and int(exact_cost) > 0:
        cost = int(exact_cost)
    elif buy_price > 0:
        cost = calc_buy_detail(buy_price, shares)["total_cost"]
    else:
        return 0.0
    tax_rate = (
        CONFIG["etf_tax_rate"] if is_etf_code(code) else CONFIG["stock_tax_rate"]
    )
    denom = shares * (1.0 - CONFIG["fee_rate"] - tax_rate)
    if denom <= 0:
        return 0.0
    raw_be = (cost + 2) / denom
    cand = round_tw_tick(raw_be, mode="ceil")
    # 逐檔驗證扣稅費後淨回收確實 >= 買進總成本（消除捨入誤差）
    for _ in range(30):
        if calc_sell_detail(code, cand, shares)["net_proceeds"] >= cost:
            break
        cand = round_tw_tick(cand + _tw_tick_step(cand), mode="ceil")
    return cand


### ==========================================================
### 4. 逐筆批次 FIFO 帳務引擎與本地／GitHub 防衝突原子持久化
### ==========================================================
_LOCAL_PERSIST_LOCK = threading.Lock()


def _gen_trade_id(prefix: str = "T") -> str:
    ts = datetime.datetime.now(TW_TZ).strftime("%Y%m%d%H%M%S")
    return f"{prefix}-{ts}-{uuid.uuid4().hex[:8]}"


def _extract_stop_from_note(note: str) -> float:
    if not note:
        return 0.0
    m = re.search(r"初始停損\s*([0-9]+(?:\.[0-9]+)?)", str(note))
    if m:
        try:
            v = float(m.group(1))
            return v if math.isfinite(v) and v > 0 else 0.0
        except Exception:
            return 0.0
    return 0.0


def _pick_valid_num(item: dict, keys: tuple, default=None):
    for k in keys:
        v = item.get(k)
        if v is not None and str(v).strip() not in ("", "None", "nan", "NaN"):
            try:
                f_val = float(str(v).replace(",", "").strip())
                if math.isfinite(f_val):
                    return f_val
            except Exception:
                pass
    return default


def normalize_lot_record(lot: dict) -> dict | None:
    if not isinstance(lot, dict):
        return None
    dt_s = _norm_date_str(lot.get("進場日期", ""))
    buy_px = float(_pick_valid_num(lot, ("買進價", "成交均價"), 0.0) or 0.0)
    orig_sh = int(round(_pick_valid_num(lot, ("原始股數", "剩餘股數", "股數"), 0) or 0))
    rem_sh = int(round(_pick_valid_num(lot, ("剩餘股數", "原始股數", "股數"), 0) or 0))
    if buy_px <= 0 or rem_sh <= 0:
        return None
    orig_sh = max(orig_sh, rem_sh)

    b_orig = calc_buy_detail(buy_px, orig_sh)
    orig_gross_raw = _pick_valid_num(lot, ("原始價金",), None)
    orig_fee_raw = _pick_valid_num(lot, ("原始手續費",), None)
    orig_gross = int(round(orig_gross_raw)) if orig_gross_raw is not None else b_orig["gross"]
    orig_fee = int(round(orig_fee_raw)) if orig_fee_raw is not None else b_orig["fee"]
    orig_cost_raw = _pick_valid_num(lot, ("原始總成本",), None)
    orig_cost = int(round(orig_cost_raw)) if orig_cost_raw is not None else (orig_gross + orig_fee)
    if orig_cost != orig_gross + orig_fee:
        orig_cost = orig_gross + orig_fee

    rem_gross_raw = _pick_valid_num(lot, ("剩餘價金",), None)
    rem_fee_raw = _pick_valid_num(lot, ("剩餘手續費",), None)
    if rem_sh == orig_sh and rem_gross_raw is None and rem_fee_raw is None:
        rem_gross, rem_fee = orig_gross, orig_fee
    else:
        rem_gross = (
            int(round(rem_gross_raw))
            if rem_gross_raw is not None
            else int(round(orig_gross * rem_sh / orig_sh))
        )
        rem_fee = (
            int(round(rem_fee_raw))
            if rem_fee_raw is not None
            else int(round(orig_fee * rem_sh / orig_sh))
        )
    rem_gross = max(0, rem_gross)
    rem_fee = max(0, rem_fee)
    rem_cost = rem_gross + rem_fee

    lot_stop = float(_pick_valid_num(lot, ("初始停損價",), 0.0) or 0.0)
    lot_rps = float(_pick_valid_num(lot, ("初始風險距",), 0.0) or 0.0)
    if lot_rps <= 0 and lot_stop > 0 and buy_px > lot_stop:
        lot_rps = round(buy_px - lot_stop, 4)

    return {
        "批次ID": str(lot.get("批次ID", "")).strip() or _gen_trade_id("LOT"),
        "進場日期": dt_s,
        "買進價": round(buy_px, 4),
        "原始股數": orig_sh,
        "剩餘股數": rem_sh,
        "原始價金": orig_gross,
        "原始手續費": orig_fee,
        "原始總成本": orig_cost,
        "剩餘價金": rem_gross,
        "剩餘手續費": rem_fee,
        "剩餘總成本": rem_cost,
        "初始停損價": round(lot_stop, 4) if lot_stop > 0 else 0.0,
        "初始風險距": round(lot_rps, 4) if lot_rps > 0 else 0.0,
    }


def make_buy_lot(
    entry_date: str,
    buy_price: float,
    shares: int,
    init_stop: float = 0.0,
    lot_id: str = "",
    exact_gross: int | None = None,
    exact_fee: int | None = None,
    init_rps: float | None = None,
) -> dict:
    sh = int(shares)
    px = round(float(buy_price), 4)
    b_det = calc_buy_detail(px, sh)
    gross = int(exact_gross) if exact_gross is not None else b_det["gross"]
    fee = int(exact_fee) if exact_fee is not None else b_det["fee"]
    total_cost = gross + fee
    stp = round(float(init_stop or 0.0), 4)
    if init_rps is not None and init_rps > 0:
        rps = round(float(init_rps), 4)
    elif stp > 0 and px > stp:
        rps = round(px - stp, 4)
    else:
        rps = 0.0
    return {
        "批次ID": str(lot_id).strip() or _gen_trade_id("LOT"),
        "進場日期": _norm_date_str(entry_date),
        "買進價": px,
        "原始股數": sh,
        "剩餘股數": sh,
        "原始價金": gross,
        "原始手續費": fee,
        "原始總成本": total_cost,
        "剩餘價金": gross,
        "剩餘手續費": fee,
        "剩餘總成本": total_cost,
        "初始停損價": stp if stp > 0 else 0.0,
        "初始風險距": rps if rps > 0 else 0.0,
    }


def recalc_holding_summary(holding: dict, is_addon: bool = False, addon_date: str = "") -> dict:
    """依持倉內所有有效 FIFO 批次精準彙整成本、手續費、均價、進場日期、高點追蹤起算日與加權 1R"""
    raw_lots = holding.get("批次") or []
    active_lots = []
    for idx_l, lt in enumerate(raw_lots):
        nl = normalize_lot_record(lt)
        if nl and nl["剩餘股數"] > 0:
            active_lots.append((idx_l, nl))

    if not active_lots:
        holding["批次"] = []
        holding["目前持有股數"] = 0
        holding["持倉總價金"] = 0
        holding["持倉總手續費"] = 0
        holding["持倉總成本"] = 0
        return holding

    active_lots.sort(key=lambda pair: (_norm_date_str(pair[1].get("進場日期", "")), pair[0]))
    lots = [pair[1] for pair in active_lots]

    total_sh = sum(int(lt["剩餘股數"]) for lt in lots)
    total_gross = sum(int(lt["剩餘價金"]) for lt in lots)
    total_fee = sum(int(lt["剩餘手續費"]) for lt in lots)
    total_cost = sum(int(lt["剩餘總成本"]) for lt in lots)
    avg_px = round(
        sum(float(lt["買進價"]) * int(lt["剩餘股數"]) for lt in lots) / total_sh, 4
    )

    # 單批持倉若外部手動調整了初始停損價，同步至批次避免不一致
    h_stop = float(holding.get("初始停損價", 0.0) or 0.0)
    if len(lots) == 1 and h_stop > 0 and not is_addon:
        lots[0]["初始停損價"] = round(h_stop, 4)
        if float(lots[0]["買進價"]) > h_stop:
            lots[0]["初始風險距"] = round(float(lots[0]["買進價"]) - h_stop, 4)

    lot_dates = [_norm_date_str(lt.get("進場日期", "")) for lt in lots if _norm_date_str(lt.get("進場日期", ""))]
    first_dt = min(lot_dates) if lot_dates else _norm_date_str(holding.get("進場日期", ""))
    last_dt = max(lot_dates) if lot_dates else first_dt

    old_track_dt = _norm_date_str(holding.get("高點追蹤起算日", ""))
    addon_dt_norm = _norm_date_str(addon_date)
    if is_addon:
        cands = [d for d in (old_track_dt, addon_dt_norm, last_dt) if d]
        track_dt = max(cands) if cands else last_dt
    elif old_track_dt:
        track_dt = max(old_track_dt, first_dt) if first_dt else old_track_dt
    else:
        track_dt = last_dt

    # 計算加權基準 1R（元／股）：確保加碼與停損上移至成本之上時，1R 單位不失真歸零或縮水
    rps_pairs = [
        (int(lt["剩餘股數"]), float(lt["初始風險距"]))
        for lt in lots
        if float(lt.get("初始風險距", 0.0) or 0.0) > 0
    ]
    if rps_pairs:
        w_sh = sum(s for s, _ in rps_pairs)
        weighted_rps = round(sum(s * r for s, r in rps_pairs) / w_sh, 4)
    elif h_stop > 0 and avg_px > h_stop:
        weighted_rps = round(avg_px - h_stop, 4)
    else:
        weighted_rps = round(float(holding.get("初始風險距", 0.0) or 0.0), 4)

    holding["批次"] = lots
    holding["目前持有股數"] = int(total_sh)
    holding["買進均價"] = avg_px
    holding["持倉總價金"] = int(total_gross)
    holding["持倉總手續費"] = int(total_fee)
    holding["持倉總成本"] = int(total_cost)
    holding["首次進場日期"] = first_dt
    holding["最近加碼日期"] = last_dt
    holding["進場日期"] = first_dt
    holding["高點追蹤起算日"] = track_dt
    holding["初始風險距"] = weighted_rps if weighted_rps > 0 else 0.0
    return holding


def get_holding_cost_summary(holding: dict) -> dict:
    """回傳持倉實際批次彙總成本（無批次時自動退回 calc_buy_detail 以維持相容）"""
    lots = holding.get("批次") or []
    active = [lt for lt in lots if isinstance(lt, dict) and int(lt.get("剩餘股數", 0) or 0) > 0]
    if active:
        gross = sum(int(lt.get("剩餘價金", 0) or 0) for lt in active)
        fee = sum(int(lt.get("剩餘手續費", 0) or 0) for lt in active)
        cost = sum(int(lt.get("剩餘總成本", gross + fee) or 0) for lt in active)
        if cost != gross + fee:
            cost = gross + fee
        return {"gross": gross, "fee": fee, "total_cost": cost}
    buy_p = float(holding.get("買進均價", 0.0) or 0.0)
    sh = int(holding.get("目前持有股數", 0) or 0)
    return calc_buy_detail(buy_p, sh)


def consume_holding_lots_fifo(holding: dict, sell_shares: int) -> dict:
    """依先進先出（FIFO）扣除股數並以整數殘差法精準分攤價金與手續費（保證加總零誤差）"""
    take_left = int(sell_shares)
    if take_left <= 0:
        return {"gross": 0, "fee": 0, "total_cost": 0, "consumed": []}

    lots = [normalize_lot_record(lt) for lt in (holding.get("批次") or [])]
    lots = [lt for lt in lots if lt is not None and lt["剩餘股數"] > 0]
    if not lots:
        buy_p = float(holding.get("買進均價", 0.0) or 0.0)
        cur_sh = int(holding.get("目前持有股數", 0) or 0)
        if cur_sh <= 0 or buy_p <= 0:
            raise ValueError("持倉無有效批次可供扣除")
        lots = [
            make_buy_lot(
                holding.get("進場日期", ""),
                buy_p,
                cur_sh,
                float(holding.get("初始停損價", 0.0) or 0.0),
            )
        ]

    lots_indexed = sorted(
        enumerate(lots),
        key=lambda p: (_norm_date_str(p[1].get("進場日期", "")), p[0]),
    )
    ordered_lots = [p[1] for p in lots_indexed]
    total_avail = sum(int(lt["剩餘股數"]) for lt in ordered_lots)
    if take_left > total_avail:
        raise ValueError(f"賣出股數 ({take_left}) 超過持有總股數 ({total_avail})")

    used_gross_sum = 0
    used_fee_sum = 0
    consumed = []
    remaining_lots = []

    for lt in ordered_lots:
        rem_sh = int(lt["剩餘股數"])
        rem_gross = int(lt["剩餘價金"])
        rem_fee = int(lt["剩餘手續費"])

        if take_left <= 0:
            remaining_lots.append(lt)
            continue

        if take_left >= rem_sh:
            take_sh = rem_sh
            take_gross = rem_gross
            take_fee = rem_fee
            take_left -= take_sh
            # 此批次全數沖銷完畢，不留入 remaining_lots
        else:
            take_sh = take_left
            take_gross = min(rem_gross, max(0, int(round(rem_gross * take_sh / rem_sh))))
            take_fee = min(rem_fee, max(0, int(round(rem_fee * take_sh / rem_sh))))
            take_left = 0
            lt["剩餘股數"] = rem_sh - take_sh
            lt["剩餘價金"] = rem_gross - take_gross
            lt["剩餘手續費"] = rem_fee - take_fee
            lt["剩餘總成本"] = lt["剩餘價金"] + lt["剩餘手續費"]
            remaining_lots.append(lt)

        take_cost = take_gross + take_fee
        used_gross_sum += take_gross
        used_fee_sum += take_fee
        consumed.append(
            {
                "批次ID": lt["批次ID"],
                "進場日期": lt["進場日期"],
                "買進價": lt["買進價"],
                "原始股數": lt["原始股數"],
                "賣出股數": take_sh,
                "分攤價金": take_gross,
                "分攤手續費": take_fee,
                "分攤成本": take_cost,
                "初始停損價": lt.get("初始停損價", 0.0),
                "初始風險距": lt.get("初始風險距", 0.0),
            }
        )

    holding["批次"] = remaining_lots
    if remaining_lots:
        recalc_holding_summary(holding)
    else:
        holding["目前持有股數"] = 0
        holding["持倉總價金"] = 0
        holding["持倉總手續費"] = 0
        holding["持倉總成本"] = 0

    return {
        "gross": used_gross_sum,
        "fee": used_fee_sum,
        "total_cost": used_gross_sum + used_fee_sum,
        "consumed": consumed,
    }


def _replay_fifo_lots_from_history(code: str, trade_history: list, fallback_stop: float = 0.0) -> list:
    """從交易帳本依 FIFO 重建特定代號的剩餘批次（供舊版存檔遷移與一致性檢核）"""
    c_target = strip_suffix(code)
    relevant = []
    for idx_t, tr in enumerate(trade_history or []):
        if not isinstance(tr, dict):
            continue
        if strip_suffix(tr.get("代號", "")) != c_target:
            continue
        side = str(tr.get("類別", "")).strip()
        if side not in ("買進", "賣出"):
            continue
        dt_s = _norm_date_str(tr.get("交易日期", ""))
        relevant.append((dt_s, 0 if side == "買進" else 1, idx_t, tr))

    relevant.sort(key=lambda x: (x[0], x[1], x[2]))
    lots = []
    for _dt, _ord, _idx, tr in relevant:
        side = str(tr.get("類別", "")).strip()
        sh = int(round(_pick_valid_num(tr, ("股數",), 0) or 0))
        px = float(_pick_valid_num(tr, ("成交均價", "成交價"), 0.0) or 0.0)
        if sh <= 0 or px <= 0:
            continue
        if side == "買進":
            b_det = calc_buy_detail(px, sh)
            g_raw = _pick_valid_num(tr, ("成交價金",), None)
            f_raw = _pick_valid_num(tr, ("手續費",), None)
            gross = int(round(g_raw)) if g_raw is not None else b_det["gross"]
            fee = int(round(f_raw)) if f_raw is not None else b_det["fee"]
            stp = float(_pick_valid_num(tr, ("初始停損價",), 0.0) or 0.0)
            if stp <= 0:
                stp = _extract_stop_from_note(tr.get("備註", ""))
            if stp <= 0 and fallback_stop > 0:
                stp = fallback_stop
            lot_id = str(tr.get("交易ID", "")).strip() or _gen_trade_id("LOT")
            lots.append(
                make_buy_lot(
                    entry_date=_dt,
                    buy_price=px,
                    shares=sh,
                    init_stop=stp,
                    lot_id=lot_id,
                    exact_gross=gross,
                    exact_fee=fee,
                )
            )
        else:
            take = sh
            next_lots = []
            for lt in lots:
                rem_sh = int(lt["剩餘股數"])
                if take <= 0:
                    next_lots.append(lt)
                    continue
                if take >= rem_sh:
                    take -= rem_sh
                else:
                    rem_g = int(lt["剩餘價金"])
                    rem_f = int(lt["剩餘手續費"])
                    used_g = min(rem_g, max(0, int(round(rem_g * take / rem_sh))))
                    used_f = min(rem_f, max(0, int(round(rem_f * take / rem_sh))))
                    lt["剩餘股數"] = rem_sh - take
                    lt["剩餘價金"] = rem_g - used_g
                    lt["剩餘手續費"] = rem_f - used_f
                    lt["剩餘總成本"] = lt["剩餘價金"] + lt["剩餘手續費"]
                    take = 0
                    next_lots.append(lt)
            lots = next_lots
    return [lt for lt in lots if int(lt["剩餘股數"]) > 0]


def normalize_holding_record(item: dict) -> dict:
    code = strip_suffix(item.get("代號", ""))
    raw_tag = str(item.get("策略標籤", "")).strip()
    strat_tag = raw_tag if raw_tag in ("趨勢", "搶反彈0050") else "趨勢"
    entry_dt = _norm_date_str(item.get("進場日期", ""))
    first_dt = _norm_date_str(item.get("首次進場日期", "")) or entry_dt
    last_dt = _norm_date_str(item.get("最近加碼日期", "")) or first_dt
    track_dt = _norm_date_str(item.get("高點追蹤起算日", "")) or last_dt
    avg_px = float(item.get("買進均價", 0.0) or 0.0)
    sh = int(item.get("目前持有股數", 0) or 0)
    init_stp = float(item.get("初始停損價", 0.0) or 0.0)
    init_rps = float(item.get("初始風險距", 0.0) or 0.0)

    raw_lots = item.get("批次")
    norm_lots = []
    if isinstance(raw_lots, list):
        for lt in raw_lots:
            nl = normalize_lot_record(lt)
            if nl and nl["剩餘股數"] > 0:
                norm_lots.append(nl)

    rec = {
        "代號": code,
        "名稱": str(item.get("名稱", "")).strip() or resolve_stock_name(code),
        "進場日期": entry_dt,
        "首次進場日期": first_dt,
        "最近加碼日期": last_dt,
        "高點追蹤起算日": track_dt,
        "買進均價": avg_px,
        "目前持有股數": sh,
        "初始停損價": init_stp,
        "初始風險距": init_rps,
        "已減碼": bool(item.get("已減碼", False)),
        "策略標籤": strat_tag,
        "批次": norm_lots,
    }
    if norm_lots:
        recalc_holding_summary(rec)
    else:
        b_det = calc_buy_detail(avg_px, sh)
        rec["持倉總價金"] = int(_pick_valid_num(item, ("持倉總價金",), b_det["gross"]) or 0)
        rec["持倉總手續費"] = int(_pick_valid_num(item, ("持倉總手續費",), b_det["fee"]) or 0)
        rec["持倉總成本"] = rec["持倉總價金"] + rec["持倉總手續費"]
    return rec


def ensure_holding_lots_all(holdings: list, trade_history: list) -> list:
    """對缺少批次明細之舊版持倉，優先依交易帳本 FIFO 重建，無對應帳本時建立單一初始批次"""
    out = []
    for raw_h in holdings:
        h = normalize_holding_record(raw_h)
        if h["目前持有股數"] <= 0 or h["買進均價"] <= 0:
            continue
        if not h.get("批次"):
            replayed = _replay_fifo_lots_from_history(
                h["代號"], trade_history, fallback_stop=float(h.get("初始停損價", 0.0) or 0.0)
            )
            replayed_sh = sum(int(lt["剩餘股數"]) for lt in replayed)
            if replayed and replayed_sh == int(h["目前持有股數"]):
                h["批次"] = replayed
                h["高點追蹤起算日"] = _norm_date_str(
                    raw_h.get("高點追蹤起算日", "")
                ) or max(lt["進場日期"] for lt in replayed if lt.get("進場日期"))
            else:
                h["批次"] = [
                    make_buy_lot(
                        entry_date=h["進場日期"],
                        buy_price=h["買進均價"],
                        shares=h["目前持有股數"],
                        init_stop=float(h.get("初始停損價", 0.0) or 0.0),
                    )
                ]
            recalc_holding_summary(h)
        out.append(h)
    return out


def normalize_trade_record(item: dict) -> dict:
    """統一新舊交易帳本欄位結構，保留批次ID與攤銷明細，自動合併重複欄位並回算缺漏數值"""
    dt_str = _norm_date_str(item.get("交易日期", "")) or str(item.get("交易日期", "")).strip()
    side = str(item.get("類別", "")).strip()
    code = strip_suffix(item.get("代號", ""))
    name = str(item.get("名稱", "")).strip() or resolve_stock_name(code)
    shares = int(_pick_valid_num(item, ("股數",), 0) or 0)
    avg_price = round(
        float(_pick_valid_num(item, ("成交均價", "成交價"), 0.0) or 0.0), 2
    )

    gross_raw = _pick_valid_num(item, ("成交價金",), None)
    gross_amt = (
        int(round(gross_raw))
        if gross_raw is not None
        else int(round(avg_price * shares))
    )

    fee = int(round(_pick_valid_num(item, ("手續費",), 0) or 0))
    tax = int(round(_pick_valid_num(item, ("證交稅",), 0) or 0))

    cf_raw = _pick_valid_num(item, ("現金流淨額", "收付淨額"), None)
    if cf_raw is not None:
        cash_flow = int(round(cf_raw))
    elif side == "買進":
        cash_flow = -(gross_amt + fee)
    else:
        cash_flow = max(0, gross_amt - fee - tax)

    realized_pnl = int(round(_pick_valid_num(item, ("稅後已實現損益",), 0) or 0))

    cost_raw = _pick_valid_num(item, ("買進成本",), None)
    if cost_raw is not None:
        buy_cost = int(round(cost_raw))
    elif side == "買進":
        buy_cost = abs(cash_flow) if cash_flow != 0 else (gross_amt + fee)
    else:
        buy_cost = max(0, cash_flow - realized_pnl)

    roi_raw = _pick_valid_num(item, ("報酬率(%)",), None)
    if roi_raw is not None:
        roi_pct = round(float(roi_raw), 2)
    elif side == "賣出" and buy_cost > 0:
        roi_pct = round(realized_pnl / buy_cost * 100.0, 2)
    else:
        roi_pct = 0.0

    rec = {
        "交易日期": dt_str,
        "類別": side,
        "代號": code,
        "名稱": name,
        "成交均價": avg_price,
        "股數": shares,
        "成交價金": gross_amt,
        "手續費": fee,
        "證交稅": tax,
        "現金流淨額": cash_flow,
        "買進成本": buy_cost,
        "稅後已實現損益": realized_pnl,
        "報酬率(%)": roi_pct,
        "備註": str(item.get("備註", "")).strip(),
    }
    tr_id = str(item.get("交易ID", "")).strip()
    if tr_id:
        rec["交易ID"] = tr_id
    st_tag = str(item.get("策略標籤", "")).strip()
    if st_tag in ("趨勢", "搶反彈0050"):
        rec["策略標籤"] = st_tag
    stp_val = _pick_valid_num(item, ("初始停損價",), None)
    if stp_val is not None and float(stp_val) > 0:
        rec["初始停損價"] = round(float(stp_val), 4)
    consumed_raw = item.get("攤銷明細")
    if isinstance(consumed_raw, list) and consumed_raw:
        rec["攤銷明細"] = consumed_raw
    return rec


def _backup_data_file():
    """每次覆寫前自動保留最近 20 份時間戳備份"""
    if not os.path.exists(DATA_FILE):
        return
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        now_dt = datetime.datetime.now(TW_TZ)
        ts = now_dt.strftime("%Y%m%d_%H%M%S_") + f"{now_dt.microsecond // 1000:03d}"
        dst = os.path.join(BACKUP_DIR, f"portfolio_data_{ts}.json")
        shutil.copy2(DATA_FILE, dst)
        backups = sorted(
            glob.glob(os.path.join(BACKUP_DIR, "portfolio_data_*.json"))
        )
        for old_f in backups[:-20]:
            try:
                os.remove(old_f)
            except Exception:
                pass
    except Exception:
        pass


def _raw_content_hash(data: dict) -> str:
    """對存檔檔案內容（排除 updated_at 時間戳）計算穩定雜湊，用於跨分頁／跨程式樂觀鎖衝突偵測"""
    core = {
        "base_cash": data.get("base_cash"),
        "holdings": data.get("holdings", []),
        "trade_history": data.get("trade_history", []),
    }
    raw = json.dumps(core, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _parse_portfolio_dict(data: dict):
    """統一解析本地與 GitHub 的 portfolio_data JSON 物件"""
    if not isinstance(data, dict):
        raise ValueError("JSON 頂層結構必須為物件 (dict)")
    raw_cash = data.get("base_cash")
    default_cash = int(float(raw_cash)) if raw_cash is not None else 306564
    raw_holdings = data.get("holdings")
    if raw_holdings is None:
        raw_holdings = []
    if not isinstance(raw_holdings, list):
        raise ValueError("holdings 欄位格式異常（非陣列）")
    raw_hist = data.get("trade_history")
    if raw_hist is None:
        raw_hist = []
    if not isinstance(raw_hist, list):
        raise ValueError("trade_history 欄位格式異常（非陣列）")

    trade_history = [
        normalize_trade_record(tr) for tr in raw_hist if isinstance(tr, dict)
    ]
    holdings = []
    for item in raw_holdings:
        if not isinstance(item, dict):
            continue
        norm = normalize_holding_record(item)
        if norm["代號"] and norm["買進均價"] > 0 and norm["目前持有股數"] > 0:
            holdings.append(norm)
    holdings = ensure_holding_lots_all(holdings, trade_history)
    updated_at = str(data.get("updated_at", "")).strip()
    raw_hash = _raw_content_hash(data)
    return default_cash, holdings, trade_history, updated_at, raw_hash


def _read_json_file(path: str):
    with open(path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    return _parse_portfolio_dict(data)


def _gh_get_config():
    """讀取 Streamlit Secrets 中的 GitHub 雲端存檔設定；未設定時回傳 None"""
    try:
        token = str(st.secrets.get("GITHUB_TOKEN", "") or "").strip()
        repo = str(st.secrets.get("GITHUB_REPO", "") or "").strip()
        branch = str(st.secrets.get("GITHUB_BRANCH", "portfolio-data") or "portfolio-data").strip()
    except Exception:
        return None
    if not token or not repo:
        return None
    repo = re.sub(r"^https?://github\.com/", "", repo).strip("/").removesuffix(".git")
    return {"token": token, "repo": repo, "branch": branch or "portfolio-data"}


def _gh_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _gh_read_file(cfg: dict):
    """讀取 GitHub 存檔檔案，回傳 (parsed_tuple_or_None, sha_str)"""
    import base64

    url = (
        f"https://api.github.com/repos/{cfg['repo']}/contents/"
        f"portfolio_data.json?ref={cfg['branch']}"
    )
    resp = requests.get(url, headers=_gh_headers(cfg["token"]), timeout=10)
    if resp.status_code == 404:
        return None, ""
    if resp.status_code != 200:
        raise RuntimeError(f"GitHub 讀取失敗 HTTP {resp.status_code}: {resp.text[:200]}")
    body = resp.json()
    sha = str(body.get("sha", ""))
    content_b64 = body.get("content", "")
    if not content_b64 and sha and int(body.get("size", 0) or 0) > 0:
        r_blob = requests.get(
            f"https://api.github.com/repos/{cfg['repo']}/git/blobs/{sha}",
            headers=_gh_headers(cfg["token"]),
            timeout=10,
        )
        if r_blob.status_code != 200:
            raise RuntimeError(f"GitHub Blob 讀取失敗 HTTP {r_blob.status_code}")
        content_b64 = r_blob.json().get("content", "")
    raw_bytes = base64.b64decode(content_b64)
    data = json.loads(raw_bytes.decode("utf-8-sig"))
    return _parse_portfolio_dict(data), sha


def _gh_ensure_branch(cfg: dict):
    hdrs = _gh_headers(cfg["token"])
    ref_url = f"https://api.github.com/repos/{cfg['repo']}/git/ref/heads/{cfg['branch']}"
    r_chk = requests.get(ref_url, headers=hdrs, timeout=10)
    if r_chk.status_code == 200:
        return
    if r_chk.status_code != 404:
        raise RuntimeError(f"GitHub 分支檢查失敗 HTTP {r_chk.status_code}: {r_chk.text[:200]}")
    r_repo = requests.get(f"https://api.github.com/repos/{cfg['repo']}", headers=hdrs, timeout=10)
    if r_repo.status_code != 200:
        raise RuntimeError(f"GitHub 倉庫讀取失敗 HTTP {r_repo.status_code}: {r_repo.text[:200]}")
    default_branch = r_repo.json().get("default_branch", "main")
    r_base = requests.get(
        f"https://api.github.com/repos/{cfg['repo']}/git/ref/heads/{default_branch}",
        headers=hdrs,
        timeout=10,
    )
    if r_base.status_code != 200:
        raise RuntimeError(f"GitHub 預設分支讀取失敗 HTTP {r_base.status_code}: {r_base.text[:200]}")
    base_sha = r_base.json()["object"]["sha"]
    r_new = requests.post(
        f"https://api.github.com/repos/{cfg['repo']}/git/refs",
        headers=hdrs,
        json={"ref": f"refs/heads/{cfg['branch']}", "sha": base_sha},
        timeout=10,
    )
    if r_new.status_code not in (200, 201, 422):
        raise RuntimeError(f"GitHub 建立存檔分支失敗 HTTP {r_new.status_code}: {r_new.text[:200]}")


class _PersistConflictError(RuntimeError):
    """樂觀鎖衝突：遠端或本地存檔已遭其他視窗／裝置修改"""


def _gh_write_file(
    cfg: dict,
    payload: dict,
    expected_sha: str | None,
    remote_existed: bool = False,
) -> str:
    """樂觀鎖寫入 GitHub：若遠端 SHA 與載入時不一致或遭刪除，立即拒絕覆寫並拋出衝突例外"""
    import base64

    _gh_ensure_branch(cfg)
    hdrs = _gh_headers(cfg["token"])
    base_url = f"https://api.github.com/repos/{cfg['repo']}/contents/portfolio_data.json"
    content_b64 = base64.b64encode(
        json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    ).decode("ascii")
    msg = f"Update portfolio_data {payload.get('updated_at', '')}"

    r_get = requests.get(
        f"{base_url}?ref={cfg['branch']}",
        headers=hdrs,
        timeout=10,
    )
    if r_get.status_code == 200:
        remote_sha = str(r_get.json().get("sha", ""))
        if expected_sha is not None and remote_sha != expected_sha:
            raise _PersistConflictError(
                "GitHub 雲端存檔已被其他視窗或裝置更新（版本 SHA 不符），已拒絕覆寫以防止資料遺失！請先點擊「重新載入最新存檔」。"
            )
    elif r_get.status_code == 404:
        remote_sha = ""
        if remote_existed:
            raise _PersistConflictError(
                "GitHub 雲端存檔已被外部刪除或移動，已拒絕自動重建覆寫！請先檢查存檔分支或重新載入。"
            )
    else:
        raise RuntimeError(f"GitHub 取得檔案版本失敗 HTTP {r_get.status_code}: {r_get.text[:200]}")

    body = {
        "message": msg,
        "content": content_b64,
        "branch": cfg["branch"],
    }
    if remote_sha:
        body["sha"] = remote_sha

    r_put = requests.put(base_url, headers=hdrs, json=body, timeout=12)
    if r_put.status_code in (200, 201):
        return str(r_put.json().get("content", {}).get("sha", ""))
    if r_put.status_code == 409:
        raise _PersistConflictError(
            "GitHub 雲端寫入發生並行衝突（HTTP 409），另一視窗剛更新存檔，已拒絕覆寫！請重新載入最新存檔後再操作。"
        )
    raise RuntimeError(f"GitHub 寫入失敗 HTTP {r_put.status_code}: {r_put.text[:200]}")


def _state_signature(base_cash: int, holdings: list, trade_history: list) -> str:
    body = {
        "base_cash": int(base_cash),
        "holdings": [normalize_holding_record(h) for h in holdings],
        "trade_history": [normalize_trade_record(tr) for tr in trade_history],
    }
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _atomic_write_local(payload: dict):
    """原子寫入本地 portfolio_data.json（含唯一暫存檔與 fsync）"""
    tmp_path = f"{DATA_FILE}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, DATA_FILE)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
        raise


def load_saved_state():
    """優先自 GitHub 獨立存檔分支讀取；並偵測本地與雲端是否出現未同步差異"""
    st.session_state["_data_conflict"] = False
    st.session_state["_data_conflict_msg"] = ""
    st.session_state["_data_local_diverged"] = False

    gh_cfg = _gh_get_config()
    if gh_cfg:
        try:
            res, sha = _gh_read_file(gh_cfg)
        except Exception as exc:
            st.session_state["_data_load_ok"] = False
            st.session_state["_data_load_err"] = f"{type(exc).__name__}: {exc}"
            st.session_state["_data_path_notice"] = ""
            st.session_state["_gh_remote_exists"] = False
            st.session_state["_gh_file_sha"] = ""
            return 306564, [], []

        if res is not None:
            gh_cash, gh_holdings, gh_hist, gh_updated, gh_raw_hash = res
            st.session_state["_gh_file_sha"] = sha
            st.session_state["_gh_remote_exists"] = True
            st.session_state["_gh_last_saved_sig"] = _state_signature(gh_cash, gh_holdings, gh_hist)
            st.session_state["_loaded_updated_at"] = gh_updated
            st.session_state["_disk_state_hash"] = gh_raw_hash
            st.session_state["_data_load_ok"] = True
            st.session_state["_data_load_err"] = ""

            notice = ""
            if os.path.exists(DATA_FILE):
                try:
                    l_cash, l_hold, l_hist, l_updated, _l_hash = _read_json_file(DATA_FILE)
                    l_sig = _state_signature(l_cash, l_hold, l_hist)
                    if l_sig != st.session_state["_gh_last_saved_sig"]:
                        st.session_state["_data_local_diverged"] = True
                        notice = (
                            f"ℹ️ 偵測到 GitHub 雲端存檔（更新於 `{gh_updated or '未知'}`｜"
                            f"{len(gh_hist)} 筆交易）與本地 `portfolio_data.json`（更新於 `{l_updated or '未知'}`｜"
                            f"{len(l_hist)} 筆交易）內容不同；目前已以 **GitHub 雲端為準**，下次儲存成功後將同步更新本地快取。"
                        )
                except Exception:
                    pass
            st.session_state["_data_path_notice"] = notice
            return gh_cash, gh_holdings, gh_hist

        # GitHub 已設定但存檔分支尚未建立檔案（HTTP 404）
        st.session_state["_gh_file_sha"] = ""
        st.session_state["_gh_remote_exists"] = False

    cwd_data = os.path.abspath("portfolio_data.json")
    abs_data = os.path.abspath(DATA_FILE)
    if not os.path.exists(DATA_FILE):
        if cwd_data != abs_data and os.path.exists(cwd_data):
            st.session_state["_data_load_ok"] = False
            st.session_state["_data_load_err"] = (
                f"程式目錄 {abs_data} 找不到存檔，但執行目錄另有 {cwd_data}"
            )
            st.session_state["_data_path_notice"] = (
                f"⚠️ 偵測到執行目錄另有存檔：`{cwd_data}`。請先確認並將正確的 "
                f"`portfolio_data.json` 搬移到程式同目錄：`{abs_data}` 後再重新整理。"
            )
            return 306564, [], []
        st.session_state["_data_load_ok"] = True
        st.session_state["_data_load_err"] = ""
        st.session_state["_data_path_notice"] = ""
        st.session_state["_gh_last_saved_sig"] = ""
        st.session_state["_local_file_existed"] = False
        st.session_state["_disk_state_hash"] = ""
        st.session_state["_loaded_updated_at"] = ""
        return 306564, [], []

    try:
        cash, holdings, hist, updated_at, raw_hash = _read_json_file(DATA_FILE)
        st.session_state["_gh_last_saved_sig"] = "" if gh_cfg else _state_signature(cash, holdings, hist)
        st.session_state["_local_file_existed"] = True
        st.session_state["_disk_state_hash"] = raw_hash
        st.session_state["_loaded_updated_at"] = updated_at
        st.session_state["_data_load_ok"] = True
        st.session_state["_data_load_err"] = ""
        if gh_cfg:
            st.session_state["_data_path_notice"] = (
                "ℹ️ GitHub 雲端尚無 `portfolio_data.json`，已先載入本地存檔；下次儲存將建立雲端初始檔。"
            )
        else:
            st.session_state["_data_path_notice"] = (
                f"ℹ️ 偵測到執行目錄另有第二份存檔 `{cwd_data}`，目前鎖定讀取程式同目錄的 `{abs_data}`。"
                if (cwd_data != abs_data and os.path.exists(cwd_data))
                else ""
            )
        return cash, holdings, hist
    except Exception as exc:
        st.session_state["_data_load_ok"] = False
        st.session_state["_data_load_err"] = f"{type(exc).__name__}: {exc}"
        st.session_state["_data_path_notice"] = ""
        return 306564, [], []


def persist_state(
    base_cash: int,
    holdings: list,
    trade_history: list,
    allow_clear: bool = False,
) -> bool:
    """原子持久化存檔（回傳 True 表示權威儲存端寫入成功；False 表示攔截／衝突／失敗）"""
    if not st.session_state.get("_data_load_ok", True):
        _load_err = st.session_state.get("_data_load_err", "")
        st.error(
            f"⛔ 偵測到先前讀取 portfolio_data.json 失敗或路徑異常（{_load_err}），"
            "已阻止自動存檔以避免清空歷史紀錄。"
        )
        return False

    if st.session_state.get("_data_conflict", False):
        st.error(
            "⛔ 存檔目前處於「衝突保護鎖定」狀態，請先點擊上方或側邊欄的「🔄 重新載入最新存檔」後再進行修改。"
        )
        return False

    clean_holdings = ensure_holding_lots_all(holdings, trade_history)
    clean_history = [normalize_trade_record(tr) for tr in trade_history]
    sig = _state_signature(base_cash, clean_holdings, clean_history)
    updated_at_str = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S")

    payload = {
        "base_cash": int(base_cash),
        "holdings": clean_holdings,
        "trade_history": clean_history,
        "updated_at": updated_at_str,
    }
    new_raw_hash = _raw_content_hash(payload)
    gh_cfg = _gh_get_config()

    # 若有啟用 GitHub 雲端：GitHub 為唯一權威來源，先完成雲端核對與樂觀鎖寫入，再更新本地快取（避免本地／雲端分歧）
    if gh_cfg:
        if (
            sig == st.session_state.get("_gh_last_saved_sig", "")
            and st.session_state.get("_gh_remote_exists", False)
        ):
            return True

        expected_sha = st.session_state.get("_gh_file_sha", "")
        remote_existed = bool(st.session_state.get("_gh_remote_exists", False))

        if not allow_clear and not clean_history:
            try:
                _old_res, _cur_sha = _gh_read_file(gh_cfg)
                if _old_res is not None and len(_old_res[2]) > 0:
                    st.error("⛔ 已攔截寫入空交易紀錄至 GitHub（雲端仍有歷史紀錄）。")
                    return False
            except Exception as exc:
                st.error(f"⛔ 無法核對 GitHub 舊存檔，已中止覆寫：{type(exc).__name__}: {exc}")
                return False

        try:
            new_sha = _gh_write_file(
                gh_cfg,
                payload,
                expected_sha=expected_sha if remote_existed else "",
                remote_existed=remote_existed,
            )
        except _PersistConflictError as c_exc:
            st.session_state["_data_conflict"] = True
            st.session_state["_data_conflict_msg"] = str(c_exc)
            st.error(f"⛔ {c_exc}")
            return False
        except Exception as exc:
            st.error(f"⛔ GitHub 雲端存檔失敗（本地檔案未異動，保持一致）：{type(exc).__name__}: {exc}")
            return False

        st.session_state["_gh_file_sha"] = new_sha
        st.session_state["_gh_remote_exists"] = True
        st.session_state["_gh_last_saved_sig"] = sig
        st.session_state["_loaded_updated_at"] = updated_at_str
        st.session_state["_disk_state_hash"] = new_raw_hash
        st.session_state["_data_local_diverged"] = False

        # 雲端成功後同步更新本地快取副本（在唯讀雲端容器下僅發出警告，不推翻已成功的雲端提交）
        with _LOCAL_PERSIST_LOCK:
            try:
                _backup_data_file()
                _atomic_write_local(payload)
                st.session_state["_local_file_existed"] = True
            except Exception as exc:
                st.warning(f"⚠️ 雲端已儲存成功，但本地快取更新失敗：{type(exc).__name__}: {exc}")
        st.toast("☁️ 已同步至 GitHub 雲端存檔", icon="✅")
        return True

    # 純本地模式：以 _LOCAL_PERSIST_LOCK 保護「讀取核對 → 樂觀鎖比對 → 備份 → 原子寫入」
    if (
        sig == st.session_state.get("_gh_last_saved_sig", "")
        and os.path.exists(DATA_FILE)
        and st.session_state.get("_local_file_existed", False)
    ):
        return True

    with _LOCAL_PERSIST_LOCK:
        existed_before = bool(st.session_state.get("_local_file_existed", False))
        expected_hash = str(st.session_state.get("_disk_state_hash", ""))
        if os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "r", encoding="utf-8-sig") as f:
                    old_data = json.load(f)
                if not isinstance(old_data, dict):
                    st.error("⛔ 原 portfolio_data.json 格式異常，已中止覆寫。")
                    return False
                disk_hash = _raw_content_hash(old_data)
            except Exception as exc:
                st.error(f"⛔ 無法讀取原 portfolio_data.json 進行核對，已中止覆寫：{type(exc).__name__}: {exc}")
                return False

            if existed_before and expected_hash and disk_hash != expected_hash:
                msg = (
                    "本地 portfolio_data.json 已被其他視窗或外部程式修改，已拒絕覆寫以防止資料遺失！"
                    "請先點擊「🔄 重新載入最新存檔」。"
                )
                st.session_state["_data_conflict"] = True
                st.session_state["_data_conflict_msg"] = msg
                st.error(f"⛔ {msg}")
                return False
            if (not existed_before) and (
                (isinstance(old_data.get("trade_history"), list) and len(old_data["trade_history"]) > 0)
                or (isinstance(old_data.get("holdings"), list) and len(old_data["holdings"]) > 0)
            ):
                msg = (
                    "偵測到外部已建立含有資料的 portfolio_data.json，已拒絕直接覆蓋！"
                    "請先點擊「🔄 重新載入最新存檔」。"
                )
                st.session_state["_data_conflict"] = True
                st.session_state["_data_conflict_msg"] = msg
                st.error(f"⛔ {msg}")
                return False

            if not allow_clear and not clean_history:
                old_hist = old_data.get("trade_history")
                if isinstance(old_hist, list) and len(old_hist) > 0:
                    st.error(
                        "⛔ 已攔截寫入空交易紀錄的動作（原檔仍有歷史紀錄），請先檢查程式碼或 backups/ 備份。"
                    )
                    return False
            if not allow_clear and not clean_holdings and not clean_history:
                old_hold = old_data.get("holdings")
                if isinstance(old_hold, list) and len(old_hold) > 0:
                    st.error(
                        "⛔ 已攔截清空全部庫存與紀錄的動作，請使用「一鍵清空全部」確認流程。"
                    )
                    return False
        elif existed_before:
            msg = "原本地 portfolio_data.json 已被外部移除或更名，已拒絕覆寫重建！請確認檔案路徑或重新載入。"
            st.session_state["_data_conflict"] = True
            st.session_state["_data_conflict_msg"] = msg
            st.error(f"⛔ {msg}")
            return False

        _backup_data_file()
        try:
            _atomic_write_local(payload)
        except Exception as exc:
            st.error(f"⛔ 寫入本地 portfolio_data.json 失敗：{type(exc).__name__}: {exc}")
            return False

        st.session_state["_local_file_existed"] = True
        st.session_state["_disk_state_hash"] = new_raw_hash
        st.session_state["_gh_last_saved_sig"] = sig
        st.session_state["_loaded_updated_at"] = updated_at_str
        return True


def _flash(level: str, msg: str):
    st.session_state["_pending_flash"] = (level, msg)


def _render_pending_flash():
    fl = st.session_state.pop("_pending_flash", None)
    if not fl:
        return
    lvl, msg = fl
    if lvl == "success":
        st.success(msg)
    elif lvl == "warning":
        st.warning(msg)
    elif lvl == "error":
        st.error(msg)
    else:
        st.info(msg)


def _reload_saved_state_callback():
    cash, holdings, hist = load_saved_state()
    st.session_state["saved_base_cash"] = cash
    st.session_state["saved_holdings"] = holdings
    st.session_state["trade_history"] = hist
    st.session_state["base_cash_widget"] = int(cash)
    st.session_state["_auto_backfill_failed_sig"] = ""
    if st.session_state.get("_data_load_ok", True):
        _flash("success", "🔄 已重新載入最新存檔。")


def _sync_base_cash_from_widget():
    old_val = int(st.session_state.get("saved_base_cash", 0))
    val = int(st.session_state["base_cash_widget"])
    if val == old_val:
        return
    if persist_state(
        val,
        st.session_state["saved_holdings"],
        st.session_state["trade_history"],
    ):
        st.session_state["saved_base_cash"] = val
        st.toast(f"💰 已更新固定原始本金：{val:,} 元", icon="✅")
    else:
        st.session_state["base_cash_widget"] = old_val


if "saved_base_cash" not in st.session_state:
    _init_cash, _init_holdings, _init_hist = load_saved_state()
    st.session_state["saved_base_cash"] = _init_cash
    st.session_state["saved_holdings"] = _init_holdings
    st.session_state["trade_history"] = _init_hist

if "base_cash_widget" not in st.session_state:
    st.session_state["base_cash_widget"] = int(st.session_state["saved_base_cash"])
if "_buy_form_seq" not in st.session_state:
    st.session_state["_buy_form_seq"] = 0
if "_data_conflict" not in st.session_state:
    st.session_state["_data_conflict"] = False


### ==========================================================
### 5. 純證交所／櫃買雙軌即時引擎：磁碟快取 (4hr) ＋ 快慢軌 MIS 排程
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
    """同時支援斜線民國年 (115/12/14)、7碼民國年 (1151214) 與 8碼西元年 (20261214)"""
    try:
        s = str(roc_str).strip()
        parts = s.split("/")
        if len(parts) == 3:
            y = int(parts[0]) + 1911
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


def _fetch_one_tpex_index_month(m_tag: str) -> list:
    """抓取櫃買中心官網單月櫃買指數（TPEx Index）每日開高低收歷史"""
    rows = []
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.tpex.org.tw/",
    }
    date_slash = f"{m_tag[:4]}/{m_tag[4:6]}/01"
    url = (
        "https://www.tpex.org.tw/www/zh-tw/afterTrading/"
        f"tradingIndex?date={date_slash}&response=json"
    )
    try:
        resp = get_twse_session().get(url, headers=headers, timeout=6)
        if resp.status_code != 200:
            return rows
        payload = resp.json()
        for tbl in payload.get("tables", []):
            fields = [str(x).strip() for x in tbl.get("fields", [])]
            idx_d = next((i for i, f in enumerate(fields) if "日期" in f), 0)
            idx_cl = next(
                (i for i, f in enumerate(fields) if "收盤" in f and "%" not in f and "幅" not in f),
                -1,
            )
            if idx_cl < 0:
                idx_cl = next(
                    (
                        i for i, f in enumerate(fields)
                        if "指數" in f and not any(bad in f for bad in ("漲跌", "%", "幅", "量", "值"))
                    ),
                    -1,
                )
            idx_o = next((i for i, f in enumerate(fields) if "開盤" in f), -1)
            idx_h = next((i for i, f in enumerate(fields) if "最高" in f), -1)
            idx_l = next((i for i, f in enumerate(fields) if "最低" in f), -1)
            if idx_cl < 0:
                continue
            for item in tbl.get("data", []):
                if len(item) <= idx_cl:
                    continue
                dt = _parse_roc_date(item[idx_d])
                c = _parse_num(item[idx_cl])
                if not dt or not c:
                    continue
                o = (_parse_num(item[idx_o]) if idx_o >= 0 and len(item) > idx_o else None) or c
                h = (_parse_num(item[idx_h]) if idx_h >= 0 and len(item) > idx_h else None) or max(o, c)
                l = (_parse_num(item[idx_l]) if idx_l >= 0 and len(item) > idx_l else None) or min(o, c)
                rows.append(
                    {
                        "Date": dt,
                        "Open": o,
                        "High": max(h, o, c),
                        "Low": min(l, o, c),
                        "Close": c,
                        "Volume": 0.0,
                    }
                )
    except Exception:
        pass
    return rows


def _fetch_taifex_txf_history(start_dt_str: str, end_dt_str: str) -> pd.DataFrame:
    """抓取期交所官網臺指期近月（TX 一般交易時段主力合約）每日歷史 OHLC"""
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.taifex.com.tw/cht/3/futDailyMarketReport",
    }
    url = "https://www.taifex.com.tw/cht/3/futDataDown"
    payload = {
        "down_type": "1",
        "commodity_id": "TX",
        "commodity_id2": "",
        "queryStartDate": start_dt_str.replace("-", "/"),
        "queryEndDate": end_dt_str.replace("-", "/"),
    }
    try:
        resp = get_twse_session().post(url, data=payload, headers=headers, timeout=8)
        if resp.status_code != 200 or not resp.content:
            return pd.DataFrame()
        text = None
        for enc in ("cp950", "big5", "utf-8-sig", "utf-8"):
            try:
                text = resp.content.decode(enc)
                break
            except Exception:
                continue
        if not text:
            return pd.DataFrame()

        import csv
        import io

        reader = csv.reader(io.StringIO(text))
        header = next(reader, None)
        if not header:
            return pd.DataFrame()
        header = [h.strip() for h in header]
        idx_dt = next((i for i, h in enumerate(header) if "交易日期" in h), 0)
        idx_cid = next((i for i, h in enumerate(header) if "契約" in h), 1)
        idx_exp = next((i for i, h in enumerate(header) if "到期月份" in h), 2)
        idx_o = next((i for i, h in enumerate(header) if "開盤價" in h), 3)
        idx_h = next((i for i, h in enumerate(header) if "最高價" in h), 4)
        idx_l = next((i for i, h in enumerate(header) if "最低價" in h), 5)
        idx_c = next((i for i, h in enumerate(header) if "收盤價" in h), 6)
        idx_v = next((i for i, h in enumerate(header) if "成交量" in h), 9)
        idx_sess = next((i for i, h in enumerate(header) if "交易時段" in h), -1)

        day_best = {}
        for row in reader:
            if len(row) <= idx_c:
                continue
            cid = row[idx_cid].strip()
            if cid != "TX":
                continue
            exp_s = row[idx_exp].strip()
            if "/" in exp_s:
                continue
            if idx_sess >= 0 and len(row) > idx_sess:
                sess_s = row[idx_sess].strip()
                if sess_s and "一般" not in sess_s:
                    continue
            dt = _parse_roc_date(row[idx_dt])
            c = _parse_num(row[idx_c])
            if not dt or not c:
                continue
            o = _parse_num(row[idx_o]) or c
            h = _parse_num(row[idx_h]) or max(o, c)
            l = _parse_num(row[idx_l]) or min(o, c)
            vol = (_parse_num(row[idx_v]) if len(row) > idx_v else None) or 0.0

            prev_rec = day_best.get(dt)
            if prev_rec is None or vol > prev_rec["Volume"]:
                day_best[dt] = {
                    "Date": dt,
                    "Open": o,
                    "High": max(h, o, c),
                    "Low": min(l, o, c),
                    "Close": c,
                    "Volume": vol,
                }
        if not day_best:
            return pd.DataFrame()
        df_txf = pd.DataFrame(list(day_best.values())).set_index("Date")
        return df_txf[~df_txf.index.duplicated(keep="last")].sort_index()
    except Exception:
        return pd.DataFrame()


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
        resp = get_twse_session().get(url, headers=headers, timeout=5)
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
                rows.append(
                    {
                        "Date": dt,
                        "Open": o,
                        "High": h,
                        "Low": l,
                        "Close": c,
                        "Volume": vol,
                    }
                )
    except Exception:
        pass
    return rows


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
    expected_date=None,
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
    if expected_date is not None:
        exp_ts = pd.to_datetime(expected_date)
        if live_dt < exp_ts:
            is_stale = True
    elif prev_trade_date is not None and live_dt < prev_trade_date:
        is_stale = True

    return df, ex_div_gap, is_stale


def compute_initial_stop_for_holding(
    code: str,
    buy_price: float,
    entry_date_str: str,
    held_stock_dfs: dict,
    etf_df: pd.DataFrame,
    stock_hist_dict: dict = None,
    live_map: dict = None,
    prev_trade_date=None,
    strategy_tag: str = "趨勢",
) -> tuple:
    """依進場日（嚴格截斷 <= 進場日，避免未來資料洩漏）與策略標籤計算初始停損價"""
    today_s = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d")
    dt_use = _norm_date_str(entry_date_str) if entry_date_str else today_s
    c = strip_suffix(code)
    fallback_stp = round_tw_tick(buy_price * 0.95, mode="floor")

    try:
        dt_ts = pd.to_datetime(dt_use)
    except Exception:
        dt_ts = None

    if c == "0050" and etf_df is not None and not etf_df.empty:
        sub_e = etf_df.loc[:dt_ts] if dt_ts is not None else etf_df
        if sub_e.empty:
            # 進場日早於目前載入歷史區間時，禁止偷看未來日線，改採保守 5% 備援停損
            return dt_use, fallback_stp
        if strategy_tag == "搶反彈0050":
            low_15 = float(sub_e.tail(15)["Low"].min())
            if math.isfinite(low_15) and low_15 > 0:
                stp = round_tw_tick(low_15, mode="floor")
                if 0 < stp < buy_price:
                    return dt_use, stp
            return dt_use, fallback_stp
        # 趨勢標籤：與一般波段股一致，取進場日當下 max(5日低點, 20MA)
        if "MA20" not in sub_e.columns:
            sub_e = add_indicators(sub_e)
        low_5d_raw = float(sub_e.tail(5)["Low"].min())
        ma20_raw = float(sub_e.iloc[-1]["MA20"]) if "MA20" in sub_e.columns else float("nan")
        low_5d = low_5d_raw if (math.isfinite(low_5d_raw) and low_5d_raw > 0) else buy_price * 0.95
        ma20_v = ma20_raw if (math.isfinite(ma20_raw) and ma20_raw > 0) else 0.0
        raw_stp = max(low_5d, ma20_v)
        if raw_stp >= buy_price:
            raw_stp = min(low_5d, buy_price * 0.96)
        stp = round_tw_tick(raw_stp, mode="floor")
        return dt_use, (stp if 0 < stp < buy_price else fallback_stp)

    matched_t = CODE_TO_TICKER.get(c)
    sdf = None
    if matched_t and held_stock_dfs and matched_t in held_stock_dfs and not held_stock_dfs[matched_t].empty:
        sdf = held_stock_dfs[matched_t]
    elif held_stock_dfs:
        fb_t = next((t for t in held_stock_dfs if strip_suffix(t) == c), None)
        if fb_t and not held_stock_dfs[fb_t].empty:
            sdf = held_stock_dfs[fb_t]

    # 新買進標的尚未在 held_stock_dfs 時，直接從 stock_hist_dict + live_map 即時合併計算
    if sdf is None and stock_hist_dict:
        hist_key = matched_t if (matched_t and matched_t in stock_hist_dict) else next(
            (t for t in stock_hist_dict if strip_suffix(t) == c),
            None,
        )
        if hist_key and not stock_hist_dict[hist_key].empty:
            raw_df = stock_hist_dict[hist_key]
            if live_map and c in live_map:
                merged_df, _, _ = merge_live_bar(raw_df, live_map[c], prev_trade_date)
            else:
                merged_df = raw_df
            sdf = add_indicators(merged_df)

    if sdf is not None and not sdf.empty:
        sub = sdf.loc[:dt_ts] if dt_ts is not None else sdf
        if sub.empty:
            # 進場日早於歷史區間時，禁止拿未來 K 棒回推停損
            return dt_use, fallback_stp
        if "MA20" not in sub.columns:
            sub = add_indicators(sub)
        low_5d_raw = float(sub.tail(5)["Low"].min())
        ma20_raw = float(sub.iloc[-1]["MA20"]) if "MA20" in sub.columns else float("nan")
        low_5d = low_5d_raw if (math.isfinite(low_5d_raw) and low_5d_raw > 0) else buy_price * 0.95
        ma20_v = ma20_raw if (math.isfinite(ma20_raw) and ma20_raw > 0) else 0.0
        raw_stp = max(low_5d, ma20_v)
        if raw_stp >= buy_price:
            raw_stp = min(low_5d, buy_price * 0.96)
        stp = round_tw_tick(raw_stp, mode="floor")
        return dt_use, (stp if 0 < stp < buy_price else fallback_stp)

    return dt_use, fallback_stp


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
    for f in glob.glob(os.path.join(BASE_DIR, ".hist_base_cache_*.pkl")):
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
    """櫃買中心官方每日櫃買指數（TPEx Index）收盤與漲跌點數備援"""
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.tpex.org.tw/",
    }
    sess = get_twse_session()
    tw_now = datetime.datetime.now(TW_TZ)

    # 端點 1：櫃買中心交易指數月報表（含開高低收與漲跌）
    try:
        date_slash = f"{tw_now.year:04d}/{tw_now.month:02d}/01"
        r1 = sess.get(
            f"https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingIndex?date={date_slash}&response=json",
            headers=headers,
            timeout=6,
        )
        if r1.status_code == 200:
            p1 = r1.json()
            for tbl in p1.get("tables", []):
                fields = [str(x).strip() for x in tbl.get("fields", [])]
                idx_d = next((i for i, f in enumerate(fields) if "日期" in f), 0)
                idx_cl = next(
                    (i for i, f in enumerate(fields) if "收盤" in f and "%" not in f and "幅" not in f),
                    -1,
                )
                if idx_cl < 0:
                    idx_cl = next(
                        (
                            i for i, f in enumerate(fields)
                            if "指數" in f and not any(bad in f for bad in ("漲跌", "%", "幅", "量", "值"))
                        ),
                        -1,
                    )
                idx_chg = next(
                    (i for i, f in enumerate(fields) if "漲跌" in f and "%" not in f and "幅" not in f),
                    -1,
                )
                idx_o = next((i for i, f in enumerate(fields) if "開盤" in f), -1)
                idx_h = next((i for i, f in enumerate(fields) if "最高" in f), -1)
                idx_l = next((i for i, f in enumerate(fields) if "最低" in f), -1)
                rows = tbl.get("data", []) if idx_cl >= 0 else []
                valid_rows = []
                for row in rows:
                    if len(row) <= idx_cl:
                        continue
                    dt = _parse_roc_date(row[idx_d])
                    c_px = _parse_num(row[idx_cl])
                    if dt and c_px:
                        valid_rows.append((dt, row, c_px))
                if valid_rows:
                    valid_rows.sort(key=lambda x: x[0])
                    dt_last, row_last, c_px = valid_rows[-1]
                    chg_v = (
                        _parse_signed_change(row_last[idx_chg])
                        if idx_chg >= 0 and len(row_last) > idx_chg
                        else None
                    )
                    if chg_v is not None:
                        prev_y = round(c_px - chg_v, 4)
                        has_ref = True
                    elif len(valid_rows) >= 2:
                        prev_y = valid_rows[-2][2]
                        has_ref = True
                    else:
                        prev_y = c_px
                        has_ref = False
                    o_px = (_parse_num(row_last[idx_o]) if idx_o >= 0 and len(row_last) > idx_o else None) or c_px
                    h_px = (_parse_num(row_last[idx_h]) if idx_h >= 0 and len(row_last) > idx_h else None) or max(o_px, c_px)
                    l_px = (_parse_num(row_last[idx_l]) if idx_l >= 0 and len(row_last) > idx_l else None) or min(o_px, c_px)
                    return {
                        "name": "櫃買指數",
                        "date": dt_last.strftime("%Y-%m-%d"),
                        "time": "13:30:00",
                        "Open": o_px,
                        "High": max(h_px, c_px, o_px),
                        "Low": min(l_px, c_px, o_px),
                        "Close": c_px,
                        "Prev_Close": prev_y,
                        "has_ref": has_ref,
                        "Volume": 0.0,
                    }
    except Exception:
        pass

    # 端點 2：櫃買中心 OpenAPI 櫃買指數每日收盤
    try:
        r2 = sess.get(
            "https://www.tpex.org.tw/openapi/v1/tpex_index",
            headers=headers,
            timeout=6,
        )
        if r2.status_code == 200:
            arr = r2.json()
            if isinstance(arr, list) and arr:
                last_it = arr[-1]
                dt = _parse_roc_date(last_it.get("Date", ""))
                c_px = _parse_num(last_it.get("Close") or last_it.get("Index"))
                chg_v = _parse_signed_change(last_it.get("Change"))
                if dt and c_px:
                    o_px = _parse_num(last_it.get("Open")) or c_px
                    h_px = _parse_num(last_it.get("High")) or max(o_px, c_px)
                    l_px = _parse_num(last_it.get("Low")) or min(o_px, c_px)
                    prev_y = round(c_px - chg_v, 4) if chg_v is not None else c_px
                    return {
                        "name": "櫃買指數",
                        "date": dt.strftime("%Y-%m-%d"),
                        "time": "13:30:00",
                        "Open": o_px,
                        "High": max(h_px, c_px, o_px),
                        "Low": min(l_px, c_px, o_px),
                        "Close": c_px,
                        "Prev_Close": prev_y,
                        "has_ref": (chg_v is not None),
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
    """分批防限流下載 200 檔＋加權／櫃買／臺指期近月歷史 K 線 ＋ 上櫃官方收盤補齊 ＋ 磁碟快照快取"""
    tw_now = datetime.datetime.now(TW_TZ)
    cache_path = f"{HIST_CACHE_PREFIX}{tw_now.strftime('%Y%m%d')}_{_get_universe_hash()}.pkl"

    # 1. 優先讀取當日且無大面積落後之磁碟快取
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "rb") as f:
                cached_pkg = pickle.load(f)
            if (
                isinstance(cached_pkg, tuple)
                and len(cached_pkg) == 8
                and not cached_pkg[0].empty
                and len(cached_pkg[4]) >= int(TOTAL_UNIVERSE * 0.9)
            ):
                c_latest_td = cached_pkg[0].index[-1]
                c_lag_cnt = sum(
                    1
                    for df_c in cached_pkg[4].values()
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
                        not isinstance(cached_pkg[5], dict)
                        or "close_tail" not in cached_pkg[5]
                        or "vol_tail" not in cached_pkg[5]
                        or cached_pkg[5]["vol_tail"].shape[1] < 21
                    ):
                        upgraded_vec = precompute_universe_snapshot_vectors(cached_pkg[4])
                        return (
                            cached_pkg[0],
                            cached_pkg[1],
                            cached_pkg[2],
                            cached_pkg[3],
                            cached_pkg[4],
                            upgraded_vec,
                            cached_pkg[6],
                            cached_pkg[7],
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

    # 2. 背景啟動大盤、櫃買指數、臺指期近月與 0050 官方日線，主執行緒同步執行分批低併發下載
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        fut_taiex_list = [
            ex.submit(_fetch_one_twse_taiex_month, m) for m in month_tags
        ]
        fut_otc_list = [
            ex.submit(_fetch_one_tpex_index_month, m) for m in month_tags
        ]
        fut_txf_hist = ex.submit(_fetch_taifex_txf_history, start_dt, end_dt)
        fut_etf_list = [
            ex.submit(_fetch_one_twse_stock_month, "0050", m) for m in month_tags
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
        txf_taifex = fut_txf_hist.result()
        etf_rows = [r for f_e in fut_etf_list for r in f_e.result()]

    if taiex_rows:
        df_t = pd.DataFrame(taiex_rows).set_index("Date")
        taiex_twse = df_t[~df_t.index.duplicated(keep="last")].sort_index()
    else:
        taiex_twse = pd.DataFrame()

    if otc_rows:
        df_o = pd.DataFrame(otc_rows).set_index("Date")
        otc_tpex = df_o[~df_o.index.duplicated(keep="last")].sort_index()
    else:
        otc_tpex = pd.DataFrame()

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

    # 櫃買指數（TPEx Index）歷史日線基期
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

    # 臺指期近月（TXF Front Month）歷史日線基期
    if len(txf_taifex) >= 60:
        txf_base = txf_taifex
    else:
        txf_raw = yf.download(
            "WTX=F",
            start=start_dt,
            end=end_dt,
            auto_adjust=True,
            progress=False,
        )
        txf_base = clean_df(txf_raw)
        if len(txf_base) < 60:
            try:
                txf_tk = yf.Ticker("WTX=F").history(
                    start=start_dt, end=end_dt, auto_adjust=True
                )
                txf_base = clean_df(txf_tk)
            except Exception:
                pass
        if len(txf_base) < 60 and not taiex_base.empty:
            txf_base = taiex_base.copy()

    if len(etf_twse) >= 60:
        etf_base = etf_twse
    else:
        etf_raw = yf.download(
            CONFIG["etf_ticker"],
            start=start_dt,
            end=end_dt,
            auto_adjust=True,
            progress=False,
        )
        etf_base = clean_df(etf_raw)
        if len(etf_base) < 60:
            try:
                etf_tk = yf.Ticker(CONFIG["etf_ticker"]).history(
                    start=start_dt, end=end_dt, auto_adjust=True
                )
                etf_base = clean_df(etf_tk)
            except Exception:
                pass

    # 3. 針對少數漏網標的執行低並發退避補抓，確保完整入庫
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

    # 3.2 修正上櫃(.TWO)歷史基期落後 1 交易日：以櫃買/證交所三端點官方收盤真實 OHLCV 補齊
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
        txf_base,
        etf_base,
        stock_hist_dict,
        universe_vectors,
        missing_list,
        hist_sync_time,
    )

    # 4. 寫入當日磁碟快取並清理舊快取
    try:
        for old_f in glob.glob(os.path.join(BASE_DIR, ".hist_base_cache_*.pkl")):
            if old_f != cache_path:
                os.remove(old_f)
        tmp_pkl = f"{cache_path}.tmp"
        with open(tmp_pkl, "wb") as f:
            pickle.dump(result_pkg, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp_pkl, cache_path)
    except Exception:
        pass

    return result_pkg


def _fetch_taifex_txf_front_month_raw() -> dict:
    """抓取期交所台指期近月即時／收盤報價（優先保留週末夜盤收盤、挑選最大量主力合約並對齊交易日）"""
    tw_now = datetime.datetime.now(TW_TZ)
    wd = tw_now.weekday()
    hhmm = tw_now.hour * 100 + tw_now.minute

    if (wd == 5 and hhmm > 505) or wd == 6 or (wd == 0 and hhmm < 840):
        session_order = [("1", "夜盤收盤"), ("0", "日盤收盤")]
    elif 505 < hhmm < 840:
        session_order = [("1", "夜盤收盤"), ("0", "日盤")]
    elif 1346 <= hhmm < 1455:
        session_order = [("0", "日盤收盤"), ("1", "夜盤")]
    elif hhmm >= 1455 or hhmm <= 505:
        session_order = [("1", "夜盤"), ("0", "日盤")]
    else:
        session_order = [("0", "日盤"), ("1", "夜盤")]

    headers = {
        "User-Agent": "Mozilla/5.0",
        "Content-Type": "application/json;charset=UTF-8",
        "Referer": "https://mis.taifex.com.tw/futures/RegularSession/EquityIndices/FuturesDomestic/",
    }
    url = "https://mis.taifex.com.tw/futures/api/getQuoteList"

    def _p_txf_num(val):
        try:
            s = str(val).replace(",", "").strip()
            if s in ("", "-", "--"):
                return None
            return float(s)
        except Exception:
            return None

    today_ts = pd.Timestamp(tw_now.date())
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
            resp = sess.post(url, json=payload, headers=headers, timeout=3.5)
            if resp.status_code != 200:
                continue
            quotes = resp.json().get("RtData", {}).get("QuoteList", [])
            candidates = []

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
                open_px = _p_txf_num(q.get("COpenPrice"))
                high_px = _p_txf_num(q.get("CHighPrice"))
                low_px = _p_txf_num(q.get("CLowPrice"))
                vol_v = _p_txf_num(q.get("CTotalVolume")) or 0.0

                # 夜盤嚴禁拿參考價（日盤價）冒充最後成交價；無有效成交價則跳過，讓外層自然退回日盤
                if last_px is None or last_px <= 0:
                    if m_type == "1":
                        continue
                    if ref_px is not None and ref_px > 0:
                        last_px = ref_px

                if diff_px is None and last_px is not None and ref_px is not None:
                    diff_px = last_px - ref_px

                if last_px is not None and last_px > 0:
                    prev_y = (
                        ref_px
                        if (ref_px is not None and ref_px > 0)
                        else (round(last_px - diff_px, 2) if diff_px is not None else last_px)
                    )
                    # 區分夜盤(m_type="1")與日盤(m_type="0")推算期交所對應交易日
                    if m_type == "1":
                        if hhmm >= 1455 or wd in (5, 6):
                            bar_dt = (today_ts + pd.tseries.offsets.BDay(1)).strftime("%Y-%m-%d")
                        else:
                            bar_dt = tw_now.strftime("%Y-%m-%d")
                    else:
                        if wd in (5, 6) or hhmm < 840:
                            bar_dt = (today_ts - pd.tseries.offsets.BDay(1)).strftime("%Y-%m-%d")
                        else:
                            bar_dt = tw_now.strftime("%Y-%m-%d")

                    o_v = open_px or last_px
                    h_v = high_px or max(o_v, last_px)
                    l_v = low_px or min(o_v, last_px)
                    candidates.append(
                        (
                            vol_v,
                            {
                                "name": disp_name or "臺指期近月",
                                "session": session_label,
                                "date": bar_dt,
                                "price": last_px,
                                "diff": diff_px or 0.0,
                                "Open": o_v,
                                "High": max(h_v, last_px, o_v),
                                "Low": min(l_v, last_px, o_v),
                                "Close": last_px,
                                "Prev_Close": prev_y,
                                "has_ref": (prev_y > 0 and prev_y != last_px)
                                or (ref_px is not None and ref_px > 0),
                                "Volume": vol_v,
                            },
                        )
                    )

            if candidates:
                candidates.sort(key=lambda item: (item[0] > 0, item[0]), reverse=True)
                return candidates[0][1]
        except Exception:
            continue
    return {}


@st.cache_data(ttl=5, show_spinner=False)
def _fetch_taifex_txf_active_cached() -> dict:
    return _fetch_taifex_txf_front_month_raw()


@st.cache_data(ttl=120, show_spinner=False)
def _fetch_taifex_txf_offhours_cached() -> dict:
    return _fetch_taifex_txf_front_month_raw()


def fetch_taifex_txf_front_month() -> dict:
    """期交所台指期近月報價短快取入口（盤中/夜盤 5 秒；休市時段 120 秒）"""
    tw_now = datetime.datetime.now(TW_TZ)
    wd = tw_now.weekday()
    hhmm = tw_now.hour * 100 + tw_now.minute
    is_txf_live = (
        (wd < 5 and (840 <= hhmm <= 1346 or hhmm >= 1455))
        or (0 < wd <= 5 and hhmm <= 505)
    )
    return _fetch_taifex_txf_active_cached() if is_txf_live else _fetch_taifex_txf_offhours_cached()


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


def _run_taifex_with_timeout(timeout_s: float = 4.0) -> tuple:
    """獨立執行緒抓取期交所台指期近月（不阻塞 shutdown，嚴格 4 秒逾時保護）"""
    t0 = time.perf_counter()
    ex_txf = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    fut_txf = ex_txf.submit(fetch_taifex_txf_front_month)
    try:
        txf_info = fut_txf.result(timeout=timeout_s)
    except Exception:
        txf_info = {}
    finally:
        ex_txf.shutdown(wait=False, cancel_futures=True)
    return txf_info, round(time.perf_counter() - t0, 3)


def fetch_twse_realtime_quotes_parallel(
    extra_codes_tuple: tuple = (),
    index_only: bool = False,
    only_codes: tuple = (),
    track_diag: dict | None = None,
) -> dict:
    """證交所／櫃買中心 MIS 即時報價（預熱 Cookie＋全批並行無阻塞＋only_codes 合併單批＋缺漏強制重試）"""
    batch_size = 40
    priority_channels = ["tse_t00.tw", "otc_o00.tw", "tse_0050.tw"]
    priority_set = set(priority_channels)

    def _codes_to_channels(code_list: list) -> list:
        chs = set()
        for raw_c in code_list:
            c = str(raw_c).strip()
            if c == "^TWII":
                chs.add("tse_t00.tw")
            elif c == "^TWOII":
                chs.add("otc_o00.tw")
            elif c == "0050":
                chs.add("tse_0050.tw")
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
            elif c == "0050":
                req_core.append("tse_0050.tw")
                expected_keys.add("0050")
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
        ordered_core = list(dict.fromkeys(req_core))
        ordered_rest = sorted(ch for ch in req_rest if ch not in set(ordered_core))
        # 快軌核心＋庫存合併為單一清單切批，總頻道數 <= 40 時只需 1 個 HTTP 請求
        combined_chs = ordered_core + ordered_rest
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
        expected_keys.update({"^TWII", "^TWOII", "0050"})
        if not index_only:
            channels = set()
            known_codes = {"0050"}
            for t in STOCK_UNIVERSE:
                c = strip_suffix(t)
                known_codes.add(c)
                expected_keys.add(c)
                if t.endswith(".TW"):
                    channels.add(f"tse_{c}.tw")
                elif t.endswith(".TWO"):
                    channels.add(f"otc_{c}.tw")

            if extra_codes_tuple:
                for raw_c in extra_codes_tuple:
                    c = strip_suffix(raw_c)
                    if c and c not in known_codes:
                        expected_keys.add(c)
                        channels.add(f"tse_{c}.tw")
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

            if raw_z is not None:
                last_px = raw_z
                price_src = "MIS-成交"
                is_real_trade = True
            elif code in ("t00", "o00"):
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
                # 盤中連續撮合暫無 z（僅五檔/試撮價）時，不得污染已成交之最高/最低價
                high_px = raw_h if raw_h is not None else open_px
                low_px = raw_l if raw_l is not None else open_px
            prev_y = raw_y or last_px

            try:
                vol_lots = float(str(msg.get("v", 0)).replace(",", "").strip() or 0)
            except Exception:
                vol_lots = 0.0

            dt_fmt = f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:8]}"
            ex_str = str(msg.get("ex", "")).strip().lower()
            if code == "o00" or (code == "t00" and ex_str == "otc"):
                k_code = "^TWOII"
            elif code == "t00":
                k_code = "^TWII"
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
                "Volume": vol_lots if code in ("t00", "o00") else vol_lots * 1000.0,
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

    # 1) 第一波全批次並行抓取（取消核心批次阻塞重試，降低慢軌總耗時）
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

    # 2) 第二波精準補抓：對任何缺漏標的強制刷新快取 Cookie 並只重試缺漏批次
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
def fetch_core_fast_cached(core_codes_tuple: tuple = ()):
    """快軌引擎（TTL 5 秒）：僅抓加權、櫃買、0050 與持倉股，並並行更新台指期近月（含 4 秒逾時保護）"""
    t_total = time.perf_counter()
    tw_now, is_pre_open, is_off_hours = _get_tw_market_clock()
    tw_now_str = tw_now.strftime("%Y-%m-%d %H:%M:%S")
    cleaned_core = [strip_suffix(c) for c in core_codes_tuple if c]
    only_codes = tuple(dict.fromkeys(["^TWII", "^TWOII", "0050"] + cleaned_core))

    fast_map = {}
    raw_diag = {"reqs": 0, "retried": 0, "hits": 0}
    mis_s = 0.0

    ex_txf = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    t_txf = time.perf_counter()
    fut_txf = ex_txf.submit(fetch_taifex_txf_front_month)

    if not is_off_hours:
        t_mis = time.perf_counter()
        fast_map = fetch_twse_realtime_quotes_parallel(
            only_codes=only_codes,
            track_diag=raw_diag,
        )
        mis_s = round(time.perf_counter() - t_mis, 3)

    try:
        txf_info = fut_txf.result(timeout=4.0)
    except Exception:
        txf_info = {}
    finally:
        ex_txf.shutdown(wait=False, cancel_futures=True)
    txf_s = round(time.perf_counter() - t_txf, 3)
    total_s = round(time.perf_counter() - t_total, 3)

    print(
        f"[DUAL-TRACK][FAST] {tw_now_str} | off_hours={is_off_hours} | "
        f"targets={len(only_codes)} | hits={len(fast_map)} | reqs={raw_diag['reqs']} | "
        f"retry={raw_diag['retried']} | mis={mis_s:.3f}s | txf={txf_s:.3f}s | total={total_s:.3f}s"
    )
    fast_diag = {
        "track": "fast",
        "ts": tw_now_str,
        "mis_s": mis_s,
        "txf_s": txf_s,
        "total_s": total_s,
        "reqs": raw_diag["reqs"],
        "retried": raw_diag["retried"],
        "hits": len(fast_map),
        "targets": len(only_codes),
    }
    return fast_map, tw_now_str, is_pre_open, is_off_hours, txf_info, fast_diag


def _fetch_universe_slow_impl(extra_codes_tuple: tuple = ()):
    """慢軌引擎核心：盤中掃描全池 200+ 檔；盤後沿用官方日收盤快取且僅在 0050 缺失或落後時核對 MIS"""
    t_total = time.perf_counter()
    target_codes = (
        {"0050"}
        | {strip_suffix(t) for t in STOCK_UNIVERSE}
        | {strip_suffix(c) for c in extra_codes_tuple if c}
    )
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
        live_map = fetch_twse_realtime_quotes_parallel(
            extra_codes_tuple=extra_codes_tuple,
            track_diag=raw_diag,
        )
        mis_s = round(time.perf_counter() - t_mis, 3)
        if live_map:
            quote_source = "證交所／櫃買雙軌即時"

    still_missing = target_codes - set(live_map.keys())
    # 盤中若即時報價已涵蓋半數以上，跳過全市場收盤快照下載以節省延遲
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

    need_core_backup = any(k not in live_map for k in ("^TWII", "^TWOII", "0050"))
    e50_dt = _norm_date_str(live_map.get("0050", {}).get("date"))
    twii_dt = _norm_date_str(live_map.get("^TWII", {}).get("date"))
    need_0050_lag_check = (not e50_dt) or (bool(twii_dt) and e50_dt < twii_dt)

    if is_off_hours and (not is_pre_open) and (final_missing or need_core_backup or need_0050_lag_check):
        mis_core_checked = True
        t_mis_b = time.perf_counter()
        if final_missing:
            patch_codes = tuple(dict.fromkeys(sorted(final_missing) + ["^TWII", "^TWOII", "0050"]))
            mis_backup = fetch_twse_realtime_quotes_parallel(
                only_codes=patch_codes,
                track_diag=raw_diag,
            )
        else:
            mis_backup = fetch_twse_realtime_quotes_parallel(
                only_codes=("^TWII", "^TWOII", "0050"),
                track_diag=raw_diag,
            )
        mis_s += time.perf_counter() - t_mis_b
        for k_m, v_m in mis_backup.items():
            if (
                final_missing
                or need_core_backup
                or k_m == "0050"
                or _norm_date_str(v_m.get("date")) > _norm_date_str(live_map.get(k_m, {}).get("date"))
            ):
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
        f"[DUAL-TRACK][SLOW] {tw_now_str} | off_hours={is_off_hours} | "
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
def _fetch_universe_slow_30s(extra_codes_tuple: tuple = ()):
    return _fetch_universe_slow_impl(extra_codes_tuple)


@st.cache_data(ttl=60, show_spinner=False)
def _fetch_universe_slow_60s(extra_codes_tuple: tuple = ()):
    return _fetch_universe_slow_impl(extra_codes_tuple)


@st.cache_data(ttl=120, show_spinner=False)
def _fetch_universe_slow_120s(extra_codes_tuple: tuple = ()):
    return _fetch_universe_slow_impl(extra_codes_tuple)


def fetch_universe_slow_cached(extra_codes_tuple: tuple = (), ttl_sec: int = 60):
    """依側邊欄設定週期（30 / 60 / 120 秒）調度慢軌全池掃描快取"""
    if ttl_sec <= 30:
        return _fetch_universe_slow_30s(extra_codes_tuple)
    if ttl_sec >= 120:
        return _fetch_universe_slow_120s(extra_codes_tuple)
    return _fetch_universe_slow_60s(extra_codes_tuple)


def _clear_slow_quote_caches():
    _fetch_universe_slow_30s.clear()
    _fetch_universe_slow_60s.clear()
    _fetch_universe_slow_120s.clear()


def compute_synthetic_otc_benchmark(
    stock_hist_dict: dict,
    live_map: dict,
    prev_trade_date: pd.Timestamp,
    vec: dict = None,
) -> dict:
    """合成所有 .TWO 上櫃等權重基準指數（Base=100）與 5/10/20MA 多空燈號（連續交易日防除息誤扣＋零拷貝）"""
    prev_td_str = _norm_date_str(prev_trade_date) if prev_trade_date is not None else ""
    norm_series_list = []

    if vec and "close_tail" in vec and "is_otc" in vec and "last_hist_date_str" in vec:
        otc_indices = np.where(vec["is_otc"])[0]
        codes = vec["codes"]
        close_tail = vec["close_tail"]
        last_h_strs = vec["last_hist_date_str"]
        for i in otc_indices:
            c = codes[i]
            c_hist = close_tail[i, -25:].copy()
            last_h_str = str(last_h_strs[i])
            q = live_map.get(c)
            if q and float(q.get("Close", 0)) > 0:
                q_dt_str = _norm_date_str(q.get("date"))
                if prev_td_str and q_dt_str < prev_td_str:
                    continue
                close_px = float(q["Close"])
                is_new_bar = bool(q_dt_str > last_h_str)
                if (
                    is_new_bar
                    and prev_td_str
                    and last_h_str == prev_td_str
                    and q.get("has_ref")
                    and float(q.get("Prev_Close", 0)) > 0
                ):
                    ref_prev = float(q["Prev_Close"])
                    diff = c_hist[-1] - ref_prev
                    if c_hist[-1] > 0 and diff > 0.05 and (diff / c_hist[-1]) >= 0.005:
                        c_hist = np.maximum(0.01, c_hist - round(diff, 2))
                if is_new_bar:
                    c_ext = np.append(c_hist[-24:], close_px)
                else:
                    c_ext = c_hist
                    c_ext[-1] = close_px
            else:
                c_ext = c_hist
            if len(c_ext) >= 25 and c_ext[0] > 0:
                norm_series_list.append(c_ext / c_ext[0] * 100.0)
    else:
        otc_tickers = [t for t in STOCK_UNIVERSE if t.endswith(".TWO")]
        for t in otc_tickers:
            df_s = stock_hist_dict.get(t)
            if df_s is None or len(df_s) < 25:
                continue
            c = strip_suffix(t)
            c_hist = df_s["Close"].to_numpy(dtype=np.float64)[-25:].copy()
            last_h_str = _norm_date_str(df_s.index[-1])
            q = live_map.get(c)
            if q and float(q.get("Close", 0)) > 0:
                q_dt_str = _norm_date_str(q.get("date"))
                if prev_td_str and q_dt_str < prev_td_str:
                    continue
                close_px = float(q["Close"])
                is_new_bar = bool(q_dt_str > last_h_str)
                if (
                    is_new_bar
                    and prev_td_str
                    and last_h_str == prev_td_str
                    and q.get("has_ref")
                    and float(q.get("Prev_Close", 0)) > 0
                ):
                    ref_prev = float(q["Prev_Close"])
                    diff = c_hist[-1] - ref_prev
                    if c_hist[-1] > 0 and diff > 0.05 and (diff / c_hist[-1]) >= 0.005:
                        c_hist = np.maximum(0.01, c_hist - round(diff, 2))
                if is_new_bar:
                    c_ext = np.append(c_hist[-24:], close_px)
                else:
                    c_ext = c_hist
                    c_ext[-1] = close_px
            else:
                c_ext = c_hist
            if len(c_ext) >= 25 and c_ext[0] > 0:
                norm_series_list.append(c_ext / c_ext[0] * 100.0)

    if not norm_series_list:
        return {
            "count": 0,
            "close": 100.0,
            "chg_pct": 0.0,
            "ma5": 100.0,
            "ma10": 100.0,
            "ma20": 100.0,
            "bull": False,  # 斷線或無有效上櫃樣本一律失效防禦，不可誤亮綠燈
        }

    syn_idx = np.mean(np.vstack(norm_series_list), axis=0)
    otc_close = float(syn_idx[-1])
    otc_prev = float(syn_idx[-2])
    otc_chg_pct = ((otc_close - otc_prev) / otc_prev * 100.0) if otc_prev > 0 else 0.0
    otc_ma5 = float(np.mean(syn_idx[-5:]))
    otc_ma10 = float(np.mean(syn_idx[-10:]))
    otc_ma20 = float(np.mean(syn_idx[-20:]))
    otc_bull = (
        (otc_close > otc_ma5)
        and (otc_close > otc_ma10)
        and (otc_close > otc_ma20)
        and (otc_ma5 > otc_ma10)
    )
    return {
        "count": len(norm_series_list),
        "close": otc_close,
        "chg_pct": otc_chg_pct,
        "ma5": otc_ma5,
        "ma10": otc_ma10,
        "ma20": otc_ma20,
        "bull": otc_bull,
    }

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
    tw_only_defense: bool = False,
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

    # 向下相容舊版快取 dict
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
    is_otc_arr = vec["is_otc"]
    close_tail = vec["close_tail"]
    low_tail = vec["low_tail"]
    vol_tail = vec["vol_tail"]

    latest_dt_str = _norm_date_str(latest_dt_ts)
    prev_td_str = _norm_date_str(prev_trade_date) if prev_trade_date is not None else ""
    # 盤中（含 13:35-14:35 盤後結算緩衝）強制對齊基準最新日 latest_dt_str，防止昨日舊價混入雷達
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
    cond_otc_ok = (~is_otc_arr) if tw_only_defense else np.ones(n, dtype=bool)
    cond_pass = cond_trend & cond_black_k & cond_stop_ok & cond_otc_ok
    cond_watch = cond_trend & (~cond_pass)

    passed_entries, watch_entries = [], []
    held_sec_set = set(held_sectors)
    kw_lower = kw_filter.lower()

    for i in np.where(cond_trend)[0]:
        c = codes[i]
        nm = names[i]
        sec = sectors[i]
        if kw_lower and (kw_lower not in c.lower() and kw_lower not in nm.lower()):
            continue
        if sec_filter != "全部族群" and sec != sec_filter:
            continue
        is_sec_locked = sec in held_sec_set
        if only_open_sec and is_sec_locked:
            continue

        c_px = float(close_arr[i])
        stp_px = float(aligned_stop[i])
        # 1R 單股風險納入雙邊稅費緩衝（買進價 * 0.38%）
        rps = max(0.01, (c_px - stp_px) + c_px * CONFIG["tax_fee_buffer"])
        shares_by_risk = math.floor(risk_1r / rps) if rps > 0 else 0
        cap_budget = min(max_pos_amt, float(cash_avail))
        denom = c_px * (1.0 + CONFIG["fee_rate"])
        shares_by_cap = math.floor(cap_budget / denom) if denom > 0 else 0
        sug_shares = max(0, min(shares_by_risk, shares_by_cap))
        while (
            sug_shares > 0
            and calc_buy_detail(c_px, sug_shares)["total_cost"] > cash_avail
        ):
            sug_shares -= 1
        buy_info = calc_buy_detail(c_px, sug_shares)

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
                is_sec_locked,
                -roc20_v,
                {
                    "代號": c,
                    "名稱": nm,
                    "細分族群": sec,
                    "族群額度": "🔒同族群已持倉" if is_sec_locked else "✅可開倉",
                    "K線型態": k_desc,
                    "最新成交價": round(c_px, 2),
                    "漲跌幅(%)": round(chg_v, 2),
                    "20日報酬(%)": round(roc20_v, 2),
                    "10MA乖離(%)": round(float(bias_10[i]) * 100, 2),
                    "60MA乖離(%)": round(float(bias_60[i]) * 100, 2),
                    "20日均量(張)": int(avg_vol20[i] // 1000),
                    "初始停損價": stp_px,
                    "停損距離(%)": round(s_dist * 100, 2),
                    "建議股數": sug_shares,
                    "預估手續費": buy_info["fee"],
                    "含費總扣款": buy_info["total_cost"],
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

            if tw_only_defense and bool(is_otc_arr[i]):
                reasons.append("櫃買基準轉弱(限上市.TW防禦)")

            watch_entries.append((
                is_sec_locked,
                -roc20_v,
                {
                    "代號": c,
                    "名稱": nm,
                    "細分族群": sec,
                    "族群額度": "🔒同族群已持倉" if is_sec_locked else "👀準候選觀察",
                    "K線型態": k_desc,
                    "最新成交價": round(c_px, 2),
                    "漲跌幅(%)": round(chg_v, 2),
                    "20日報酬(%)": round(roc20_v, 2),
                    "10MA乖離(%)": round(float(bias_10[i]) * 100, 2),
                    "60MA乖離(%)": round(float(bias_60[i]) * 100, 2),
                    "20日均量(張)": int(avg_vol20[i] // 1000),
                    "初始停損價": stp_px,
                    "停損距離(%)": round(s_dist * 100, 2),
                    "未通過原因(待觀察條件)": " ＋ ".join(reasons) if reasons else "待確認",
                    "建議股數": sug_shares,
                    "預估手續費": buy_info["fee"],
                    "含費總扣款": buy_info["total_cost"],
                },
            ))

    passed_rows = [item[2] for item in sorted(passed_entries, key=lambda x: (x[0], x[1]))]
    watch_rows = [item[2] for item in sorted(watch_entries, key=lambda x: (x[0], x[1]))]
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
### 6. 套用專業 CSS 與側邊欄控制面板（獨立於自動輪詢外防止中斷）
### ==========================================================
inject_pro_css()
if not st.session_state.get("_data_load_ok", True):
    _load_err = st.session_state.get("_data_load_err", "")
    st.error(
        f"⛔ **偵測到 `portfolio_data.json` 讀取異常或路徑風險**：`{_load_err}`\n\n"
        f"系統已自動鎖定存檔保護，**禁止自動覆蓋原檔**。目前鎖定路徑：`{DATA_FILE}`"
    )
    st.button(
        "🔄 重新嘗試載入存檔",
        on_click=_reload_saved_state_callback,
        key="btn_reload_after_load_err",
    )
if st.session_state.get("_data_conflict", False):
    st.error(
        f"⛔ **偵測到存檔版本衝突**：{st.session_state.get('_data_conflict_msg', '')}"
    )
    st.button(
        "🔄 重新載入最新存檔（解除鎖定）",
        type="primary",
        on_click=_reload_saved_state_callback,
        key="btn_reload_after_conflict",
    )
if st.session_state.get("_data_path_notice"):
    st.warning(st.session_state["_data_path_notice"])
_render_pending_flash()
st.sidebar.markdown("### ⚡ 純證交所／櫃買雙軌行情控制")
st.sidebar.caption(
    "快軌 MIS 快取 5 秒盯加權、櫃買、0050 與持倉；慢軌依下方週期掃描全池觀察名單。"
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
    help="控制 200 檔觀察池完整掃描之快取 TTL（預設 60 秒），大幅減少 MIS 請求量。",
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
    help="平日 09:00–13:35 預設自動開啟；盤後與假日預設關閉。僅局部更新看板、雷達與庫存監控，不干擾搜尋輸入與帳本編輯。",
)
enable_rebound_0050 = st.sidebar.toggle(
    "🟢 紅燈破底翻 0050 搶反彈提示（選配）",
    value=False,
    help="預設關閉（嚴守空頭全現金紀律）。開啟後將於紅燈期間額外顯示 0050 止跌搶反彈檢核資訊。",
)

if st.sidebar.button(
    "🗄️ 重載 201 檔歷史日線基期",
    width="stretch",
    help="清除記憶體與當日磁碟快照（含官方收盤與台指期快取），重新下載 200 檔歷史 K 線。",
):
    clear_disk_hist_cache()
    fetch_historical_base_data.clear()
    fetch_core_fast_cached.clear()
    _clear_slow_quote_caches()
    _fetch_twse_taiex_eod_official.clear()
    _fetch_tpex_index_eod_official.clear()
    _fetch_all_official_eod_raw.clear()
    _fetch_all_official_eod_safe.clear()
    _fetch_taifex_txf_active_cached.clear()
    _fetch_taifex_txf_offhours_cached.clear()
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
_ver_tag = st.session_state.get("_loaded_updated_at") or "尚未存檔"
_store_mode = "GitHub 雲端（含本地快取）" if _gh_get_config() else "本地 JSON"
st.sidebar.caption(f"💾 存檔模式：{_store_mode}｜版本：`{_ver_tag}`")
st.sidebar.button(
    "🔄 重新載入存檔",
    width="stretch",
    on_click=_reload_saved_state_callback,
    key="btn_sidebar_reload_state",
    help="從權威來源（GitHub 雲端或本地 portfolio_data.json）重新讀取最新帳本並同步衝突鎖定。",
)

sidebar_metrics_box = st.sidebar.empty()
manual_held_sectors = st.sidebar.multiselect(
    "手動額外鎖定族群（避免重複開倉）",
    options=ALL_SECTORS,
    default=[],
)
sidebar_sector_lock_box = st.sidebar.empty()

with st.spinner(f"正在載入 {TOTAL_UNIVERSE} 檔歷史均線基期與向量快照..."):
    (
        taiex_hist,
        otc_hist,
        txf_hist,
        etf_hist,
        stock_hist_dict,
        universe_vectors,
        missing_list,
        hist_sync_time,
    ) = fetch_historical_base_data()

if taiex_hist.empty:
    st.error("無法取得加權指數歷史數據，請點擊左側「重載歷史日線基期」重試。")
    st.stop()


### ==========================================================
### 7. 觀察池篩選控制列（獨立於雙軌自動輪詢外防止打字中斷）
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
### 8. 局部自動刷新工作區（大盤儀表 ＋ Stage 1/2 向量雷達 ＋ Stage 3 出場監控）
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


def detect_taiex_rebound_0050(taiex_df: pd.DataFrame, etf_df: pd.DataFrame) -> dict:
    """紅燈期間選配：偵測加權／0050 破底翻短線搶反彈參考條件（不覆蓋預設空頭全現金開關）"""
    if etf_df is None or etf_df.empty or len(etf_df) < 15:
        return {"triggered": False, "summary": "0050 資料不足，無法檢核搶反彈條件。"}
    er = etf_df.iloc[-1]
    c_e = float(er.get("Close", 0.0) or 0.0)
    o_e = float(er.get("Open", c_e) or c_e)
    ma5_e = float(er.get("MA5", 0.0) or 0.0)
    ma20_e = float(er.get("MA20", 0.0) or 0.0)
    low_15 = float(etf_df.tail(15)["Low"].min())
    stp_e = round_tw_tick(low_15, mode="floor")
    dist_pct = ((c_e - stp_e) / c_e * 100.0) if c_e > 0 else 0.0
    above_ma5 = ma5_e > 0 and c_e > ma5_e
    bull_candle = c_e >= o_e
    taiex_ok = False
    if taiex_df is not None and not taiex_df.empty:
        tr = taiex_df.iloc[-1]
        taiex_ok = float(tr.get("Close", 0.0) or 0.0) > float(tr.get("MA5", 0.0) or 0.0)
    triggered = bool(above_ma5 and bull_candle and taiex_ok and 0.0 < dist_pct <= 8.0)
    return {
        "triggered": triggered,
        "close": c_e,
        "ma5": ma5_e,
        "ma20": ma20_e,
        "stop_15d": stp_e,
        "stop_dist_pct": dist_pct,
        "above_ma5": above_ma5,
        "bull_candle": bull_candle,
        "taiex_above_5ma": taiex_ok,
        "summary": (
            f"0050 {c_e:.2f}（5MA{'✓' if above_ma5 else '✗'}｜紅K/止跌{'✓' if bull_candle else '✗'}）｜"
            f"加權>5MA{'✓' if taiex_ok else '✗'}｜15日低防守 {stp_e:.2f}（距 {dist_pct:.2f}%）"
        ),
    }


def assess_holding_quote_freshness(
    code: str,
    live_map: dict,
    bar_df: pd.DataFrame | None,
    latest_dt_str: str,
    is_off_hours: bool,
    is_pre_open: bool,
) -> dict:
    """評估單檔持倉行情是否足夠新鮮以輸出確定買賣指令"""
    c = strip_suffix(code)
    q = live_map.get(c) if live_map else None
    bar_dt = ""
    bar_px = 0.0
    if bar_df is not None and not bar_df.empty:
        bar_dt = _norm_date_str(bar_df.index[-1])
        bar_px = float(bar_df.iloc[-1].get("Close", 0.0) or 0.0)
    elif q:
        bar_dt = _norm_date_str(q.get("date"))
        bar_px = float(q.get("Close", 0.0) or 0.0)

    q_dt = _norm_date_str(q.get("date")) if q else ""
    q_tm = str(q.get("time", "")).strip() if q else ""
    q_src = str(q.get("source", "")).strip() if q else ""
    q_is_real = bool(q.get("is_real_trade", q_src in _REAL_TRADE_SOURCES)) if q else False

    if bar_px <= 0 or not bar_dt:
        return {
            "is_fresh": False,
            "badge": "⚠️ 無報價",
            "reason": "無有效成交價格或日期",
            "bar_dt": bar_dt,
            "quote_dt": q_dt,
            "quote_time": q_tm,
            "quote_src": q_src or "缺報價",
        }
    if is_pre_open:
        return {
            "is_fresh": False,
            "badge": "⏸️ 盤前昨收",
            "reason": f"盤前試撮時段鎖定昨收 ({bar_dt})，待 09:00 開盤確認",
            "bar_dt": bar_dt,
            "quote_dt": q_dt,
            "quote_time": q_tm,
            "quote_src": q_src or "前一交易日收盤",
        }
    if latest_dt_str and bar_dt < latest_dt_str:
        return {
            "is_fresh": False,
            "badge": "⚠️ 行情過期",
            "reason": f"資料停留在 {bar_dt}，落後基準交易日 {latest_dt_str}",
            "bar_dt": bar_dt,
            "quote_dt": q_dt,
            "quote_time": q_tm,
            "quote_src": q_src or "歷史基期",
        }
    if not is_off_hours:
        if not q:
            return {
                "is_fresh": False,
                "badge": "⚠️ 缺即時價",
                "reason": "盤中未取得即時報價（僅歷史基期）",
                "bar_dt": bar_dt,
                "quote_dt": q_dt,
                "quote_time": q_tm,
                "quote_src": "歷史基期",
            }
        if latest_dt_str and q_dt < latest_dt_str:
            return {
                "is_fresh": False,
                "badge": "⚠️ 報價逾期",
                "reason": f"報價日期 {q_dt} 落後基準日 {latest_dt_str}",
                "bar_dt": bar_dt,
                "quote_dt": q_dt,
                "quote_time": q_tm,
                "quote_src": q_src,
            }
        if q_src == "歷史收盤備援":
            return {
                "is_fresh": False,
                "badge": "⚠️ 歷史備援",
                "reason": "盤中僅取得歷史收盤備援",
                "bar_dt": bar_dt,
                "quote_dt": q_dt,
                "quote_time": q_tm,
                "quote_src": q_src,
            }
        if not q_is_real:
            return {
                "is_fresh": False,
                "badge": "⚠️ 待成交確認",
                "reason": f"僅 {q_src or '非真實成交'} 參考價，尚無實際成交價",
                "bar_dt": bar_dt,
                "quote_dt": q_dt,
                "quote_time": q_tm,
                "quote_src": q_src,
            }
        return {
            "is_fresh": True,
            "badge": f"🟢 即時 {q_tm[:5]}" if q_tm else "🟢 即時成交",
            "reason": "",
            "bar_dt": bar_dt,
            "quote_dt": q_dt,
            "quote_time": q_tm,
            "quote_src": q_src,
        }

    # 盤後／休市時段且 bar_dt 已同步至基準交易日
    return {
        "is_fresh": True,
        "badge": f"📘 收盤 {bar_dt[5:]}" if len(bar_dt) >= 10 else "📘 基準收盤",
        "reason": "",
        "bar_dt": bar_dt,
        "quote_dt": q_dt or bar_dt,
        "quote_time": q_tm,
        "quote_src": q_src or "官方/歷史收盤",
    }


def _evaluate_exit_decision_row(
    item: dict,
    live_map: dict,
    held_stock_dfs: dict,
    etf_df: pd.DataFrame,
    stock_hist_dict: dict,
    prev_trade_date,
    latest_dt_str: str,
    is_off_hours: bool,
    is_pre_open: bool,
) -> tuple:
    """回傳 (exit_row_dict, fresh_info_dict) — 嚴格依策略標籤、批次成本、加碼起算日與行情新鮮度產出決策"""
    h = normalize_holding_record(item)
    raw_code = h["代號"]
    buy_p = float(h["買進均價"])
    shares = int(h["目前持有股數"])
    first_dt_str = str(h.get("首次進場日期") or h.get("進場日期") or "").strip()
    last_dt_str = str(h.get("最近加碼日期") or first_dt_str).strip()
    track_dt_str = str(h.get("高點追蹤起算日") or last_dt_str).strip()
    strat_tag = str(h.get("策略標籤") or "趨勢").strip()
    if raw_code != "0050":
        strat_tag = "趨勢"
    locked_stp = float(h.get("初始停損價", 0.0) or 0.0)
    lots = h.get("批次") or []

    b_det = get_holding_cost_summary(h)
    buy_cost = int(b_det["total_cost"])
    exact_be = calc_exact_breakeven(raw_code, buy_p, shares, exact_cost=buy_cost)
    disp_name = resolve_stock_name(raw_code, live_map)

    if len(lots) > 1 or (first_dt_str and last_dt_str and first_dt_str != last_dt_str):
        dt_display = f"{first_dt_str or '-'} ({len(lots)}批／近{last_dt_str[5:]})"
    else:
        dt_display = first_dt_str or "-"

    def _compute_peak_after_track(df_src: pd.DataFrame, curr_px: float) -> float:
        pk = max(buy_p, curr_px)
        if track_dt_str and df_src is not None and not df_src.empty:
            try:
                t_ts = pd.to_datetime(track_dt_str)
                after_df = df_src.loc[df_src.index > t_ts]
                if not after_df.empty:
                    pk = max(
                        pk,
                        float(after_df["High"].max()),
                        float(after_df["Close"].max()),
                    )
            except Exception:
                pass
        return pk

    def _resolve_rps(init_stp_val: float, include_tax_buf: bool = False) -> float:
        stored_rps = float(h.get("初始風險距", 0.0) or 0.0)
        if stored_rps > 0:
            base_r = stored_rps
        elif buy_p > init_stp_val > 0:
            base_r = buy_p - init_stp_val
        else:
            base_r = 0.0
        if include_tax_buf:
            return max(0.01, base_r + buy_p * CONFIG["tax_fee_buffer"])
        return base_r

    # 1) 0050 標的（明確區分「搶反彈0050」與「趨勢」兩套出場規則）
    if raw_code == "0050":
        fresh_info = assess_holding_quote_freshness(
            "0050", live_map, etf_df, latest_dt_str, is_off_hours, is_pre_open
        )
        if locked_stp > 0:
            init_stp = round_tw_tick(locked_stp, mode="floor")
        else:
            _, init_stp = compute_initial_stop_for_holding(
                "0050",
                buy_p,
                first_dt_str,
                held_stock_dfs,
                etf_df,
                stock_hist_dict=stock_hist_dict,
                live_map=live_map,
                prev_trade_date=prev_trade_date,
                strategy_tag=strat_tag,
            )

        if etf_df is None or etf_df.empty:
            curr_c = float(live_map.get("0050", {}).get("Close", 0.0) or 0.0)
            eval_px = curr_c if curr_c > 0 else buy_p
            s_det = calc_sell_detail("0050", eval_px, shares)
            net_pnl = s_det["net_proceeds"] - buy_cost
            net_roi = (net_pnl / buy_cost * 100.0) if buy_cost > 0 else 0.0
            row = {
                "代號": "0050",
                "名稱": disp_name,
                "策略標籤": strat_tag,
                "進場日期": dt_display,
                "持有股數": shares,
                "買進均價": round(buy_p, 2),
                "最新成交價": round(curr_c, 2) if curr_c > 0 else "-",
                "報價狀態": fresh_info["badge"],
                "稅後未實現損益": f"{net_pnl:+,} ({net_roi:+.2f}%)" if curr_c > 0 else "-",
                "鎖定初始停損": init_stp,
                "含稅損益兩平價": exact_be,
                "目前有效防守價": init_stp,
                "尾盤決策指令(13:15)": f"⏸️ 行情過期／待確認（{fresh_info['reason']}）：暫停輸出確定買賣指令",
            }
            return row, fresh_info

        etf_last = etf_df.iloc[-1]
        curr_c = float(etf_last["Close"])
        ma20 = float(etf_last["MA20"]) if "MA20" in etf_df.columns else curr_c
        s_det = calc_sell_detail("0050", curr_c, shares)
        net_pnl = s_det["net_proceeds"] - buy_cost
        net_roi = (net_pnl / buy_cost * 100.0) if buy_cost > 0 else 0.0

        if strat_tag == "搶反彈0050":
            be_price = exact_be
            peak_p = _compute_peak_after_track(etf_df, curr_c)
            one_r_unit = _resolve_rps(init_stp, include_tax_buf=True)
            max_r = (peak_p - buy_p) / one_r_unit if one_r_unit > 0 else 0.0
            curr_r = (curr_c - buy_p) / one_r_unit if one_r_unit > 0 else 0.0
            if max_r >= 1.0 or net_roi >= 4.0:
                eff_def = max(init_stp, be_price)
                reason_tag = f"已達保本 (最高 +{max_r:.2f}R / 現 {curr_r:+.2f}R / 報酬 {net_roi:+.2f}%)"
                hit_txt = f"🚨 [搶反彈0050] 跌破保本防守線（{eff_def:.2f}）：13:15 全數賣出 {shares:,} 股"
                hold_txt = f"🟡 [搶反彈0050] 保本鎖利：防守上移含稅兩平 {eff_def:.2f} 元（{reason_tag}｜起算 {track_dt_str or '-'}）"
            else:
                eff_def = init_stp
                reason_tag = f"未達 +1R/+4% (最高 +{max_r:.2f}R / 報酬 {net_roi:+.2f}%)"
                hit_txt = f"🚨 [搶反彈0050] 跌破 15日低防守線（{eff_def:.2f}）：13:15 全數賣出 {shares:,} 股"
                hold_txt = f"🛡️ [搶反彈0050] 續抱：嚴守 15日低點 {eff_def:.2f} 元（{reason_tag}）"
            if not fresh_info["is_fresh"]:
                action = (
                    f"⏸️ 行情過期／待確認（{fresh_info['reason']}）："
                    f"暫停輸出確定買賣指令（參考防守 {eff_def:.2f} 元）"
                )
            else:
                action = hit_txt if curr_c < eff_def else hold_txt
        else:
            # 0050 趨勢標籤：完整比照 v5.1 三階段全倉移動停利（+1R 保本 / +2R 沿 20MA 鎖利）
            be_price = max(
                exact_be,
                round_tw_tick(buy_p * CONFIG["breakeven_buffer"], mode="ceil"),
            )
            peak_p = _compute_peak_after_track(etf_df, curr_c)
            rps = _resolve_rps(init_stp, include_tax_buf=False)
            max_r = (peak_p - buy_p) / rps if rps > 0 else 0.0
            if max_r >= 2.0 and rps > 0:
                one_r_lock = round_tw_tick(buy_p + rps, mode="floor")
                ma20_floor = round_tw_tick(ma20, mode="floor")
                eff_def = max(init_stp, be_price, one_r_lock, ma20_floor)
                hit_txt = (
                    f"🚨 [趨勢0050] 跌破 +2R 移動停利線（{eff_def:.2f}｜20MA={ma20:.2f}）："
                    f"13:15 全數賣出 {shares:,} 股"
                )
                hold_txt = (
                    f"🟢 [趨勢0050] 階段三｜+2R 鎖利（最高 +{max_r:.2f}R｜1R={rps:.2f}｜起算 {track_dt_str or '-'}）："
                    f"沿 20MA（{ma20:.2f}）續抱，有效防守 {eff_def:.2f} 元"
                )
            elif max_r >= 1.0 and rps > 0:
                eff_def = max(init_stp, be_price)
                hit_txt = (
                    f"🚨 [趨勢0050] 觸及 +1R 保本底線（{eff_def:.2f}）："
                    f"13:15 全數賣出 {shares:,} 股"
                )
                hold_txt = (
                    f"🟡 [趨勢0050] 階段二｜+1R 保本（最高 +{max_r:.2f}R｜1R={rps:.2f}）："
                    f"盤前掛 {eff_def:.2f} 元保本智慧單，全倉續抱衝刺 +2R"
                )
            else:
                eff_def = init_stp
                hit_txt = (
                    f"🚨 [趨勢0050] 觸發鎖定停損（跌破 {eff_def:.2f}）："
                    f"13:15 全數賣出 {shares:,} 股"
                )
                hold_txt = (
                    f"🛡️ [趨勢0050] 階段一｜初始防守（最高 +{max_r:.2f}R｜1R={rps:.2f}｜起算 {track_dt_str or '-'}）："
                    f"13:15 嚴守停損 {eff_def:.2f} 元"
                )
            if not fresh_info["is_fresh"]:
                action = (
                    f"⏸️ 行情過期／待確認（{fresh_info['reason']}）："
                    f"暫停輸出確定買賣指令（參考防守 {eff_def:.2f} 元）"
                )
            else:
                action = hit_txt if curr_c < eff_def else hold_txt

        row = {
            "代號": "0050",
            "名稱": disp_name,
            "策略標籤": strat_tag,
            "進場日期": dt_display,
            "持有股數": shares,
            "買進均價": round(buy_p, 2),
            "最新成交價": round(curr_c, 2),
            "報價狀態": fresh_info["badge"],
            "稅後未實現損益": f"{net_pnl:+,} ({net_roi:+.2f}%)",
            "鎖定初始停損": init_stp,
            "含稅損益兩平價": be_price,
            "目前有效防守價": eff_def,
            "尾盤決策指令(13:15)": action,
        }
        return row, fresh_info

    # 2) 非觀察池標的（無歷史均線）
    t_guess_ex = CODE_TO_TICKER.get(raw_code)
    matched_t = t_guess_ex if (t_guess_ex and t_guess_ex in held_stock_dfs) else next(
        (t for t in held_stock_dfs if strip_suffix(t) == raw_code),
        None,
    )
    if matched_t is None:
        fresh_info = assess_holding_quote_freshness(
            raw_code, live_map, None, latest_dt_str, is_off_hours, is_pre_open
        )
        fb_stop = round_tw_tick(
            locked_stp if locked_stp > 0 else buy_p * 0.95,
            mode="floor",
        )
        live_c = (
            float(live_map[raw_code]["Close"])
            if raw_code in live_map and float(live_map[raw_code].get("Close", 0) or 0) > 0
            else None
        )
        eval_px = live_c if live_c else buy_p
        s_det = calc_sell_detail(raw_code, eval_px, shares)
        net_pnl = s_det["net_proceeds"] - buy_cost
        net_roi = (net_pnl / buy_cost * 100.0) if buy_cost > 0 else 0.0
        if not fresh_info["is_fresh"]:
            action = (
                f"⏸️ 行情過期／待確認（{fresh_info['reason']}）："
                "暫停輸出確定買賣指令，請刷新報價或人工核對"
            )
        else:
            action = "⚠️ 非觀察池標的（缺歷史 20MA 均線），請人工核對停損與均線"
        row = {
            "代號": raw_code,
            "名稱": disp_name,
            "策略標籤": strat_tag,
            "進場日期": dt_display,
            "持有股數": shares,
            "買進均價": round(buy_p, 2),
            "最新成交價": round(live_c, 2) if live_c else "-",
            "報價狀態": fresh_info["badge"],
            "稅後未實現損益": f"{net_pnl:+,} ({net_roi:+.2f}%)" if live_c else "-",
            "鎖定初始停損": fb_stop,
            "含稅損益兩平價": exact_be,
            "目前有效防守價": fb_stop,
            "尾盤決策指令(13:15)": action,
        }
        return row, fresh_info

    # 3) 觀察池一般個股：v5.1 三階段全倉移動停利 + 嚴格行情新鮮度閘門
    s_name, _ = STOCK_UNIVERSE[matched_t]
    sdf = held_stock_dfs[matched_t]
    fresh_info = assess_holding_quote_freshness(
        raw_code, live_map, sdf, latest_dt_str, is_off_hours, is_pre_open
    )
    sr = sdf.iloc[-1]
    curr_c = float(sr["Close"])
    ma20 = float(sr["MA20"])

    s_det = calc_sell_detail(raw_code, curr_c, shares)
    net_pnl = s_det["net_proceeds"] - buy_cost
    net_roi = (net_pnl / buy_cost * 100.0) if buy_cost > 0 else 0.0

    if locked_stp > 0:
        init_stp = round_tw_tick(locked_stp, mode="floor")
    else:
        _, init_stp = compute_initial_stop_for_holding(
            raw_code,
            buy_p,
            first_dt_str,
            held_stock_dfs,
            etf_df,
            stock_hist_dict=stock_hist_dict,
            live_map=live_map,
            prev_trade_date=prev_trade_date,
            strategy_tag=strat_tag,
        )

    peak_p = _compute_peak_after_track(sdf, curr_c)
    rps = _resolve_rps(init_stp, include_tax_buf=False)
    max_r = (peak_p - buy_p) / rps if rps > 0 else 0.0
    be_price = max(
        exact_be,
        round_tw_tick(buy_p * CONFIG["breakeven_buffer"], mode="ceil"),
    )

    if max_r >= 2.0 and rps > 0:
        one_r_lock = round_tw_tick(buy_p + rps, mode="floor")
        ma20_floor = round_tw_tick(ma20, mode="floor")
        eff_defense = max(init_stp, be_price, one_r_lock, ma20_floor)
        hit_txt = (
            f"🚨 跌破 +2R 移動停利線（{eff_defense:.2f}｜20MA={ma20:.2f}）："
            f"13:15 全數賣出 {shares:,} 股"
        )
        hold_txt = (
            f"🟢 階段三｜+2R 主升段鎖利（最高 +{max_r:.2f}R｜1R={rps:.2f}｜起算 {track_dt_str or '-'}）："
            f"全倉沿 20MA（{ma20:.2f}）續抱，有效防守 {eff_defense:.2f} 元"
        )
    elif max_r >= 1.0 and rps > 0:
        eff_defense = max(init_stp, be_price)
        hit_txt = (
            f"🚨 觸及 +1R 保本底線（{eff_defense:.2f}）："
            f"13:15 全數賣出 {shares:,} 股"
        )
        hold_txt = (
            f"🟡 階段二｜+1R 全倉保本（最高 +{max_r:.2f}R｜1R={rps:.2f}｜起算 {track_dt_str or '-'}）："
            f"盤前掛 {eff_defense:.2f} 元保本智慧單，全倉續抱衝刺 +2R"
        )
    else:
        eff_defense = init_stp
        hit_txt = (
            f"🚨 觸發鎖定停損（跌破 {eff_defense:.2f}）："
            f"13:15 全數賣出 {shares:,} 股"
        )
        hold_txt = (
            f"🛡️ 階段一｜初始防守（最高 +{max_r:.2f}R｜1R={rps:.2f}｜起算 {track_dt_str or '-'}）："
            f"13:15 嚴守停損 {eff_defense:.2f} 元（達 +1R 自動上移保本）"
        )

    if not fresh_info["is_fresh"]:
        action = (
            f"⏸️ 行情過期／待確認（{fresh_info['reason']}）："
            f"暫停輸出確定買賣指令（參考防守 {eff_defense:.2f} 元）"
        )
    else:
        action = hit_txt if curr_c < eff_defense else hold_txt

    row = {
        "代號": raw_code,
        "名稱": s_name,
        "策略標籤": strat_tag,
        "進場日期": dt_display,
        "持有股數": shares,
        "買進均價": round(buy_p, 2),
        "最新成交價": round(curr_c, 2),
        "報價狀態": fresh_info["badge"],
        "稅後未實現損益": f"{net_pnl:+,} ({net_roi:+.2f}%)",
        "鎖定初始停損": init_stp,
        "含稅損益兩平價": be_price,
        "目前有效防守價": eff_defense,
        "尾盤決策指令(13:15)": action,
    }
    return row, fresh_info


@st.fragment(run_every=ui_refresh_sec if auto_refresh_10s else None)
def render_live_monitoring_fragment(
    kw_filter: str,
    sec_filter: str,
    only_open_sec: bool,
):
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
        slow_map,
        slow_ts,
        quote_source,
        slow_pre_open,
        slow_off_hours,
        slow_diag,
    ) = fetch_universe_slow_cached(
        tuple(sorted(extra_codes_set)),
        ttl_sec=slow_track_ttl,
    )
    (
        fast_map,
        fast_ts,
        fast_pre_open,
        fast_off_hours,
        txf_info,
        fast_diag,
    ) = fetch_core_fast_cached(
        tuple(sorted(held_codes_set)),
    )

    is_pre_open = fast_pre_open or slow_pre_open
    is_off_hours_merged = fast_off_hours and slow_off_hours

    # 先載入慢軌全池報價，再以快軌結果逐檔透過 _is_newer_or_better_quote() 合併覆蓋
    live_map = dict(slow_map)
    for k_f, v_f in fast_map.items():
        if _is_newer_or_better_quote(
            live_map.get(k_f), v_f, is_off_hours=is_off_hours_merged
        ):
            live_map[k_f] = v_f

    live_active = len(live_map) > 0 and (not is_off_hours_merged)
    if is_pre_open:
        quote_source = "盤前試撮時段（鎖定前一交易日收盤基準）"
    elif live_active and quote_source == "證交所盤後／官方日收盤":
        quote_source = "證交所／櫃買雙軌即時"

    fetch_time = fast_ts if (live_active and fast_map) else slow_ts

    fast_hit_cache = (st.session_state.get("_last_fast_ts") == fast_ts)
    slow_hit_cache = (st.session_state.get("_last_slow_ts") == slow_ts)
    st.session_state["_last_fast_ts"] = fast_ts
    st.session_state["_last_slow_ts"] = slow_ts

    with sidebar_perf_box.container():
        with st.expander("⏱️ 雙軌耗時診斷", expanded=False):
            fast_mode_lbl = "快取命中" if fast_hit_cache else "實際抓取"
            slow_mode_lbl = "快取命中" if slow_hit_cache else "實際抓取"
            st.caption(
                f"**快軌** (TTL 5s | {fast_mode_lbl}) "
                f"· 時間：`{fast_ts}` "
                f"· 命中：{fast_diag['hits']}/{fast_diag['targets']} 檔"
                f"（請求 {fast_diag['reqs']} 次／重試 {fast_diag['retried']} 批）"
                f"· 耗時：MIS `{fast_diag['mis_s']:.3f}`s"
                f"｜TXF `{fast_diag['txf_s']:.3f}`s"
                f"｜總計 `{fast_diag['total_s']:.3f}`s"
            )
            st.caption(
                f"**慢軌** (TTL {slow_track_ttl}s | {slow_mode_lbl}) "
                f"· 時間：`{slow_ts}` "
                f"· 命中：{slow_diag['hits']}/{slow_diag['targets']} 檔"
                f"· 耗時：`{slow_diag['total_s']:.3f}`s"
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

    # 櫃買指數（TPEx Index）合併即時報價並計算 5/10/20/60MA
    otc_base_df = otc_hist.copy() if not otc_hist.empty else pd.DataFrame()
    if "^TWOII" in live_map and not otc_base_df.empty:
        otc_base_df, _, _ = merge_live_bar(
            otc_base_df, live_map["^TWOII"], prev_trade_date, is_index=True
        )
    otc_df = add_indicators(otc_base_df)

    # 臺指期近月（TXF Front Month）合併即時盤價並計算 5/10/20/60MA
    txf_base_df = txf_hist.copy() if not txf_hist.empty else taiex_base.copy()
    if txf_info and not txf_base_df.empty:
        txf_base_df, _, _ = merge_live_bar(
            txf_base_df, txf_info, prev_trade_date, is_index=True
        )
    txf_df = add_indicators(txf_base_df)

    etf_base = etf_hist.copy()
    ex_div_notes = []
    if "0050" in live_map:
        etf_base, etf_gap, _ = merge_live_bar(
            etf_base, live_map["0050"], prev_trade_date, expected_date=live_taiex_dt
        )
        if etf_gap > 0:
            ex_div_notes.append(f"0050(-{etf_gap:.2f})")
    etf_df = add_indicators(etf_base)

    held_stock_dfs = {}
    held_ex_div_alerts = []
    for t_key, cdf in stock_hist_dict.items():
        c_code = strip_suffix(t_key)
        if c_code in held_codes_set:
            if c_code in live_map:
                m_c, h_gap, _ = merge_live_bar(
                    cdf, live_map[c_code], prev_trade_date, expected_date=live_taiex_dt
                )
                if h_gap > 0:
                    note_h = f"{c_code}(-{h_gap:.2f})"
                    ex_div_notes.append(note_h)
                    held_ex_div_alerts.append(note_h)
            else:
                m_c = cdf
            held_stock_dfs[t_key] = add_indicators(m_c)

    cand_bf_holdings = [normalize_holding_record(h) for h in st.session_state["saved_holdings"]]
    cand_bf_history = [normalize_trade_record(tr) for tr in st.session_state["trade_history"]]
    holdings_locked_updated = False
    for h_it in cand_bf_holdings:
        if (
            not h_it.get("進場日期")
            or float(h_it.get("初始停損價", 0.0)) <= 0
        ):
            lk_dt, lk_stp = compute_initial_stop_for_holding(
                h_it["代號"],
                float(h_it["買進均價"]),
                h_it.get("進場日期", ""),
                held_stock_dfs,
                etf_df,
                stock_hist_dict=stock_hist_dict,
                live_map=live_map,
                prev_trade_date=prev_trade_date,
                strategy_tag=h_it.get("策略標籤", "趨勢"),
            )
            if not h_it.get("進場日期"):
                h_it["進場日期"] = lk_dt
                h_it["首次進場日期"] = lk_dt
                h_it["最近加碼日期"] = h_it.get("最近加碼日期") or lk_dt
                h_it["高點追蹤起算日"] = h_it.get("高點追蹤起算日") or lk_dt
                holdings_locked_updated = True
            if float(h_it.get("初始停損價", 0.0)) <= 0:
                h_it["初始停損價"] = lk_stp
                recalc_holding_summary(h_it)
                holdings_locked_updated = True

    hist_name_updated = False
    for tr in cand_bf_history:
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

    if (
        (holdings_locked_updated or hist_name_updated)
        and st.session_state.get("_data_load_ok", True)
        and not st.session_state.get("_data_conflict", False)
    ):
        bf_sig = _state_signature(
            st.session_state["saved_base_cash"],
            cand_bf_holdings,
            cand_bf_history,
        )
        if st.session_state.get("_auto_backfill_failed_sig") != bf_sig:
            if persist_state(
                st.session_state["saved_base_cash"],
                cand_bf_holdings,
                cand_bf_history,
            ):
                st.session_state["saved_holdings"] = cand_bf_holdings
                st.session_state["trade_history"] = cand_bf_history
                st.session_state["_auto_backfill_failed_sig"] = ""
            else:
                st.session_state["_auto_backfill_failed_sig"] = bf_sig

    total_buy_cost = 0
    calc_net_stock_val = 0
    calc_unrealized_net_pnl = 0
    auto_held_sectors = []
    unrealized_rows = []

    _latest_taiex_dt_str = taiex.index[-1].strftime("%Y-%m-%d") if not taiex.empty else ""
    _tw_now_chk = datetime.datetime.now(TW_TZ)
    _hhmm_chk = _tw_now_chk.hour * 100 + _tw_now_chk.minute
    _is_off_h_chk = (_tw_now_chk.weekday() >= 5) or (_hhmm_chk < 900) or (_hhmm_chk > 1435)
    _is_pre_o_chk = is_pre_open

    holding_fresh_map = {}
    for item in st.session_state["saved_holdings"]:
        h_n = normalize_holding_record(item)
        code = h_n["代號"]
        buy_p = float(h_n["買進均價"])
        sh = int(h_n["目前持有股數"])
        if code and buy_p > 0 and sh > 0:
            b_det = get_holding_cost_summary(h_n)
            total_buy_cost += b_det["total_cost"]
            s_name = resolve_stock_name(code, live_map)

            t_guess = CODE_TO_TICKER.get(code)
            matched_t = t_guess if (t_guess and t_guess in held_stock_dfs) else next(
                (t for t in held_stock_dfs if strip_suffix(t) == code),
                None,
            )
            bar_df_u = None
            if matched_t:
                bar_df_u = held_stock_dfs[matched_t]
                latest_px = float(bar_df_u.iloc[-1]["Close"])
                sec = STOCK_UNIVERSE[matched_t][1]
                if sec not in auto_held_sectors:
                    auto_held_sectors.append(sec)
            elif code == "0050" and not etf_df.empty:
                bar_df_u = etf_df
                latest_px = float(etf_df.iloc[-1]["Close"])
            elif code in live_map and float(live_map[code].get("Close", 0) or 0) > 0:
                latest_px = float(live_map[code]["Close"])
            else:
                latest_px = buy_p

            u_fresh = assess_holding_quote_freshness(
                code, live_map, bar_df_u, _latest_taiex_dt_str, _is_off_h_chk, _is_pre_o_chk
            )
            holding_fresh_map[code] = u_fresh

            s_det = calc_sell_detail(code, latest_px, sh)
            u_pnl = s_det["net_proceeds"] - b_det["total_cost"]
            u_roi = (
                (u_pnl / b_det["total_cost"] * 100)
                if b_det["total_cost"] > 0
                else 0.0
            )

            calc_net_stock_val += s_det["net_proceeds"]
            calc_unrealized_net_pnl += u_pnl

            lots_cnt = len(h_n.get("批次") or [])
            dt_lbl = (
                f"{h_n['首次進場日期']} ({lots_cnt}批)"
                if lots_cnt > 1
                else (h_n.get("進場日期") or "-")
            )
            unrealized_rows.append(
                {
                    "代號": code,
                    "名稱": s_name,
                    "策略標籤": h_n.get("策略標籤", "趨勢"),
                    "進場日期": dt_lbl,
                    "持有股數": sh,
                    "買進均價": round(buy_p, 2),
                    "買進手續費": b_det["fee"],
                    "買進總成本": b_det["total_cost"],
                    "最新市價": round(latest_px, 2),
                    "報價狀態": u_fresh["badge"],
                    "預估賣出稅費": s_det["total_deduct"],
                    "預估稅後淨現值": s_det["net_proceeds"],
                    "稅後未實現損益": u_pnl,
                    "稅後報酬率(%)": round(u_roi, 2),
                }
            )

    fixed_base_cash = int(st.session_state["saved_base_cash"])
    total_realized_pnl = sum(
        int(x.get("稅後已實現損益", 0))
        for x in st.session_state["trade_history"]
        if x.get("類別") == "賣出"
    )
    realized_account_capital = fixed_base_cash + total_realized_pnl
    cash_avail = max(0, realized_account_capital - total_buy_cost)
    total_equity = cash_avail + calc_net_stock_val
    latest_dt_ts = taiex.index[-1]
    latest_dt = latest_dt_ts.strftime("%Y-%m-%d")
    idx = taiex.iloc[-1]
    live_tick_time = live_map.get("^TWII", {}).get("time", "")

    bull_switch = (
        (idx["Close"] > idx["MA5"])
        and (idx["Close"] > idx["MA10"])
        and (idx["Close"] > idx["MA20"])
        and (idx["MA5"] > idx["MA10"])
    )
    otc_bench = compute_synthetic_otc_benchmark(
        stock_hist_dict=stock_hist_dict,
        live_map=live_map,
        prev_trade_date=prev_trade_date,
        vec=universe_vectors,
    )
    if not otc_df.empty and len(otc_df) >= 20:
        _or = otc_df.iloc[-1]
        otc_bull = bool(
            (_or["Close"] > _or["MA5"])
            and (_or["Close"] > _or["MA10"])
            and (_or["Close"] > _or["MA20"])
            and (_or["MA5"] > _or["MA10"])
        )
    else:
        otc_bull = bool(otc_bench["bull"])
    tw_only_defense = bool(bull_switch and (not otc_bull))
    risk_mult = 0.75 if tw_only_defense else 1.0

    base_risk_1r = total_equity * CONFIG["risk_per_trade_pct"]
    risk_1r = base_risk_1r * risk_mult
    max_pos_amt = total_equity * CONFIG["max_pos_pct"]

    held_sectors = sorted(
        list(set(auto_held_sectors) | set(manual_held_sectors))
    )

    _tw_q_snap = live_map.get("^TWII", {})
    _tw_src_snap = str(_tw_q_snap.get("source", "")).strip()
    _taiex_is_fresh = True
    _taiex_fresh_reason = ""
    if taiex.empty or len(taiex) < 20:
        _taiex_is_fresh = False
        _taiex_fresh_reason = "加權指數歷史 K 線不足 20 根，無法判定均線多空"
    elif (not is_off_hours_merged) and (not is_pre_open):
        if _tw_src_snap == "歷史收盤備援":
            _taiex_is_fresh = False
            _taiex_fresh_reason = "盤中加權指數僅取得歷史收盤備援，尚未取得即時報價"
        elif _norm_date_str(_tw_q_snap.get("date")) < latest_dt:
            _taiex_is_fresh = False
            _taiex_fresh_reason = f"加權指數報價日期 ({_tw_q_snap.get('date')}) 落後基準日 {latest_dt}"

    _rebound_0050_info = detect_taiex_rebound_0050(taiex, etf_df)
    _today_s_snap = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d")
    _opened_today_codes = sorted(
        list(
            {
                strip_suffix(h["代號"])
                for h in st.session_state["saved_holdings"]
                if _norm_date_str(h.get("首次進場日期") or h.get("進場日期", "")) == _today_s_snap
            }
            | {
                strip_suffix(t["代號"])
                for t in st.session_state["trade_history"]
                if _norm_date_str(t.get("交易日期", "")) == _today_s_snap
                and t.get("類別") == "買進"
            }
        )
    )

    st.session_state["live_snapshot"] = {
        "taiex_df": taiex,
        "otc_df": otc_df,
        "etf_df": etf_df,
        "held_stock_dfs": held_stock_dfs,
        "live_map": live_map,
        "prev_trade_date": prev_trade_date,
        "latest_dt": latest_dt,
        "latest_dt_ts": latest_dt_ts,
        "total_buy_cost": total_buy_cost,
        "calc_unrealized_net_pnl": calc_unrealized_net_pnl,
        "unrealized_rows": unrealized_rows,
        "cash_avail": int(cash_avail),
        "total_equity": int(total_equity),
        "realized_account_capital": int(realized_account_capital),
        "max_pos_amt": float(max_pos_amt),
        "base_risk_1r": float(base_risk_1r),
        "risk_1r": float(risk_1r),
        "risk_mult": float(risk_mult),
        "bull_switch": bool(bull_switch),
        "otc_bull": bool(otc_bull),
        "tw_only_defense": bool(tw_only_defense),
        "held_sectors": list(held_sectors),
        "auto_held_sectors": list(auto_held_sectors),
        "manual_held_sectors": list(manual_held_sectors),
        "taiex_is_fresh": _taiex_is_fresh,
        "taiex_fresh_reason": _taiex_fresh_reason,
        "holding_fresh_map": holding_fresh_map,
        "rebound_0050_info": _rebound_0050_info,
        "opened_today_codes": _opened_today_codes,
        "is_off_hours": bool(is_off_hours_merged),
        "is_pre_open": bool(is_pre_open),
    }

    with sidebar_metrics_box.container():
        c_s1, c_s2 = st.columns(2)
        c_s1.metric("可動用現金", f"{cash_avail:,}")
        c_s2.metric("庫存淨現值", f"{calc_net_stock_val:,}")
        st.metric(
            "帳戶預估總淨值（稅後）",
            f"{total_equity:,} 元",
            delta=f"已實現 {total_realized_pnl:+,} ｜ 未實現 {calc_unrealized_net_pnl:+,}",
        )
        c_r1, c_r2 = st.columns(2)
        if tw_only_defense:
            c_r1.metric(
                "單筆 0.75R (防禦)",
                f"{risk_1r:,.0f}",
                delta="櫃買轉弱降檔",
            )
        else:
            c_r1.metric(
                "單筆 1.0R (1.25%)",
                f"{risk_1r:,.0f}",
                delta="雙綠燈全額" if bull_switch else None,
            )
        c_r2.metric("單檔上限 (33%)", f"{max_pos_amt:,.0f}")
        actual_buy_cap = min(max_pos_amt, cash_avail)
        cap_note = (
            "（受限於剩餘現金）"
            if cash_avail < max_pos_amt
            else "（現金可買滿 33%）"
        )
        st.caption(f"💡 目前單檔實際可買上限：**{actual_buy_cap:,.0f} 元**{cap_note}")

    with sidebar_sector_lock_box.container():
        if auto_held_sectors:
            sec_str = "、".join(auto_held_sectors)
            st.warning(f"🔒 已持倉自動排除：{sec_str}")

    _tw_now_frag = datetime.datetime.now(TW_TZ)
    _hhmm_frag = _tw_now_frag.hour * 100 + _tw_now_frag.minute
    _is_off_hours_frag = (_tw_now_frag.weekday() >= 5) or (_hhmm_frag < 900) or (_hhmm_frag > 1435)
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
        held_sectors=held_sectors,
        kw_filter=kw_filter,
        sec_filter=sec_filter,
        only_open_sec=only_open_sec,
        risk_1r=risk_1r,
        max_pos_amt=max_pos_amt,
        cash_avail=cash_avail,
        tw_only_defense=tw_only_defense,
        is_off_hours=_is_off_hours_frag,
    )
    ex_div_notes.extend(vec_ex_div_notes)

    pill_cls = "badge-live" if live_active else "badge-eod"
    tick_suffix = f" ({live_tick_time})" if live_tick_time else ""
    pill_txt = (
        f"🟢 {quote_source}{tick_suffix}"
        if live_active
        else f"🟡 {quote_source}"
    )
    auto_badge = f" ｜ 🔄 雙軌輪詢（核心 {ui_refresh_sec}s / 全池 {slow_track_ttl}s）" if auto_refresh_10s else ""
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

    top_c1, top_c2 = st.columns([5, 1])
    with top_c1:
        st.markdown(
            f"""
            <div class="terminal-banner">
                <div class="terminal-title">📈 台股順勢波段量化終端 <span style="font-size:0.95rem; color:#38bdf8;">v7.4 Pro（含C組櫃買輔助濾網）</span></div>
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
            help="僅清除快軌、慢軌即時報價與台指期盤中快取，保留盤後官方收盤與休市快取以加速刷新；若需強制重抓全市場官方基期請按左側重載按鈕。",
        ):
            fetch_core_fast_cached.clear()
            _clear_slow_quote_caches()
            _fetch_taifex_txf_active_cached.clear()
            st.rerun()

    if held_ex_div_alerts:
        st.warning(
            f"✂️ **庫存標的除息偵測提醒（{', '.join(held_ex_div_alerts)}）**："
            "歷史均線已自動扣除除息缺口，但帳本中的「買進均價」與「鎖定初始停損價」"
            "請依實際配息金額人工核對是否需要調整！"
        )

    if gap_fill_stocks:
        st.warning(
            f"🛡️ 偵測到 {len(gap_fill_stocks)} 檔個股尚未同步至基準交易日 {latest_dt}"
            f"（已排除於雷達與觀察池外，避免舊價誤導）："
            f"{', '.join(gap_fill_stocks[:12])}"
            + (" ..." if len(gap_fill_stocks) > 12 else "")
            + "。若持續未補齊，請點擊「⚡ 立即刷新報價」或左側「🗄️ 重載 200 檔歷史日線基期」。"
        )

    # ==============================================================
    # 大盤三列渲染函式與呼叫區塊（加權主卡 ＋「櫃買與臺指期明細」展開區）
    # ==============================================================
    def _render_market_grid_row(
        primary_card: tuple,
        status_card: tuple,
        ma_cards: tuple,
        is_sub_row: bool = False,
    ):
        marker_cls = "mkt-grid-marker mkt-grid-sub" if is_sub_row else "mkt-grid-marker mkt-grid-main"
        st.markdown(f'<span class="{marker_cls}"></span>', unsafe_allow_html=True)
        c1, c2, c3, c4, c5, c6 = st.columns(6)
        c1.metric(primary_card[0], primary_card[1], primary_card[2])
        c2.metric(status_card[0], status_card[1], status_card[2])
        c3.metric("5MA (週線)", ma_cards[0])
        c4.metric("10MA (雙週線)", ma_cards[1])
        c5.metric("20MA (月線)", ma_cards[2])
        c6.metric("60MA (季線)", ma_cards[3])

    def _render_market_dashboard_three_rows():
        # 第 1 列：加權指數主卡區（TAIEX）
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

        _render_market_grid_row(
            primary_card=(
                "加權指數 (TAIEX)",
                f"{idx['Close']:,.2f}",
                f"{idx_chg:+.2f} ({idx_chg_pct:+.2f}%)",
            ),
            status_card=(
                "大盤多空位階",
                "🟢 多頭綠燈" if bull_switch else "🔴 偏空紅燈",
                f"距月線 {taiex_bias20:+.2f}%",
            ),
            ma_cards=(
                f"{idx['MA5']:,.2f}",
                f"{idx['MA10']:,.2f}",
                f"{idx['MA20']:,.2f}",
                f"{idx['MA60']:,.2f}",
            ),
            is_sub_row=False,
        )

        # 組合展開列即時摘要標題（預設收合僅顯示加權主卡，點擊展開櫃買與臺指期明細）
        if not otc_df.empty:
            _otc_sum_px = f"櫃買 {float(otc_df.iloc[-1]['Close']):,.2f}"
        else:
            _otc_sum_px = f"櫃買基準 {otc_bench['close']:,.2f}"
        _otc_sum_light = "🟢" if otc_bull else "🔴"

        if txf_info and float(txf_info.get("price", 0)) > 0:
            _txf_sum_px = f"{txf_info['name']}({txf_info['session']}) {float(txf_info['price']):,.0f}"
        elif not txf_df.empty:
            _txf_sum_px = f"臺指期 {float(txf_df.iloc[-1]['Close']):,.0f}"
        else:
            _txf_sum_px = "臺指期 暫無報價"

        expander_label = (
            f"📊 櫃買與臺指期明細（{_otc_sum_light} {_otc_sum_px} ｜ {_txf_sum_px}）"
        )
        with st.expander(expander_label, expanded=False):
            # 第 2 列：櫃買指數 (TPEx)
            if not otc_df.empty:
                otc_idx = otc_df.iloc[-1]
                twoii_live = live_map.get("^TWOII", {})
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
                otc_chg_v = float(otc_idx["Close"]) - otc_official_prev
                otc_chg_p = (
                    (otc_chg_v / otc_official_prev * 100.0)
                    if otc_official_prev > 0
                    else 0.0
                )
                otc_bias20 = (
                    ((float(otc_idx["Close"]) - float(otc_idx["MA20"])) / float(otc_idx["MA20"]) * 100.0)
                    if float(otc_idx["MA20"]) > 0
                    else 0.0
                )
                _render_market_grid_row(
                    primary_card=(
                        "櫃買指數 (TPEx)",
                        f"{otc_idx['Close']:,.2f}",
                        f"{otc_chg_v:+.2f} ({otc_chg_p:+.2f}%)",
                    ),
                    status_card=(
                        "櫃買濾網燈號",
                        (
                            ("🟢 相對抗跌 (0R 禁開)" if otc_bull else "🔴 轉弱 (0R 禁開)")
                            if not bull_switch
                            else ("🟢 多頭 (1.0R)" if otc_bull else "🔴 轉弱 (0.75R)")
                        ),
                        f"距月線 {otc_bias20:+.2f}%",
                    ),
                    ma_cards=(
                        f"{otc_idx['MA5']:,.2f}",
                        f"{otc_idx['MA10']:,.2f}",
                        f"{otc_idx['MA20']:,.2f}",
                        f"{otc_idx['MA60']:,.2f}",
                    ),
                    is_sub_row=True,
                )
            else:
                _render_market_grid_row(
                    primary_card=(
                        f"櫃買基準 ({TOTAL_OTC}檔合成)",
                        f"{otc_bench['close']:,.2f}",
                        f"{otc_bench['chg_pct']:+.2f}%",
                    ),
                    status_card=(
                        "櫃買濾網燈號",
                        (
                            ("🟢 相對抗跌 (0R 禁開)" if otc_bull else "🔴 轉弱 (0R 禁開)")
                            if not bull_switch
                            else ("🟢 多頭 (1.0R)" if otc_bull else "🔴 轉弱 (0.75R)")
                        ),
                        f"{TOTAL_OTC}檔 .TWO 等權",
                    ),
                    ma_cards=(
                        f"{otc_bench['ma5']:,.2f}",
                        f"{otc_bench['ma10']:,.2f}",
                        f"{otc_bench['ma20']:,.2f}",
                        "載入中",
                    ),
                    is_sub_row=True,
                )

            # 第 3 列：臺指期近月 (TXF)
            if not txf_df.empty:
                txf_idx = txf_df.iloc[-1]
                txf_price = float(txf_info["price"]) if txf_info else float(txf_idx["Close"])
                txf_diff_v = (
                    float(txf_info["diff"])
                    if txf_info
                    else (float(txf_idx["Close"]) - float(txf_idx["Prev_Close"]))
                )
                txf_prev_ref = txf_price - txf_diff_v
                txf_diff_p = (txf_diff_v / txf_prev_ref * 100.0) if txf_prev_ref > 0 else 0.0
                txf_title = (
                    f"{txf_info['name']} ({txf_info['session']})"
                    if txf_info
                    else "臺指期近月 (收盤)"
                )
                spread = txf_price - float(idx["Close"])
                spread_pct = (spread / float(idx["Close"]) * 100.0) if float(idx["Close"]) > 0 else 0.0
                spread_label = "正價差" if spread >= 0 else "逆價差"

                _render_market_grid_row(
                    primary_card=(
                        txf_title,
                        f"{txf_price:,.0f}",
                        f"{txf_diff_v:+.0f} ({txf_diff_p:+.2f}%)",
                    ),
                    status_card=(
                        "期現貨價差",
                        f"{spread:+.0f} 點",
                        f"{spread_label} ({spread_pct:+.2f}%)",
                    ),
                    ma_cards=(
                        f"{txf_idx['MA5']:,.0f}",
                        f"{txf_idx['MA10']:,.0f}",
                        f"{txf_idx['MA20']:,.0f}",
                        f"{txf_idx['MA60']:,.0f}",
                    ),
                    is_sub_row=True,
                )
            else:
                _render_market_grid_row(
                    primary_card=("臺指期近月", "暫無報價", "連線逾時"),
                    status_card=("期現貨價差", "-", "待報價同步"),
                    ma_cards=("-", "-", "-", "-"),
                    is_sub_row=True,
                )

    # 呼叫大盤三列渲染函式
    _render_market_dashboard_three_rows()

    if is_pre_open:
        st.info(
            "⏳ **目前為盤前模擬試撮時段（08:30～08:59）**："
            "已啟動時間閘門鎖定前一交易日收盤基準，避免試撮假單造成誤判；將於 **09:00 正式開盤**自動切換盤中即時報價。"
        )

    otc_light = "🟢 多頭" if otc_bull else "🔴 轉弱"
    taiex_chk_str = format_ma_checklist(idx)
    taiex_status_line = f"加權檢核：<code>{taiex_chk_str}</code>"
    if not otc_df.empty:
        _or_b = otc_df.iloc[-1]
        otc_chk_str = format_ma_checklist(_or_b)
        otc_status_line = (
            f"櫃買指數（TPEx）：<b>{otc_light}</b> ｜ 點位 <b>{_or_b['Close']:.2f}</b>"
            f" ｜ 5MA {_or_b['MA5']:.2f} / 10MA {_or_b['MA10']:.2f} / 20MA {_or_b['MA20']:.2f} / 60MA {_or_b['MA60']:.2f}"
            f"（檢核：<code>{otc_chk_str}</code>｜{otc_bench['count'] or TOTAL_OTC}檔合成：{otc_bench['close']:.2f}）"
        )
    else:
        _bc, _m5, _m10, _m20 = (
            otc_bench["close"],
            otc_bench["ma5"],
            otc_bench["ma10"],
            otc_bench["ma20"],
        )
        otc_chk_str = (
            f"5MA{'✓' if _bc > _m5 else '✗'}｜10MA{'✓' if _bc > _m10 else '✗'}｜"
            f"20MA{'✓' if _bc > _m20 else '✗'}｜5>10{'✓' if _m5 > _m10 else '✗'}"
        )
        otc_status_line = (
            f"櫃買基準（{otc_bench['count']} 檔 .TWO 合成）：<b>{otc_light}</b> "
            f"｜ 指數 <b>{otc_bench['close']:.2f}</b>（{otc_bench['chg_pct']:+.2f}%）"
            f"｜ 5MA {otc_bench['ma5']:.2f} / 10MA {otc_bench['ma10']:.2f} / 20MA {otc_bench['ma20']:.2f}"
            f"（檢核：<code>{otc_chk_str}</code>）"
        )

    if bull_switch and otc_bull:
        regime_tag = "雙綠燈 1.0R 全池開放"
        st.markdown(
            f"""
            <div class="regime-box regime-bull">
                <b>🟢 大盤綠燈 ＋ 🟢 櫃買基準綠燈 ➔ 雙綠燈全攻模式（單筆風險 1.0R｜全池 200 檔開放）</b><br>
                加權指數與櫃買基準同步站上 5MA / 10MA / 20MA 且 5MA &gt; 10MA ➔ 開放上市 <code>.TW</code> 與上櫃 <code>.TWO</code> 全池五道濾網開倉（每日限新開 1 倉、同細分族群限持 1 檔）。<br>
                <span style="font-size:0.86rem; opacity:0.92;">📊 {taiex_status_line} ｜ {otc_status_line}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
    elif bull_switch and not otc_bull:
        regime_tag = "櫃買轉弱 0.75R 上市防禦"
        st.markdown(
            f"""
            <div class="regime-box regime-defense">
                <b>🟢 大盤綠燈 ＋ 🔴 櫃買基準轉弱 ➔ C 組輔助濾網：切換權值／上市防禦模式（單筆風險降為 0.75R｜僅限上市 <code>.TW</code> 開倉）</b><br>
                加權指數維持多頭排列，但櫃買基準跌破短中期均線或 5MA &le; 10MA ➔ 自動過濾排除上櫃 <code>.TWO</code> 開倉並將單筆風險降檔至 <b>0.75R</b>（每日限新開 1 倉、同細分族群限持 1 檔）。<br>
                <span style="font-size:0.86rem; opacity:0.92;">📊 {taiex_status_line} ｜ {otc_status_line}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        regime_tag = "大盤紅燈 嚴禁開倉"
        st.markdown(
            f"""
            <div class="regime-box regime-bear">
                <b>🔴 大盤多頭開關關閉（全面空手抱現金觀望｜嚴禁新開倉）</b><br>
                加權指數未同時站上短中期均線或 5MA 未大於 10MA ➔ 嚴禁買進任何個股或逆勢搶反彈，保留現金靜待大盤重回多頭排列。<br>
                <span style="font-size:0.86rem; opacity:0.92;">📊 {taiex_status_line} ｜ {otc_status_line}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if enable_rebound_0050:
            reb_info = detect_taiex_rebound_0050(taiex, etf_df)
            if reb_info["triggered"]:
                st.info(
                    f"⚡ **選配觀察｜0050 破底翻短線搶反彈訊號出現**：{reb_info['summary']}。"
                    "若手動買進請於庫存登記將策略標籤選為 `搶反彈0050`，出場監控將改守 15日低點 / +1R 保本（預設紀律仍建議空手抱現金）。"
                )
            else:
                st.caption(f"⚡ 選配觀察｜0050 搶反彈條件未齊：{reb_info['summary']}")

    _tw_q = live_map.get("^TWII", {})
    _otc_q = live_map.get("^TWOII", {})
    _e50_q = live_map.get("0050", {})
    _e50_px = f"{float(_e50_q['Close']):.2f}" if _e50_q.get("Close") else "缺"
    _tw_info = f"{_tw_q.get('date', '-')} {_tw_q.get('time', '-')}（{_tw_q.get('source', '歷史備援')}）"
    _otc_info = f"{_otc_q.get('date', '-')} {_otc_q.get('time', '-')}（{_otc_q.get('source', '歷史/合成備援')}）"
    _e50_info = f"{_e50_px} {_e50_q.get('date', '-')} {_e50_q.get('time', '-')}（{_e50_q.get('source', '歷史備援')}）"
    _fast_tag = "快取" if fast_hit_cache else "更新"
    _slow_tag = "快取" if slow_hit_cache else "掃描"
    st.caption(
        f"🔎 核心報價核對｜加權：{_tw_info}｜櫃買：{_otc_info}｜0050：{_e50_info}"
    )
    st.caption(
        f"⏱️ 雙軌排程狀態｜週期：核心 {ui_refresh_sec}s (TTL 5s) / 全池 {slow_track_ttl}s"
        f"｜快軌更新：`{fast_ts}`（{_fast_tag} {fast_diag['total_s']:.2f}s）"
        f"｜全池掃描：`{slow_ts}`（{_slow_tag} {slow_diag['total_s']:.2f}s）"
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
        f"🎯 選股雷達（Stage 1）：{TOTAL_UNIVERSE} 檔主流標的五道濾網掃描",
        f"強制對齊大盤交易日 ({latest_dt}) ｜ {regime_tag} ｜ 排序：近 20 日報酬率 (ROC_20)",
    )

    today_str = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d")
    opened_today = sorted(
        list(
            {
                f"{h['代號']} {resolve_stock_name(h['代號'], live_map)}"
                for h in st.session_state["saved_holdings"]
                if str(h.get("進場日期", "")).strip() == today_str
            }
            | {
                f"{t['代號']} {resolve_stock_name(t['代號'], live_map)}"
                for t in st.session_state["trade_history"]
                if str(t.get("交易日期", "")).strip() == today_str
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
        "最新成交價": st.column_config.NumberColumn("最新成交價", format="%.2f"),
        "漲跌幅(%)": st.column_config.NumberColumn("漲跌幅(%)", format="%.2f"),
        "20日報酬(%)": st.column_config.NumberColumn("20日報酬(%)", format="%.2f"),
        "10MA乖離(%)": st.column_config.NumberColumn("10MA乖離(%)", format="%.2f"),
        "60MA乖離(%)": st.column_config.NumberColumn("60MA乖離(%)", format="%.2f"),
        "20日均量(張)": st.column_config.NumberColumn("20日均量(張)", format="%d"),
        "初始停損價": st.column_config.NumberColumn("初始停損價", format="%.2f"),
        "停損距離(%)": st.column_config.NumberColumn("停損距離(%)", format="%.2f"),
        "建議股數": st.column_config.NumberColumn("建議股數", format="%d"),
        "預估手續費": st.column_config.NumberColumn("預估手續費", format="%d"),
        "含費總扣款": st.column_config.NumberColumn("含費總扣款", format="%d"),
    }

    st.markdown(f"##### ✅ 完全通過五道濾網之合格候選股（共 {len(passed_rows)} 檔）")
    if passed_rows:
        df_pass = pd.DataFrame(passed_rows)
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
        df_watch = pd.DataFrame(watch_rows)
        st.dataframe(
            df_watch,
            width="stretch",
            hide_index=True,
            column_config=stage2_col_cfg,
            key="df_stage2_watch",
        )
    else:
        st.caption("目前篩選條件下無準候選觀察標的。")

    render_stage_header(
        "⚖️ 移動停利監控（Stage 2）：v5.1 三階段全倉移動停利決策",
        "13:15 尾盤決策優先順序：先執行出場，再評估開新倉（未達+1R守停損 ｜ +1R全倉保本 ｜ +2R全倉沿20MA鎖利）",
    )

    h_m1, h_m2, h_m3, h_m4 = st.columns(4)
    h_m1.metric("目前持有檔數", f"{len(st.session_state['saved_holdings'])} 檔")
    h_m2.metric("庫存投入總成本", f"{total_buy_cost:,} 元")
    h_m3.metric("庫存稅後淨現值", f"{calc_net_stock_val:,} 元")
    h_m4.metric("庫存稅後未實現損益", f"{calc_unrealized_net_pnl:+,} 元")

    exit_results = []
    stale_holding_msgs = []
    for item in st.session_state["saved_holdings"]:
        _row_ex, _f_info = _evaluate_exit_decision_row(
            item=item,
            live_map=live_map,
            held_stock_dfs=held_stock_dfs,
            etf_df=etf_df,
            stock_hist_dict=stock_hist_dict,
            prev_trade_date=prev_trade_date,
            latest_dt_str=latest_dt,
            is_off_hours=is_off_hours_merged,
            is_pre_open=is_pre_open,
        )
        exit_results.append(_row_ex)
        if not _f_info["is_fresh"]:
            stale_holding_msgs.append(
                f"{_row_ex['代號']} {_row_ex['名稱']}（{_f_info['reason']}）"
            )

    if stale_holding_msgs:
        st.warning(
            f"⏸️ **偵測到 {len(stale_holding_msgs)} 檔持倉行情過期或待確認，已暫停輸出確定買賣指令**："
            f"{'、'.join(stale_holding_msgs)}"
        )

    if exit_results:
        import html as _html

        _price_cols = {
            "買進均價",
            "最新成交價",
            "鎖定初始停損",
            "含稅損益兩平價",
            "目前有效防守價",
        }
        _left_cols = {"代號", "名稱", "策略標籤", "進場日期", "報價狀態"}
        _cols = list(exit_results[0].keys())
        _th_cells = []
        for _c in _cols:
            _th_cls = (
                "exit-col-action"
                if "指令" in str(_c)
                else ("exit-col-left" if _c in _left_cols else "exit-col-num")
            )
            _th_cells.append(f'<th class="{_th_cls}">{_html.escape(str(_c))}</th>')
        _thead = "".join(_th_cells)

        _tbody_rows = []
        for _row in exit_results:
            _act_txt = str(_row.get("尾盤決策指令(13:15)", ""))
            if "⏸️" in _act_txt or "行情過期" in _act_txt or "盤前" in _act_txt:
                _row_cls = "exit-row-stale"
            elif "🚨" in _act_txt or "跌破" in _act_txt or "觸及" in _act_txt:
                _row_cls = "exit-row-danger"
            elif "階段二" in _act_txt or "🟡" in _act_txt:
                _row_cls = "exit-row-warn"
            else:
                _row_cls = "exit-row-normal"
            _tds = []
            for _c in _cols:
                _v = _row.get(_c, "-")
                if _c in _price_cols:
                    try:
                        _fv = float(_v)
                        _txt = f"{_fv:.2f}" if math.isfinite(_fv) else "-"
                    except Exception:
                        _txt = "-" if _v is None else str(_v)
                elif _c == "持有股數":
                    try:
                        _txt = f"{int(round(float(_v))):,}"
                    except Exception:
                        _txt = str(_v)
                else:
                    _txt = "-" if _v is None else str(_v)
                _td_cls = (
                    "exit-col-action"
                    if "指令" in str(_c)
                    else ("exit-col-left" if _c in _left_cols else "exit-col-num")
                )
                _tds.append(f'<td class="{_td_cls}">{_html.escape(_txt)}</td>')
            _row_html = "".join(_tds)
            _tbody_rows.append(f'<tr class="{_row_cls}">{_row_html}</tr>')

        _tbody_html = "".join(_tbody_rows)
        _table_html = (
            "<style>"
            ".exit-wrap{width:100%;overflow-x:auto;border:1px solid #35322c;border-radius:8px;margin:4px 0 8px 0;background:#111110;}"
            ".exit-tbl{width:100%;border-collapse:collapse;font-size:13.2px;line-height:1.45;color:#f3f4f6;}"
            ".exit-tbl th{background:#23211e;color:#d1d5db;font-weight:600;padding:9px 9px;border-bottom:1px solid #3f3b34;text-align:center;white-space:nowrap;}"
            ".exit-tbl th.exit-col-action{text-align:left;}"
            ".exit-tbl td{padding:9px 9px;border-bottom:1px solid #2b2925;vertical-align:middle;}"
            ".exit-col-left{text-align:left;white-space:nowrap;}"
            ".exit-col-num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;}"
            ".exit-col-action{text-align:left;white-space:normal;word-break:break-word;min-width:250px;}"
            ".exit-row-normal{background:#121210;}"
            ".exit-row-warn{background:rgba(180,120,20,0.16);}"
            ".exit-row-danger{background:rgba(200,50,50,0.20);}"
            ".exit-row-stale{background:rgba(120,130,145,0.22);color:#e5e7eb;}"
            "</style>"
            '<div class="exit-wrap"><table class="exit-tbl">'
            f"<thead><tr>{_thead}</tr></thead>"
            f"<tbody>{_tbody_html}</tbody>"
            "</table></div>"
        )
        st.markdown(_table_html, unsafe_allow_html=True)
    else:
        st.info("目前帳戶空手，尚無持有部位需要出場檢核。")


render_live_monitoring_fragment(
    kw_filter_val, sec_filter_val, only_open_sec_val
)


### ==========================================================
### 9. 互動編輯與帳本工作區（獨立於雙軌自動輪詢外，確保打字輸入零中斷）
### ==========================================================
def validate_buy_order_rules(
    c_clean: str,
    dt_str: str,
    b_price: float,
    b_shares: int,
    b_stop_manual: float,
    b_strat_tag: str,
    snap: dict,
    holdings: list,
    trade_history: list,
    etf_df: pd.DataFrame,
    held_stock_dfs: dict,
    stock_hist_dict: dict,
    live_map: dict,
    prev_trade_date,
    enable_rebound_0050: bool,
) -> dict:
    """強制檢核大盤、每日開倉、族群、資金（現金＋33%單檔上限）與 1R 風險限制"""
    errors = []
    warnings = []
    tw_today = datetime.datetime.now(TW_TZ).date()

    if not st.session_state.get("_data_load_ok", True):
        errors.append("存檔讀取異常鎖定中，禁止新增交易。")
    if st.session_state.get("_data_conflict", False):
        errors.append("存檔處於版本衝突鎖定狀態，請先重新載入最新存檔。")

    if not c_clean or not re.match(r"^[0-9A-Za-z]{4,6}$", c_clean):
        errors.append("請輸入有效的股票代號（4～6 碼英數，例如 2330 或 0050）。")
    if b_price <= 0:
        errors.append("買進成交均價必須大於 0。")
    if int(b_shares) <= 0:
        errors.append("買進股數必須大於 0。")
    try:
        b_dt_obj = datetime.date.fromisoformat(dt_str)
        if b_dt_obj > tw_today:
            errors.append(f"進場交易日（{dt_str}）不可晚於今日（{tw_today.isoformat()}）。")
    except Exception:
        errors.append(f"進場交易日格式異常：{dt_str}")

    if b_strat_tag == "搶反彈0050" and c_clean != "0050":
        errors.append("「搶反彈0050」策略標籤僅適用於 0050，一般個股請選「趨勢」。")

    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings}

    eff_tag = b_strat_tag if (c_clean == "0050" and b_strat_tag == "搶反彈0050") else "趨勢"
    bull_switch = bool(snap.get("bull_switch", False))
    tw_only_defense = bool(snap.get("tw_only_defense", False))
    taiex_is_fresh = bool(snap.get("taiex_is_fresh", True))
    taiex_fresh_reason = str(snap.get("taiex_fresh_reason", ""))
    reb_info = snap.get("rebound_0050_info") or {}
    held_sectors = set(snap.get("held_sectors") or [])
    cash_avail = int(snap.get("cash_avail", 0))
    total_equity = int(snap.get("total_equity", 0))
    max_pos_amt = float(snap.get("max_pos_amt", 0.0))
    risk_1r = float(snap.get("risk_1r", 0.0))

    existing_h = next(
        (normalize_holding_record(h) for h in holdings if strip_suffix(h.get("代號", "")) == c_clean),
        None,
    )
    matched_t = CODE_TO_TICKER.get(c_clean)
    is_otc_stock = bool(matched_t and matched_t.endswith(".TWO"))
    buy_sector = STOCK_UNIVERSE[matched_t][1] if matched_t in STOCK_UNIVERSE else ""

    # 1) 大盤與櫃買輔助濾網限制
    if not taiex_is_fresh:
        errors.append(f"大盤行情未同步（{taiex_fresh_reason}），無法驗證多空開關，禁止新買進。")
    elif not bull_switch:
        is_valid_0050_rebound = (
            c_clean == "0050"
            and eff_tag == "搶反彈0050"
            and enable_rebound_0050
            and bool(reb_info.get("triggered", False))
        )
        if not is_valid_0050_rebound:
            if c_clean == "0050" and eff_tag == "搶反彈0050":
                if not enable_rebound_0050:
                    errors.append("大盤紅燈關閉中，且側邊欄「紅燈破底翻 0050 搶反彈提示」尚未開啟，禁止買進。")
                else:
                    errors.append(f"大盤紅燈且 0050 搶反彈條件未齊（{reb_info.get('summary', '未觸發')}），禁止買進。")
            else:
                errors.append("大盤目前為紅燈關閉狀態（未同時站上 5/10/20MA 且 5MA>10MA），嚴禁新開倉。")
        else:
            warnings.append("大盤紅燈期間依「搶反彈0050」選配訊號執行，仍受資金與 1R 風險上限約束。")
    elif tw_only_defense and is_otc_stock:
        errors.append(f"櫃買基準轉弱（上市防禦模式 0.75R），禁止買進上櫃標的 {c_clean}（{matched_t}）。")

    # 2) 每日限新開 1 倉限制（同一交易日禁止買進第 2 檔不同標的）
    same_day_other_codes = set()
    for tr in trade_history:
        if (
            str(tr.get("類別", "")).strip() == "買進"
            and _norm_date_str(tr.get("交易日期", "")) == dt_str
        ):
            tc = strip_suffix(tr.get("代號", ""))
            if tc and tc != c_clean:
                same_day_other_codes.add(tc)
    for h_it in holdings:
        hc = strip_suffix(h_it.get("代號", ""))
        if not hc or hc == c_clean:
            continue
        if _norm_date_str(h_it.get("首次進場日期") or h_it.get("進場日期", "")) == dt_str:
            same_day_other_codes.add(hc)
        for lt in (h_it.get("批次") or []):
            if _norm_date_str(lt.get("進場日期", "")) == dt_str:
                same_day_other_codes.add(hc)
    if same_day_other_codes:
        other_txt = "、".join(
            f"{oc} {resolve_stock_name(oc, live_map)}" for oc in sorted(same_day_other_codes)
        )
        errors.append(f"每日開倉限制：{dt_str} 已有買進其他標的（{other_txt}），同日禁止再開第 2 倉。")

    # 3) 族群分散限制（新開倉時同細分族群限持 1 檔；既有同股加碼除外）
    if existing_h is None and buy_sector and buy_sector in held_sectors:
        errors.append(
            f"族群分散限制：細分族群「{buy_sector}」目前已有持倉或被手動鎖定，同族群限持 1 檔。"
        )
    elif existing_h is None and c_clean != "0050" and not buy_sector:
        warnings.append(f"{c_clean} 為非觀察池標的，系統無法自動驗證族群重複與趨勢濾網，請自行核對。")

    # 計算初始停損價（依進場日截斷，0050 區分趨勢與搶反彈）
    if b_stop_manual > 0:
        lock_stp = round_tw_tick(b_stop_manual, mode="floor")
    else:
        _, lock_stp = compute_initial_stop_for_holding(
            c_clean,
            b_price,
            dt_str,
            held_stock_dfs,
            etf_df,
            stock_hist_dict=stock_hist_dict,
            live_map=live_map,
            prev_trade_date=prev_trade_date,
            strategy_tag=eff_tag,
        )

    # 4) 資金限制（可動用現金 ＋ 單檔 33% 上限）
    b_det = calc_buy_detail(b_price, int(b_shares))
    new_buy_cost = int(b_det["total_cost"])
    existing_cost = int(get_holding_cost_summary(existing_h)["total_cost"]) if existing_h else 0
    combined_cost = existing_cost + new_buy_cost

    if total_equity <= 0:
        errors.append("帳戶總淨值 <= 0，禁止開倉。")
    if new_buy_cost > cash_avail:
        errors.append(
            f"可動用現金不足：此次含費總扣款 {new_buy_cost:,} 元 > 可動用現金 {cash_avail:,} 元。"
        )
    if max_pos_amt > 0 and combined_cost > max_pos_amt + 1.0:
        remain_cap = max(0, int(math.floor(max_pos_amt - existing_cost)))
        errors.append(
            f"單檔資金上限限制（33%）：買後合計成本 {combined_cost:,} 元（含既有 {existing_cost:,}）"
            f" > 上限 {max_pos_amt:,.0f} 元（目前尚可投入約 {remain_cap:,} 元）。"
        )

    # 5) 風險限制（有效停損價、停損距 <= 8.0%、單筆／加碼合計風險 <= 1.0R or 0.75R）
    if lock_stp <= 0 or lock_stp >= b_price:
        errors.append(f"初始停損價（{lock_stp:.2f}）必須大於 0 且低於買進價（{b_price:.2f}）。")
        return {
            "ok": False,
            "errors": errors,
            "warnings": warnings,
            "lock_stp": lock_stp,
            "eff_tag": eff_tag,
            "b_det": b_det,
        }

    stop_dist_pct = (b_price - lock_stp) / b_price
    if stop_dist_pct > CONFIG["max_stop_pct"] + 1e-9:
        errors.append(
            f"停損距離過大：{stop_dist_pct * 100:.2f}% > 系統上限 {CONFIG['max_stop_pct'] * 100:.1f}%。"
        )
    elif stop_dist_pct < CONFIG["min_stop_pct"] and existing_h is None and c_clean != "0050":
        warnings.append(
            f"停損距離較窄：{stop_dist_pct * 100:.2f}%（低於標準 3.5%），請確認並非過度貼近雜訊。"
        )

    if existing_h:
        old_sh = int(existing_h["目前持有股數"])
        old_p = float(existing_h["買進均價"])
        old_stp = float(existing_h.get("初始停損價", 0.0) or 0.0)
        eff_stop = lock_stp if b_stop_manual > 0 else max(old_stp, lock_stp)
        new_sh = old_sh + int(b_shares)
        new_avg_px = (old_sh * old_p + int(b_shares) * b_price) / new_sh
        est_risk = max(
            0.0,
            (new_avg_px - eff_stop) + new_avg_px * CONFIG["tax_fee_buffer"],
        ) * new_sh
        rps_single = (b_price - lock_stp) + b_price * CONFIG["tax_fee_buffer"]
        new_lot_risk = max(0.0, rps_single) * int(b_shares)
        check_risk = max(est_risk, new_lot_risk)
    else:
        eff_stop = lock_stp
        rps_single = (b_price - lock_stp) + b_price * CONFIG["tax_fee_buffer"]
        est_risk = max(0.0, rps_single) * int(b_shares)
        check_risk = est_risk

    if risk_1r > 0 and check_risk > risk_1r + 1.0:
        r_label = "0.75R 防禦上限" if tw_only_defense else "1.0R 上限"
        rps_for_cap = max(0.01, (b_price - lock_stp) + b_price * CONFIG["tax_fee_buffer"])
        max_sh_by_risk = int(math.floor(risk_1r / rps_for_cap))
        errors.append(
            f"單筆風險超限：預估風險 {check_risk:,.0f} 元 > {r_label} {risk_1r:,.0f} 元"
            f"（依此價位與停損 {lock_stp:.2f}，單筆風險上限約可買 {max_sh_by_risk:,} 股）。"
        )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "lock_stp": lock_stp,
        "eff_stop": eff_stop,
        "eff_tag": eff_tag,
        "b_det": b_det,
        "est_risk": est_risk,
        "stop_dist_pct": stop_dist_pct,
    }


def _apply_trade_delete_to_holdings(
    target_tr: dict,
    norm_holdings: list,
    remaining_hist: list,
    live_map: dict,
) -> tuple:
    """刪除單筆交易後精準同步持倉批次（回傳 (ok, new_holdings, err_msg, warn_msg)）"""
    tr_code = strip_suffix(target_tr.get("代號", ""))
    tr_side = str(target_tr.get("類別", "")).strip()
    tr_sh = int(round(float(target_tr.get("股數", 0) or 0)))
    tr_px = float(target_tr.get("成交均價", 0.0) or 0.0)
    tr_dt = _norm_date_str(target_tr.get("交易日期", ""))
    tr_id = str(target_tr.get("交易ID", "")).strip()
    tr_nm = str(target_tr.get("名稱", "")).strip() or resolve_stock_name(tr_code, live_map)
    tr_cost = int(round(float(target_tr.get("買進成本", 0) or 0)))
    tr_tag = str(target_tr.get("策略標籤", "趨勢")).strip()
    if tr_code != "0050" or tr_tag not in ("趨勢", "搶反彈0050"):
        tr_tag = "趨勢"

    new_holdings = [normalize_holding_record(h) for h in norm_holdings]
    match_i = next(
        (k for k, h in enumerate(new_holdings) if strip_suffix(h.get("代號", "")) == tr_code),
        None,
    )
    warn_msg = ""

    if tr_side == "買進" and tr_sh > 0:
        if match_i is None:
            return (
                False,
                norm_holdings,
                f"找不到 {tr_code} 目前的庫存批次（可能已賣出），請先刪除對應賣出紀錄後再刪除此買進批次。",
                "",
            )
        cur_h = new_holdings[match_i]
        lots = [normalize_lot_record(lt) for lt in (cur_h.get("批次") or [])]
        lots = [lt for lt in lots if lt is not None]

        # 優先以交易ID（批次ID）精準比對
        lot_idx = None
        if tr_id:
            lot_idx = next((i for i, lt in enumerate(lots) if lt.get("批次ID") == tr_id), None)
        if lot_idx is None:
            lot_idx = next(
                (
                    i for i, lt in enumerate(lots)
                    if _norm_date_str(lt.get("進場日期", "")) == tr_dt
                    and abs(float(lt.get("買進價", 0)) - tr_px) <= 0.02
                    and int(lt.get("原始股數", 0)) == tr_sh
                ),
                None,
            )

        if lot_idx is not None:
            target_lot = lots[lot_idx]
            if int(target_lot["剩餘股數"]) < int(target_lot["原始股數"]):
                return (
                    False,
                    norm_holdings,
                    f"⛔ 此買進批次（{tr_dt} @ {tr_px:.2f}，原 {target_lot['原始股數']:,} 股）"
                    f"已賣出部分股數（目前僅剩 {target_lot['剩餘股數']:,} 股），"
                    "請先刪除對應的賣出紀錄後再刪除此筆買進，以免 FIFO 帳務失真！",
                    "",
                )
            lots.pop(lot_idx)
            cur_h["批次"] = lots
            if not lots:
                new_holdings.pop(match_i)
            else:
                recalc_holding_summary(cur_h)
            return True, new_holdings, "", ""

        # 舊版相容：未能以批次精準對應時，若剩餘股數足夠才比例扣除並提示人工核對
        cur_sh = int(cur_h.get("目前持有股數", 0) or 0)
        if cur_sh < tr_sh:
            return (
                False,
                norm_holdings,
                f"目前僅持有 {cur_sh:,} 股，少於欲刪除買進股數 {tr_sh:,} 股，請先刪除相關賣出紀錄。",
                "",
            )
        replayed = _replay_fifo_lots_from_history(
            tr_code, remaining_hist, fallback_stop=float(cur_h.get("初始停損價", 0.0) or 0.0)
        )
        if sum(int(lt["剩餘股數"]) for lt in replayed) == (cur_sh - tr_sh):
            if not replayed:
                new_holdings.pop(match_i)
            else:
                cur_h["批次"] = replayed
                recalc_holding_summary(cur_h)
            return True, new_holdings, "", "已依剩餘交易帳本 FIFO 重新核對批次成本。"

        # 最後保底（舊資料無交易ID且歷史不全）
        if cur_sh == tr_sh:
            new_holdings.pop(match_i)
        else:
            rem_sh = cur_sh - tr_sh
            cur_cost = int(get_holding_cost_summary(cur_h)["total_cost"])
            cur_fee = int(get_holding_cost_summary(cur_h)["fee"])
            del_cost = tr_cost if tr_cost > 0 else calc_buy_detail(tr_px, tr_sh)["total_cost"]
            del_fee = int(round(float(target_tr.get("手續費", 0) or 0)))
            new_fee = max(0, cur_fee - del_fee)
            new_cost = max(0, cur_cost - del_cost)
            new_gross = max(0, new_cost - new_fee)
            new_px = round(new_gross / rem_sh, 4) if rem_sh > 0 else tr_px
            cur_h["批次"] = [
                make_buy_lot(
                    entry_date=cur_h.get("進場日期", tr_dt),
                    buy_price=new_px,
                    shares=rem_sh,
                    init_stop=float(cur_h.get("初始停損價", 0.0) or 0.0),
                    exact_gross=new_gross,
                    exact_fee=new_fee,
                )
            ]
            recalc_holding_summary(cur_h)
        warn_msg = "此為舊版無批次ID紀錄，已依差額回算剩餘成本，建議核對庫存明細。"
        return True, new_holdings, "", warn_msg

    if tr_side == "賣出" and tr_sh > 0:
        consumed_list = target_tr.get("攤銷明細")
        restored_lots = []
        if isinstance(consumed_list, list) and consumed_list:
            existing_lots = (
                [normalize_lot_record(lt) for lt in (new_holdings[match_i].get("批次") or [])]
                if match_i is not None
                else []
            )
            existing_lots = [lt for lt in existing_lots if lt is not None]
            for cl in consumed_list:
                if not isinstance(cl, dict):
                    continue
                lid = str(cl.get("批次ID", "")).strip()
                c_sh = int(round(float(cl.get("賣出股數", 0) or 0)))
                c_g = int(round(float(cl.get("分攤價金", 0) or 0)))
                c_f = int(round(float(cl.get("分攤手續費", 0) or 0)))
                if c_sh <= 0:
                    continue
                ex_lt = next((lt for lt in existing_lots if lid and lt.get("批次ID") == lid), None)
                if ex_lt is not None:
                    ex_lt["剩餘股數"] = int(ex_lt["剩餘股數"]) + c_sh
                    ex_lt["剩餘價金"] = int(ex_lt["剩餘價金"]) + c_g
                    ex_lt["剩餘手續費"] = int(ex_lt["剩餘手續費"]) + c_f
                    ex_lt["剩餘總成本"] = ex_lt["剩餘價金"] + ex_lt["剩餘手續費"]
                    ex_lt["原始股數"] = max(int(ex_lt["原始股數"]), int(ex_lt["剩餘股數"]))
                else:
                    restored_lots.append(
                        {
                            "批次ID": lid or _gen_trade_id("LOT"),
                            "進場日期": _norm_date_str(cl.get("進場日期", tr_dt)),
                            "買進價": round(float(cl.get("買進價", tr_px) or tr_px), 4),
                            "原始股數": int(cl.get("原始股數", c_sh) or c_sh),
                            "剩餘股數": c_sh,
                            "原始價金": c_g,
                            "原始手續費": c_f,
                            "原始總成本": c_g + c_f,
                            "剩餘價金": c_g,
                            "剩餘手續費": c_f,
                            "剩餘總成本": c_g + c_f,
                            "初始停損價": float(cl.get("初始停損價", 0.0) or 0.0),
                            "初始風險距": float(cl.get("初始風險距", 0.0) or 0.0),
                        }
                    )
            all_lots = existing_lots + restored_lots
            if match_i is not None:
                new_holdings[match_i]["批次"] = all_lots
                recalc_holding_summary(new_holdings[match_i])
            else:
                new_h = normalize_holding_record(
                    {
                        "代號": tr_code,
                        "名稱": tr_nm,
                        "進場日期": tr_dt,
                        "買進均價": tr_px,
                        "目前持有股數": tr_sh,
                        "初始停損價": max((float(x.get("初始停損價", 0) or 0) for x in all_lots), default=0.0),
                        "已減碼": False,
                        "策略標籤": tr_tag,
                        "批次": all_lots,
                    }
                )
                recalc_holding_summary(new_h)
                new_holdings.append(new_h)
            return True, new_holdings, "", ""

        # 舊版無攤銷明細之賣出：精準保留原紀錄「買進成本」，反算價金與手續費加總嚴格等於買進成本
        if tr_cost > 0:
            est_gross_approx = tr_cost / (1.0 + CONFIG["fee_rate"])
            est_fee = max(CONFIG["min_fee"], math.floor(est_gross_approx * CONFIG["fee_rate"]))
            est_fee = min(est_fee, max(0, tr_cost - 1))
            est_gross = tr_cost - est_fee
            est_buy_px = round(est_gross / tr_sh, 4)
        else:
            b_fb = calc_buy_detail(tr_px, tr_sh)
            est_gross, est_fee, est_buy_px = b_fb["gross"], b_fb["fee"], tr_px

        back_lot = make_buy_lot(
            entry_date=tr_dt,
            buy_price=est_buy_px,
            shares=tr_sh,
            init_stop=0.0,
            exact_gross=est_gross,
            exact_fee=est_fee,
        )
        if match_i is not None:
            cur_h = new_holdings[match_i]
            cur_lots = [normalize_lot_record(lt) for lt in (cur_h.get("批次") or [])]
            cur_lots = [lt for lt in cur_lots if lt is not None]
            cur_lots.append(back_lot)
            cur_h["批次"] = cur_lots
            recalc_holding_summary(cur_h)
        else:
            new_h = normalize_holding_record(
                {
                    "代號": tr_code,
                    "名稱": tr_nm,
                    "進場日期": tr_dt,
                    "買進均價": est_buy_px,
                    "目前持有股數": tr_sh,
                    "初始停損價": 0.0,
                    "已減碼": False,
                    "策略標籤": tr_tag,
                    "批次": [back_lot],
                }
            )
            recalc_holding_summary(new_h)
            new_holdings.append(new_h)
        warn_msg = "此為舊版無攤銷明細賣出紀錄，已保留原始買進成本回補批次，請核對進場日期與停損價。"
        return True, new_holdings, "", warn_msg

    return True, new_holdings, "", ""


snap = st.session_state.get("live_snapshot")
if not snap:
    st.warning("⚠️ 尚未取得即時行情快照，請點擊上方「⚡ 立即刷新報價」。")
    st.stop()

etf_df = snap["etf_df"]
held_stock_dfs = snap["held_stock_dfs"]
live_map = snap["live_map"]
prev_trade_date = snap["prev_trade_date"]
total_buy_cost = snap["total_buy_cost"]
calc_unrealized_net_pnl = snap["calc_unrealized_net_pnl"]
unrealized_rows = snap["unrealized_rows"]
holding_fresh_map = snap.get("holding_fresh_map") or {}

st.markdown("---")
tab1, tab2, tab_spec = st.tabs(
    [
        "📦 庫存登記與平倉執行",
        "📊 Stage 4 帳戶損益總表與買賣交易帳本",
        "📐 策略風控與費率規格",
    ]
)

with tab1:
    # 顯示買進風控閘門即時摘要
    _gate_regime = (
        "🟢 雙綠燈 (1.0R 全池)"
        if (snap.get("bull_switch") and snap.get("otc_bull"))
        else (
            "🟡 上市防禦 (0.75R 限.TW)"
            if snap.get("tw_only_defense")
            else "🔴 大盤紅燈 (禁新開倉)"
        )
    )
    _opened_t = snap.get("opened_today_codes") or []
    _quota_lbl = f"今日已開 {len(_opened_t)} 檔 ({', '.join(_opened_t)})" if _opened_t else "今日剩餘 1 倉"
    st.caption(
        f"🛡️ **下單風控閘門**：{_gate_regime} ｜ {_quota_lbl} ｜ "
        f"可用現金：**{snap.get('cash_avail', 0):,}** 元 ｜ "
        f"單檔上限(33%)：**{snap.get('max_pos_amt', 0):,.0f}** 元 ｜ "
        f"單筆風險上限：**{snap.get('risk_1r', 0):,.0f}** 元 ｜ "
        f"鎖定族群：{', '.join(snap.get('held_sectors') or ['無'])}"
    )

    col_buy, col_sell = st.columns([1, 1])
    with col_buy:
        st.markdown("#### ➕ 新倉買進登記（強制風控檢核＋逐筆批次記帳）")
        _buy_seq = int(st.session_state.get("_buy_form_seq", 0))
        with st.form(f"form_new_buy_{_buy_seq}", clear_on_submit=False):
            b_code = st.text_input("股票代號", placeholder="例如：2330 或 0050").strip()
            b_date = st.date_input(
                "進場交易日", value=datetime.datetime.now(TW_TZ).date()
            )
            b_price = st.number_input(
                "買進成交均價（元）", min_value=0.0, step=0.5, format="%.2f"
            )
            b_shares = st.number_input("買進股數（股）", min_value=0, step=100)
            b_stop_manual = st.number_input(
                "鎖定初始停損價（留 0 依進場日自動計算：趨勢取 max(5日低,20MA)／搶反彈0050 取 15日低）",
                min_value=0.0,
                step=0.5,
                format="%.2f",
            )
            b_strat_tag = st.selectbox(
                "策略標籤（0050 搶反彈時改選「搶反彈0050」，將切換專屬出場規則）",
                options=["趨勢", "搶反彈0050"],
                index=0,
            )
            sub_buy = st.form_submit_button(
                "✅ 確認買進並寫入庫存", type="primary", width="stretch"
            )

        if sub_buy:
            c_clean = strip_suffix(b_code).upper()
            dt_str = b_date.strftime("%Y-%m-%d")
            chk = validate_buy_order_rules(
                c_clean=c_clean,
                dt_str=dt_str,
                b_price=float(b_price),
                b_shares=int(b_shares),
                b_stop_manual=float(b_stop_manual),
                b_strat_tag=b_strat_tag,
                snap=snap,
                holdings=st.session_state["saved_holdings"],
                trade_history=st.session_state["trade_history"],
                etf_df=etf_df,
                held_stock_dfs=held_stock_dfs,
                stock_hist_dict=stock_hist_dict,
                live_map=live_map,
                prev_trade_date=prev_trade_date,
                enable_rebound_0050=bool(enable_rebound_0050),
            )
            if not chk["ok"]:
                err_md = (
                    "⛔ **此次買進登記已被風控規則阻擋（請修正後重送）**：\n"
                    + "\n".join(f"- {e}" for e in chk["errors"])
                )
                st.error(err_md)
            else:
                nm_str = resolve_stock_name(c_clean, live_map)
                eff_tag = chk["eff_tag"]
                lock_stp = float(chk["lock_stp"])
                b_det = chk["b_det"]
                trade_id = _gen_trade_id("BUY")

                cand_holdings = [normalize_holding_record(h) for h in st.session_state["saved_holdings"]]
                existing = next(
                    (h for h in cand_holdings if strip_suffix(h["代號"]) == c_clean),
                    None,
                )
                new_lot_rps = max(0.0, float(b_price) - lock_stp)
                new_lot = make_buy_lot(
                    entry_date=dt_str,
                    buy_price=float(b_price),
                    shares=int(b_shares),
                    init_stop=lock_stp,
                    lot_id=trade_id,
                    exact_gross=b_det["gross"],
                    exact_fee=b_det["fee"],
                    init_rps=new_lot_rps if new_lot_rps > 0 else None,
                )
                if existing:
                    old_stp = float(existing.get("初始停損價", 0.0) or 0.0)
                    lots = list(existing.get("批次") or [])
                    lots.append(new_lot)
                    existing["批次"] = lots
                    if b_stop_manual > 0:
                        existing["初始停損價"] = lock_stp
                    elif lock_stp > 0:
                        existing["初始停損價"] = max(old_stp, lock_stp)
                    if c_clean == "0050":
                        existing["策略標籤"] = eff_tag
                    recalc_holding_summary(existing, is_addon=True, addon_date=dt_str)
                    final_stp_note = float(existing.get("初始停損價", lock_stp))
                else:
                    new_h = normalize_holding_record(
                        {
                            "代號": c_clean,
                            "名稱": nm_str,
                            "進場日期": dt_str,
                            "首次進場日期": dt_str,
                            "最近加碼日期": dt_str,
                            "高點追蹤起算日": dt_str,
                            "買進均價": round(float(b_price), 4),
                            "目前持有股數": int(b_shares),
                            "初始停損價": lock_stp,
                            "初始風險距": round(new_lot_rps, 4),
                            "已減碼": False,
                            "策略標籤": eff_tag,
                            "批次": [new_lot],
                        }
                    )
                    recalc_holding_summary(new_h)
                    cand_holdings.append(new_h)
                    final_stp_note = lock_stp

                note_parts = [f"初始停損 {final_stp_note:.2f}"]
                if existing:
                    note_parts.append("加碼批次")
                if eff_tag == "搶反彈0050":
                    note_parts.append("搶反彈0050")
                cand_history = [normalize_trade_record(t) for t in st.session_state["trade_history"]] + [
                    {
                        "交易ID": trade_id,
                        "交易日期": dt_str,
                        "類別": "買進",
                        "代號": c_clean,
                        "名稱": nm_str,
                        "成交均價": round(float(b_price), 2),
                        "股數": int(b_shares),
                        "成交價金": b_det["gross"],
                        "手續費": b_det["fee"],
                        "證交稅": 0,
                        "現金流淨額": -b_det["total_cost"],
                        "買進成本": b_det["total_cost"],
                        "稅後已實現損益": 0,
                        "報酬率(%)": 0.0,
                        "策略標籤": eff_tag,
                        "初始停損價": lock_stp,
                        "備註": "｜".join(note_parts),
                    }
                ]
                if persist_state(
                    st.session_state["saved_base_cash"],
                    cand_holdings,
                    cand_history,
                ):
                    st.session_state["saved_holdings"] = cand_holdings
                    st.session_state["trade_history"] = cand_history
                    st.session_state["_buy_form_seq"] = _buy_seq + 1
                    warn_sfx = (
                        f"（提醒：{'；'.join(chk['warnings'])}）"
                        if chk.get("warnings")
                        else ""
                    )
                    _flash(
                        "success",
                        f"✅ 已買進 {c_clean} {nm_str} {int(b_shares):,} 股"
                        f"（價金 {b_det['gross']:,} + 手續費 {b_det['fee']:,} = 總扣款 {b_det['total_cost']:,} 元，停損 {final_stp_note:.2f}）。{warn_sfx}",
                    )
                    st.rerun()

    with col_sell:
        st.markdown("#### ➖ 庫存減碼／平倉賣出執行（FIFO 逐批攤銷成本與手續費）")
        holdings_list = st.session_state["saved_holdings"]
        if not holdings_list:
            st.info("目前無持有庫存可供平倉賣出。")
        else:
            opt_labels = [
                f"{h['代號']} {resolve_stock_name(h['代號'], live_map)}"
                f"（持有 {h['目前持有股數']:,} 股｜{len(h.get('批次') or [])}批｜均價 {h['買進均價']:.2f}）"
                for h in holdings_list
            ]
            sel_idx = st.selectbox(
                "選擇欲賣出標的",
                options=range(len(opt_labels)),
                format_func=lambda idx_i: opt_labels[idx_i],
                key="sell_target_sel",
            )
            target_h = normalize_holding_record(holdings_list[sel_idx])
            t_code = target_h["代號"]
            max_sh = int(target_h["目前持有股數"])
            t_fresh = holding_fresh_map.get(t_code, {})
            if t_fresh and not t_fresh.get("is_fresh", True):
                st.warning(
                    f"⚠️ {t_code} 預設帶入之市價狀態為「{t_fresh.get('badge', '過期')}」"
                    f"（{t_fresh.get('reason', '')}），請務必改填券商實際成交價！"
                )
            raw_default_px = (
                float(live_map[t_code]["Close"])
                if t_code in live_map and float(live_map[t_code].get("Close", 0) or 0) > 0
                else float(target_h["買進均價"])
            )
            default_px = max(0.01, float(round(raw_default_px, 2)))
            sell_key_suffix = f"{sel_idx}_{t_code}_{max_sh}"

            with st.form(f"form_exec_sell_{sell_key_suffix}"):
                s_date = st.date_input(
                    "賣出交割日期",
                    value=datetime.datetime.now(TW_TZ).date(),
                    key=f"sell_date_{sell_key_suffix}",
                )
                s_price = st.number_input(
                    "賣出成交均價（元）",
                    min_value=0.01,
                    value=default_px,
                    step=0.5,
                    format="%.2f",
                    key=f"sell_price_{sell_key_suffix}",
                )
                s_shares = st.number_input(
                    "賣出股數（股）",
                    min_value=1,
                    max_value=max_sh,
                    value=max_sh,
                    step=100 if max_sh >= 100 else 1,
                    key=f"sell_shares_{sell_key_suffix}",
                )
                sub_sell = st.form_submit_button(
                    "💰 確認賣出並結算損益", type="primary", width="stretch"
                )

            if sub_sell:
                if not st.session_state.get("_data_load_ok", True):
                    st.error("⛔ 存檔讀取異常鎖定中，禁止寫入賣出紀錄。")
                elif st.session_state.get("_data_conflict", False):
                    st.error("⛔ 存檔處於版本衝突鎖定狀態，請先重新載入最新存檔。")
                else:
                    dt_str = s_date.strftime("%Y-%m-%d")
                    nm_str = resolve_stock_name(t_code, live_map)
                    s_det = calc_sell_detail(t_code, float(s_price), int(s_shares))

                    cand_holdings = [normalize_holding_record(h) for h in st.session_state["saved_holdings"]]
                    sell_h = cand_holdings[sel_idx]
                    fifo_out = consume_holding_lots_fifo(sell_h, int(s_shares))
                    cost_portion = int(fifo_out["total_cost"])
                    realized_pnl = int(s_det["net_proceeds"]) - cost_portion
                    sell_roi = (
                        round(realized_pnl / cost_portion * 100.0, 2)
                        if cost_portion > 0
                        else 0.0
                    )

                    if int(sell_h["目前持有股數"]) <= 0:
                        cand_holdings.pop(sel_idx)
                    else:
                        sell_h["已減碼"] = True

                    lot_note = f"FIFO沖銷 {len(fifo_out['consumed'])} 批（買進手續費 {fifo_out['fee']:,}）"
                    sell_note = ("部分減碼" if int(s_shares) < max_sh else "全數平倉") + f"｜{lot_note}"
                    cand_history = [normalize_trade_record(t) for t in st.session_state["trade_history"]] + [
                        {
                            "交易ID": _gen_trade_id("SELL"),
                            "交易日期": dt_str,
                            "類別": "賣出",
                            "代號": t_code,
                            "名稱": nm_str,
                            "成交均價": round(float(s_price), 2),
                            "股數": int(s_shares),
                            "成交價金": s_det["gross"],
                            "手續費": s_det["fee"],
                            "證交稅": s_det["tax"],
                            "現金流淨額": s_det["net_proceeds"],
                            "買進成本": cost_portion,
                            "稅後已實現損益": realized_pnl,
                            "報酬率(%)": sell_roi,
                            "策略標籤": sell_h.get("策略標籤", "趨勢"),
                            "攤銷明細": fifo_out["consumed"],
                            "備註": sell_note,
                        }
                    ]
                    if persist_state(
                        st.session_state["saved_base_cash"],
                        cand_holdings,
                        cand_history,
                    ):
                        st.session_state["saved_holdings"] = cand_holdings
                        st.session_state["trade_history"] = cand_history
                        _flash(
                            "success",
                            f"✅ 已賣出 {t_code} {nm_str} {int(s_shares):,} 股"
                            f"（FIFO 批次成本 {cost_portion:,} 元｜稅後已實現損益：{realized_pnl:+,} 元，{sell_roi:+.2f}%）。",
                        )
                        st.rerun()

with tab2:
    st.markdown("#### 📊 Stage 4 帳戶損益總表與買賣交易帳本")
    fixed_base = int(st.session_state["saved_base_cash"])
    sell_records = [
        x for x in st.session_state["trade_history"] if x.get("類別") == "賣出"
    ]
    realized_sum = sum(int(x.get("稅後已實現損益", 0)) for x in sell_records)
    win_cnt = sum(1 for x in sell_records if int(x.get("稅後已實現損益", 0)) > 0)
    win_rate = (win_cnt / len(sell_records) * 100) if sell_records else 0.0

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("固定原始本金", f"{fixed_base:,} 元")
    m2.metric("累計稅後已實現損益", f"{realized_sum:+,} 元")
    m3.metric("目前庫存未實現損益", f"{calc_unrealized_net_pnl:+,} 元")
    m4.metric("已平倉勝率", f"{win_rate:.1f}% ({win_cnt}/{len(sell_records)})")

    if unrealized_rows:
        st.markdown("##### 📦 目前庫存稅後損益明細（逐筆 FIFO 批次彙總）")
        st.dataframe(
            pd.DataFrame(unrealized_rows),
            width="stretch",
            hide_index=True,
            key="df_tab2_unrealized",
        )
        # 展開檢視個別 FIFO 批次明細
        with st.expander("🧾 檢視持倉逐筆買進批次（FIFO 成本與手續費明細）", expanded=False):
            _lot_view_rows = []
            for _h_raw in st.session_state["saved_holdings"]:
                _hn = normalize_holding_record(_h_raw)
                for _lt in (_hn.get("批次") or []):
                    _lot_view_rows.append(
                        {
                            "代號": _hn["代號"],
                            "名稱": resolve_stock_name(_hn["代號"], live_map),
                            "策略標籤": _hn.get("策略標籤", "趨勢"),
                            "進場日期": _lt["進場日期"],
                            "買進價": _lt["買進價"],
                            "原始股數": _lt["原始股數"],
                            "剩餘股數": _lt["剩餘股數"],
                            "剩餘價金": _lt["剩餘價金"],
                            "剩餘手續費": _lt["剩餘手續費"],
                            "剩餘總成本": _lt["剩餘總成本"],
                            "批次停損": _lt.get("初始停損價", 0.0),
                            "批次1R": _lt.get("初始風險距", 0.0),
                        }
                    )
            if _lot_view_rows:
                st.dataframe(
                    pd.DataFrame(_lot_view_rows),
                    width="stretch",
                    hide_index=True,
                    key="df_tab2_lots_detail",
                )

    st.markdown("##### 🧾 歷史買賣交割帳本")
    _norm_hist = [
        normalize_trade_record(tr)
        for tr in st.session_state["trade_history"]
        if isinstance(tr, dict)
    ]
    _disp_cols_order = [
        "交易日期",
        "類別",
        "代號",
        "名稱",
        "策略標籤",
        "成交均價",
        "股數",
        "成交價金",
        "手續費",
        "證交稅",
        "現金流淨額",
        "買進成本",
        "稅後已實現損益",
        "報酬率(%)",
        "備註",
    ]
    if _norm_hist:
        _disp_hist = []
        for tr in _norm_hist:
            row_d = {col: tr.get(col, "") for col in _disp_cols_order}
            if not row_d["策略標籤"]:
                row_d["策略標籤"] = "趨勢"
            _disp_hist.append(row_d)
        df_hist = pd.DataFrame(_disp_hist)
        df_hist.insert(0, "編號", range(1, len(df_hist) + 1))
        st.dataframe(
            df_hist,
            width="stretch",
            hide_index=True,
            column_config={
                "編號": st.column_config.NumberColumn("編號", format="%d"),
                "成交均價": st.column_config.NumberColumn("成交均價", format="%.2f"),
                "股數": st.column_config.NumberColumn("股數", format="%d"),
                "成交價金": st.column_config.NumberColumn("成交價金", format="%d"),
                "手續費": st.column_config.NumberColumn("手續費", format="%d"),
                "證交稅": st.column_config.NumberColumn("證交稅", format="%d"),
                "現金流淨額": st.column_config.NumberColumn("現金流淨額", format="%d"),
                "買進成本": st.column_config.NumberColumn("買進成本", format="%d"),
                "稅後已實現損益": st.column_config.NumberColumn(
                    "稅後已實現損益", format="%d"
                ),
                "報酬率(%)": st.column_config.NumberColumn(
                    "報酬率(%)", format="%.2f"
                ),
            },
            key="df_tab2_history",
        )
    else:
        st.info("尚無歷史買賣交易紀錄。")

    _h_cnt = len(st.session_state["saved_holdings"])
    if _norm_hist or _h_cnt > 0:
        with st.expander("🗑️ 一鍵刪除（庫存批次＋交易明細同步）", expanded=True):
            if _norm_hist:
                _del_options = list(range(len(_norm_hist)))

                def _fmt_hist_row(i: int) -> str:
                    r = _norm_hist[i]
                    return (
                        f"#{i + 1}｜{r.get('交易日期', '')}｜{r.get('類別', '')}｜"
                        f"{r.get('代號', '')} {r.get('名稱', '')}｜"
                        f"{int(r.get('股數', 0)):,} 股 @ {float(r.get('成交均價', 0.0)):.2f}"
                    )

                _del_idx = st.selectbox(
                    "選取要刪除的單筆交易（預設最新一筆）",
                    options=_del_options,
                    index=len(_del_options) - 1,
                    format_func=_fmt_hist_row,
                    key=f"sel_oneclick_del_trade_{len(_norm_hist)}",
                )
                if st.button(
                    "🗑️ 一鍵刪除此筆（交易明細＋對應批次庫存同步還原）",
                    type="primary",
                    width="stretch",
                    key="btn_oneclick_del_trade",
                ):
                    _target_tr = _norm_hist[_del_idx]
                    _new_hist = [
                        _tr for _j, _tr in enumerate(_norm_hist) if _j != _del_idx
                    ]
                    _del_ok, _new_holdings, _del_err, _del_warn = _apply_trade_delete_to_holdings(
                        _target_tr,
                        st.session_state["saved_holdings"],
                        _new_hist,
                        live_map,
                    )
                    if not _del_ok:
                        st.error(_del_err)
                    elif persist_state(
                        st.session_state["saved_base_cash"],
                        _new_holdings,
                        _new_hist,
                        allow_clear=True,
                    ):
                        st.session_state["saved_holdings"] = _new_holdings
                        st.session_state["trade_history"] = _new_hist
                        _flash(
                            "warning" if _del_warn else "success",
                            f"🗑️ 已刪除交易紀錄並同步更新批次庫存。{_del_warn}",
                        )
                        st.rerun()

            if _h_cnt > 0:
                st.markdown("---")
                _h_list = [
                    normalize_holding_record(_h)
                    for _h in st.session_state["saved_holdings"]
                ]
                _h_opts = list(range(len(_h_list)))

                def _fmt_hold_row(i: int) -> str:
                    h = _h_list[i]
                    _c = strip_suffix(h.get("代號", ""))
                    _nm = str(h.get("名稱", "")).strip() or resolve_stock_name(
                        _c, live_map
                    )
                    return (
                        f"{_c} {_nm}｜進場 {h.get('進場日期', '-')}｜"
                        f"{int(h.get('目前持有股數', 0)):,} 股｜{len(h.get('批次') or [])}批｜"
                        f"均價 {float(h.get('買進均價', 0.0)):.2f}"
                    )

                _del_h_idx = st.selectbox(
                    "或直接選取庫存股票（刪除該檔庫存＋該檔全部明細）",
                    options=_h_opts,
                    format_func=_fmt_hold_row,
                    key=f"sel_oneclick_del_hold_{len(_h_list)}",
                )
                if st.button(
                    "🗑️ 一鍵刪除此檔股票（庫存＋該檔全部明細同時消失）",
                    width="stretch",
                    key="btn_oneclick_del_holding_and_hist",
                ):
                    _target_h_code = strip_suffix(
                        _h_list[_del_h_idx].get("代號", "")
                    )
                    _new_holdings = [
                        _h for _j, _h in enumerate(_h_list) if _j != _del_h_idx
                    ]
                    _new_hist = [
                        _tr
                        for _tr in _norm_hist
                        if strip_suffix(_tr.get("代號", "")) != _target_h_code
                    ]
                    if persist_state(
                        st.session_state["saved_base_cash"],
                        _new_holdings,
                        _new_hist,
                        allow_clear=True,
                    ):
                        st.session_state["saved_holdings"] = _new_holdings
                        st.session_state["trade_history"] = _new_hist
                        _flash("success", f"🗑️ 已刪除 {_target_h_code} 庫存與全部歷史明細。")
                        st.rerun()

            st.markdown("---")
            _confirm_clear_all = st.checkbox(
                "我確定要清空全部（所有庫存＋所有交易明細）",
                key=f"chk_oneclick_clear_all_{len(_norm_hist)}_{_h_cnt}",
            )
            if st.button(
                "🧹 一鍵清空全部（庫存＋交易明細）",
                disabled=not _confirm_clear_all,
                width="stretch",
                key="btn_oneclick_clear_all",
            ):
                if persist_state(
                    st.session_state["saved_base_cash"],
                    [],
                    [],
                    allow_clear=True,
                ):
                    st.session_state["saved_holdings"] = []
                    st.session_state["trade_history"] = []
                    _flash("success", "🧹 已清空所有庫存與交易明細。")
                    st.rerun()

    if _norm_hist:
        csv_bytes = (
            df_hist.drop(columns=["編號"]).to_csv(index=False).encode("utf-8-sig")
        )
        st.download_button(
            "⬇️ 匯出交易帳本 CSV",
            data=csv_bytes,
            file_name=f"tw_swing_ledger_{datetime.datetime.now(TW_TZ).strftime('%Y%m%d')}.csv",
            mime="text/csv",
        )

with tab_spec:
    render_stage_header(
        "📘 策略風控參數與國泰證券費率規格表",
        "系統內建風控常數、逐筆 FIFO 帳務與每日 13:15 執行紀律",
    )
    sp_c1, sp_c2 = st.columns(2)
    with sp_c1:
        st.markdown("##### 🛡️ 資金風控與濾網參數")
        st.table(
            pd.DataFrame(
                [
                    {"參數項目": "單筆最大風險 (1R)", "系統設定值": "帳戶總淨值 × 1.25%（買進登記強制檢核）"},
                    {"參數項目": "單檔資金上限", "系統設定值": "帳戶總淨值 × 33.0%（含既有持倉累計成本）"},
                    {"參數項目": "開倉與分散鐵律", "系統設定值": "每日限新開 1 倉 ＋ 同細分族群限持 1 檔（買進強制阻擋）"},
                    {"參數項目": "C組輔助濾網（櫃買基準）", "系統設定值": f"{TOTAL_OTC}檔 .TWO 合成基準｜雙綠燈 1.0R 全池；櫃買轉弱上市防禦 0.75R 禁開 .TWO"},
                    {"參數項目": "20日均量流動性門檻", "系統設定值": ">= 800 張（800,000 股）"},
                    {"參數項目": "均線乖離率上限", "系統設定值": "10MA 乖離 <= 6.0% ｜ 60MA 乖離 <= 25.0%"},
                    {"參數項目": "初始停損距離區間", "系統設定值": "3.5% ～ 8.0%（嚴格截斷至進場日，禁止未來資料洩漏）"},
                    {"參數項目": "行情過期與存檔保護", "系統設定值": "過期／試撮報價暫停輸出確定買賣指令；本地／GitHub 樂觀鎖防衝突"},
                ]
            )
        )
    with sp_c2:
        st.markdown("##### 💳 國泰證券 2.8 折交易稅費規格")
        st.table(
            pd.DataFrame(
                [
                    {"費用項目": "電子下單手續費率", "系統設定值": "0.1425% × 2.8 折（約 0.0399%，最低 1 元）"},
                    {"費用項目": "成本核算方式", "系統設定值": "逐筆買進批次 FIFO 攤銷＋整數殘差法（手續費與總成本零誤差）"},
                    {"費用項目": "一般個股證交稅", "系統設定值": "0.3%（賣出時無條件捨去至整數元）"},
                    {"費用項目": "ETF 證交稅 (0050)", "系統設定值": "0.1%（賣出時無條件捨去至整數元）"},
                    {"費用項目": "雙邊稅費風險緩衝", "系統設定值": "買進價 × 0.38%（預先納入 1R 股數計算）"},
                    {"費用項目": "保本智慧單基準", "系統設定值": "max(逐批精準含稅兩平價, 買進均價 × 1.005)"},
                    {"費用項目": "0050 雙策略出場規則", "系統設定值": "趨勢＝v5.1 三階段 (+1R保本/+2R守20MA)；搶反彈0050＝15日低點/+1R保本"},
                    {"費用項目": "加碼追蹤基準", "系統設定值": "加碼後重置高點追蹤起算日並採加權初始 1R，防前視偏差誤觸停利"},
                ]
            )
        )
