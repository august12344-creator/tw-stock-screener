import os
import re
import json
import math
import time
import datetime
import concurrent.futures
import urllib3
import requests
import numpy as np
import pandas as pd
import yfinance as yf
import streamlit as st

urllib3.disable_warnings(
    urllib3.exceptions.InsecureRequestWarning
)

# ==========================================================
# 1. 網頁基本設定與策略常數（國泰證券 2.8 折精準費率）
# ==========================================================
st.set_page_config(
    page_title="台股量化波段交易終端 v6.3 Pro",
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
            margin: 8px 0 14px 0;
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
        button[data-baseweb="tab"] {
            font-size: 0.96rem !important;
            font-weight: 700 !important;
            padding: 10px 18px !important;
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
# 3. 股票名稱解析、K線型態判讀與國泰證券稅費核算模組
# ==========================================================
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
    return round((cost + 2) / denom, 2)


# ==========================================================
# 4. 本地持久化存檔（含基準現金、庫存與買賣交易明細）
# ==========================================================
def load_saved_state():
    default_cash = 306564
    holdings = []
    trade_history = []
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            default_cash = int(
                data.get("base_cash", 306564)
            )
            for item in data.get("holdings", []):
                code = strip_suffix(item.get("代號", ""))
                price = float(item.get("買進均價", 0.0))
                sh = int(item.get("目前持有股數", 0))
                if code and price > 0 and sh > 0:
                    holdings.append({
                        "代號": code,
                        "買進均價": price,
                        "目前持有股數": sh,
                    })
            raw_hist = data.get("trade_history", [])
            if isinstance(raw_hist, list):
                trade_history = raw_hist
        except Exception:
            pass
    return default_cash, holdings, trade_history


def persist_state(
    base_cash: int,
    holdings: list,
    trade_history: list = None,
):
    if trade_history is None:
        trade_history = st.session_state.get(
            "trade_history", []
        )
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "base_cash": int(base_cash),
                    "holdings": holdings,
                    "trade_history": trade_history,
                },
                f,
                ensure_ascii=False,
                indent=2,
            )
    except Exception:
        pass


if "saved_base_cash" not in st.session_state:
    c0, h0, t0 = load_saved_state()
    st.session_state["saved_base_cash"] = c0
    st.session_state["saved_holdings"] = h0
    st.session_state["trade_history"] = t0
if "trade_history" not in st.session_state:
    st.session_state["trade_history"] = []
if "editor_version" not in st.session_state:
    st.session_state["editor_version"] = 0


# ==========================================================
# 5. 快取分離雙引擎：歷史基期 (4hr) ＋ Fugle 股期／證交所 (5sec)
# ==========================================================
def get_fugle_api_key() -> str:
    try:
        if "FUGLE_API_KEY" in st.secrets:
            return str(st.secrets["FUGLE_API_KEY"]).strip()
    except Exception:
        pass
    return os.environ.get("FUGLE_API_KEY", "").strip()


def _safe_float(val, default: float = 0.0) -> float:
    try:
        if val is None:
            return default
        return float(val)
    except Exception:
        return default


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
    try:
        parts = str(roc_str).strip().split("/")
        if len(parts) != 3:
            return None
        y = int(parts[0]) + 1911
        m = int(parts[1])
        d = int(parts[2])
        return pd.Timestamp(year=y, month=m, day=d)
    except Exception:
        return None


def _parse_num(val):
    try:
        s = str(val).replace(",", "").strip()
        if not s or s in ("--", "-", "X"):
            return None
        v = float(s)
        return v if v > 0 else None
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


def fetch_twse_taiex_history(
    tw_now: datetime.datetime,
) -> pd.DataFrame:
    rows = []
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.twse.com.tw/",
    }
    for m_tag in _recent_month_tags(tw_now, 4):
        url = (
            "https://www.twse.com.tw/rwd/zh/afterTrading/"
            f"MI_5MINS_HIST?date={m_tag}&response=json"
        )
        try:
            resp = requests.get(
                url, headers=headers, timeout=5, verify=False
            )
            if resp.status_code != 200:
                continue
            payload = resp.json()
            if payload.get("stat") != "OK":
                continue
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
            continue

    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).set_index("Date")
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


def fetch_twse_stock_history(
    stock_no: str, tw_now: datetime.datetime
) -> pd.DataFrame:
    rows = []
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.twse.com.tw/",
    }
    for m_tag in _recent_month_tags(tw_now, 4):
        url = (
            "https://www.twse.com.tw/rwd/zh/afterTrading/"
            f"STOCK_DAY?date={m_tag}&stockNo={stock_no}&response=json"
        )
        try:
            resp = requests.get(
                url, headers=headers, timeout=5, verify=False
            )
            if resp.status_code != 200:
                continue
            payload = resp.json()
            if payload.get("stat") != "OK":
                continue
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
            continue

    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).set_index("Date")
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


@st.cache_data(ttl=14400, show_spinner=False)
def fetch_historical_base_data():
    """歷史日線基期快取（4 小時更新一次，盤中刷新不重抓）"""
    tw_now = datetime.datetime.now(TW_TZ)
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

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=2
    ) as ex:
        fut_taiex = ex.submit(
            fetch_twse_taiex_history, tw_now
        )
        fut_etf = ex.submit(
            fetch_twse_stock_history, "0050", tw_now
        )
        taiex_twse = fut_taiex.result()
        etf_twse = fut_etf.result()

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

    raw_batch = yf.download(
        tickers,
        start=start_dt,
        end=end_dt,
        group_by="ticker",
        auto_adjust=False,
        progress=False,
        threads=True,
    )
    _extract_hist_batch(raw_batch, tickers)

    retry_tickers = [
        t for t in tickers if t not in stock_hist_dict
    ]
    if retry_tickers:
        time.sleep(0.25)
        raw_retry = yf.download(
            retry_tickers,
            start=retry_start_dt,
            end=end_dt,
            group_by="ticker",
            auto_adjust=False,
            progress=False,
            threads=False,
        )
        _extract_hist_batch(raw_retry, retry_tickers)

    missing_list = [
        f"{strip_suffix(t)}{STOCK_UNIVERSE[t][0]}"
        for t in tickers
        if t not in stock_hist_dict
    ]
    hist_sync_time = tw_now.strftime("%H:%M:%S")
    return (
        taiex_base,
        etf_base,
        stock_hist_dict,
        missing_list,
        hist_sync_time,
    )


def fetch_fugle_realtime_quotes(
    api_key: str, target_codes: set
) -> dict:
    """富果 Fugle MarketData v1.0 全市場快照（3 請求並行包辦 200 檔＋指數）"""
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

    def _query_fugle_endpoint(url: str) -> dict:
        part = {}
        try:
            resp = requests.get(
                url, headers=headers, timeout=5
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
                if raw_c is None:
                    raw_c = item.get("lastPrice")
                close_px = _safe_float(raw_c, 0.0)
                if close_px <= 0:
                    continue

                open_px = (
                    _safe_float(item.get("openPrice"))
                    or close_px
                )
                high_px = (
                    _safe_float(item.get("highPrice"))
                    or close_px
                )
                low_px = (
                    _safe_float(item.get("lowPrice"))
                    or close_px
                )

                raw_prev = _safe_float(
                    item.get("previousClose")
                ) or _safe_float(
                    item.get("referencePrice")
                )
                if raw_prev > 0:
                    prev_y = raw_prev
                else:
                    chg = _safe_float(item.get("change"))
                    prev_y = round(close_px - chg, 4)

                vol_raw = _safe_float(
                    item.get("tradeVolume")
                )
                vol_val = (
                    vol_raw
                    if sym == "IX0001"
                    else vol_raw * 1000.0
                )

                tick_tm = fallback_tm
                lu = item.get("lastUpdated")
                if isinstance(lu, (int, float)) and lu > 1e12:
                    tick_tm = datetime.datetime.fromtimestamp(
                        lu / 1_000_000, tz=TW_TZ
                    ).strftime("%H:%M:%S")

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


def fetch_fugle_txf_quote(api_key: str) -> dict:
    """富果 Fugle MarketData v1.0 台指期近一（TXF1!）日／夜盤自動切換"""
    if not api_key:
        return {}

    headers = {
        "X-API-KEY": api_key,
        "Accept": "application/json",
    }
    tw_now = datetime.datetime.now(TW_TZ)
    hhmm = tw_now.hour * 100 + tw_now.minute
    # 14:45 ~ 次日 05:15 查詢盤後夜盤，其餘時段查詢一般日盤
    is_afterhours = (hhmm >= 1445) or (hhmm <= 515)

    def _call_txf(afterhours_flag: bool):
        url = (
            "https://api.fugle.tw/marketdata/v1.0/"
            "futopt/intraday/quote/TXF1!"
        )
        if afterhours_flag:
            url += "?session=afterhours"
        try:
            resp = requests.get(
                url, headers=headers, timeout=5
            )
            if resp.status_code == 403:
                return "NO_PERM", {}
            if resp.status_code != 200:
                return "ERR", {}
            return "OK", resp.json()
        except Exception:
            return "ERR", {}

    status, data = _call_txf(is_afterhours)
    if status == "NO_PERM":
        return {"status": "NO_PERM"}

    session_label = "夜盤" if is_afterhours else "日盤"
    has_trade = (
        _safe_float(data.get("lastPrice")) > 0
        or _safe_float(data.get("closePrice")) > 0
    )

    # 若夜盤尚未開盤（如 14:45~15:00）尚無成交價，自動回退顯示最新日盤收盤
    if is_afterhours and not has_trade:
        st_reg, data_reg = _call_txf(False)
        if st_reg == "OK" and (
            _safe_float(data_reg.get("lastPrice")) > 0
            or _safe_float(data_reg.get("closePrice")) > 0
        ):
            data = data_reg
            session_label = "日盤(待夜盤)"

    if not data:
        return {}

    last_px = _safe_float(data.get("lastPrice")) or _safe_float(
        data.get("closePrice")
    )
    ref_px = _safe_float(
        data.get("referencePrice")
    ) or _safe_float(data.get("previousClose"))
    is_preopen = False
    if last_px <= 0 and ref_px > 0:
        last_px = ref_px
        is_preopen = True

    if last_px <= 0:
        return {}

    prev_c = ref_px if ref_px > 0 else last_px
    chg = _safe_float(
        data.get("change"), round(last_px - prev_c, 2)
    )
    chg_pct = _safe_float(
        data.get("changePercent"),
        round((chg / prev_c * 100) if prev_c > 0 else 0.0, 2),
    )
    open_px = _safe_float(data.get("openPrice")) or last_px
    high_px = _safe_float(data.get("highPrice")) or last_px
    low_px = _safe_float(data.get("lowPrice")) or last_px

    total_blk = data.get("total")
    vol_val = 0
    if isinstance(total_blk, dict):
        vol_val = int(
            _safe_float(total_blk.get("tradeVolume"))
        )
    if vol_val <= 0:
        vol_val = int(_safe_float(data.get("tradeVolume")))

    tick_tm = tw_now.strftime("%H:%M:%S")
    lu = data.get("lastUpdated")
    if isinstance(lu, (int, float)) and lu > 1e12:
        tick_tm = datetime.datetime.fromtimestamp(
            lu / 1_000_000, tz=TW_TZ
        ).strftime("%H:%M:%S")

    return {
        "status": "OK",
        "session": session_label,
        "is_preopen": is_preopen,
        "symbol": str(
            data.get("symbol") or "TXF1!"
        ).strip(),
        "date": str(data.get("date") or "").strip(),
        "time": tick_tm,
        "open": open_px,
        "high": max(high_px, last_px, open_px),
        "low": min(low_px, last_px, open_px),
        "close": last_px,
        "prev_close": prev_c,
        "change": chg,
        "change_pct": chg_pct,
        "volume": vol_val,
    }


def fetch_twse_realtime_quotes_parallel(
    tickers_tuple: tuple, extra_codes_tuple: tuple = ()
) -> dict:
    """證交所／櫃買中心 MIS 並行批次即時盤價"""
    channels = ["tse_t00.tw", "tse_0050.tw"]
    known_codes = {"0050"}
    for t in tickers_tuple:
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
        "|".join(channels[i:i + 40])
        for i in range(0, len(channels), 40)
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

    def _query_one_batch(batch_str: str) -> dict:
        res = {}
        url = (
            "https://mis.twse.com.tw/stock/api/"
            f"getStockInfo.jsp?ex_ch={batch_str}&json=1&delay=0"
        )
        try:
            resp = requests.get(
                url, headers=headers, timeout=4, verify=False
            )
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
                if last_px is None:
                    bids = str(msg.get("b", "")).split("_")
                    if bids:
                        last_px = _p_px(bids[0])
                if last_px is None:
                    last_px = _p_px(msg.get("y"))

                open_px = _p_px(msg.get("o")) or last_px
                high_px = _p_px(msg.get("h")) or last_px
                low_px = _p_px(msg.get("l")) or last_px
                prev_y = _p_px(msg.get("y")) or last_px

                try:
                    vol_lots = float(msg.get("v", 0))
                except Exception:
                    vol_lots = 0.0

                if last_px and last_px > 0:
                    dt_fmt = (
                        f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:8]}"
                    )
                    k_code = (
                        "^TWII" if code == "t00" else code
                    )
                    res[k_code] = {
                        "name": stock_name,
                        "date": dt_fmt,
                        "time": str(msg.get("t", "")),
                        "Open": open_px,
                        "High": max(high_px, last_px, open_px),
                        "Low": min(low_px, last_px, open_px),
                        "Close": last_px,
                        "Prev_Close": prev_y,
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
        max_workers=4
    ) as executor:
        for partial_map in executor.map(
            _query_one_batch, batches
        ):
            live_map.update(partial_map)

    return live_map


