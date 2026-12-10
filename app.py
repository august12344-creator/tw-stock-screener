import io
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
# 4. 證交所／期交所（台指期 TXF）雙引擎即時與歷史數據抓取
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
        if not s or s in ("--", "-", "X", "None", "nan"):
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


# --- 期交所台指期（TX）歷史日K＋OpenAPI＋即時報價三軌引擎 ---
def fetch_taifex_tx_history(
    tw_now: datetime.datetime,
) -> pd.DataFrame:
    """抓取期交所台指期（TX）近 90 天一般交易時段主力近月日K"""
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.taifex.com.tw/cht/3/futDailyMarketReport",
    }
    all_records = {}
    end_d = tw_now.date()

    # 期交所 futDataDown 單次查詢上限為 30 天，分 3 段抓取近 90 天
    for chunk_i in range(3):
        c_end = end_d - datetime.timedelta(days=chunk_i * 30)
        c_start = c_end - datetime.timedelta(days=29)
        form_data = {
            "down_type": "1",
            "commodity_id": "TX",
            "commodity_id2": "",
            "queryStartDate": c_start.strftime("%Y/%m/%d"),
            "queryEndDate": c_end.strftime("%Y/%m/%d"),
        }
        try:
            resp = requests.post(
                "https://www.taifex.com.tw/cht/3/futDataDown",
                data=form_data,
                headers=headers,
                timeout=8,
                verify=False,
            )
            if resp.status_code != 200 or not resp.content:
                continue
            txt = resp.content.decode("cp950", errors="ignore")
            if "交易日期" not in txt:
                continue
            # CRITICAL: index_col=False 避免期交所 CSV 結尾多餘逗號造成欄位錯位
            raw_csv = pd.read_csv(
                io.StringIO(txt), index_col=False, dtype=str
            )
            raw_csv.columns = [
                str(c).strip() for c in raw_csv.columns
            ]

            for _, r in raw_csv.iterrows():
                contract = str(r.get("契約", "")).strip()
                if contract != "TX":
                    continue
                # 排除跨月價差單 (202612/202701)，僅保留純 6 位數月份
                m_str = str(r.get("到期月份(週別)", "")).strip()
                if not re.fullmatch(r"\d{6}", m_str):
                    continue
                if "交易時段" in raw_csv.columns:
                    sess = str(r.get("交易時段", "")).strip()
                    if sess and sess != "一般":
                        continue

                dt_raw = str(r.get("交易日期", "")).strip()
                try:
                    dt_ts = pd.to_datetime(dt_raw)
                except Exception:
                    continue

                o = _parse_num(r.get("開盤價"))
                h = _parse_num(r.get("最高價"))
                l = _parse_num(r.get("最低價"))
                c = _parse_num(r.get("收盤價"))
                vol = _parse_num(r.get("成交量")) or 0.0
                if not (o and h and l and c):
                    continue

                # 同日多月份取成交量最大之主力近月合約
                prev_rec = all_records.get(dt_ts)
                if prev_rec is None or vol > prev_rec["Volume"]:
                    all_records[dt_ts] = {
                        "Open": o,
                        "High": h,
                        "Low": l,
                        "Close": c,
                        "Volume": vol,
                    }
        except Exception:
            continue

    # 補充查詢期交所 OpenAPI 最新一個交易日行情
    try:
        oa_resp = requests.get(
            "https://openapi.taifex.com.tw/v1/DailyMarketReportFut",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=6,
            verify=False,
        )
        if oa_resp.status_code == 200:
            for item in oa_resp.json():
                if str(item.get("Contract", "")).strip() != "TX":
                    continue
                m_str = str(
                    item.get("ContractMonth(Week)", "")
                ).strip()
                if not re.fullmatch(r"\d{6}", m_str):
                    continue
                sess = str(
                    item.get("TradingSession", "")
                ).strip()
                if sess and sess not in ("Regular", "一般"):
                    continue
                dt_raw = str(item.get("Date", "")).strip()
                if len(dt_raw) == 8 and dt_raw.isdigit():
                    dt_ts = pd.to_datetime(
                        f"{dt_raw[:4]}-{dt_raw[4:6]}-{dt_raw[6:8]}"
                    )
                else:
                    dt_ts = pd.to_datetime(dt_raw)
                o = _parse_num(item.get("Open"))
                h = _parse_num(item.get("High"))
                l = _parse_num(item.get("Low"))
                c = _parse_num(item.get("Last"))
                vol = _parse_num(item.get("Volume")) or 0.0
                if o and h and l and c:
                    prev_rec = all_records.get(dt_ts)
                    if (
                        prev_rec is None
                        or vol > prev_rec["Volume"]
                    ):
                        all_records[dt_ts] = {
                            "Open": o,
                            "High": h,
                            "Low": l,
                            "Close": c,
                            "Volume": vol,
                        }
    except Exception:
        pass

    if not all_records:
        return pd.DataFrame()
    df = pd.DataFrame.from_dict(all_records, orient="index")
    df.index.name = "Date"
    return df.sort_index()


