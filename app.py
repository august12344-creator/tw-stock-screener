import os
import re
import json
import math
import time
import datetime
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
    page_title="台股波段策略篩選器（含台指期與損益帳本）",
    page_icon="📈",
    layout="wide",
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
    # ================= 原有 100 檔（完整保留） =================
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
# 2. 股票名稱解析、K線型態判讀與國泰證券稅費核算模組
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
# 3. 本地持久化存檔（含基準現金、庫存與買賣交易明細）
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
# 4. 證交所／期交所官方歷史與即時報價雙引擎
# ==========================================================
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


def fetch_twse_realtime_quotes(
    tickers: list, extra_codes: list = None
) -> dict:
    channels = ["tse_t00.tw", "tse_0050.tw"]
    known_codes = {"0050"}
    for t in tickers:
