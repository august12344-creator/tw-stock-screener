import ast
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
import json
import math
import os
import re
import time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
import streamlit as st
import yfinance as yf

# ==========================================================
# 0. 頁面與視覺設計（高對比極簡金融終端風 v7.3 Pro）
# ==========================================================
st.set_page_config(
    page_title="台股量化波段交易終端 v7.3 Pro",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Noto+Sans+TC:wght@400;500;700&display=swap');
html, body, [class*="css"] {
    font-family: 'Inter', 'Noto Sans TC', -apple-system, BlinkMacSystemFont, sans-serif;
}
.block-container {
    padding-top: 1.1rem;
    padding-bottom: 2.5rem;
    max-width: 1480px;
}
.main-title {
    font-size: 1.55rem;
    font-weight: 700;
    color: #0F172A;
    margin-bottom: 0.1rem;
    letter-spacing: -0.02em;
}
.sub-caption {
    font-size: 0.86rem;
    color: #475569;
    margin-bottom: 0.9rem;
}
.status-banner-green {
    background: linear-gradient(90deg, #ECFDF5 0%, #D1FAE5 100%);
    border-left: 5px solid #059669;
    color: #065F46;
    padding: 0.85rem 1.1rem;
    border-radius: 6px;
    font-weight: 600;
    font-size: 0.96rem;
    margin: 0.6rem 0 1rem 0;
}
.status-banner-hybrid {
    background: linear-gradient(90deg, #FFFBEB 0%, #FEF3C7 100%);
    border-left: 5px solid #D97706;
    color: #92400E;
    padding: 0.85rem 1.1rem;
    border-radius: 6px;
    font-weight: 600;
    font-size: 0.96rem;
    margin: 0.6rem 0 1rem 0;
}
.status-banner-red {
    background: linear-gradient(90deg, #FEF2F2 0%, #FEE2E2 100%);
    border-left: 5px solid #DC2626;
    color: #991B1B;
    padding: 0.85rem 1.1rem;
    border-radius: 6px;
    font-weight: 600;
    font-size: 0.96rem;
    margin: 0.6rem 0 1rem 0;
}
.time-gate-box {
    background-color: #FFFBEB;
    border: 1px solid #F59E0B;
    border-left: 5px solid #D97706;
    color: #92400E;
    padding: 0.72rem 1rem;
    border-radius: 6px;
    font-size: 0.88rem;
    margin-bottom: 0.85rem;
}
.time-gate-ok {
    background-color: #F0F9FF;
    border: 1px solid #BAE6FD;
    border-left: 5px solid #0284C7;
    color: #075985;
    padding: 0.72rem 1rem;
    border-radius: 6px;
    font-size: 0.88rem;
    margin-bottom: 0.85rem;
}
div[data-testid="stMetric"] {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    padding: 0.72rem 0.85rem;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
div[data-testid="stMetricLabel"] {
    font-size: 0.80rem;
    color: #64748B;
    font-weight: 600;
}
div[data-testid="stMetricValue"] {
    font-size: 1.28rem;
    font-weight: 700;
    color: #0F172A;
    font-variant-numeric: tabular-nums;
}
.section-header {
    font-size: 1.08rem;
    font-weight: 700;
    color: #1E293B;
    margin-top: 0.8rem;
    margin-bottom: 0.5rem;
    padding-bottom: 0.3rem;
    border-bottom: 2px solid #E2E8F0;
}
</style>
""", unsafe_allow_html=True)

# ==========================================================
# 1. 系統常數、本地持久化與台灣時區設定
# ==========================================================
DATA_FILE = "portfolio_data.json"
DEFAULT_INITIAL_CASH = 306000
TW_TZ = ZoneInfo("Asia/Taipei")

CONFIG = {
    "etf_ticker": "0050.TW",
    "fee_rate": 0.001425 * 0.28,           # 國泰電子下單 2.8 折
    "min_fee": 1,                          # 最低手續費 1 元
    "stock_tax_rate": 0.003,               # 一般個股證交稅 0.3%
    "etf_tax_rate": 0.001,                 # ETF 證交稅 0.1%
    "risk_per_trade_pct": 0.0125,          # 單筆最大風險 1R = 1.25%
    "max_pos_pct": 0.33,                   # 單檔資金上限 33%
    "min_avg_vol_shares": 800000,          # 20日均量 >= 800張
    "max_bias_10ma": 0.06,                 # 10MA 乖離 <= 6%
    "max_bias_60ma": 0.25,                 # 60MA 乖離 <= 25%
    "min_stop_pct": 0.035,                 # 停損距下限 3.5%
    "max_stop_pct": 0.08,                  # 停損距上限 8.0%
    "tax_fee_buffer": 0.0038,              # 雙邊稅費緩衝 0.38%
    "breakeven_buffer": 1.005,             # +0.5% 含稅保本線（v5.1 階段二保本基準）
    # C組：權值中小分流（OTC 合成指數輔助濾網）
    "otc_fallback_risk_mult": 0.75,        # 權值防禦期單筆風險 0.75R
    "otc_fallback_max_positions": 2,       # 權值防禦期建議持倉上限 2 檔
    "otc_fallback_min_vol_shares": 5000000 # 權值防禦期非核心名單上市股 20日均量 >= 5,000張
}

# 核心大型權值股名單（用於櫃買基準轉弱時的權值防禦分流）
LARGE_CAP_CORE = {
    "2330", "2317", "2454", "2308", "2382",
    "2881", "2882", "2891", "3711", "2303",
    "3231", "6669", "2357", "3017", "2383",
    "2345", "2603", "2412", "3008", "2327",
}

# 200 檔台股主流與各產業領頭羊觀察池（41 檔上櫃 .TWO 同步作為櫃買基準指數樣本）
STOCK_UNIVERSE = {
    "2330.TW": ("台積電", "半導體晶圓"), "2303.TW": ("聯電", "半導體晶圓"),
    "2344.TW": ("華邦電", "記憶體"), "2408.TW": ("南亞科", "記憶體"),
    "3260.TWO": ("威剛", "記憶體"), "2337.TW": ("旺宏", "記憶體"),
    "4967.TW": ("十銓", "記憶體"), "3711.TW": ("日月光投控", "封測"),
    "2449.TW": ("京元電子", "封測"), "2441.TW": ("超豐", "封測"),
    "6239.TW": ("力成", "封測"), "8150.TW": ("南茂", "封測"),
    "3583.TW": ("辛耘", "半導體設備"), "2464.TW": ("盟立", "半導體設備"),
    "3131.TWO": ("弘塑", "半導體設備"), "6187.TWO": ("萬潤", "半導體設備"),
    "3413.TW": ("京鼎", "半導體設備"), "3680.TWO": ("家登", "半導體設備"),
    "3363.TWO": ("上詮", "矽光子CPO"), "3450.TW": ("聯鈞", "矽光子CPO"),
    "4979.TWO": ("華星光", "矽光子CPO"), "6442.TW": ("光聖", "矽光子CPO"),
    "2454.TW": ("聯發科", "IC設計"), "3034.TW": ("聯詠", "IC設計"),
    "2379.TW": ("瑞昱", "IC設計"), "3443.TW": ("創意", "IC設計"),
    "3661.TW": ("世芯-KY", "IC設計"), "8299.TWO": ("群聯", "IC設計"),
    "2388.TW": ("威盛", "IC設計"), "4966.TWO": ("譜瑞-KY", "IC設計"),
    "5269.TW": ("祥碩", "IC設計"), "6415.TW": ("矽力*-KY", "IC設計"),
    "2317.TW": ("鴻海", "AI伺服器ODM"), "2382.TW": ("廣達", "AI伺服器ODM"),
    "3231.TW": ("緯創", "AI伺服器ODM"), "6669.TW": ("緯穎", "AI伺服器ODM"),
    "2356.TW": ("英業達", "AI伺服器ODM"), "2376.TW": ("技嘉", "AI伺服器ODM"),
    "2357.TW": ("華碩", "PC品牌"), "2324.TW": ("仁寶", "PC品牌"),
    "3017.TW": ("奇鋐", "散熱"), "3324.TWO": ("雙鴻", "散熱"),
    "2421.TW": ("建準", "散熱"), "3653.TW": ("健策", "散熱"),
    "3483.TWO": ("力致", "散熱"), "6230.TW": ("尼得科超眾", "散熱"),
    "2308.TW": ("台達電", "電源管理"), "2301.TW": ("光寶科", "電源管理"),
    "3037.TW": ("欣興", "ABF載板"), "8046.TW": ("南電", "ABF載板"),
    "3189.TW": ("景碩", "ABF載板"), "2383.TW": ("台光電", "銅箔基板CCL"),
    "6274.TWO": ("台燿", "銅箔基板CCL"), "2368.TW": ("金像電", "PCB硬板"),
    "3044.TW": ("健鼎", "PCB硬板"), "2313.TW": ("華通", "PCB硬板"),
    "4958.TW": ("臻鼎-KY", "PCB硬板"), "8358.TWO": ("金居", "玻纖銅箔"),
    "1815.TWO": ("富喬", "玻纖銅箔"), "1802.TW": ("台玻", "玻纖銅箔"),
    "3533.TW": ("嘉澤", "電子零組件"), "3023.TW": ("信邦", "電子零組件"),
    "2327.TW": ("國巨", "電子零組件"), "3665.TW": ("貿聯-KY", "電子零組件"),
    "3008.TW": ("大立光", "光學鏡頭"), "3406.TW": ("玉晶光", "光學鏡頭"),
    "2484.TW": ("希華", "石英元件"), "2409.TW": ("友達", "面板光電"),
    "3481.TW": ("群創", "面板光電"), "8069.TWO": ("元太", "面板光電"),
    "1519.TW": ("華城", "重電能源"), "1513.TW": ("中興電", "重電能源"),
    "1503.TW": ("士電", "重電能源"), "1514.TW": ("亞力", "重電能源"),
    "1609.TW": ("大亞", "電線電纜"), "2049.TW": ("上銀", "機器人自動化"),
    "2359.TW": ("所羅門", "機器人自動化"), "4576.TW": ("大銀微系統", "機器人自動化"),
    "6215.TW": ("和椿", "機器人自動化"), "2634.TW": ("漢翔", "航太軍工"),
    "8033.TW": ("雷虎", "航太軍工"), "3004.TW": ("豐達科", "航太軍工"),
    "2345.TW": ("智邦", "網通"), "5388.TW": ("中磊", "網通"),
    "6285.TW": ("啟碁", "網通"), "3596.TW": ("智易", "網通"),
    "4906.TW": ("正文", "網通"), "3029.TW": ("零壹", "資訊軟體"),
    "6214.TW": ("精誠", "資訊軟體"), "2453.TW": ("凌群", "資訊軟體"),
    "2603.TW": ("長榮", "航運"), "2609.TW": ("陽明", "航運"),
    "2618.TW": ("長榮航", "航運"), "2615.TW": ("萬海", "航運"),
    "2610.TW": ("華航", "航運"), "2881.TW": ("富邦金", "金控"),
    "2882.TW": ("國泰金", "金控"), "2891.TW": ("中信金", "金控"),
    "2886.TW": ("兆豐金", "金控"), "2884.TW": ("玉山金", "金控"),
    "6488.TWO": ("環球晶", "矽晶圓"), "5483.TWO": ("中美晶", "矽晶圓"),
    "6182.TWO": ("合晶", "矽晶圓"), "3532.TW": ("台勝科", "矽晶圓"),
    "3016.TW": ("嘉晶", "化合物半導體"), "3707.TWO": ("漢磊", "化合物半導體"),
    "3105.TWO": ("穩懋", "PA砷化鎵"), "8086.TWO": ("宏捷科", "PA砷化鎵"),
    "2455.TW": ("全新", "PA砷化鎵"), "3081.TWO": ("聯亞", "矽光子CPO"),
    "3163.TWO": ("波若威", "矽光子CPO"), "4908.TWO": ("前鼎", "矽光子CPO"),
    "6515.TW": ("穎崴", "半導體測試介面"), "6223.TWO": ("旺矽", "半導體測試介面"),
    "6683.TWO": ("雍智科技", "半導體測試介面"), "6510.TWO": ("精測", "半導體測試介面"),
    "1560.TW": ("中砂", "半導體耗材"), "8028.TW": ("昇陽半導體", "半導體晶圓"),
    "2404.TW": ("漢唐", "無塵室工程"), "6196.TW": ("帆宣", "半導體設備"),
    "6139.TW": ("亞翔", "無塵室工程"), "5536.TWO": ("聖暉*", "無塵室工程"),
    "6613.TWO": ("朋億*", "無塵室工程"), "6691.TW": ("洋基工程", "無塵室工程"),
    "5434.TW": ("崇越", "半導體通路材料"), "3010.TW": ("華立", "半導體通路材料"),
    "3702.TW": ("大聯大", "IC通路"), "3036.TW": ("文曄", "IC通路"),
    "8112.TW": ("至上", "IC通路"), "3211.TWO": ("順達", "BBU電池模組"),
    "6121.TWO": ("新普", "BBU電池模組"), "4931.TWO": ("新盛力", "BBU電池模組"),
    "6781.TW": ("AES-KY", "BBU電池模組"), "2059.TW": ("川湖", "AI伺服器機構"),
    "8210.TW": ("勤誠", "AI伺服器機構"), "3693.TWO": ("營邦", "AI伺服器機構"),
    "6117.TW": ("迎廣", "AI伺服器機構"), "3013.TW": ("晟銘電", "AI伺服器機構"),
    "2377.TW": ("微星", "PC與板卡"), "3515.TW": ("華擎", "PC與板卡"),
    "3005.TW": ("神基", "強固電腦"), "2395.TW": ("研華", "工業電腦"),
    "6414.TW": ("樺漢", "工業電腦"), "8114.TW": ("振樺電", "工業電腦"),
    "6166.TW": ("凌華", "工業電腦"), "3088.TWO": ("艾訊", "工業電腦"),
    "6206.TW": ("飛捷", "工業電腦"), "2360.TW": ("致茂", "量測與自動化"),
    "2474.TW": ("可成", "金屬機殼"), "2637.TW": ("慧洋-KY", "散裝航運"),
    "2354.TW": ("鴻準", "金屬機殼"), "4938.TW": ("和碩", "電子代工"),
    "2312.TW": ("金寶", "電子代工"), "2328.TW": ("廣宇", "電子零組件"),
    "2392.TW": ("正崴", "電子零組件"), "2492.TW": ("華新科", "被動元件"),
    "6173.TWO": ("信昌電", "被動元件"), "2478.TW": ("大毅", "被動元件"),
    "2428.TW": ("興勤", "被動元件"), "3042.TW": ("晶技", "石英元件"),
    "6271.TW": ("同欣電", "封測"), "6789.TW": ("采鈺", "光學感測"),
    "3374.TWO": ("精材", "封測"), "3264.TWO": ("欣銓", "封測"),
    "6257.TW": ("矽格", "封測"), "3265.TWO": ("台星科", "封測"),
    "2329.TW": ("華泰", "封測"), "6548.TWO": ("長科*", "導線架"),
    "2351.TW": ("順德", "導線架"), "5285.TW": ("界霖", "導線架"),
    "1504.TW": ("東元", "重電能源"), "1605.TW": ("華新", "電線電纜"),
    "9958.TW": ("世紀鋼", "離岸風電"), "3708.TW": ("上緯投控", "離岸風電"),
    "6472.TW": ("保瑞", "生技醫療"), "6869.TW": ("雲豹能源", "綠能環保"),
    "8926.TW": ("台汽電", "重電能源"), "1301.TW": ("台塑", "塑化"),
    "1303.TW": ("南亞", "塑化"), "1326.TW": ("台化", "塑化"),
    "6505.TW": ("台塑化", "塑化"), "2002.TW": ("中鋼", "鋼鐵"),
    "2014.TW": ("中鴻", "鋼鐵"), "2027.TW": ("大成鋼", "鋼鐵"),
    "1101.TW": ("台泥", "水泥"), "1102.TW": ("亞泥", "水泥"),
    "1216.TW": ("統一", "食品內需"), "2912.TW": ("統一超", "百貨零售"),
    "2207.TW": ("和泰車", "汽車"), "1319.TW": ("東陽", "汽車零組件"),
    "1522.TW": ("堤維西", "汽車零組件"), "9914.TW": ("美利達", "自行車"),
    "9921.TW": ("巨大", "自行車"), "1476.TW": ("儒鴻", "紡織成衣"),
    "1477.TW": ("聚陽", "紡織成衣"), "9904.TW": ("寶成", "製鞋"),
    "9910.TW": ("豐泰", "製鞋"), "2412.TW": ("中華電", "電信"),
    "3045.TW": ("台灣大", "電信"), "4904.TW": ("遠傳", "電信"),
}

OTC_UNIVERSE_TICKERS = [t for t in STOCK_UNIVERSE if t.endswith(".TWO")]
CODE_TO_INFO = {k.split(".")[0]: (v[0], v[1], k) for k, v in STOCK_UNIVERSE.items()}


def get_tw_now() -> datetime:
    return datetime.now(TW_TZ)


def get_default_holdings() -> list:
    return []


def load_portfolio_data() -> dict:
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "holdings" in data:
                data.setdefault("base_cash", DEFAULT_INITIAL_CASH)
                data.setdefault("trade_history", [])
                return data
        except Exception:
            pass
    return {
        "base_cash": DEFAULT_INITIAL_CASH,
        "holdings": get_default_holdings(),
        "trade_history": [],
    }


def save_portfolio_data(base_cash: float, holdings: list, trade_history: list) -> None:
    payload = {
        "base_cash": int(round(float(base_cash))),
        "holdings": holdings,
        "trade_history": trade_history,
        "updated_at": get_tw_now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    tmp_file = f"{DATA_FILE}.tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp_file, DATA_FILE)


def get_fugle_api_key() -> str:
    try:
        if "FUGLE_API_KEY" in st.secrets:
            val = str(st.secrets["FUGLE_API_KEY"]).strip()
            if val:
                return val
    except Exception:
        pass
    return os.environ.get("FUGLE_API_KEY", "").strip()


# ==========================================================
# 2. 台股 Tick 升降單位對齊與精準稅費計算引擎
# ==========================================================
def normalize_ticker(raw_code: str) -> str:
    code = str(raw_code).strip().upper()
    if not code:
        return ""
    if code.endswith(".TW") or code.endswith(".TWO"):
        return code
    base = code.split(".")[0]
    if base in CODE_TO_INFO:
        return CODE_TO_INFO[base][2]
    return f"{base}.TW"


def strip_suffix(ticker: str) -> str:
    return str(ticker).strip().upper().split(".")[0]


def is_etf_code(ticker_or_code: str) -> bool:
    code = strip_suffix(ticker_or_code)
    return code.startswith("00")


def round_tw_tick(price: float, mode: str = "nearest") -> float:
    if price <= 0 or math.isnan(price):
        return 0.0
    if price < 10:
        tick_str = "0.01"
    elif price < 50:
        tick_str = "0.05"
    elif price < 100:
        tick_str = "0.1"
    elif price < 500:
        tick_str = "0.5"
    elif price < 1000:
        tick_str = "1.0"
    else:
        tick_str = "5.0"

    d_px = Decimal(str(price))
    d_tk = Decimal(tick_str)
    rounding_map = {
        "floor": ROUND_FLOOR,
        "ceil": ROUND_CEILING,
        "nearest": ROUND_HALF_UP,
    }
    aligned = (d_px / d_tk).to_integral_value(
        rounding=rounding_map.get(mode, ROUND_HALF_UP)
    ) * d_tk
    return float(aligned)


def calc_fee(gross_amount: float) -> int:
    if gross_amount <= 0:
        return 0
    return max(CONFIG["min_fee"], math.floor(gross_amount * CONFIG["fee_rate"]))


def calc_tax(gross_amount: float, is_etf: bool = False) -> int:
    if gross_amount <= 0:
        return 0
    rate = CONFIG["etf_tax_rate"] if is_etf else CONFIG["stock_tax_rate"]
    return math.floor(gross_amount * rate)


def calc_buy_total_cost(buy_price: float, shares: int) -> int:
    gross = round(buy_price * shares)
    return int(gross + calc_fee(gross))


def calc_sell_net_proceeds(sell_price: float, shares: int, is_etf: bool = False) -> int:
    gross = round(sell_price * shares)
    fee = calc_fee(gross)
    tax = calc_tax(gross, is_etf=is_etf)
    return int(max(0, gross - fee - tax))


def calc_exact_breakeven_price(buy_price: float, shares: int, is_etf: bool = False) -> float:
    if buy_price <= 0 or shares <= 0:
        return 0.0
    total_buy_cost = calc_buy_total_cost(buy_price, shares)
    tax_rate = CONFIG["etf_tax_rate"] if is_etf else CONFIG["stock_tax_rate"]
    denom = shares * (1.0 - CONFIG["fee_rate"] - tax_rate)
    if denom <= 0:
        return round_tw_tick(buy_price * 1.006, mode="ceil")
    raw_be = (total_buy_cost + 2) / denom
    be_px = round_tw_tick(raw_be, mode="ceil")
    while calc_sell_net_proceeds(be_px, shares, is_etf=is_etf) < total_buy_cost:
        be_px = round_tw_tick(be_px + 0.01, mode="ceil")
    return be_px


def estimate_effective_roundtrip_cost_pct(est_trade_amount: float, is_etf: bool = False) -> float:
    tax_rate = CONFIG["etf_tax_rate"] if is_etf else CONFIG["stock_tax_rate"]
    if est_trade_amount <= 0:
        return CONFIG["fee_rate"] * 2 + tax_rate
    eff_fee_pct = max(CONFIG["fee_rate"], CONFIG["min_fee"] / est_trade_amount)
    return eff_fee_pct * 2 + tax_rate


# ==========================================================
# 3. 混合雙引擎報價架構（180天歷史基底 + 盤中即時行情）
# ==========================================================
def _normalize_yf_df(raw_df: pd.DataFrame) -> pd.DataFrame:
    if raw_df is None or raw_df.empty:
        return pd.DataFrame()
    df = raw_df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    cols = [c for c in ["Open", "High", "Low", "Close", "Volume"] if c in df.columns]
    df = df[cols].dropna(subset=["Close"])
    if df.empty:
        return df
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


@st.cache_data(ttl=21600, show_spinner=False)
def fetch_historical_base_data(extra_tickers_tuple: tuple) -> dict:
    """快取 6 小時：抓取過去 180 天還原權息歷史日線"""
    base_tickers = list(STOCK_UNIVERSE.keys()) + ["^TWII", "0050.TW", "WTX=F"]
    for t in extra_tickers_tuple:
        if t and t not in base_tickers:
            base_tickers.append(t)

    hist_map = {}
    chunk_size = 50
    for i in range(0, len(base_tickers), chunk_size):
        chunk = base_tickers[i:i + chunk_size]
        try:
            raw = yf.download(
                chunk,
                period="180d",
                interval="1d",
                group_by="ticker",
                auto_adjust=True,
                progress=False,
                threads=True,
            )
            if isinstance(raw.columns, pd.MultiIndex):
                lvl0 = set(raw.columns.get_level_values(0))
                for t in chunk:
                    if t in lvl0:
                        sub = _normalize_yf_df(raw[t])
                        if not sub.empty:
                            hist_map[t] = sub
            else:
                if len(chunk) == 1:
                    sub = _normalize_yf_df(raw)
                    if not sub.empty:
                        hist_map[chunk[0]] = sub
        except Exception:
            pass
    return hist_map


def _fetch_fugle_single_quote(code: str, api_key: str) -> tuple:
    url = f"https://api.fugle.tw/marketdata/v1.0/stock/intraday/quote/{code}"
    headers = {"X-API-KEY": api_key}
    try:
        resp = requests.get(url, headers=headers, timeout=3.5)
        if resp.status_code == 200:
            d = resp.json()
            close_px = d.get("closePrice") or d.get("lastPrice") or (d.get("lastTrade") or {}).get("price")
            open_px = d.get("openPrice") or close_px
            high_px = d.get("highPrice") or close_px
            low_px = d.get("lowPrice") or close_px
            vol_lots = (d.get("total") or {}).get("tradeVolume") or d.get("tradeVolume") or 0
            ref_px = d.get("referencePrice") or d.get("previousClose") or 0
            trade_date = d.get("date") or get_tw_now().strftime("%Y-%m-%d")
            if close_px and float(close_px) > 0:
                return code, {
                    "Open": float(open_px),
                    "High": float(high_px),
                    "Low": float(low_px),
                    "Close": float(close_px),
                    "Volume": float(vol_lots) * 1000.0,
                    "Ref_Close": float(ref_px) if ref_px else 0.0,
                    "has_ref": bool(ref_px and float(ref_px) > 0),
                    "date": str(trade_date)[:10],
                    "source": "Fugle即時API",
                }
    except Exception:
        pass
    return code, None


def _fetch_twse_mis_batch(codes_with_market: list) -> dict:
    """免費備援：批次查詢 TWSE / TPEx 官方盤中即時報價"""
    results = {}
    if not codes_with_market:
        return results

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://mis.twse.com.tw/stock/fibest.jsp",
    })

    batch_size = 70
    for i in range(0, len(codes_with_market), batch_size):
        batch = codes_with_market[i:i + batch_size]
        ex_ch = "|".join([f"{mkt}_{code}.tw" for code, mkt in batch])
        url = f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch={ex_ch}&json=1&delay=0"
        try:
            resp = session.get(url, timeout=4.5)
            if resp.status_code == 200:
                data = resp.json()
                for item in data.get("msgArray", []):
                    code = str(item.get("c", "")).strip()
                    if not code:
                        continue
                    z_raw = str(item.get("z", "-")).strip()
                    y_raw = str(item.get("y", "-")).strip()
                    o_raw = str(item.get("o", "-")).strip()
                    h_raw = str(item.get("h", "-")).strip()
                    l_raw = str(item.get("l", "-")).strip()
                    v_raw = str(item.get("v", "0")).strip()
                    d_raw = str(item.get("d", "")).strip()

                    def _to_f(val, fallback=0.0):
                        try:
                            if val in ("-", "", "None", "null"):
                                return fallback
                            return float(val)
                        except Exception:
                            return fallback

                    ref_px = _to_f(y_raw, 0.0)
                    last_px = _to_f(z_raw, 0.0)
                    if last_px <= 0:
                        b_list = [x for x in str(item.get("b", "")).split("_") if x and x != "-"]
                        a_list = [x for x in str(item.get("a", "")).split("_") if x and x != "-"]
                        if b_list:
                            last_px = _to_f(b_list[0], 0.0)
                        elif a_list:
                            last_px = _to_f(a_list[0], 0.0)
                        elif ref_px > 0:
                            last_px = ref_px

                    if last_px > 0:
                        open_px = _to_f(o_raw, last_px)
                        high_px = _to_f(h_raw, max(open_px, last_px))
                        low_px = _to_f(l_raw, min(open_px, last_px))
                        vol_lots = _to_f(v_raw, 0.0)
                        if len(d_raw) == 8 and d_raw.isdigit():
                            dt_str = f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}"
                        else:
                            dt_str = get_tw_now().strftime("%Y-%m-%d")

                        results[code] = {
                            "Open": open_px if open_px > 0 else last_px,
                            "High": high_px if high_px > 0 else last_px,
                            "Low": low_px if low_px > 0 else last_px,
                            "Close": last_px,
                            "Volume": vol_lots * 1000.0,
                            "Ref_Close": ref_px,
                            "has_ref": ref_px > 0,
                            "date": dt_str,
                            "source": "TWSE/TPEx即時",
                        }
        except Exception:
            pass
    return results


@st.cache_data(ttl=25, show_spinner=False)
def fetch_realtime_quotes_cached(tickers_tuple: tuple, fugle_key: str) -> tuple:
    """快取 25 秒：即時抓取 200 檔個股、加權指數與台指期最新報價"""
    live_map = {}
    used_source = "TWSE/TPEx即時"

    codes_with_mkt = []
    for t in tickers_tuple:
        if t in ("^TWII", "WTX=F"):
            continue
        code = strip_suffix(t)
        mkt = "otc" if t.endswith(".TWO") else "tse"
        codes_with_mkt.append((code, mkt))

    if fugle_key:
        used_source = "Fugle即時API"
        with ThreadPoolExecutor(max_workers=16) as pool:
            futures = [pool.submit(_fetch_fugle_single_quote, c, fugle_key) for c, _ in codes_with_mkt]
            for fut in as_completed(futures):
                c, q = fut.result()
                if q:
                    live_map[c] = q
        missing = [(c, m) for c, m in codes_with_mkt if c not in live_map]
        if missing:
            fallback_map = _fetch_twse_mis_batch(missing)
            live_map.update(fallback_map)
            if not any(v.get("source") == "Fugle即時API" for v in live_map.values()):
                used_source = "TWSE/TPEx即時(備援)"
    else:
        live_map = _fetch_twse_mis_batch(codes_with_mkt)

    try:
        idx_raw = yf.download(["^TWII", "WTX=F"], period="5d", interval="1d", group_by="ticker", progress=False, threads=True)
        if isinstance(idx_raw.columns, pd.MultiIndex):
            lvl0 = set(idx_raw.columns.get_level_values(0))
            for sym in ("^TWII", "WTX=F"):
                if sym in lvl0:
                    sub = _normalize_yf_df(idx_raw[sym])
                    if not sub.empty:
                        last_row = sub.iloc[-1]
                        prev_c = float(sub["Close"].iloc[-2]) if len(sub) >= 2 else float(last_row["Close"])
                        live_map[sym] = {
                            "Open": float(last_row["Open"]),
                            "High": float(last_row["High"]),
                            "Low": float(last_row["Low"]),
                            "Close": float(last_row["Close"]),
                            "Volume": float(last_row.get("Volume", 0.0)),
                            "Ref_Close": prev_c,
                            "has_ref": prev_c > 0,
                            "date": sub.index[-1].strftime("%Y-%m-%d"),
                            "source": "Yahoo即時",
                        }
    except Exception:
        pass

    return live_map, used_source, get_tw_now().strftime("%Y-%m-%d %H:%M:%S")


def merge_live_bar(hist_df: pd.DataFrame, live_q: dict) -> pd.DataFrame:
    """將當日即時 K 棒與 180 天歷史 K 線無縫縫合，並自動執行除權息還原校準"""
    if hist_df is None or hist_df.empty:
        if not live_q:
            return pd.DataFrame()
        dt = pd.to_datetime(live_q["date"]).normalize()
        return pd.DataFrame([{
            "Open": live_q["Open"],
            "High": live_q["High"],
            "Low": live_q["Low"],
            "Close": live_q["Close"],
            "Volume": live_q["Volume"],
        }], index=[dt])

    df = hist_df.copy()
    if not live_q or float(live_q.get("Close", 0)) <= 0:
        return df

    q_dt = pd.to_datetime(live_q["date"]).normalize()
    last_h_dt = df.index[-1]

    if q_dt > last_h_dt and live_q.get("has_ref") and float(live_q.get("Ref_Close", 0)) > 0:
        prev_hist_close = float(df["Close"].iloc[-1])
        ref_px = float(live_q["Ref_Close"])
        q_close = float(live_q["Close"])
        if 0 < ref_px < prev_hist_close * 0.995 and q_close > ref_px * 0.85:
            adj_factor = ref_px / prev_hist_close
            for col in ["Open", "High", "Low", "Close"]:
                if col in df.columns:
                    df[col] = df[col] * adj_factor

    new_row = {
        "Open": float(live_q["Open"]),
        "High": float(live_q["High"]),
        "Low": float(live_q["Low"]),
        "Close": float(live_q["Close"]),
        "Volume": float(live_q["Volume"]),
    }

    if q_dt == last_h_dt:
        for k, v in new_row.items():
            if k == "Volume" and v <= 0 and df.loc[last_h_dt, k] > 0:
                continue
            df.loc[last_h_dt, k] = v
    elif q_dt > last_h_dt:
        add_df = pd.DataFrame([new_row], index=[q_dt])
        df = pd.concat([df, add_df])

    return df


def compute_otc_synthetic_metrics(stock_hist_dict: dict, live_map: dict, taiex_index: pd.DatetimeIndex) -> dict:
    """
    C組核心指標：以觀察池 41 檔上櫃股（.TWO）等權重合成櫃買指數基準（與五年回測 100% 一致）
    回傳櫃買合成指數之收盤、漲跌幅、5/10/20MA 與多頭開關布林值。
    """
    if taiex_index is None or len(taiex_index) < 25:
        return {
            "close": 200.0, "prev_close": 200.0, "chg": 0.0, "chg_pct": 0.0,
            "ma5": 200.0, "ma10": 200.0, "ma20": 200.0, "bull": True, "count": 0,
        }

    series_dict = {}
    for t in OTC_UNIVERSE_TICKERS:
        h_df = stock_hist_dict.get(t)
        if h_df is None or h_df.empty:
            continue
        c = strip_suffix(t)
        merged = merge_live_bar(h_df, live_map.get(c))
        if not merged.empty and "Close" in merged.columns:
            series_dict[t] = merged["Close"]

    if not series_dict:
        return {
            "close": 200.0, "prev_close": 200.0, "chg": 0.0, "chg_pct": 0.0,
            "ma5": 200.0, "ma10": 200.0, "ma20": 200.0, "bull": True, "count": 0,
        }

    otc_closes = pd.DataFrame(series_dict).reindex(taiex_index).ffill()
    # 找出每檔股票在視窗內的第一個有效收盤價作為基準（基準日 = 200.0 點）
    first_valid = otc_closes.apply(lambda s: s.dropna().iloc[0] if not s.dropna().empty else np.nan)
    norm_df = otc_closes.div(first_valid, axis=1)
    synth_close = norm_df.mean(axis=1) * 200.0

    ma5_s = synth_close.rolling(5).mean()
    ma10_s = synth_close.rolling(10).mean()
    ma20_s = synth_close.rolling(20).mean()

    c_val = float(synth_close.iloc[-1])
    prev_val = float(synth_close.iloc[-2]) if len(synth_close) >= 2 else c_val
    ma5_val = float(ma5_s.iloc[-1])
    ma10_val = float(ma10_s.iloc[-1])
    ma20_val = float(ma20_s.iloc[-1])

    chg = c_val - prev_val
    chg_pct = (chg / prev_val * 100.0) if prev_val > 0 else 0.0
    bull = bool(
        not any(math.isnan(x) for x in (c_val, ma5_val, ma10_val, ma20_val))
        and (c_val > ma5_val)
        and (c_val > ma10_val)
        and (c_val > ma20_val)
        and (ma5_val > ma10_val)
    )

    return {
        "close": c_val,
        "prev_close": prev_val,
        "chg": chg,
        "chg_pct": chg_pct,
        "ma5": ma5_val,
        "ma10": ma10_val,
        "ma20": ma20_val,
        "bull": bull,
        "count": len(series_dict),
    }


def extract_latest_metrics(df: pd.DataFrame) -> dict:
    if df is None or len(df) < 20:
        return {}
    c = df["Close"]
    ma5 = float(c.rolling(5).mean().iloc[-1])
    ma10 = float(c.rolling(10).mean().iloc[-1])
    ma20 = float(c.rolling(20).mean().iloc[-1])
    ma60 = float(c.rolling(60).mean().iloc[-1]) if len(df) >= 60 else float(c.mean())
    ma20_5d_ago = float(c.rolling(20).mean().iloc[-6]) if len(df) >= 26 else ma20
    low_5d = float(df["Low"].tail(5).min())
    vol_ma20 = float(df["Volume"].tail(20).mean()) if "Volume" in df.columns else 0.0
    roc_20 = (
        float((c.iloc[-1] - c.iloc[-21]) / c.iloc[-21] * 100.0)
        if len(df) >= 21 and c.iloc[-21] > 0
        else 0.0
    )
    prev_c = float(c.iloc[-2]) if len(df) >= 2 else float(c.iloc[-1])
    cur_c = float(c.iloc[-1])
    cur_o = float(df["Open"].iloc[-1])
    cur_h = float(df["High"].iloc[-1])
    cur_l = float(df["Low"].iloc[-1])
    chg_pct = (cur_c - prev_c) / prev_c * 100.0 if prev_c > 0 else 0.0

    return {
        "Open": cur_o,
        "High": cur_h,
        "Low": cur_l,
        "Close": cur_c,
        "Prev_Close": prev_c,
        "Chg": cur_c - prev_c,
        "Chg_Pct": chg_pct,
        "MA5": ma5,
        "MA10": ma10,
        "MA20": ma20,
        "MA60": ma60,
        "MA20_5d_ago": ma20_5d_ago,
        "Low_5d": low_5d,
        "Vol_MA20": vol_ma20,
        "ROC_20": roc_20,
        "Date": df.index[-1].strftime("%Y-%m-%d"),
    }


@st.cache_data(ttl=21600, show_spinner=False)
def prepare_vectorized_history_arrays(stock_hist_dict: dict) -> dict:
    """預先將 200 檔前 179 天歷史序列轉為 NumPy 矩陣（毫秒級即時運算）"""
    tickers, codes, names, sectors = [], [], [], []
    sum_c4, sum_c9, sum_c19, sum_c59 = [], [], [], []
    sum_c19_5d_ago, low_4d, sum_v19, close_20d_ago, prev_close = [], [], [], [], []
    last_hist_dates = []

    for ticker, (name, sector) in STOCK_UNIVERSE.items():
        df = stock_hist_dict.get(ticker)
        if df is None or len(df) < 65:
            continue
        c = df["Close"].to_numpy(dtype=np.float64)
        l = df["Low"].to_numpy(dtype=np.float64)
        v = df["Volume"].to_numpy(dtype=np.float64)

        tickers.append(ticker)
        codes.append(strip_suffix(ticker))
        names.append(name)
        sectors.append(sector)
        last_hist_dates.append(df.index[-1].strftime("%Y-%m-%d"))

        sum_c4.append(np.sum(c[-4:]))
        sum_c9.append(np.sum(c[-9:]))
        sum_c19.append(np.sum(c[-19:]))
        sum_c59.append(np.sum(c[-59:]))
        sum_c19_5d_ago.append(np.sum(c[-24:-5]))
        low_4d.append(np.min(l[-4:]))
        sum_v19.append(np.sum(v[-19:]))
        close_20d_ago.append(c[-20])
        prev_close.append(c[-1])

    return {
        "tickers": np.array(tickers),
        "codes": np.array(codes),
        "names": np.array(names),
        "sectors": np.array(sectors),
        "last_hist_dates": np.array(last_hist_dates),
        "sum_c4": np.array(sum_c4, dtype=np.float64),
        "sum_c9": np.array(sum_c9, dtype=np.float64),
        "sum_c19": np.array(sum_c19, dtype=np.float64),
        "sum_c59": np.array(sum_c59, dtype=np.float64),
        "sum_c19_5d_ago": np.array(sum_c19_5d_ago, dtype=np.float64),
        "low_4d": np.array(low_4d, dtype=np.float64),
        "sum_v19": np.array(sum_v19, dtype=np.float64),
        "close_20d_ago": np.array(close_20d_ago, dtype=np.float64),
        "prev_close": np.array(prev_close, dtype=np.float64),
    }


def scan_stage2_vectorized(
    vec: dict,
    live_map: dict,
    total_equity: float,
    avail_cash: float,
    held_codes: set,
    held_sectors: set,
    large_cap_only: bool = False,
    risk_mult: float = 1.0,
) -> tuple:
    """
    向量化全池 200 檔即時多頭掃描（整合 C 組權值中小分流邏輯）：
    - 雙綠燈（large_cap_only=False, risk_mult=1.0）：全觀察池 200 檔開放，單筆風險 1.0R。
    - 權值防禦期（large_cap_only=True, risk_mult=0.75）：排除所有 .TWO 上櫃股，
      僅放行 LARGE_CAP_CORE 核心權值股或 20日均量 >= 5,000 張之上市大型股，單筆風險 0.75R。
    """
    n = len(vec["codes"])
    if n == 0:
        return [], []

    cur_open = np.copy(vec["prev_close"])
    cur_close = np.copy(vec["prev_close"])
    cur_low = np.copy(vec["prev_close"])
    cur_vol = np.zeros(n, dtype=np.float64)
    prev_c_arr = np.copy(vec["prev_close"])
    adj_ratio = np.ones(n, dtype=np.float64)
    is_live_today = np.zeros(n, dtype=bool)

    for i, c in enumerate(vec["codes"]):
        q = live_map.get(c)
        if q and float(q.get("Close", 0)) > 0:
            q_dt = str(q.get("date", ""))[:10]
            h_dt = str(vec["last_hist_dates"][i])[:10]
            q_close = float(q["Close"])
            cur_open[i] = float(q["Open"])
            cur_close[i] = q_close
            cur_low[i] = float(q["Low"])
            cur_vol[i] = float(q["Volume"])
            is_live_today[i] = True

            if q.get("has_ref") and float(q.get("Ref_Close", 0)) > 0:
                ref_px = float(q["Ref_Close"])
                prev_c_arr[i] = ref_px
                if q_dt > h_dt and 0 < ref_px < vec["prev_close"][i] * 0.995 and q_close > ref_px * 0.85:
                    adj_ratio[i] = ref_px / vec["prev_close"][i]

    ma5 = (vec["sum_c4"] * adj_ratio + cur_close) / 5.0
    ma10 = (vec["sum_c9"] * adj_ratio + cur_close) / 10.0
    ma20 = (vec["sum_c19"] * adj_ratio + cur_close) / 20.0
    ma60 = (vec["sum_c59"] * adj_ratio + cur_close) / 60.0
    ma20_prev = (vec["sum_c19_5d_ago"] * adj_ratio) / 20.0
    low_5d = np.minimum(vec["low_4d"] * adj_ratio, cur_low)
    avg_vol20 = np.where(cur_vol > 0, (vec["sum_v19"] + cur_vol) / 20.0, vec["sum_v19"] / 19.0)
    adj_c20_ago = vec["close_20d_ago"] * adj_ratio
    roc_20 = np.where(adj_c20_ago > 0, (cur_close - adj_c20_ago) / adj_c20_ago * 100.0, 0.0)
    chg_pct = np.where(prev_c_arr > 0, (cur_close - prev_c_arr) / prev_c_arr * 100.0, 0.0)

    bias_10 = (cur_close - ma10) / ma10
    bias_60 = (cur_close - ma60) / ma60

    # C組：權值中小分流檢核
    is_otc = np.char.endswith(vec["tickers"].astype(str), ".TWO")
    is_core_large = np.isin(vec["codes"], list(LARGE_CAP_CORE))
    if large_cap_only:
        cond_large_cap = (~is_otc) & (is_core_large | (avg_vol20 >= CONFIG["otc_fallback_min_vol_shares"]))
    else:
        cond_large_cap = np.ones(n, dtype=bool)

    # 五道核心濾網向量化布林遮罩
    cond_vol = avg_vol20 >= CONFIG["min_avg_vol_shares"]
    cond_trend = (
        (cur_close > ma5)
        & (cur_close > ma10)
        & (cur_close > ma20)
        & (cur_close > ma60)
        & (ma5 > ma10)
        & (ma20 > ma20_prev)
    )
    cond_bias = (bias_10 <= CONFIG["max_bias_10ma"]) & (bias_60 <= CONFIG["max_bias_60ma"])
    cond_black_k = (cur_close < cur_open) & (chg_pct < 9.5) & (chg_pct > -9.5)

    raw_stop = np.maximum(low_5d, ma20)
    init_stop_arr = np.array([round_tw_tick(x, mode="floor") for x in raw_stop], dtype=np.float64)
    stop_dist = np.where(cur_close > 0, (cur_close - init_stop_arr) / cur_close, 0.0)
    cond_stop_dist = (stop_dist >= CONFIG["min_stop_pct"]) & (stop_dist <= CONFIG["max_stop_pct"])

    cond_pass = cond_large_cap & cond_vol & cond_trend & cond_bias & cond_black_k & cond_stop_dist

    risk_1r = total_equity * CONFIG["risk_per_trade_pct"] * risk_mult
    max_pos_budget = total_equity * CONFIG["max_pos_pct"]

    passed_rows = []
    watch_rows = []

    for i in range(n):
        code = str(vec["codes"][i])
        name = str(vec["names"][i])
        sector = str(vec["sectors"][i])
        c_px = float(cur_close[i])
        s_px = float(init_stop_arr[i])
        s_dist = float(stop_dist[i])
        r20 = float(roc_20[i])
        b10 = float(bias_10[i])
        vol_lots = int(round(avg_vol20[i] / 1000.0))

        rps = max(0.01, c_px - s_px)
        shares_by_risk = math.floor(risk_1r / rps)
        cap_limit = min(max_pos_budget, avail_cash)
        shares_by_cap = math.floor(cap_limit / (c_px * (1.0 + CONFIG["fee_rate"]))) if c_px > 0 else 0
        sug_shares = max(0, min(shares_by_risk, shares_by_cap))
        while sug_shares > 0 and calc_buy_total_cost(c_px, sug_shares) > avail_cash:
            sug_shares -= 1
        est_cost = calc_buy_total_cost(c_px, sug_shares) if sug_shares > 0 else 0

        if cond_pass[i]:
            tags = []
            if code in held_codes:
                tags.append("已持有")
            if sector in held_sectors:
                tags.append("同族群已持有")
            if sug_shares <= 0:
                tags.append("可用現金不足")
            if not is_live_today[i]:
                tags.append("盤前昨收試算")
            if large_cap_only:
                tags.append("權值防禦0.75R")
            note_str = " / ".join(tags) if tags else "✅ 可立即開倉"

            passed_rows.append({
                "排序": 0,
                "代號": code,
                "名稱": name,
                "細分族群": sector,
                "參考買價": round(c_px, 2),
                "初始停損": round(s_px, 2),
                "停損距(%)": round(s_dist * 100.0, 2),
                "20日動能(%)": round(r20, 2),
                "10MA乖離(%)": round(b10 * 100.0, 2),
                "建議零股數": int(sug_shares),
                "預估總成本": int(est_cost),
                "狀態備註": note_str,
            })
        else:
            if cond_trend[i] and cond_vol[i] and cond_bias[i]:
                reasons = []
                if large_cap_only and not cond_large_cap[i]:
                    reasons.append("櫃買轉弱(權值防禦期暫停中小/上櫃股)")
                if not cond_black_k[i]:
                    reasons.append("今日收紅K(等拉回黑K)")
                if not cond_stop_dist[i]:
                    reasons.append(f"停損距{s_dist*100:.1f}%(需3.5%~8%)")
                watch_rows.append({
                    "代號": code,
                    "名稱": name,
                    "細分族群": sector,
                    "現價": round(c_px, 2),
                    "20日動能(%)": round(r20, 2),
                    "10MA乖離(%)": round(b10 * 100.0, 2),
                    "20日均量(張)": vol_lots,
                    "未觸發原因": "；".join(reasons),
                })

    passed_rows.sort(key=lambda x: x["20日動能(%)"], reverse=True)
    for idx_no, item in enumerate(passed_rows, start=1):
        item["排序"] = idx_no

    watch_rows.sort(key=lambda x: x["20日動能(%)"], reverse=True)
    return passed_rows, watch_rows


# ==========================================================
# 4. 狀態初始化與側邊欄（獨立帳戶餘額與風控計算）
# ==========================================================
if "portfolio_initialized" not in st.session_state:
    persisted = load_portfolio_data()
    st.session_state["base_cash"] = int(persisted["base_cash"])
    st.session_state["saved_holdings"] = persisted["holdings"]
    st.session_state["trade_history"] = persisted["trade_history"]
    st.session_state["portfolio_initialized"] = True

st.markdown('<div class="main-title">📈 台股量化波段交易終端 <span style="font-size:0.95rem;color:#0284C7;font-weight:600;">v7.3 Pro 權值中小分流定案版</span></div>', unsafe_allow_html=True)
st.markdown('<div class="sub-caption">純做多動能趨勢波段｜加權＋櫃買雙指數分流（雙綠燈 1.0R 全池 / 櫃買弱 0.75R 權值防禦）｜盤前/盤中極速運算＋13:15 尾盤確認</div>', unsafe_allow_html=True)

with st.sidebar:
    st.header("💼 帳戶資金與風控參數")

    base_cash_input = st.number_input(
        "可用現金餘額（元）",
        min_value=0,
        max_value=100_000_000,
        value=int(st.session_state["base_cash"]),
        step=1000,
        help="填入交割帳戶目前實際可用現金（扣除已買入庫存成本後的餘額）。",
    )
    if base_cash_input != st.session_state["base_cash"]:
        st.session_state["base_cash"] = int(base_cash_input)
        save_portfolio_data(
            st.session_state["base_cash"],
            st.session_state["saved_holdings"],
            st.session_state["trade_history"],
        )

    sidebar_metrics_box = st.container()
    st.divider()

    auto_refresh = st.toggle("⚡ 開啟盤中 30 秒自動輪詢", value=True)
    if st.button("🔄 立即手動刷新報價", width="stretch"):
        fetch_realtime_quotes_cached.clear()
        st.rerun()
    if st.button("📥 重載 180 天歷史 K 線基底", width="stretch"):
        fetch_historical_base_data.clear()
        prepare_vectorized_history_arrays.clear()
        fetch_realtime_quotes_cached.clear()
        st.rerun()

    st.divider()
    with st.expander("🔑 Fugle API 狀態（選填）", expanded=False):
        fugle_key_env = get_fugle_api_key()
        if fugle_key_env:
            st.success("已偵測到環境變數 / Secrets API Key")
            active_fugle_key = fugle_key_env
        else:
            active_fugle_key = st.text_input(
                "輸入 Fugle API Key（留空自動走 TWSE/TPEx 官方免費即時源）",
                type="password",
            ).strip()

    with st.expander("💾 本地帳本備份與還原", expanded=False):
        export_json = json.dumps(
            {
                "base_cash": st.session_state["base_cash"],
                "holdings": st.session_state["saved_holdings"],
                "trade_history": st.session_state["trade_history"],
            },
            ensure_ascii=False,
            indent=2,
        )
        st.download_button(
            label="下載 portfolio_data.json 備份",
            data=export_json,
            file_name=f"portfolio_backup_{get_tw_now().strftime('%Y%m%d')}.json",
            mime="application/json",
            width="stretch",
        )


# ==========================================================
# 5. 核心即時監控區塊（st.fragment 局部刷新，不打斷表單輸入）
# ==========================================================
extra_holding_tickers = tuple(
    sorted({normalize_ticker(h.get("code", "")) for h in st.session_state["saved_holdings"] if h.get("code")})
)
all_query_tickers = tuple(sorted(set(list(STOCK_UNIVERSE.keys()) + ["^TWII", "0050.TW", "WTX=F"] + list(extra_holding_tickers))))

with st.spinner("載入 180 天還原權息歷史基底（快取 6 小時）..."):
    stock_hist_dict = fetch_historical_base_data(extra_holding_tickers)
    vec_arrays = prepare_vectorized_history_arrays(stock_hist_dict)


@st.fragment(run_every=30 if auto_refresh else None)
def render_live_monitoring_fragment():
    now_tw = get_tw_now()
    hhmm = now_tw.hour * 100 + now_tw.minute
    is_weekday = now_tw.weekday() < 5

    if is_weekday and 900 <= hhmm < 1315:
        st.markdown(
            f'<div class="time-gate-box">⏳ <b>盤中觀察期（台灣時間 {now_tw.strftime("%H:%M:%S")}）</b>：'
            f'目前距離 <b>13:15 尾盤決策確認點</b> 尚有時間，以下為即時動態試算，請待 13:15 後確認站穩/跌破再行下單。</div>',
            unsafe_allow_html=True,
        )
    elif is_weekday and 1315 <= hhmm <= 1330:
        st.markdown(
            f'<div class="time-gate-ok">🎯 <b>黃金尾盤執行窗口（台灣時間 {now_tw.strftime("%H:%M:%S")}）</b>：'
            f'已進入 13:15～13:30 決策窗口，請依下方亮紅底／亮黃底庫存指令與選股清單執行下單！</div>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f'<div class="time-gate-ok">📊 <b>盤後／盤前復盤模式（台灣時間 {now_tw.strftime("%H:%M:%S")}）</b>：'
            f'目前非盤中時段，系統自動以最新收盤價為您試算明日盤前預備名單與風控水位。</div>',
            unsafe_allow_html=True,
        )

    live_map, data_src, fetched_ts = fetch_realtime_quotes_cached(all_query_tickers, active_fugle_key)
    st.caption(f"⚡ 報價來源：**{data_src}** ｜ 最後更新：**{fetched_ts}**（台灣時間）｜ 歷史基準池：**{len(vec_arrays['codes'])} 檔**")

    # 1. 加權指數 + 櫃買觀察基準（41 檔 .TWO 合成）+ 台指期指標計算
    taiex_base = stock_hist_dict.get("^TWII")
    taiex_merged = merge_live_bar(taiex_base, live_map.get("^TWII"))
    idx = extract_latest_metrics(taiex_merged)

    otc_m = compute_otc_synthetic_metrics(
        stock_hist_dict,
        live_map,
        taiex_merged.index if not taiex_merged.empty else None,
    )

    wtx_merged = merge_live_bar(stock_hist_dict.get("WTX=F"), live_map.get("WTX=F"))
    wtx = extract_latest_metrics(wtx_merged)

    # 2. 計算目前庫存總市值與帳戶總淨值（權益數）
    holdings_list = st.session_state["saved_holdings"]
    total_pos_net_value = 0
    total_pos_cost = 0
    enriched_holdings = []

    for h in holdings_list:
        code = strip_suffix(h["code"])
        ticker = normalize_ticker(h["code"])
        shares = int(h["shares"])
        buy_px = float(h["buy_price"])
        init_stop = float(h["init_stop"])
        peak_px = float(h.get("peak_price", buy_px))
        etf_flag = is_etf_code(code)

        hist_s = stock_hist_dict.get(ticker)
        merged_s = merge_live_bar(hist_s, live_map.get(code))
        m_s = extract_latest_metrics(merged_s)

        cur_px = float(m_s["Close"]) if m_s else buy_px
        day_high = float(m_s["High"]) if m_s else cur_px
        ma20_val = float(m_s["MA20"]) if m_s else 0.0

        buy_date_str = str(h.get("buy_date", ""))
        today_str = now_tw.strftime("%Y-%m-%d")
        if buy_date_str and today_str > buy_date_str:
            new_peak = max(peak_px, day_high, cur_px)
        else:
            new_peak = max(peak_px, cur_px)

        if new_peak > peak_px:
            h["peak_price"] = round(new_peak, 2)
            save_portfolio_data(
                st.session_state["base_cash"],
                st.session_state["saved_holdings"],
                st.session_state["trade_history"],
            )

        buy_cost = int(h.get("total_buy_cost") or calc_buy_total_cost(buy_px, shares))
        net_val = calc_sell_net_proceeds(cur_px, shares, is_etf=etf_flag)
        unrealized_pnl = net_val - buy_cost
        unrealized_pct = (unrealized_pnl / buy_cost * 100.0) if buy_cost > 0 else 0.0

        total_pos_cost += buy_cost
        total_pos_net_value += net_val

        enriched_holdings.append({
            **h,
            "code": code,
            "ticker": ticker,
            "cur_px": cur_px,
            "ma20": ma20_val,
            "peak_px": new_peak,
            "buy_cost": buy_cost,
            "net_val": net_val,
            "unrealized_pnl": unrealized_pnl,
            "unrealized_pct": unrealized_pct,
            "is_etf": etf_flag,
        })

    avail_cash = int(st.session_state["base_cash"])
    total_equity = avail_cash + total_pos_net_value

    # 3. 判定雙指數大盤燈號（C組：權值中小分流）
    taiex_bull = False
    if idx:
        taiex_bull = (
            (idx["Close"] > idx["MA5"])
            and (idx["Close"] > idx["MA10"])
            and (idx["Close"] > idx["MA20"])
            and (idx["MA5"] > idx["MA10"])
        )

    otc_bull = bool(otc_m.get("bull", True))
    large_cap_only = bool(taiex_bull and (not otc_bull))
    effective_risk_mult = CONFIG["otc_fallback_risk_mult"] if large_cap_only else 1.0

    # 更新側邊欄即時資金與動態風控指標
    with sidebar_metrics_box:
        st.metric("帳戶總淨值（權益數）", f"{total_equity:,} 元")
        c_s1, c_s2 = st.columns(2)
        c_s1.metric("庫存淨市值", f"{total_pos_net_value:,}")
        if large_cap_only:
            c_s2.metric(
                "單筆風險 (0.75R)",
                f"{int(round(total_equity * CONFIG['risk_per_trade_pct'] * effective_risk_mult)):,}",
                delta="權值防禦縮水",
                delta_color="off",
            )
        else:
            c_s2.metric(
                "單筆最大風險 (1R)",
                f"{int(round(total_equity * CONFIG['risk_per_trade_pct'])):,}",
            )
        st.metric("單檔資金上限 (33%)", f"{int(round(total_equity * CONFIG['max_pos_pct'])):,} 元")

    # 4. 大盤指標看板（7 欄：加權、櫃買基準、台指期、四大均線）
    col1, col2, col3, col4, col5, col6, col7 = st.columns(7)
    if idx:
        col1.metric(
            "加權指數 (TAIEX)",
            f"{idx['Close']:,.2f}",
            f"{idx['Chg']:+,.2f} ({idx['Chg_Pct']:+.2f}%)",
        )
        otc_tag = "多頭" if otc_bull else "轉弱"
        col2.metric(
            f"櫃買基準 ({otc_tag})",
            f"{otc_m['close']:,.2f}",
            f"{otc_m['chg']:+,.2f} ({otc_m['chg_pct']:+.2f}%)",
        )
        col3.metric(
            "台指期近月",
            f"{wtx['Close']:,.0f}" if wtx else "N/A",
            f"{wtx['Chg']:+,.0f} ({wtx['Chg_Pct']:+.2f}%)" if wtx else None,
        )
        col4.metric("加權 5MA", f"{idx['MA5']:,.2f}", "站上" if idx["Close"] > idx["MA5"] else "跌破")
        col5.metric("加權 10MA", f"{idx['MA10']:,.2f}", "站上" if idx["Close"] > idx["MA10"] else "跌破")
        col6.metric("加權 20MA", f"{idx['MA20']:,.2f}", "站上" if idx["Close"] > idx["MA20"] else "跌破")
        col7.metric("加權 60MA", f"{idx['MA60']:,.2f}", "站上" if idx["Close"] > idx["MA60"] else "跌破")

    if taiex_bull and otc_bull:
        st.markdown(
            f'<div class="status-banner-green">🟢 <b>雙指數多頭綠燈開啟</b>：'
            f'加權指數（{idx["Close"]:,.2f}）與櫃買基準（{otc_m["close"]:,.2f} / 20MA {otc_m["ma20"]:,.2f}）同步多頭排列，'
            f'開放全觀察池 200 檔開新倉（單筆風險 1.0R｜建議上限 3 檔）。</div>',
            unsafe_allow_html=True,
        )
    elif taiex_bull and (not otc_bull):
        st.markdown(
            f'<div class="status-banner-hybrid">🟡 <b>權值防禦黃綠燈啟動（權值強、中小弱）</b>：'
            f'加權指數站穩多頭，但櫃買基準（{otc_m["close"]:,.2f} vs 20MA {otc_m["ma20"]:,.2f}）轉弱，'
            f'自動排除上櫃與中小型股，<b>僅限核心權值／均量 ≥ 5,000 張上市股</b>，單筆風險降為 <b>0.75R</b>（建議上限 2 檔）。</div>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            '<div class="status-banner-red">🔴 <b>大盤多頭開關關閉</b>：加權指數未滿足站上 5/10/20MA 且 5MA > 10MA，'
            '依紀律<b>全面空手抱現金觀望</b>，嚴禁新開倉（僅執行既有庫存之移動停利與停損）。</div>',
            unsafe_allow_html=True,
        )

    # 5. 第一區塊：現有庫存三階段移動停利監控表
    st.markdown('<div class="section-header">🛡️ 庫存風控與三階段全倉移動停利監控</div>', unsafe_allow_html=True)
    if not enriched_holdings:
        st.info("目前無持有庫存。若需登記新買入部位，請至下方「⚙️ 庫存登記與帳本管理」分頁新增。")
    else:
        exit_results = []
        for pos in enriched_holdings:
            buy_px = float(pos["buy_price"])
            cur_px = float(pos["cur_px"])
            init_stop = float(pos["init_stop"])
            peak_px = float(pos["peak_px"])
            ma20 = float(pos["ma20"])
            shares = int(pos["shares"])

            rps = max(0.01, buy_px - init_stop)
            cur_r = (cur_px - buy_px) / rps
            max_r = (peak_px - buy_px) / rps

            exact_be = calc_exact_breakeven_price(buy_px, shares, is_etf=pos["is_etf"])
            buf_be = round_tw_tick(buy_px * CONFIG["breakeven_buffer"], mode="ceil")
            be_price = max(exact_be, buf_be)

            if max_r >= 2.0:
                stage = "🚀 階段三 (+2R以上)"
                trail_ma20 = round_tw_tick(ma20, mode="floor") if ma20 > 0 else init_stop
                plus_1r_px = round_tw_tick(buy_px + rps, mode="floor")
                eff_stop = max(init_stop, be_price, plus_1r_px, trail_ma20)
                if cur_px < eff_stop:
                    cmd = f"🚨 跌破移動停利線({eff_stop:.2f}) ➔ 13:15全數市價停利"
                else:
                    cmd = f"✅ 續抱讓利潤奔跑 (守 {eff_stop:.2f})"
            elif max_r >= 1.0:
                stage = "🛡️ 階段二 (+1R保本)"
                eff_stop = max(init_stop, be_price)
                if cur_px < eff_stop:
                    cmd = f"🚨 跌破含稅保本線({eff_stop:.2f}) ➔ 13:15全數保本出場"
                else:
                    cmd = f"🟡 已啟動零虧損防護 (保本線 {eff_stop:.2f})"
            else:
                stage = "⏳ 階段一 (初始防守)"
                eff_stop = init_stop
                if cur_px < eff_stop:
                    cmd = f"🚨 跌破初始停損({eff_stop:.2f}) ➔ 13:15無條件停損"
                else:
                    cmd = f"⏳ 續抱觀察 (距停損 {(cur_px - eff_stop) / cur_px * 100:.1f}%)"

            exit_results.append({
                "代號": pos["code"],
                "名稱": pos["name"],
                "零股數": shares,
                "買進均價": round(buy_px, 2),
                "現價": round(cur_px, 2),
                "含稅損益(元)": int(pos["unrealized_pnl"]),
                "報酬率(%)": round(pos["unrealized_pct"], 2),
                "波段最高": round(peak_px, 2),
                "最高R倍數": round(max_r, 2),
                "目前R倍數": round(cur_r, 2),
                "當前防守線": round(eff_stop, 2),
                "風控階段": stage,
                "尾盤決策指令(13:15)": cmd,
            })

        df_exit = pd.DataFrame(exit_results)

        def _highlight_exit_row(row):
            cmd = str(row.get("尾盤決策指令(13:15)", ""))
            if "🚨" in cmd:
                return ["background-color: rgba(239, 68, 68, 0.16)"] * len(row)
            if "🟡" in cmd:
                return ["background-color: rgba(245, 158, 11, 0.16)"] * len(row)
            return [""] * len(row)

        styled_exit = df_exit.style.apply(_highlight_exit_row, axis=1).format({
            "買進均價": "{:.2f}",
            "現價": "{:.2f}",
            "含稅損益(元)": "{:+,d}",
            "報酬率(%)": "{:+.2f}%",
            "波段最高": "{:.2f}",
            "最高R倍數": "{:+.2f}R",
            "目前R倍數": "{:+.2f}R",
            "當前防守線": "{:.2f}",
        })
        st.dataframe(styled_exit, width="stretch", hide_index=True)

    # 6. 第二區塊：全池 200 檔向量化動能選股雷達
    st.markdown('<div class="section-header">🎯 動能趨勢選股雷達（按 20 日動能 ROC 排序）</div>', unsafe_allow_html=True)

    held_codes_set = {p["code"] for p in enriched_holdings}
    held_sectors_set = {p.get("sector", "") for p in enriched_holdings if p.get("sector")}

    passed_rows, watch_rows = scan_stage2_vectorized(
        vec_arrays,
        live_map,
        total_equity=total_equity,
        avail_cash=avail_cash,
        held_codes=held_codes_set,
        held_sectors=held_sectors_set,
        large_cap_only=large_cap_only,
        risk_mult=effective_risk_mult,
    )

    if large_cap_only and len(enriched_holdings) >= CONFIG["otc_fallback_max_positions"]:
        st.warning(
            f"⚠️ 目前為「權值防禦模式」（櫃買基準轉弱），建議持倉上限為 **{CONFIG['otc_fallback_max_positions']} 檔**"
            f"（目前已持有 {len(enriched_holdings)} 檔），建議優先消化現有庫存再評估開新倉。"
        )

    if not taiex_bull:
        st.warning("大盤目前為紅燈空手狀態，今日不建議開立任何新倉。下方僅列出技術面仍強勢之觀察標的供復盤參考。")

    if passed_rows:
        df_pass = pd.DataFrame(passed_rows)
        st.dataframe(
            df_pass,
            width="stretch",
            hide_index=True,
            column_config={
                "排序": st.column_config.NumberColumn("排序", format="%d"),
                "參考買價": st.column_config.NumberColumn("參考買價", format="%.2f"),
                "初始停損": st.column_config.NumberColumn("初始停損", format="%.2f"),
                "停損距(%)": st.column_config.NumberColumn("停損距(%)", format="%.2f%%"),
                "20日動能(%)": st.column_config.NumberColumn("20日動能(%)", format="%+.2f%%"),
                "10MA乖離(%)": st.column_config.NumberColumn("10MA乖離(%)", format="%+.2f%%"),
                "建議零股數": st.column_config.NumberColumn("建議零股數", format="%d 股"),
                "預估總成本": st.column_config.NumberColumn("預估總成本", format="$%d"),
            },
        )
    else:
        if large_cap_only:
            st.info("目前「權值防禦模式」下（僅限核心權值／均量 ≥ 5,000 張上市股），尚無同時滿足四線多頭、乖離合格與實體黑K之標的。")
        else:
            st.info("目前 200 檔觀察池中，尚無同時滿足四線多頭、乖離合格、停損距 3.5%~8% 且收實體黑K之標的。")

    with st.expander(f"👀 查看「準候選觀察池」（均線多頭已成型，等待拉回黑K或權值解鎖｜共 {len(watch_rows)} 檔）", expanded=False):
        if watch_rows:
            st.dataframe(pd.DataFrame(watch_rows), width="stretch", hide_index=True)
        else:
            st.write("目前無準候選觀察標的。")


render_live_monitoring_fragment()

# ==========================================================
# 6. 第三區塊：庫存登記、賣出平倉與交易帳本（完全獨立於輪詢之外）
# ==========================================================
st.markdown('<div class="section-header">⚙️ 庫存登記與帳本管理（操作不受 30 秒自動刷新干擾）</div>', unsafe_allow_html=True)

tab1, tab2, tab_spec = st.tabs([
    "➕ 登記新買入 / 執行賣出平倉",
    "📒 帳戶損益總表與買賣交易帳本",
    "📐 策略風控與費率規格（v7.3 Pro）",
])

with tab1:
    col_add, col_sell = st.columns(2)

    with col_add:
        st.subheader("➕ 登記新買入庫存")
        with st.form("form_add_holding", clear_on_submit=True):
            c1, c2 = st.columns(2)
            in_code = c1.text_input("股票代號（如 2330 或 3260）", placeholder="輸入 4~6 碼代號").strip().upper()
            in_name = c2.text_input("股票名稱（留空自動帶入）", placeholder="選填").strip()

            c3, c4 = st.columns(2)
            in_shares = c3.number_input("買進股數（零股）", min_value=1, max_value=1_000_000, value=100, step=1)
            in_buy_px = c4.number_input("成交買進均價", min_value=0.01, max_value=50000.0, value=100.0, step=0.05, format="%.2f")

            c5, c6 = st.columns(2)
            in_stop_px = c5.number_input("設定初始停損價", min_value=0.01, max_value=50000.0, value=94.0, step=0.05, format="%.2f")
            in_date = c6.date_input("買進日期", value=get_tw_now().date())

            deduct_cash = st.checkbox("自動從左側「可用現金餘額」扣除本次買進含手續費總成本", value=True)
            submitted_add = st.form_submit_button("✅ 確認寫入庫存並存檔", width="stretch")

            if submitted_add:
                clean_code = strip_suffix(in_code)
                if not clean_code:
                    st.error("請輸入有效的股票代號！")
                elif in_stop_px >= in_buy_px:
                    st.error("初始停損價必須低於成交買進均價！")
                else:
                    info_tuple = CODE_TO_INFO.get(clean_code)
                    final_name = in_name if in_name else (info_tuple[0] if info_tuple else clean_code)
                    final_sector = info_tuple[1] if info_tuple else "自選標的"
                    buy_dt_str = in_date.strftime("%Y-%m-%d")
                    tx_cost = calc_buy_total_cost(in_buy_px, int(in_shares))

                    existing_idx = next(
                        (idx_i for idx_i, item in enumerate(st.session_state["saved_holdings"]) if strip_suffix(item["code"]) == clean_code),
                        None,
                    )
                    if existing_idx is not None:
                        old = st.session_state["saved_holdings"][existing_idx]
                        old_sh = int(old["shares"])
                        old_cost = int(old.get("total_buy_cost") or calc_buy_total_cost(float(old["buy_price"]), old_sh))
                        new_tot_sh = old_sh + int(in_shares)
                        new_tot_cost = old_cost + tx_cost
                        new_avg_px = (float(old["buy_price"]) * old_sh + in_buy_px * int(in_shares)) / new_tot_sh
                        old["shares"] = new_tot_sh
                        old["buy_price"] = round(new_avg_px, 4)
                        old["total_buy_cost"] = new_tot_cost
                        old["init_stop"] = round(float(in_stop_px), 2)
                        old["peak_price"] = round(max(float(old.get("peak_price", new_avg_px)), in_buy_px), 2)
                        old["buy_date"] = buy_dt_str
                    else:
                        st.session_state["saved_holdings"].append({
                            "code": clean_code,
                            "name": final_name,
                            "sector": final_sector,
                            "shares": int(in_shares),
                            "buy_price": round(float(in_buy_px), 4),
                            "total_buy_cost": tx_cost,
                            "init_stop": round(float(in_stop_px), 2),
                            "peak_price": round(float(in_buy_px), 2),
                            "buy_date": buy_dt_str,
                        })

                    if deduct_cash:
                        st.session_state["base_cash"] = max(0, int(st.session_state["base_cash"]) - tx_cost)

                    st.session_state["trade_history"].append({
                        "時間": get_tw_now().strftime("%Y-%m-%d %H:%M"),
                        "方向": "買進",
                        "代號": clean_code,
                        "名稱": final_name,
                        "股數": int(in_shares),
                        "成交價": round(float(in_buy_px), 2),
                        "淨收付金額": -tx_cost,
                        "已實現損益": 0,
                        "備註": f"初始停損 {in_stop_px:.2f}",
                    })

                    save_portfolio_data(
                        st.session_state["base_cash"],
                        st.session_state["saved_holdings"],
                        st.session_state["trade_history"],
                    )
                    st.success(f"已成功寫入 {clean_code} {final_name}（{in_shares} 股 @ {in_buy_px:.2f}，總成本 {tx_cost:,} 元）！")
                    st.rerun()

    with col_sell:
        st.subheader("💰 執行賣出平倉（部分或全數出場）")
        cur_h_list = st.session_state["saved_holdings"]
        if not cur_h_list:
            st.info("目前無庫存可執行賣出。")
        else:
            options_map = {
                f"{strip_suffix(h['code'])} {h['name']}（持有 {h['shares']} 股｜均價 {float(h['buy_price']):.2f}）": idx_i
                for idx_i, h in enumerate(cur_h_list)
            }
            selected_label = st.selectbox("選擇欲賣出之庫存標的", list(options_map.keys()))
            sel_idx = options_map[selected_label]
            target_h = cur_h_list[sel_idx]

            with st.form("form_sell_holding"):
                s1, s2 = st.columns(2)
                sell_shares = s1.number_input(
                    "賣出股數",
                    min_value=1,
                    max_value=int(target_h["shares"]),
                    value=int(target_h["shares"]),
                    step=1,
                )
                sell_px = s2.number_input(
                    "實際成交賣出價",
                    min_value=0.01,
                    max_value=50000.0,
                    value=float(target_h["buy_price"]),
                    step=0.05,
                    format="%.2f",
                )
                sell_reason = st.selectbox(
                    "出場原因",
                    ["+2R 跌破 20MA 移動停利", "+1R 含稅保本出場", "觸發初始停損", "手動調節出場"],
                )
                credit_cash = st.checkbox("自動將扣除手續費與證交稅後之淨額加回「可用現金餘額」", value=True)
                submitted_sell = st.form_submit_button("💸 確認賣出並結算損益", width="stretch")

                if submitted_sell:
                    c_code = strip_suffix(target_h["code"])
                    etf_f = is_etf_code(c_code)
                    tot_h_shares = int(target_h["shares"])
                    tot_h_cost = int(target_h.get("total_buy_cost") or calc_buy_total_cost(float(target_h["buy_price"]), tot_h_shares))

                    net_in = calc_sell_net_proceeds(sell_px, int(sell_shares), is_etf=etf_f)
                    if int(sell_shares) == tot_h_shares:
                        alloc_cost = tot_h_cost
                        st.session_state["saved_holdings"].pop(sel_idx)
                    else:
                        alloc_cost = int(round(tot_h_cost * (int(sell_shares) / tot_h_shares)))
                        target_h["shares"] = tot_h_shares - int(sell_shares)
                        target_h["total_buy_cost"] = max(0, tot_h_cost - alloc_cost)

                    realized_pnl = net_in - alloc_cost
                    if credit_cash:
                        st.session_state["base_cash"] = int(st.session_state["base_cash"]) + net_in

                    st.session_state["trade_history"].append({
                        "時間": get_tw_now().strftime("%Y-%m-%d %H:%M"),
                        "方向": "賣出",
                        "代號": c_code,
                        "名稱": target_h["name"],
                        "股數": int(sell_shares),
                        "成交價": round(float(sell_px), 2),
                        "淨收付金額": net_in,
                        "已實現損益": realized_pnl,
                        "備註": sell_reason,
                    })

                    save_portfolio_data(
                        st.session_state["base_cash"],
                        st.session_state["saved_holdings"],
                        st.session_state["trade_history"],
                    )
                    st.success(f"已完成 {c_code} {target_h['name']} 賣出結算！淨入帳 {net_in:,} 元，已實現損益 {realized_pnl:+,} 元。")
                    st.rerun()

with tab2:
    st.subheader("📒 已平倉績效與買賣交易明細")
    hist_records = st.session_state["trade_history"]
    if not hist_records:
        st.info("目前尚無歷史買賣成交紀錄。")
    else:
        df_hist = pd.DataFrame(hist_records)
        sells_df = df_hist[df_hist["方向"] == "賣出"]
        tot_realized = int(sells_df["已實現損益"].sum()) if not sells_df.empty else 0
        win_cnt = int((sells_df["已實現損益"] > 0).sum()) if not sells_df.empty else 0
        sell_cnt = len(sells_df)
        win_rate = (win_cnt / sell_cnt * 100.0) if sell_cnt > 0 else 0.0

        m1, m2, m3 = st.columns(3)
        m1.metric("累計已實現淨損益", f"{tot_realized:+,} 元")
        m2.metric("已平倉總筆數", f"{sell_cnt} 筆")
        m3.metric("已平倉勝率", f"{win_rate:.1f}%")

        st.dataframe(df_hist.iloc[::-1], width="stretch", hide_index=True)

        if st.button("🗑️ 清空歷史交易明細（不影響目前庫存與現金）"):
            st.session_state["trade_history"] = []
            save_portfolio_data(
                st.session_state["base_cash"],
                st.session_state["saved_holdings"],
                [],
            )
            st.rerun()

with tab_spec:
    st.markdown("""
    ### 📐 台股量化波段交易終端 v7.3 Pro 策略規則定案書
    * **大盤與櫃買雙指數分流開關（C 組權值中小分流，五年回測 +244.41% / MDD -23.04%）：**
      * **雙綠燈（全面多頭）：** 加權指數與櫃買觀察基準（41 檔 `.TWO` 等權重合成）**同時**滿足 `收盤 > 5MA, 10MA, 20MA` 且 `5MA > 10MA` ➔ 開放完整 **200 檔**觀察池，單筆風險 **`1.0R`（1.25%）**，建議最多持有 **3 檔**。
      * **權值防禦黃綠燈（權值強、中小弱）：** 加權指數為多頭綠燈，但櫃買基準轉弱破線 ➔ 自動排除所有 `.TWO` 上櫃股與中小型股，**僅放行 20 檔核心大型權值股或 20 日均量 ≥ 5,000 張之上市大型股**，單筆風險縮放為 **`0.75R`**，建議持倉上限 **2 檔**。
      * **紅燈（全面空手）：** 加權指數未達標即全面停止新開倉，純抱現金等待。
    * **五道個股選股濾網：**
      1. 20 日均量 $\ge 800$ 張（確保零股流動性）。
      2. 收盤價同時站上 `5MA / 10MA / 20MA / 60MA`，且 `5MA > 10MA`、月線斜率上揚（`20MA > 5日前 20MA`）。
      3. `10MA` 乖離率 $\le 6\%$，且 `60MA` 乖離率 $\le 25\%$。
      4. `max(近5日最低價, 20MA)` 計算之初始停損距介於 `3.5% ~ 8.0%` 之間，且已對齊台股最小升降單位。
      5. 當日收實體黑K（`收盤 < 開盤` 且非漲跌停鎖死）低吸切入，並按 `20日動能 (ROC)` 由高至低排序。
    * **三階段全倉移動停利：**
      * **階段一（未達 +1R）：** 嚴守初始停損價。
      * **階段二（最高觸及 +1R）：** 停損上移至「精準含稅保本價與買價 `+0.5%` 之較高者」，確保零虧損（整列亮琥珀黃底提示）。
      * **階段三（最高觸及 +2R）：** 啟動 `20MA`（月線）移動停利，收盤跌破 `max(20MA, +1R價)` 才全數獲利了結。
    * **國泰 2.8 折零股精算：** 買進手續費 `max(1, floor(成交金額 × 0.001425 × 0.28))`；賣出再加計證交稅（一般個股 `0.3%`、ETF `0.1%`）。
    """)