@st.cache_data(ttl=5, show_spinner=False)
def fetch_realtime_quotes_cached(
    tickers_tuple: tuple,
    extra_codes_tuple: tuple = (),
    fugle_key: str = "",
    prefer_fugle: bool = False,
):
    """Fugle 股期雙引擎 ＋ 證交所 MIS 即時盤價快取（5 秒更新）"""
    target_codes = (
        {"0050"}
        | {strip_suffix(t) for t in tickers_tuple}
        | {
            strip_suffix(c)
            for c in extra_codes_tuple
            if c
        }
    )

    live_map = {}
    txf_info = {}
    quote_source = "證交所盤後／歷史基期"

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=2
    ) as ex:
        fut_txf = (
            ex.submit(fetch_fugle_txf_quote, fugle_key)
            if fugle_key
            else None
        )

        if prefer_fugle and fugle_key:
            live_map = fetch_fugle_realtime_quotes(
                fugle_key, target_codes
            )
            if live_map:
                quote_source = "富果 Fugle 即時專線"

        if not live_map:
            live_map = fetch_twse_realtime_quotes_parallel(
                tickers_tuple, extra_codes_tuple
            )
            if live_map:
                quote_source = "證交所／櫃買即時"

        if (
            (len(live_map) < 20 or "^TWII" not in live_map)
            and fugle_key
            and not prefer_fugle
        ):
            fugle_map = fetch_fugle_realtime_quotes(
                fugle_key, target_codes
            )
            if fugle_map:
                live_map.update(fugle_map)
                quote_source = "富果 Fugle 備援接手"

        if fut_txf is not None:
            txf_info = fut_txf.result()

    tw_now_str = datetime.datetime.now(TW_TZ).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    live_ok = len(live_map) > 0
    return (
        live_map,
        txf_info,
        tw_now_str,
        quote_source,
        live_ok,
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
    df["Prev_Close"] = existing_prev.combine_first(shifted_prev)
    df["ROC_20"] = df["Close"].pct_change(20)
    df["Bias_10"] = (df["Close"] - df["MA10"]) / df["MA10"]
    df["Bias_60"] = (df["Close"] - df["MA60"]) / df["MA60"]
    return df


def merge_live_bar(
    df: pd.DataFrame,
    live_info: dict,
    prev_trade_date: pd.Timestamp = None,
) -> pd.DataFrame:
    if df.empty or not live_info:
        return df
    df = df.copy()
    if "Prev_Close" not in df.columns:
        df["Prev_Close"] = np.nan

    live_ts = pd.to_datetime(live_info["date"])
    last_ts = df.index[-1]
    prev_y = live_info.get("Prev_Close")

    if live_ts < last_ts:
        return df

    if (
        prev_trade_date is not None
        and last_ts < prev_trade_date < live_ts
        and prev_y is not None
        and prev_y > 0
    ):
        fill_row = {
            "Open": float(prev_y),
            "High": float(prev_y),
            "Low": float(prev_y),
            "Close": float(prev_y),
            "Volume": float(df.iloc[-1]["Volume"]),
            "Prev_Close": np.nan,
        }
        df = pd.concat(
            [df, pd.DataFrame([fill_row], index=[prev_trade_date])]
        )
        last_ts = prev_trade_date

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
        "Prev_Close": (
            float(prev_y)
            if prev_y is not None and prev_y > 0
            else np.nan
        ),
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
        if not pd.isna(new_row["Prev_Close"]):
            df.loc[live_ts, "Prev_Close"] = new_row["Prev_Close"]
    else:
        add_df = pd.DataFrame([new_row], index=[live_ts])
        df = pd.concat([df, add_df])

    return df


def build_merged_market_state(
    taiex_hist: pd.DataFrame,
    etf_hist: pd.DataFrame,
    stock_hist_dict: dict,
    live_map: dict,
):
    """將快取的歷史日線與最新 5 秒即時報價於記憶體秒速合成指標"""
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
        taiex_base = merge_live_bar(
            taiex_base, live_map["^TWII"], prev_trade_date
        )
    taiex = add_indicators(taiex_base)

    etf_base = etf_hist.copy()
    if "0050" in live_map:
        etf_base = merge_live_bar(
            etf_base, live_map["0050"], prev_trade_date
        )
    etf_df = add_indicators(etf_base)

    stock_dict = {}
    for t, cdf in stock_hist_dict.items():
        c = strip_suffix(t)
        merged_c = (
            merge_live_bar(cdf, live_map[c], prev_trade_date)
            if c in live_map
            else cdf
        )
        if len(merged_c) >= 65:
            stock_dict[t] = add_indicators(merged_c)

    return taiex, etf_df, stock_dict


# ==========================================================
# 6. 套用專業 CSS 與側邊欄即時更新控制面板
# ==========================================================
inject_pro_css()

fugle_api_key = get_fugle_api_key()

st.sidebar.markdown("### ⚡ 即時行情引擎控制")
prefer_fugle_mode = st.sidebar.toggle(
    "🚀 優先使用富果 Fugle 即時專線",
    value=bool(fugle_api_key),
    disabled=(not bool(fugle_api_key)),
    help=(
        "開啟後直接透過富果 API 抓取 200 檔全市場快照與台指期近一；"
        "若未設定 FUGLE_API_KEY 則自動使用證交所即時報價。"
    ),
)
if not fugle_api_key:
    st.sidebar.caption(
        "💡 尚未偵測到 Secrets 中的 `FUGLE_API_KEY`，目前以證交所即時為主。"
    )

auto_refresh_10s = st.sidebar.toggle(
    "🔄 盤中自動刷新（每 10 秒）",
    value=False,
    help="開啟後每 10 秒自動同步最新撮合報價，無需手動點擊刷新。",
)
if st.sidebar.button(
    "🗄️ 重載 200 檔歷史日線基期",
    use_container_width=True,
    help="僅在跨日開盤或需要重新下載歷史 K 線時點擊；一般盤中請用右上角 5 秒即時刷新。",
):
    fetch_historical_base_data.clear()
    fetch_realtime_quotes_cached.clear()
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.markdown("### 🏦 國泰證券交割與風控中心")
base_cash_input = st.sidebar.number_input(
    "帳戶原始總資金（元｜含庫存投入成本）",
    min_value=0,
    value=int(st.session_state["saved_base_cash"]),
    step=1000,
)

if base_cash_input != st.session_state["saved_base_cash"]:
    st.session_state["saved_base_cash"] = int(
        base_cash_input
    )
    persist_state(
        st.session_state["saved_base_cash"],
        st.session_state["saved_holdings"],
        st.session_state["trade_history"],
    )

with st.spinner(
    f"正在載入 {TOTAL_UNIVERSE} 檔歷史均線基期（首次載入約需數秒）..."
):
    (
        taiex_hist,
        etf_hist,
        stock_hist_dict,
        missing_list,
        hist_sync_time,
    ) = fetch_historical_base_data()

if taiex_hist.empty:
    st.error("無法取得加權指數歷史數據，請點擊左側「重載歷史日線基期」重試。")
    st.stop()


# ==========================================================
# 7. 局部自動刷新工作區（支援每 10 秒自動更新即時報價）
# ==========================================================
@st.fragment(run_every=10 if auto_refresh_10s else None)
def render_live_terminal():
    extra_codes_set = set()
    for item in st.session_state["saved_holdings"]:
        if item.get("代號"):
            extra_codes_set.add(strip_suffix(item["代號"]))
    for tr in st.session_state["trade_history"]:
        if tr.get("代號"):
            extra_codes_set.add(strip_suffix(tr["代號"]))

    (
        live_map,
        txf_info,
        fetch_time,
        quote_source,
        live_active,
    ) = fetch_realtime_quotes_cached(
        tuple(STOCK_UNIVERSE.keys()),
        tuple(sorted(extra_codes_set)),
        fugle_key=fugle_api_key,
        prefer_fugle=prefer_fugle_mode,
    )
    taiex, etf_df, stock_dict = build_merged_market_state(
        taiex_hist, etf_hist, stock_hist_dict, live_map
    )

    live_tick_time = live_map.get("^TWII", {}).get(
        "time", ""
    )

    # 補齊歷史紀錄中缺失的中文名稱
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
    if hist_name_updated:
        persist_state(
            st.session_state["saved_base_cash"],
            st.session_state["saved_holdings"],
            st.session_state["trade_history"],
        )

    # 計算目前庫存市值與未實現損益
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
                    for t in stock_dict
                    if strip_suffix(t) == code
                ),
                None,
            )
            if matched_t:
                latest_px = float(
                    stock_dict[matched_t].iloc[-1]["Close"]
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
                "持有股數": sh,
                "買進均價": round(buy_p, 2),
                "買進總成本": b_det["total_cost"],
                "最新市價": round(latest_px, 2),
                "預估賣出稅費": s_det["total_deduct"],
                "預估稅後淨現值": s_det["net_proceeds"],
                "稅後未實現損益": u_pnl,
                "稅後報酬率(%)": round(u_roi, 2),
            })

    cash_avail = max(
        0, int(base_cash_input) - total_buy_cost
    )
    total_equity = cash_avail + calc_net_stock_val
    risk_1r = total_equity * CONFIG["risk_per_trade_pct"]
    max_pos_amt = total_equity * CONFIG["max_pos_pct"]

    # 渲染側邊欄動態資金指標與風控設定
    with st.sidebar:
        c_s1, c_s2 = st.columns(2)
        c_s1.metric("可動用現金", f"{cash_avail:,}")
        c_s2.metric("庫存淨現值", f"{calc_net_stock_val:,}")

        st.metric(
            "帳戶預估總淨值（稅後）",
            f"{total_equity:,} 元",
            delta=(
                f"未實現淨損益 {calc_unrealized_net_pnl:+,} 元"
                if total_buy_cost > 0
                else "目前全現金待機"
            ),
        )

        c_r1, c_r2 = st.columns(2)
        c_r1.metric("單筆 1R (1.25%)", f"{risk_1r:,.0f}")
        c_r2.metric("單檔上限 (33%)", f"{max_pos_amt:,.0f}")

        st.markdown("---")
        st.markdown("### 🛡️ 倉位與族群風控鎖定")
        if auto_held_sectors:
            sec_str = "、".join(auto_held_sectors)
            st.warning(f"🔒 已持倉自動排除：{sec_str}")

        manual_held_sectors = st.multiselect(
            "額外手動排除細分族群",
            options=ALL_SECTORS,
            default=[],
            key="sidebar_manual_sectors",
        )
        held_sectors = sorted(
            list(
                set(auto_held_sectors)
                | set(manual_held_sectors)
            )
        )

        has_holdings = (
            len(st.session_state["saved_holdings"]) > 0
        )
        is_empty_account = st.checkbox(
            "帳戶完全空手（啟用 Stage 1 0050 偵測）",
            value=(not has_holdings),
            key="sidebar_empty_acct_chk",
        )
        if has_holdings:
            is_empty_account = False

        st.markdown("---")
        with st.expander(
            "💾 買賣資料備份與還原", expanded=False
        ):
            backup_payload = json.dumps(
                {
                    "base_cash": int(
                        st.session_state["saved_base_cash"]
                    ),
                    "holdings": st.session_state[
                        "saved_holdings"
                    ],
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
                use_container_width=True,
                key="dl_json_btn",
            )

            if st.session_state["trade_history"]:
                csv_bytes = (
                    pd.DataFrame(
                        st.session_state["trade_history"]
                    )
                    .to_csv(index=False)
                    .encode("utf-8-sig")
                )
                st.download_button(
                    "📊 匯出買賣損益明細 (.csv)",
                    data=csv_bytes,
                    file_name=f"trade_pnl_{datetime.datetime.now(TW_TZ).strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    use_container_width=True,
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
                    use_container_width=True,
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
                        r_hold = restored.get("holdings", [])
                        r_hist = restored.get(
                            "trade_history", []
                        )
                        st.session_state[
                            "saved_base_cash"
                        ] = r_cash
                        st.session_state[
                            "saved_holdings"
                        ] = r_hold
                        st.session_state[
                            "trade_history"
                        ] = r_hist
                        st.session_state[
                            "editor_version"
                        ] += 1
                        persist_state(r_cash, r_hold, r_hist)
                        st.rerun()
                    except Exception as err:
                        st.error(f"備份檔格式錯誤：{err}")

    # ======================================================
    # 8. 頂部專業終端橫幅、大盤均線與台指期近一前瞻儀表
    # ======================================================
    latest_dt = taiex.index[-1].strftime("%Y-%m-%d")
    idx = taiex.iloc[-1]

    pill_cls = "badge-live" if live_active else "badge-eod"
    tick_suffix = (
        f" ({live_tick_time})" if live_tick_time else ""
    )
    pill_txt = (
        f"🟢 {quote_source}{tick_suffix}"
        if live_active
        else f"🟡 {quote_source}"
    )
    txf_tag = ""
    if txf_info.get("status") == "OK":
        txf_tag = (
            f" ｜ 📡 台指期({txf_info['session']} {txf_info['symbol']})已連線"
        )
    auto_badge = (
        " ｜ 🔄 10秒自動輪詢中" if auto_refresh_10s else ""
    )
    missing_txt = (
        f" ｜ ⚠️ 暫缺：{', '.join(missing_list)}"
        if missing_list
        else ""
    )

    top_c1, top_c2 = st.columns([5, 1])
    with top_c1:
        st.markdown(
            f"""
            <div class="terminal-banner">
                <div class="terminal-title">📈 台股雙段順勢波段量化終端 <span style="font-size:0.95rem; color:#38bdf8;">v6.3 Pro Fugle 股期雙引擎版</span></div>
                <div class="terminal-sub">
                    <span class="badge-pill {pill_cls}">{pill_txt}</span>
                    基準日：<b>{latest_dt}</b> ｜ 載入：<b>{len(stock_dict)}/{TOTAL_UNIVERSE} 檔</b> ｜ 即時更新：<b>{fetch_time}</b>（基期 {hist_sync_time}）{txf_tag}{auto_badge}{missing_txt}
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
            use_container_width=True,
            type="primary",
            key="fast_refresh_btn",
        ):
            fetch_realtime_quotes_cached.clear()
            st.rerun(scope="fragment")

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

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric(
        "加權指數 (TAIEX)",
        f"{idx['Close']:,.2f}",
        f"{idx_chg:+.2f} ({idx_chg_pct:+.2f}%)",
    )
    col2.metric("5MA (週線)", f"{idx['MA5']:,.2f}")
    col3.metric("10MA (雙週線)", f"{idx['MA10']:,.2f}")
    col4.metric("20MA (月線)", f"{idx['MA20']:,.2f}")
    col5.metric("60MA (季線)", f"{idx['MA60']:,.2f}")

    # 台指期近月（TXF1!）日／夜盤前瞻風向列
    if txf_info.get("status") == "OK":
        txf_c = float(txf_info["close"])
        txf_chg = float(txf_info["change"])
        txf_pct = float(txf_info["change_pct"])
        basis_spread = txf_c - float(idx["Close"])
        basis_label = (
            "正價差 (期貨領漲)"
            if basis_spread >= 0
            else "逆價差 (期貨偏弱)"
        )
        sess_icon = (
            "🌙" if "夜盤" in txf_info["session"] else "☀️"
        )
        pre_txt = (
            " [盤前參考]" if txf_info.get("is_preopen") else ""
        )
        diff_5ma = txf_c - float(idx["MA5"])
        diff_20ma = txf_c - float(idx["MA20"])

        f_c1, f_c2, f_c3, f_c4 = st.columns(4)
        f_c1.metric(
            f"{sess_icon} 台指期近一 ({txf_info['symbol']}·{txf_info['session']}){pre_txt}",
            f"{txf_c:,.0f}",
            f"{txf_chg:+.0f} ({txf_pct:+.2f}%)",
        )
        f_c2.metric(
            "期現貨正逆價差",
            f"{basis_spread:+.1f} 點",
            basis_label,
        )
        f_c3.metric(
            f"期指高低區間 ({txf_info['time']})",
            f"{txf_info['low']:,.0f} ~ {txf_info['high']:,.0f}",
            f"開盤 {txf_info['open']:,.0f} ｜ 量 {txf_info['volume']:,} 口",
        )
        f_c4.metric(
            "期指相對大盤均線領先距",
            f"距 5MA {diff_5ma:+.0f} 點",
            f"距 20MA {diff_20ma:+.0f} 點",
        )
    elif txf_info.get("status") == "NO_PERM":
        st.caption(
            "ℹ️ 目前的 Fugle API Key 尚未開通「期權行情（FutOpt）」權限，僅顯示台股現貨報價。"
        )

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

    # ======================================================
    # 9. 四大專業工作區分頁（Stage 1~4 統一抬頭）
    # ======================================================
    tab_radar, tab_hold, tab_pnl, tab_spec = st.tabs([
        "📡 戰情選股雷達（Stage 1 & 2）",
        "⚖️ 庫存與平倉執行（Stage 3）",
        "📊 帳戶損益與帳本（Stage 4）",
        "📘 策略風控與費率規格",
    ])

    # ------------------------------------------------------
    # 分頁一：Stage 1 & Stage 2 戰情選股雷達
    # ------------------------------------------------------
    with tab_radar:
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
            wave_low_etf = float(
                etf_df.tail(15)["Low"].min()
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
            did_break_20d = (
                wave_low_idx < pre_break_20d_low
            )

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

            etf_shares = math.floor(
                min(budget, cash_avail)
                / (
                    etf_last["Close"]
                    * (1 + CONFIG["fee_rate"])
                )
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

        st.markdown(
            "<div style='height:8px'></div>",
            unsafe_allow_html=True,
        )
        render_stage_header(
            f"🎯 第二階段（Stage 2）：{TOTAL_UNIVERSE} 檔主流標的五道濾網掃描",
            "排序依據：近 20 日報酬率 (ROC_20) 由強至弱",
        )

        flt_c1, flt_c2, flt_c3 = st.columns([2, 2, 2])
        kw_filter = flt_c1.text_input(
            "🔍 搜尋股票代號或名稱",
            placeholder="例如：2330 或 台積電",
            key="radar_kw_input",
        ).strip()
        sec_filter = flt_c2.selectbox(
            "🏭 篩選細分族群",
            options=["全部族群"] + ALL_SECTORS,
            key="radar_sec_sel",
        )
        only_open_sec = flt_c3.checkbox(
            "✅ 僅顯示可開倉族群（排除已持有族群）",
            value=False,
            key="radar_open_only_chk",
        )

        passed_rows = []
        watch_rows = []

        for ticker, sdf in stock_dict.items():
            name, sector = STOCK_UNIVERSE[ticker]
            code_clean = strip_suffix(ticker)

            if kw_filter and (
                kw_filter not in code_clean
                and kw_filter not in name
            ):
                continue
            if (
                sec_filter != "全部族群"
                and sector != sec_filter
            ):
                continue
            sector_blocked = sector in held_sectors
            if only_open_sec and sector_blocked:
                continue

            r = sdf.iloc[-1]
            if pd.isna(r["MA60"]) or pd.isna(
                r["MA20_5d_ago"]
            ):
                continue

            f1 = (
                (r["Close"] > r["MA60"])
                and (r["Close"] > r["MA5"])
                and (r["Close"] > r["MA10"])
                and (r["Close"] > r["MA20"])
            )
            f2 = r["MA20"] > r["MA20_5d_ago"]
            f3 = (
                r["Vol_MA20"]
                >= CONFIG["min_avg_vol_shares"]
            )
            f4 = (
                (0 <= r["Bias_10"] <= CONFIG["max_bias_10ma"])
                and (
                    0
                    <= r["Bias_60"]
                    <= CONFIG["max_bias_60ma"]
                )
            )

            daily_chg = (
                (r["Close"] - r["Prev_Close"])
                / r["Prev_Close"]
                if r["Prev_Close"] > 0
                else 0.0
            )
            kline_label = classify_kline(
                float(r["Open"]),
                float(r["High"]),
                float(r["Low"]),
                float(r["Close"]),
                float(r["Prev_Close"]),
            )
            is_black_k = (r["Close"] < r["Open"]) and (
                daily_chg > -0.095
            )
            not_limit_move = -0.095 < daily_chg < 0.095

            init_stop = max(r["Low_5d"], r["MA20"])
            stop_dist_pct = (
                (r["Close"] - init_stop) / r["Close"]
            )
            valid_stop = (
                CONFIG["min_stop_pct"]
                <= stop_dist_pct
                <= CONFIG["max_stop_pct"]
            ) and (r["Close"] >= init_stop)

            risk_per_share = r["Close"] - init_stop
            buffered_risk = risk_per_share + (
                r["Close"] * CONFIG["tax_fee_buffer"]
            )
            raw_shares = (
                math.floor(risk_1r / buffered_risk)
                if buffered_risk > 0
                else 0
            )
            cap_shares = (
                math.floor(max_pos_amt / r["Close"])
                if r["Close"] > 0
                else 0
            )
            cash_shares = math.floor(
                max(0.0, cash_avail - 1.0)
                / (r["Close"] * (1 + CONFIG["fee_rate"]))
            )
            buy_shares = min(
                raw_shares, cap_shares, cash_shares
            )
            while (
                buy_shares > 0
                and calc_buy_detail(r["Close"], buy_shares)[
                    "total_cost"
                ]
                > cash_avail
            ):
                buy_shares -= 1

            b_info = calc_buy_detail(r["Close"], buy_shares)

            row_info = {
                "代號": code_clean,
                "名稱": name,
                "所屬族群": sector,
                "族群風控": (
                    "⛔已持有"
                    if sector_blocked
                    else "✅可開倉"
                ),
                "最新成交價": round(float(r["Close"]), 2),
                "漲跌幅(%)": round(daily_chg * 100, 2),
                "當日K線型態": kline_label,
                "20日報酬(%)": round(
                    float(r["ROC_20"]) * 100, 2
                ),
                "10MA乖離(%)": round(
                    float(r["Bias_10"]) * 100, 2
                ),
                "60MA乖離(%)": round(
                    float(r["Bias_60"]) * 100, 2
                ),
                "20日均量(張)": int(r["Vol_MA20"] // 1000),
                "初始停損價": round(float(init_stop), 2),
                "停損距離(%)": round(
                    stop_dist_pct * 100, 2
                ),
                "建議股數": int(buy_shares),
                "預估手續費": int(b_info["fee"]),
                "含費總扣款": int(b_info["total_cost"]),
            }

            if (
                f1
                and f2
                and f3
                and f4
                and is_black_k
                and not_limit_move
                and valid_stop
            ):
                passed_rows.append(row_info)
            elif f1 and f2 and f3 and f4:
                watch_rows.append(row_info)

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
                use_container_width=True,
                hide_index=True,
                column_config=stage2_col_cfg,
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
                use_container_width=True,
                hide_index=True,
                column_config=stage2_col_cfg,
            )
        else:
            st.caption("目前篩選條件下無準候選觀察標的。")

    # ------------------------------------------------------
    # 分頁二：Stage 3 庫存風控與平倉執行
    # ------------------------------------------------------
    with tab_hold:
        render_stage_header(
            "⚖️ 第三階段（Stage 3）：既有庫存出場檢核與平倉操作",
            "13:15 尾盤決策優先順序：先執行出場，再評估開新倉",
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
            b_det = calc_buy_detail(buy_p, shares)
            exact_be = calc_exact_breakeven(
                raw_code, buy_p, shares
            )
            disp_name = resolve_stock_name(
                raw_code, live_map
            )

            if raw_code == "0050" and not etf_df.empty:
                er = etf_df.iloc[-1]
                curr_c = float(er["Close"])
                ma20_e = float(er["MA20"])
                low_e = float(etf_df.tail(15)["Low"].min())
                s_det = calc_sell_detail(
                    "0050", curr_c, shares
                )
                net_pnl = (
                    s_det["net_proceeds"]
                    - b_det["total_cost"]
                )
                net_roi = (
                    (net_pnl / b_det["total_cost"] * 100)
                    if b_det["total_cost"] > 0
                    else 0.0
                )

                if curr_c < low_e:
                    action = (
                        f"🚨 跌破破底停損（{low_e:.2f}）："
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
                    "持有股數": shares,
                    "買進均價": round(buy_p, 2),
                    "最新成交價": round(curr_c, 2),
                    "稅後未實現損益": (
                        f"{net_pnl:+,} ({net_roi:+.2f}%)"
                    ),
                    "自動初始停損": round(low_e, 2),
                    "含稅損益兩平價": exact_be,
                    "尾盤決策指令(13:15)": action,
                })
                continue

            matched_t = next(
                (
                    t
                    for t in stock_dict
                    if strip_suffix(t) == raw_code
                ),
                None,
            )
            if matched_t is None:
                fb_stop = round(buy_p * 0.95, 2)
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
                    s_det["net_proceeds"]
                    - b_det["total_cost"]
                )
                net_roi = (
                    (net_pnl / b_det["total_cost"] * 100)
                    if b_det["total_cost"] > 0
                    else 0.0
                )
                exit_results.append({
                    "代號": raw_code,
                    "名稱": disp_name,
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
                    "自動初始停損": fb_stop,
                    "含稅損益兩平價": exact_be,
                    "尾盤決策指令(13:15)": (
                        "⚠️ 非觀察池標的（已抓即時市價），請核對均線"
                    ),
                })
                continue

            s_name, _ = STOCK_UNIVERSE[matched_t]
            sdf = stock_dict[matched_t]
            sr = sdf.iloc[-1]
            curr_c = float(sr["Close"])
            ma5 = float(sr["MA5"])
            ma10 = float(sr["MA10"])

            s_det = calc_sell_detail(
                raw_code, curr_c, shares
            )
            net_pnl = (
                s_det["net_proceeds"] - b_det["total_cost"]
            )
            net_roi = (
                (net_pnl / b_det["total_cost"] * 100)
                if b_det["total_cost"] > 0
                else 0.0
            )

            recent_sdf = sdf.tail(60)
            in_rng = recent_sdf[
                (recent_sdf["Low"] <= buy_p)
                & (recent_sdf["High"] >= buy_p)
            ]
            if not in_rng.empty:
                entry_dt = in_rng.index[-1]
            else:
                entry_dt = (
                    (recent_sdf["Close"] - buy_p)
                    .abs()
                    .idxmin()
                )

            entry_row = sdf.loc[entry_dt]
            raw_stop = max(
                float(entry_row["Low_5d"]),
                float(entry_row["MA20"]),
            )
            if (
                pd.isna(raw_stop)
                or raw_stop >= buy_p * 0.985
            ):
                init_stp = round(buy_p * 0.95, 2)
            else:
                init_stp = round(raw_stop, 2)

            post_df = sdf.loc[entry_dt:]
            peak_p = float(post_df["Close"].max())
            rps = buy_p - init_stp
            max_r = (
                (peak_p - buy_p) / rps if rps > 0 else 0.0
            )
            be_price = max(
                exact_be,
                round(
                    buy_p * CONFIG["breakeven_buffer"], 2
                ),
            )

            auto_half = False
            half_dt = None
            run_max_r = 0.0
            if len(post_df) > 1:
                for dt_i, brow in post_df.iloc[:-1].iterrows():
                    if (
                        dt_i > entry_dt
                        and run_max_r >= 1.0
                        and float(brow["Close"])
                        < float(brow["MA5"])
                    ):
                        auto_half = True
                        half_dt = dt_i.strftime("%m/%d")
                        break
                    bar_r = (
                        (float(brow["Close"]) - buy_p) / rps
                        if rps > 0
                        else 0.0
                    )
                    run_max_r = max(run_max_r, bar_r)

            if not auto_half:
                if curr_c < init_stp:
                    action = (
                        f"🚨 觸發初始停損（跌破 {init_stp:.2f}）："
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
                if curr_c < fl_px:
                    action = (
                        f"🚨 觸及保本底線（{fl_px:.2f}）："
                        f"剩餘 {shares} 股全出"
                    )
                elif curr_c < ma10:
                    action = (
                        f"🚨 跌破 10MA（{ma10:.2f}）："
                        f"13:15 剩餘 {shares} 股全出"
                    )
                else:
                    action = (
                        f"🟢 半倉鎖利續抱（{half_dt} 已減碼）："
                        f"盤前掛 {fl_px:.2f} 保本單，守 10MA（{ma10:.2f}）"
                    )

            exit_results.append({
                "代號": raw_code,
                "名稱": s_name,
                "持有股數": shares,
                "買進均價": round(buy_p, 2),
                "最新成交價": round(curr_c, 2),
                "稅後未實現損益": (
                    f"{net_pnl:+,} ({net_roi:+.2f}%)"
                ),
                "自動初始停損": round(init_stp, 2),
                "含稅損益兩平價": be_price,
                "尾盤決策指令(13:15)": action,
            })

        if exit_results:
            st.markdown("##### 📋 庫存即時出場決策總表")
            st.dataframe(
                pd.DataFrame(exit_results),
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info(
                "目前帳戶空手，尚無持有部位需要出場檢核。"
            )

        st.markdown("---")
        ed_col, sell_col = st.columns([3, 2])

        with ed_col:
            st.markdown(
                "##### 📝 庫存登記與編輯（自動抓取股名與記帳）"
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
                        }
                    ]
                )
                default_holdings = pd.DataFrame(editor_rows)

                edited_holdings = st.data_editor(
                    default_holdings,
                    num_rows="dynamic",
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "代號": st.column_config.TextColumn(
                            "股票代號 (如 2330)",
                            required=False,
                        ),
                        "買進均價": st.column_config.NumberColumn(
                            "買進均價",
                            min_value=0.0,
                            format="%.2f",
                        ),
                        "目前持有股數": st.column_config.NumberColumn(
                            "持有股數", min_value=0, step=1
                        ),
                    },
                    key=f"s3_ed_{st.session_state['editor_version']}",
                )

                auto_log_buy = st.checkbox(
                    "新增／加碼股數自動寫入買進交易紀錄",
                    value=True,
                )
                submitted = st.form_submit_button(
                    "💾 儲存庫存並同步更新資金",
                    use_container_width=True,
                    type="primary",
                )

            if submitted:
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
                        old_cost_map.get(oc, 0.0)
                        + opx * osh
                    )

                cleaned = []
                new_qty_map = {}
                new_cost_map = {}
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

                    if raw_code and buy_p > 0 and shares > 0:
                        cleaned.append({
                            "代號": raw_code,
                            "買進均價": round(buy_p, 2),
                            "目前持有股數": shares,
                        })
                        new_qty_map[raw_code] = (
                            new_qty_map.get(raw_code, 0)
                            + shares
                        )
                        new_cost_map[raw_code] = (
                            new_cost_map.get(raw_code, 0.0)
                            + buy_p * shares
                        )

                if auto_log_buy:
                    today_str = datetime.datetime.now(
                        TW_TZ
                    ).strftime("%Y-%m-%d")
                    for n_code, n_sh in new_qty_map.items():
                        o_sh = old_qty_map.get(n_code, 0)
                        if n_sh > o_sh:
                            add_sh = n_sh - o_sh
                            diff_val = (
                                new_cost_map[n_code]
                                - old_cost_map.get(
                                    n_code, 0.0
                                )
                            )
                            est_px = (
                                round(diff_val / add_sh, 2)
                                if diff_val > 0
                                else round(
                                    new_cost_map[n_code]
                                    / n_sh,
                                    2,
                                )
                            )
                            b_rec = calc_buy_detail(
                                est_px, add_sh
                            )
                            st.session_state[
                                "trade_history"
                            ].append({
                                "交易日期": today_str,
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
                                "收付淨額": -b_rec[
                                    "total_cost"
                                ],
                                "買進成本": b_rec[
                                    "total_cost"
                                ],
                                "稅後已實現損益": 0,
                                "報酬率(%)": 0.0,
                                "備註": "庫存新增自動記帳",
                            })

                st.session_state["saved_holdings"] = cleaned
                st.session_state["editor_version"] += 1
                persist_state(
                    st.session_state["saved_base_cash"],
                    cleaned,
                    st.session_state["trade_history"],
                )
                st.rerun()

        with sell_col:
            st.markdown("##### 💰 賣出平倉入帳結算")
            if st.session_state["saved_holdings"]:
                hold_opts = [
                    f"{h['代號']} {resolve_stock_name(h['代號'], live_map)} "
                    f"({h['目前持有股數']}股 @ {h['買進均價']})"
                    for h in st.session_state[
                        "saved_holdings"
                    ]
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
                        max_value=int(
                            tgt_h["目前持有股數"]
                        ),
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
                    settle_btn = st.form_submit_button(
                        "✅ 確認賣出並入帳現金",
                        use_container_width=True,
                    )

                if settle_btn:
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

                    new_cash = (
                        int(
                            st.session_state[
                                "saved_base_cash"
                            ]
                        )
                        + r_pnl
                    )
                    upd_list = []
                    for idx_h, h_it in enumerate(
                        st.session_state["saved_holdings"]
                    ):
                        if idx_h == sel_i:
                            rem = o_sh - int(sell_sh_in)
                            if rem > 0:
                                upd_list.append({
                                    "代號": c_sold,
                                    "買進均價": o_buy,
                                    "目前持有股數": rem,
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
                        "saved_base_cash"
                    ] = new_cash
                    st.session_state[
                        "saved_holdings"
                    ] = upd_list
                    st.session_state["editor_version"] += 1
                    persist_state(
                        new_cash,
                        upd_list,
                        st.session_state["trade_history"],
                    )
                    st.rerun()
            else:
                st.caption("尚無庫存可執行賣出平倉。")

    # ------------------------------------------------------
    # 分頁三：Stage 4 帳戶損益總表與買賣交易帳本
    # ------------------------------------------------------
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
            (
                calc_unrealized_net_pnl
                / total_buy_cost
                * 100
            )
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
            df_chart["筆數序號"] = range(
                1, len(df_chart) + 1
            )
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
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.info(
                    "目前帳戶空手，尚無未實現損益庫存。"
                )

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
                    use_container_width=True,
                    hide_index=True,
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
                    use_container_width=True,
                    hide_index=True,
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
                        use_container_width=True,
                    )

                if m_submit:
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
                                "收付淨額": -bd[
                                    "total_cost"
                                ],
                                "買進成本": bd[
                                    "total_cost"
                                ],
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
                            st.session_state[
                                "saved_base_cash"
                            ],
                            st.session_state[
                                "saved_holdings"
                            ],
                            st.session_state[
                                "trade_history"
                            ],
                        )
                        st.rerun()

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
                        st.session_state[
                            "trade_history"
                        ].pop(del_idx)
                        persist_state(
                            st.session_state[
                                "saved_base_cash"
                            ],
                            st.session_state[
                                "saved_holdings"
                            ],
                            st.session_state[
                                "trade_history"
                            ],
                        )
                        st.rerun()

    # ------------------------------------------------------
    # 分頁四：策略風控與費率規格速查
    # ------------------------------------------------------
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
                    {"參數項目": "初始停損距離區間", "系統設定值": "3.5% ～ 8.0%（取 max(5日低點, 20MA)）"},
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


render_live_terminal()