def fetch_taifex_tx_realtime() -> dict:
    """抓取期交所行情資訊網台指期近月即時報價（自動支援日盤與夜盤）"""
    url = "https://mis.taifex.com.tw/futures/api/getQuoteList"
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://mis.taifex.com.tw/futures/",
        "Content-Type": "application/json",
    }
    for m_type, sess_label in [
        ("0", "日盤即時"),
        ("1", "夜盤即時"),
    ]:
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
            resp = requests.post(
                url,
                json=payload,
                headers=headers,
                timeout=5,
                verify=False,
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            q_list = data.get("RtData", {}).get(
                "QuoteList", []
            )
            if not q_list:
                continue

            candidates = []
            for q in q_list:
                sid = str(q.get("SymbolID", "")).strip()
                if not sid.startswith("TXF"):
                    continue
                if "-I" in sid or "/" in sid:
                    continue
                last_v = _parse_num(q.get("CLastPrice"))
                ref_v = _parse_num(q.get("CRefPrice"))
                if last_v or ref_v:
                    vol_v = (
                        _parse_num(q.get("CTotalVolume"))
                        or 0.0
                    )
                    candidates.append((sid, q, vol_v))

            if not candidates:
                continue

            candidates.sort(key=lambda x: (-x[2], x[0]))
            sid, q, vol_v = candidates[0]

            last_px = _parse_num(
                q.get("CLastPrice")
            ) or _parse_num(q.get("CRefPrice"))
            prev_y = (
                _parse_num(q.get("CRefPrice")) or last_px
            )
            open_px = (
                _parse_num(q.get("COpenPrice")) or last_px
            )
            high_px = (
                _parse_num(q.get("CHighPrice")) or last_px
            )
            low_px = (
                _parse_num(q.get("CLowPrice")) or last_px
            )
            disp_nm = str(
                q.get("DispCName", sid)
            ).strip()
            t_str = str(q.get("CTime", "")).strip()
            if len(t_str) == 6 and t_str.isdigit():
                t_str = (
                    f"{t_str[:2]}:{t_str[2:4]}:{t_str[4:6]}"
                )

            d_raw = str(q.get("CDate", "")).strip()
            if len(d_raw) == 8 and d_raw.isdigit():
                dt_fmt = (
                    f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}"
                )
            else:
                dt_fmt = datetime.datetime.now(
                    TW_TZ
                ).strftime("%Y-%m-%d")

            if last_px and last_px > 0:
                return {
                    "symbol": sid,
                    "name": disp_nm or "台指期近月",
                    "session": sess_label,
                    "date": dt_fmt,
                    "time": t_str,
                    "Open": open_px,
                    "High": max(high_px, last_px, open_px),
                    "Low": min(low_px, last_px, open_px),
                    "Close": last_px,
                    "Prev_Close": prev_y,
                    "Volume": vol_v,
                }
        except Exception:
            continue
    return {}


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
        c = strip_suffix(t)
        known_codes.add(c)
        if t.endswith(".TW"):
            channels.append(f"tse_{c}.tw")
        elif t.endswith(".TWO"):
            channels.append(f"otc_{c}.two")

    if extra_codes:
        for raw_c in extra_codes:
            c = strip_suffix(raw_c)
            if c and c not in known_codes:
                channels.append(f"tse_{c}.tw")
                channels.append(f"otc_{c}.two")

    channels = sorted(list(set(channels)))
    live_map = {}
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://mis.twse.com.tw/",
    }

    for i in range(0, len(channels), 40):
        batch = "|".join(channels[i:i + 40])
        url = (
            "https://mis.twse.com.tw/stock/api/"
            f"getStockInfo.jsp?ex_ch={batch}&json=1&delay=0"
        )
        try:
            resp = requests.get(
                url, headers=headers, timeout=4, verify=False
            )
            if resp.status_code != 200:
                continue
            payload = resp.json()
            for msg in payload.get("msgArray", []):
                code = str(msg.get("c", "")).strip()
                d_str = str(msg.get("d", "")).strip()
                stock_name = str(msg.get("n", "")).strip()
                if not code or len(d_str) != 8:
                    continue

                def p_px(val):
                    try:
                        v = float(val)
                        return v if v > 0 else None
                    except Exception:
                        return None

                last_px = p_px(msg.get("z"))
                if last_px is None:
                    bids = str(msg.get("b", "")).split("_")
                    if bids:
                        last_px = p_px(bids[0])
                if last_px is None:
                    last_px = p_px(msg.get("y"))

                open_px = p_px(msg.get("o")) or last_px
                high_px = p_px(msg.get("h")) or last_px
                low_px = p_px(msg.get("l")) or last_px
                prev_y = p_px(msg.get("y")) or last_px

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
                    live_map[k_code] = {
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
            continue
        time.sleep(0.05)

    return live_map


def merge_live_bar(
    df: pd.DataFrame,
    live_info: dict,
    prev_trade_date: pd.Timestamp = None,
) -> pd.DataFrame:
    if not live_info:
        return df
    if df is None or df.empty:
        live_ts = pd.to_datetime(live_info["date"])
        return pd.DataFrame(
            [
                {
                    "Open": float(live_info["Open"]),
                    "High": float(live_info["High"]),
                    "Low": float(live_info["Low"]),
                    "Close": float(live_info["Close"]),
                    "Volume": float(live_info.get("Volume", 0.0)),
                    "Prev_Close": float(
                        live_info.get(
                            "Prev_Close", live_info["Close"]
                        )
                    ),
                }
            ],
            index=[live_ts],
        )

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


@st.cache_data(ttl=60)
def fetch_all_market_data(extra_codes_tuple: tuple = ()):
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
    live_map = fetch_twse_realtime_quotes(
        tickers, list(extra_codes_tuple)
    )

    # 1. 加權指數
    taiex_twse = fetch_twse_taiex_history(tw_now)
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

    # 2. 台指期主力近月（TXF）歷史＋即時合併
    tx_hist = fetch_taifex_tx_history(tw_now)
    tx_live = fetch_taifex_tx_realtime()
    if tx_live:
        tx_hist = merge_live_bar(
            tx_hist, tx_live, prev_trade_date
        )
    tx_df = (
        add_indicators(tx_hist)
        if not tx_hist.empty
        else pd.DataFrame()
    )

    # 3. 0050 ETF
    etf_twse = fetch_twse_stock_history("0050", tw_now)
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

    if "0050" in live_map:
        etf_base = merge_live_bar(
            etf_base, live_map["0050"], prev_trade_date
        )
    etf_df = add_indicators(etf_base)

    # 4. 200 檔觀察池下載
    stock_dict = {}

    def _extract_batch(batch_df, target_list):
        if batch_df is None or batch_df.empty:
            return
        for t in target_list:
            if t in stock_dict:
                continue
            sub = pd.DataFrame()
            if isinstance(batch_df.columns, pd.MultiIndex):
                if t in batch_df.columns.get_level_values(0):
                    sub = batch_df[t]
            elif len(target_list) == 1:
                sub = batch_df
            cdf = clean_df(sub)
            c = strip_suffix(t)
            if c in live_map:
                cdf = merge_live_bar(
                    cdf, live_map[c], prev_trade_date
                )
            if len(cdf) >= 65:
                stock_dict[t] = add_indicators(cdf)

    raw_batch = yf.download(
        tickers,
        start=start_dt,
        end=end_dt,
        group_by="ticker",
        auto_adjust=False,
        progress=False,
        threads=True,
    )
    _extract_batch(raw_batch, tickers)

    retry_tickers = [
        t for t in tickers if t not in stock_dict
    ]
    if retry_tickers:
        time.sleep(0.3)
        raw_retry = yf.download(
            retry_tickers,
            start=retry_start_dt,
            end=end_dt,
            group_by="ticker",
            auto_adjust=False,
            progress=False,
            threads=False,
        )
        _extract_batch(raw_retry, retry_tickers)

    missing_list = [
        f"{strip_suffix(t)}{STOCK_UNIVERSE[t][0]}"
        for t in tickers
        if t not in stock_dict
    ]

    now_str = tw_now.strftime("%Y-%m-%d %H:%M:%S")
    live_ok = len(live_map) > 0
    tick_t = live_map.get("^TWII", {}).get("time", "")
    return (
        taiex,
        tx_df,
        tx_live,
        etf_df,
        stock_dict,
        live_map,
        missing_list,
        now_str,
        live_ok,
        tick_t,
    )


# ==========================================================
# 5. 主標題與行情載入
# ==========================================================
st.title("📈 台股雙段順勢波段策略篩選器（v5.6 台指期＋損益帳本版）")

col_b1, col_b2 = st.columns([4, 1])
with col_b1:
    st.caption(
        """已啟用【證交所＆期交所（台指期 TXF）即時報價＋國泰 2.8 折精準稅費＋損益總表與買賣明細帳本】，
        每 60 秒自動刷新；13:15 尾盤決策前可點擊右側按鈕立即更新。"""
    )
with col_b2:
    if st.button(
        "⚡ 立即刷新即時報價", use_container_width=True
    ):
        st.cache_data.clear()
        st.rerun()

extra_codes_set = set()
for item in st.session_state["saved_holdings"]:
    if item.get("代號"):
        extra_codes_set.add(strip_suffix(item["代號"]))
for tr in st.session_state["trade_history"]:
    if tr.get("代號"):
        extra_codes_set.add(strip_suffix(tr["代號"]))

with st.spinner(
    f"正在連線證交所、期交所（台指期）與 {TOTAL_UNIVERSE} 檔觀察池..."
):
    (
        taiex,
        tx_df,
        tx_live,
        etf_df,
        stock_dict,
        live_map,
        missing_list,
        fetch_time,
        live_active,
        live_tick_time,
    ) = fetch_all_market_data(
        tuple(sorted(extra_codes_set))
    )

if taiex.empty:
    st.error("無法取得加權指數數據，請稍後重試。")
    st.stop()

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
            (t for t in stock_dict if strip_suffix(t) == code),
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
        elif code in live_map and live_map[code]["Close"] > 0:
            latest_px = float(live_map[code]["Close"])
        else:
            latest_px = buy_p

        s_det = calc_sell_detail(code, latest_px, sh)
        u_pnl = s_det["net_proceeds"] - b_det["total_cost"]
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
            "買進總成本(含費)": b_det["total_cost"],
            "最新市價": round(latest_px, 2),
            "預估賣出稅費": s_det["total_deduct"],
            "預估稅後淨現值": s_det["net_proceeds"],
            "稅後未實現損益": u_pnl,
            "稅後報酬率(%)": round(u_roi, 2),
        })

# ==========================================================
# 6. 側邊欄：國泰證券交割帳戶、風控同步與資料備份匯出
# ==========================================================
st.sidebar.header("💼 國泰證券帳戶與風控同步")
base_cash_input = st.sidebar.number_input(
    "帳戶原始總資金（含已投入庫存成本，元）",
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

cash_avail = max(
    0, int(base_cash_input) - total_buy_cost
)
total_equity = cash_avail + calc_net_stock_val

risk_1r = total_equity * CONFIG["risk_per_trade_pct"]
max_pos_amt = total_equity * CONFIG["max_pos_pct"]

st.sidebar.markdown("---")
c_s1, c_s2 = st.sidebar.columns(2)
c_s1.metric("可動用交割現金", f"{cash_avail:,} 元")
c_s2.metric("庫存預估淨現值", f"{calc_net_stock_val:,} 元")
st.sidebar.metric(
    "帳戶預估總淨值（稅後）",
    f"{total_equity:,} 元",
    delta=(
        f"未實現淨損益 {calc_unrealized_net_pnl:+,} 元"
        if total_buy_cost > 0
        else None
    ),
)
st.sidebar.metric(
    "單筆最大風險 1R (1.25%)", f"{risk_1r:,.0f} 元"
)
st.sidebar.metric(
    "單檔資金上限 (33%)", f"{max_pos_amt:,.0f} 元"
)

st.sidebar.markdown("---")
if auto_held_sectors:
    sec_str = ", ".join(auto_held_sectors)
    st.sidebar.info(
        f"""🔒 庫存已自動鎖定排除族群：{sec_str}"""
    )

manual_held_sectors = st.sidebar.multiselect(
    "額外手動排除族群",
    options=ALL_SECTORS,
    default=[],
)
held_sectors = sorted(
    list(
        set(auto_held_sectors) | set(manual_held_sectors)
    )
)

has_holdings = (
    len(st.session_state["saved_holdings"]) > 0
)
is_empty_account = st.sidebar.checkbox(
    "目前帳戶完全空手（啟用 Stage 1 0050 偵測）",
    value=(not has_holdings),
)
if has_holdings:
    is_empty_account = False

# --- 側邊欄：買賣資料與帳務備份還原 ---
st.sidebar.markdown("---")
st.sidebar.subheader("💾 買賣資料備份與匯出")

backup_payload = json.dumps(
    {
        "base_cash": int(st.session_state["saved_base_cash"]),
        "holdings": st.session_state["saved_holdings"],
        "trade_history": st.session_state["trade_history"],
    },
    ensure_ascii=False,
    indent=2,
)
st.sidebar.download_button(
    "📥 下載完整帳務備份 (.json)",
    data=backup_payload.encode("utf-8"),
    file_name=f"portfolio_backup_{datetime.datetime.now(TW_TZ).strftime('%Y%m%d')}.json",
    mime="application/json",
    use_container_width=True,
)

if st.session_state["trade_history"]:
    csv_bytes = (
        pd.DataFrame(st.session_state["trade_history"])
        .to_csv(index=False)
        .encode("utf-8-sig")
    )
    st.sidebar.download_button(
        "📊 匯出買賣損益明細 (.csv)",
        data=csv_bytes,
        file_name=f"trade_pnl_{datetime.datetime.now(TW_TZ).strftime('%Y%m%d')}.csv",
        mime="text/csv",
        use_container_width=True,
    )

uploaded_backup = st.sidebar.file_uploader(
    "📤 匯入還原備份檔 (.json)",
    type=["json"],
    key="restore_json_uploader",
)
if uploaded_backup is not None:
    if st.sidebar.button(
        "✅ 確認覆蓋還原備份資料", use_container_width=True
    ):
        try:
            restored = json.loads(
                uploaded_backup.getvalue().decode("utf-8")
            )
            r_cash = int(restored.get("base_cash", 306564))
            r_hold = restored.get("holdings", [])
            r_hist = restored.get("trade_history", [])
            st.session_state["saved_base_cash"] = r_cash
            st.session_state["saved_holdings"] = r_hold
            st.session_state["trade_history"] = r_hist
            st.session_state["editor_version"] += 1
            persist_state(r_cash, r_hold, r_hist)
            st.rerun()
        except Exception as err:
            st.sidebar.error(f"備份檔格式錯誤：{err}")

# ==========================================================
# 7. 主畫面：報價來源狀態、大盤與台指期指標、雙階段篩選結果
# ==========================================================
latest_dt = taiex.index[-1].strftime("%Y-%m-%d")
idx = taiex.iloc[-1]
quote_badge = (
    f"🟢 證交所即時盤中報價（{live_tick_time}）"
    if live_active
    else "🟡 證交所盤後／備援報價（非盤中或連線延遲）"
)
tx_badge = (
    f" ｜ 📉 台指期（{tx_live.get('symbol', 'TXF')} {tx_live.get('session', '即時')} {tx_live.get('time', '')}）"
    if tx_live
    else (
        " ｜ 📉 台指期（期交所盤後日線）"
        if not tx_df.empty
        else " ｜ ⚠️ 台指期連線逾時"
    )
)
missing_note = (
    f" ｜ ⚠️ 未載入：{', '.join(missing_list)}"
    if missing_list
    else ""
)
st.info(
    f"""資料基準日：**{latest_dt}** ｜ {quote_badge}{tx_badge} ｜
    更新時間：{fetch_time} ｜
    成功載入：**{len(stock_dict)} / {TOTAL_UNIVERSE} 檔**{missing_note}"""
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

col1, col2, col3, col4, col5 = st.columns(5)
col1.metric(
    "加權指數",
    f"{idx['Close']:,.2f}",
    f"{idx_chg:+.2f} ({idx_chg_pct:+.2f}%)",
)
col2.metric("5MA (週線)", f"{idx['MA5']:,.2f}")
col3.metric("10MA (雙週線)", f"{idx['MA10']:,.2f}")
col4.metric("20MA (月線)", f"{idx['MA20']:,.2f}")
col5.metric("60MA (季線)", f"{idx['MA60']:,.2f}")

# --- 台指期（TXF）主力近月即時監控列 ---
if not tx_df.empty:
    tx_idx = tx_df.iloc[-1]
    tx_close = float(tx_idx["Close"])
    tx_prev = (
        float(tx_idx["Prev_Close"])
        if not pd.isna(tx_idx["Prev_Close"])
        else tx_close
    )
    tx_chg = tx_close - tx_prev
    tx_chg_pct = (
        (tx_chg / tx_prev * 100) if tx_prev > 0 else 0.0
    )
    basis_pts = tx_close - float(idx["Close"])
    basis_tag = (
        f"正價差 {basis_pts:+.2f} 點"
        if basis_pts >= 0
        else f"逆價差 {basis_pts:+.2f} 點"
    )
    tx_title = (
        f"台指期 ({tx_live.get('symbol', 'TXF')})"
        if tx_live
        else "台指期近月 (TX)"
    )

    tc1, tc2, tc3, tc4, tc5 = st.columns(5)
    tc1.metric(
        tx_title,
        f"{tx_close:,.0f}",
        f"{tx_chg:+.0f} ({tx_chg_pct:+.2f}%)",
    )
    tc2.metric(
        "期現正逆價差",
        f"{basis_pts:+.2f} 點",
        basis_tag,
    )
    tc3.metric(
        "台指期 5MA",
        f"{tx_idx['MA5']:,.0f}"
        if not pd.isna(tx_idx["MA5"])
        else "-",
    )
    tc4.metric(
        "台指期 10MA",
        f"{tx_idx['MA10']:,.0f}"
        if not pd.isna(tx_idx["MA10"])
        else "-",
    )
    tc5.metric(
        "台指期 20MA",
        f"{tx_idx['MA20']:,.0f}"
        if not pd.isna(tx_idx["MA20"])
        else "-",
    )
else:
    st.warning(
        "⚠️ 目前無法從期交所取得台指期（TXF）數據（可能為期交所系統維護或雲端連線逾時），請點擊右上角「⚡ 立即刷新即時報價」重試。"
    )

st.markdown("---")

if bull_switch:
    st.success(
        """🟢 **大盤多頭綠燈開啟**：站上 5MA / 10MA / 20MA
        且 5MA > 10MA ➔ 開放第二階段個股選股（每日限新開 1 倉）"""
    )
else:
    st.error(
        """🔴 **大盤多頭開關關閉**：未同時站上短中期均線或
        5MA 未大於 10MA ➔ 全面禁止新開個股倉位！"""
    )

# --- Stage 1 檢核面板 ---
with st.expander(
    "🛡️ 第一階段（Stage 1）：空頭破底翻 0050 代打檢核",
    expanded=(not bull_switch and is_empty_account),
):
    if not etf_df.empty:
        etf_last = etf_df.iloc[-1]
        recent_taiex = taiex.tail(15)
        wave_low_idx = recent_taiex["Low"].min()
        wave_low_etf = etf_df.tail(15)["Low"].min()
        prev_20d_low = idx["Prev_Low_20d"]

        no_new_low = 0
        for i in range(len(recent_taiex) - 1, 0, -1):
            if (
                recent_taiex["Low"].iloc[i]
                > recent_taiex["Low"].iloc[i - 1]
            ):
                no_new_low += 1
            else:
                break

        sig_a = (
            (wave_low_idx < prev_20d_low)
            and (idx["Close"] > idx["Open"])
            and (idx["Close"] > prev_20d_low)
        )
        sig_b = (
            (wave_low_idx < prev_20d_low)
            and (no_new_low >= 2)
            and (idx["Close"] > idx["MA5"])
        )

        c1, c2, c3, c4 = st.columns(4)
        c1.metric(
            "0050 最新成交價", f"{etf_last['Close']:.2f} 元"
        )
        c2.metric(
            "0050 本波最低 (停損點)", f"{wave_low_etf:.2f} 元"
        )
        c3.metric(
            "大盤前 20 日低點", f"{prev_20d_low:,.2f}"
        )
        c4.metric("連日未破低天數", f"{no_new_low} 天")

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
            / (etf_last["Close"] * (1 + CONFIG["fee_rate"]))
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
            st.write(
                f"""👉 建議買進 **0050 共 {etf_shares:,} 股**
                （{etf_shares // 1000} 張 {etf_shares % 1000} 股），
                成交價金 {etf_buy['gross']:,} 元＋買進手續費
                {etf_buy['fee']:,} 元＝**總扣款 {etf_buy['total_cost']:,} 元**，
                停損智慧單設 **{wave_low_etf:.2f} 元**。"""
            )
        else:
            st.write(
                f"""目前狀態：訊號 A（破底翻站回）= `{sig_a}` ｜
                訊號 B（連2日不破低站上5MA）= `{sig_b}`。
                未同時滿足空手與破底翻條件，維持觀望。"""
            )

# --- Stage 2 200檔候選股掃描 ---
st.subheader(
    f"🎯 第二階段（Stage 2）：{TOTAL_UNIVERSE} 檔主流標的五道濾網掃描"
)

passed_rows = []
watch_rows = []

for ticker, sdf in stock_dict.items():
    name, sector = STOCK_UNIVERSE[ticker]
    r = sdf.iloc[-1]
    if pd.isna(r["MA60"]) or pd.isna(r["MA20_5d_ago"]):
        continue

    f1 = (
        (r["Close"] > r["MA60"])
        and (r["Close"] > r["MA5"])
        and (r["Close"] > r["MA10"])
        and (r["Close"] > r["MA20"])
    )
    f2 = r["MA20"] > r["MA20_5d_ago"]
    f3 = r["Vol_MA20"] >= CONFIG["min_avg_vol_shares"]
    f4 = (
        (0 <= r["Bias_10"] <= CONFIG["max_bias_10ma"])
        and (0 <= r["Bias_60"] <= CONFIG["max_bias_60ma"])
    )

    daily_chg = (
        (r["Close"] - r["Prev_Close"]) / r["Prev_Close"]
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
    is_black_k = (
        (r["Close"] < r["Open"]) and (daily_chg > -0.095)
    )
    not_limit_move = -0.095 < daily_chg < 0.095

    init_stop = max(r["Low_5d"], r["MA20"])
    stop_dist_pct = (r["Close"] - init_stop) / r["Close"]
    valid_stop = (
        (
            CONFIG["min_stop_pct"]
            <= stop_dist_pct
            <= CONFIG["max_stop_pct"]
        )
        and (r["Close"] >= init_stop)
    )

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
    buy_shares = min(raw_shares, cap_shares, cash_shares)
    while (
        buy_shares > 0
        and calc_buy_detail(r["Close"], buy_shares)[
            "total_cost"
        ]
        > cash_avail
    ):
        buy_shares -= 1

    b_info = calc_buy_detail(r["Close"], buy_shares)
    sector_blocked = sector in held_sectors

    row_info = {
        "代號": strip_suffix(ticker),
        "名稱": name,
        "所屬族群": sector,
        "族群風控": (
            "⛔已持有" if sector_blocked else "✅可開倉"
        ),
        "最新成交價": round(r["Close"], 2),
        "當日漲跌幅": f"{daily_chg*100:+.2f}%",
        "當日K線型態": kline_label,
        "20日報酬率(ROC)": f"{r['ROC_20']*100:+.2f}%",
        "_roc_sort": r["ROC_20"],
        "10MA乖離": f"{r['Bias_10']*100:.2f}%",
        "60MA乖離": f"{r['Bias_60']*100:.2f}%",
        "20日均量(張)": int(r["Vol_MA20"] // 1000),
        "初始停損價": round(init_stop, 2),
        "停損距離": f"{stop_dist_pct*100:.2f}%",
        "建議買進股數": buy_shares,
        "預估手續費": b_info["fee"],
        "含費總扣款": b_info["total_cost"],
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

if passed_rows:
    df_pass = (
        pd.DataFrame(passed_rows)
        .sort_values(by="_roc_sort", ascending=False)
        .drop(columns=["_roc_sort"])
    )
    st.markdown("#### ✅ 完全通過五道濾網之合格候選股")
    if not bull_switch:
        st.warning(
            """⚠️ 注意：目前大盤為紅燈關閉狀態，
            以下個股僅供觀察，嚴禁下單買進！"""
        )
    st.dataframe(
        df_pass, use_container_width=True, hide_index=True
    )
else:
    st.info(
        f"""今日 {TOTAL_UNIVERSE} 檔觀察池中，尚無同時符合五道濾網
        （含實體收黑與 3.5%~8% 停損距）的標的。"""
    )

if watch_rows:
    df_watch = (
        pd.DataFrame(watch_rows)
        .sort_values(by="_roc_sort", ascending=False)
        .drop(columns=["_roc_sort"])
    )
    with st.expander(
        f"👀 準候選觀察池（已過均線與乖離濾網，共 {len(df_watch)} 檔）"
    ):
        st.dataframe(
            df_watch,
            use_container_width=True,
            hide_index=True,
        )

# ==========================================================
# 8. 第三階段（Stage 3）：既有庫存出場檢核＋精準稅費＋平倉入帳
# ==========================================================
st.markdown("---")
with st.expander(
    "⚖️ 第三階段（Stage 3）：既有庫存出場檢核與平倉操作",
    expanded=True,
):
    st.caption(
        """輸入「股票代號、買進均價、目前持有股數」，
        系統會自動抓取中文股名（含非觀察池個股）、計入 2.8 折手續費與證交稅，
        並可自動將新增買進與賣出平倉寫入下方交易明細帳本。"""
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
                    "股票代號 (如 2330 或 0050)",
                    required=False,
                ),
                "買進均價": st.column_config.NumberColumn(
                    "買進均價", min_value=0.0, format="%.2f"
                ),
                "目前持有股數": st.column_config.NumberColumn(
                    "目前持有股數", min_value=0, step=1
                ),
            },
            key=f"s3_ed_{st.session_state['editor_version']}",
        )

        f_col1, f_col2 = st.columns([2, 3])
        auto_log_buy = f_col1.checkbox(
            "📝 新增／加碼股數自動寫入買進交易紀錄",
            value=True,
        )
        submitted = f_col2.form_submit_button(
            "💾 儲存庫存並同步更新資金",
            use_container_width=True,
        )

    if submitted:
        old_holdings = st.session_state["saved_holdings"]
        old_qty_map = {}
        old_cost_map = {}
        for oh in old_holdings:
            oc = strip_suffix(oh["代號"])
            osh = int(oh["目前持有股數"])
            opx = float(oh["買進均價"])
            old_qty_map[oc] = old_qty_map.get(oc, 0) + osh
            old_cost_map[oc] = (
                old_cost_map.get(oc, 0.0) + opx * osh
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
            buy_p = 0.0 if pd.isna(bp_v) else float(bp_v)
            sh_v = hrow.get("目前持有股數")
            shares = (
                0 if pd.isna(sh_v) else int(float(sh_v))
            )

            if raw_code and buy_p > 0 and shares > 0:
                cleaned.append({
                    "代號": raw_code,
                    "買進均價": round(buy_p, 2),
                    "目前持有股數": shares,
                })
                new_qty_map[raw_code] = (
                    new_qty_map.get(raw_code, 0) + shares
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
                        - old_cost_map.get(n_code, 0.0)
                    )
                    est_px = (
                        round(diff_val / add_sh, 2)
                        if diff_val > 0
                        else round(
                            new_cost_map[n_code] / n_sh, 2
                        )
                    )
                    b_rec = calc_buy_detail(est_px, add_sh)
                    st.session_state["trade_history"].append({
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
                        "收付淨額": -b_rec["total_cost"],
                        "買進成本": b_rec["total_cost"],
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

    exit_results = []
    for item in st.session_state["saved_holdings"]:
        raw_code = item["代號"]
        buy_p = float(item["買進均價"])
        shares = int(item["目前持有股數"])
        b_det = calc_buy_detail(buy_p, shares)
        exact_be = calc_exact_breakeven(
            raw_code, buy_p, shares
        )
        disp_name = resolve_stock_name(raw_code, live_map)

        if raw_code == "0050" and not etf_df.empty:
            er = etf_df.iloc[-1]
            curr_c = float(er["Close"])
            ma20_e = float(er["MA20"])
            low_e = float(etf_df.tail(15)["Low"].min())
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
                "買進總成本(含費)": f"{b_det['total_cost']:,}",
                "最新成交價": round(curr_c, 2),
                "預估賣出稅費": f"{s_det['total_deduct']:,}",
                "預估淨現值": f"{s_det['net_proceeds']:,}",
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
                "買進總成本(含費)": f"{b_det['total_cost']:,}",
                "最新成交價": (
                    round(live_c, 2) if live_c else "-"
                ),
                "預估賣出稅費": f"{s_det['total_deduct']:,}",
                "預估淨現值": f"{s_det['net_proceeds']:,}",
                "稅後未實現損益": (
                    f"{net_pnl:+,} ({net_roi:+.2f}%)"
                    if live_c
                    else "-"
                ),
                "自動初始停損": fb_stop,
                "含稅損益兩平價": exact_be,
                "尾盤決策指令(13:15)": (
                    "⚠️ 非200檔觀察池（已抓即時報價），請核對均線"
                ),
            })
            continue

        s_name, _ = STOCK_UNIVERSE[matched_t]
        sdf = stock_dict[matched_t]
        sr = sdf.iloc[-1]
        curr_c = float(sr["Close"])
        ma5 = float(sr["MA5"])
        ma10 = float(sr["MA10"])

        s_det = calc_sell_detail(raw_code, curr_c, shares)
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
        if pd.isna(raw_stop) or raw_stop >= buy_p * 0.985:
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
            round(buy_p * CONFIG["breakeven_buffer"], 2),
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
            "買進總成本(含費)": f"{b_det['total_cost']:,}",
            "最新成交價": round(curr_c, 2),
            "預估賣出稅費": f"{s_det['total_deduct']:,}",
            "預估淨現值": f"{s_det['net_proceeds']:,}",
            "稅後未實現損益": (
                f"{net_pnl:+,} ({net_roi:+.2f}%)"
            ),
            "自動初始停損": round(init_stp, 2),
            "含稅損益兩平價": be_price,
            "尾盤決策指令(13:15)": action,
        })

    if exit_results:
        st.dataframe(
            pd.DataFrame(exit_results),
            use_container_width=True,
            hide_index=True,
        )

        st.markdown(
            "##### 💰 賣出平倉入帳（自動扣 2.8 折手續費＋證交稅並寫入損益表）"
        )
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
        tgt_h = st.session_state["saved_holdings"][sel_i]

        with st.form("settle_sell_form"):
            sc1, sc2, sc3 = st.columns([2, 2, 2])
            sell_sh_in = sc1.number_input(
                "賣出股數",
                min_value=1,
                max_value=int(tgt_h["目前持有股數"]),
                value=int(tgt_h["目前持有股數"]),
                step=1,
            )
            sell_px_in = sc2.number_input(
                "實際賣出成交價",
                min_value=0.01,
                value=float(tgt_h["買進均價"]),
                step=0.05,
                format="%.2f",
            )
            settle_btn = sc3.form_submit_button(
                "確認賣出並入帳現金",
                use_container_width=True,
            )

        if settle_btn:
            c_sold = tgt_h["代號"]
            o_buy = float(tgt_h["買進均價"])
            o_sh = int(tgt_h["目前持有股數"])
            s_nm = resolve_stock_name(c_sold, live_map)

            s_info = calc_sell_detail(
                c_sold, sell_px_in, sell_sh_in
            )
            b_cost = calc_buy_detail(o_buy, sell_sh_in)[
                "total_cost"
            ]
            r_pnl = s_info["net_proceeds"] - b_cost
            r_roi = (
                round((r_pnl / b_cost * 100), 2)
                if b_cost > 0
                else 0.0
            )

            new_cash = (
                int(st.session_state["saved_base_cash"])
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
                "成交價": round(float(sell_px_in), 2),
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

            st.session_state["saved_base_cash"] = new_cash
            st.session_state["saved_holdings"] = upd_list
            st.session_state["editor_version"] += 1
            persist_state(
                new_cash,
                upd_list,
                st.session_state["trade_history"],
            )
            st.rerun()

# ==========================================================
# 9. 第四階段（Stage 4）：帳戶損益總表與買進賣出交易帳本
# ==========================================================
st.markdown("---")
st.subheader("📊 第四階段（Stage 4）：帳戶損益總表與買賣交易帳本")

hist_list = st.session_state["trade_history"]
sell_records = [
    x for x in hist_list if x.get("類別") == "賣出"
]
total_realized_pnl = sum(
    int(x.get("稅後已實現損益", 0)) for x in sell_records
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

tab_unr, tab_real, tab_ledger = st.tabs([
    "📈 未實現損益表（目前庫存）",
    "💰 已實現損益表（平倉結算）",
    "📒 完整買進／賣出交易明細帳本",
])

with tab_unr:
    if unrealized_rows:
        df_unr = pd.DataFrame(unrealized_rows)
        st.dataframe(
            df_unr,
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("目前帳戶空手，尚無未實現損益庫存。")

with tab_real:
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

with tab_ledger:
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
                value=datetime.datetime.now(TW_TZ).date(),
            )
            m_type = mc2.selectbox(
                "交易類別", options=["買進", "賣出"]
            )
            m_code = mc3.text_input("股票代號 (如 2330)")
            m_shares = mc4.number_input(
                "成交股數", min_value=1, value=100, step=1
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
                    bd = calc_buy_detail(m_price, m_shares)
                    rec_item = {
                        "交易日期": m_date.strftime(
                            "%Y-%m-%d"
                        ),
                        "類別": "買進",
                        "代號": c_clean,
                        "名稱": nm_clean,
                        "成交價": round(float(m_price), 2),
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
                        "成交價": round(float(m_price), 2),
                        "股數": int(m_shares),
                        "成交價金": sd["gross"],
                        "手續費": sd["fee"],
                        "證交稅": sd["tax"],
                        "收付淨額": sd["net_proceeds"],
                        "買進成本": bc,
                        "稅後已實現損益": rpnl,
                        "報酬率(%)": rroi,
                        "備註": m_note,
                    }

                st.session_state["trade_history"].append(
                    rec_item
                )
                persist_state(
                    st.session_state["saved_base_cash"],
                    st.session_state["saved_holdings"],
                    st.session_state["trade_history"],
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
                st.session_state["trade_history"].pop(
                    del_idx
                )
                persist_state(
                    st.session_state["saved_base_cash"],
                    st.session_state["saved_holdings"],
                    st.session_state["trade_history"],
                )
                st.rerun()
