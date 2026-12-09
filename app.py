import os
import json
import math
import datetime
import urllib3
import requests
import numpy as np
import pandas as pd
import yfinance as yf
import streamlit as st

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ==============================================================================
# 1. 網頁基本設定與 v5.4 策略常數（國泰證券 2.8 折精準費率）
# ==============================================================================
st.set_page_config(
    page_title="台股 v5.4 波段策略篩選器",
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
    # 1. 半導體晶圓與記憶體 (7檔)
    "2330.TW": ("台積電", "半導體晶圓"), "2303.TW": ("聯電", "半導體晶圓"),
    "2344.TW": ("華邦電", "記憶體"), "2408.TW": ("南亞科", "記憶體"),
    "3260.TWO": ("威剛", "記憶體"), "2337.TW": ("旺宏", "記憶體"),
    "4967.TW": ("十銓", "記憶體"),

    # 2. 封測與半導體設備 (11檔)
    "3711.TW": ("日月光投控", "封測"), "2449.TW": ("京元電子", "封測"),
    "2441.TW": ("超豐", "封測"), "6239.TW": ("力成", "封測"),
    "8150.TW": ("南茂", "封測"),
    "3583.TW": ("辛耘", "半導體設備"), "2464.TW": ("盟立", "半導體設備"),
    "3131.TWO": ("弘塑", "半導體設備"), "6187.TWO": ("萬潤", "半導體設備"),
    "3413.TW": ("京鼎", "半導體設備"), "3680.TWO": ("家登", "半導體設備"),

    # 3. 矽光子 CPO 與光通訊 (4檔)
    "3363.TWO": ("上詮", "矽光子CPO"), "3450.TW": ("聯鈞", "矽光子CPO"),
    "4979.TWO": ("華星光", "矽光子CPO"), "6442.TW": ("光聖", "矽光子CPO"),

    # 4. IC 設計 (10檔)
    "2454.TW": ("聯發科", "IC設計"), "3034.TW": ("聯詠", "IC設計"),
    "2379.TW": ("瑞昱", "IC設計"), "3443.TW": ("創意", "IC設計"),
    "3661.TW": ("世芯-KY", "IC設計"), "8299.TWO": ("群聯", "IC設計"),
    "2388.TW": ("威盛", "IC設計"), "4966.TWO": ("譜瑞-KY", "IC設計"),
    "5269.TW": ("祥碩", "IC設計"), "6415.TW": ("矽力*-KY", "IC設計"),

    # 5. AI 伺服器 ODM 與 PC 品牌 (8檔)
    "2317.TW": ("鴻海", "AI伺服器ODM"), "2382.TW": ("廣達", "AI伺服器ODM"),
    "3231.TW": ("緯創", "AI伺服器ODM"), "6669.TW": ("緯穎", "AI伺服器ODM"),
    "2356.TW": ("英業達", "AI伺服器ODM"), "2376.TW": ("技嘉", "AI伺服器ODM"),
    "2357.TW": ("華碩", "PC品牌"), "2324.TW": ("仁寶", "PC品牌"),

    # 6. 散熱與電源管理 (8檔)
    "3017.TW": ("奇鋐", "散熱"), "3324.TWO": ("雙鴻", "散熱"),
    "2421.TW": ("建準", "散熱"), "3653.TW": ("健策", "散熱"),
    "3483.TWO": ("力致", "散熱"), "6230.TW": ("尼得科超眾", "散熱"),
    "2308.TW": ("台達電", "電源管理"), "2301.TW": ("光寶科", "電源管理"),

    # 7. PCB、載板、CCL 與玻纖銅箔 (12檔)
    "3037.TW": ("欣興", "ABF載板"), "8046.TW": ("南電", "ABF載板"),
    "3189.TW": ("景碩", "ABF載板"),
    "2383.TW": ("台光電", "銅箔基板CCL"), "6274.TWO": ("台燿", "銅箔基板CCL"),
    "2368.TW": ("金像電", "PCB硬板"), "3044.TW": ("健鼎", "PCB硬板"),
    "2313.TW": ("華通", "PCB硬板"), "4958.TW": ("臻鼎-KY", "PCB硬板"),
    "8358.TWO": ("金居", "玻纖銅箔"), "1815.TWO": ("富喬", "玻纖銅箔"),
    "1802.TW": ("台玻", "玻纖銅箔"),

    # 8. 電子零組件與連接器 (4檔)
    "3533.TW": ("嘉澤", "電子零組件"), "3023.TW": ("信邦", "電子零組件"),
    "2327.TW": ("國巨", "電子零組件"), "3665.TW": ("貿聯-KY", "電子零組件"),

    # 9. 光學鏡頭、面板光電與石英元件 (6檔)
    "3008.TW": ("大立光", "光學鏡頭"), "3406.TW": ("玉晶光", "光學鏡頭"),
    "2484.TW": ("希華", "石英元件"),
    "2409.TW": ("友達", "面板光電"), "3481.TW": ("群創", "面板光電"),
    "8069.TWO": ("元太", "面板光電"),

    # 10. 重電能源與電線電纜 (5檔)
    "1519.TW": ("華城", "重電能源"), "1513.TW": ("中興電", "重電能源"),
    "1503.TW": ("士電", "重電能源"), "1514.TW": ("亞力", "重電能源"),
    "1609.TW": ("大亞", "電線電纜"),

    # 11. 機器人自動化與航太軍工 (7檔)
    "2049.TW": ("上銀", "機器人自動化"), "2359.TW": ("所羅門", "機器人自動化"),
    "4576.TW": ("大銀微系統", "機器人自動化"), "6215.TW": ("和椿", "機器人自動化"),
    "2634.TW": ("漢翔", "航太軍工"), "8033.TW": ("雷虎", "航太軍工"),
    "3004.TW": ("豐達科", "航太軍工"),

    # 12. 網通與資訊軟體 (8檔)
    "2345.TW": ("智邦", "網通"), "5388.TW": ("中磊", "網通"),
    "6285.TW": ("啟碁", "網通"), "3596.TW": ("智易", "網通"),
    "4906.TW": ("正文", "網通"),
    "3029.TW": ("零壹", "資訊軟體"), "6214.TW": ("精誠", "資訊軟體"),
    "2453.TW": ("凌群", "資訊軟體"),

    # 13. 航運與金控 (10檔)
    "2603.TW": ("長榮", "航運"), "2609.TW": ("陽明", "航運"),
    "2618.TW": ("長榮航", "航運"), "2615.TW": ("萬海", "航運"),
    "2610.TW": ("華航", "航運"),
    "2881.TW": ("富邦金", "金控"), "2882.TW": ("國泰金", "金控"),
    "2891.TW": ("中信金", "金控"), "2886.TW": ("兆豐金", "金控"),
    "2884.TW": ("玉山金", "金控"),
}

ALL_SECTORS = sorted(list({v[1] for v in STOCK_UNIVERSE.values()}))
DATA_FILE = "portfolio_data.json"


# ==============================================================================
# 1.2 精準 K 線型態判讀與國泰證券稅費核算模組
# ==============================================================================
def classify_kline(
    open_p: float,
    high_p: float,
    low_p: float,
    close_p: float,
    prev_close: float,
) -> str:
    chg_pct = (close_p - prev_close) / prev_close if prev_close > 0 else 0.0
    if chg_pct >= 0.095:
        if abs(close_p - high_p) < 1e-4 and abs(open_p - close_p) < 1e-4:
            return "漲停鎖死(一字)"
        if abs(close_p - high_p) < 1e-4:
            return "漲停鎖死(紅K)"
        return "漲停打開(留上影)"
    if chg_pct <= -0.095:
        if abs(close_p - low_p) < 1e-4:
            return "跌停鎖死"
        return "觸及跌停"
    if close_p < open_p:
        return "實體黑K(符合)"
    if close_p > open_p:
        return "實體紅K"
    return "十字線(開收同價)"


def is_etf_code(code: str) -> bool:
    clean_c = str(code).strip().replace(".TW", "").replace(".TWO", "")
    return clean_c.startswith("00")


def calc_buy_detail(price: float, shares: int) -> dict:
    if price <= 0 or shares <= 0:
        return {"gross": 0, "fee": 0, "total_cost": 0}
    gross = int(math.floor(price * shares + 1e-6))
    fee = max(CONFIG["min_fee"], int(math.floor(gross * CONFIG["fee_rate"])))
    return {
        "gross": gross,
        "fee": fee,
        "total_cost": gross + fee,
    }


def calc_sell_detail(code: str, price: float, shares: int) -> dict:
    if price <= 0 or shares <= 0:
        return {"gross": 0, "fee": 0, "tax": 0, "total_deduct": 0, "net_proceeds": 0}
    gross = int(math.floor(price * shares + 1e-6))
    fee = max(CONFIG["min_fee"], int(math.floor(gross * CONFIG["fee_rate"])))
    tax_rate = CONFIG["etf_tax_rate"] if is_etf_code(code) else CONFIG["stock_tax_rate"]
    tax = int(math.floor(gross * tax_rate))
    total_deduct = fee + tax
    return {
        "gross": gross,
        "fee": fee,
        "tax": tax,
        "total_deduct": total_deduct,
        "net_proceeds": max(0, gross - total_deduct),
    }


def calc_exact_breakeven(code: str, buy_price: float, shares: int) -> float:
    if buy_price <= 0 or shares <= 0:
        return 0.0
    buy_cost = calc_buy_detail(buy_price, shares)["total_cost"]
    tax_rate = CONFIG["etf_tax_rate"] if is_etf_code(code) else CONFIG["stock_tax_rate"]
    est_price = (buy_cost + 2) / (shares * (1.0 - CONFIG["fee_rate"] - tax_rate))
    return round(est_price, 2)


# ==============================================================================
# 1.5 本地安全存檔與狀態初始化
# ==============================================================================
def load_saved_state():
    default_cash = 306564
    holdings = []
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            default_cash = int(data.get("base_cash", 306564))
            for item in data.get("holdings", []):
                code = str(item.get("代號", "")).strip()
                price = float(item.get("買進均價", 0.0))
                sh = int(item.get("目前持有股數", 0))
                if code and price > 0 and sh > 0:
                    holdings.append({
                        "代號": code,
                        "買進均價": price,
                        "目前持有股數": sh,
                    })
        except Exception:
            pass
    return default_cash, holdings


def persist_state(base_cash: int, holdings: list):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(
                {"base_cash": int(base_cash), "holdings": holdings},
                f,
                ensure_ascii=False,
                indent=2,
            )
    except Exception:
        pass


if "saved_base_cash" not in st.session_state:
    init_cash, init_holdings = load_saved_state()
    st.session_state["saved_base_cash"] = init_cash
    st.session_state["saved_holdings"] = init_holdings
if "editor_version" not in st.session_state:
    st.session_state["editor_version"] = 0


# ==============================================================================
# 2. 證交所／櫃買中心即時報價 + Yahoo 歷史日線雙引擎
# ==============================================================================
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


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["MA5"] = df["Close"].rolling(5).mean()
    df["MA10"] = df["Close"].rolling(10).mean()
    df["MA20"] = df["Close"].rolling(20).mean()
    df["MA60"] = df["Close"].rolling(60).mean()
    df["MA20_5d_ago"] = df["MA20"].shift(5)
    df["Vol_MA20"] = df["Volume"].rolling(20).mean()
    df["Low_5d"] = df["Low"].rolling(5).min()
    df["Low_20d"] = df["Low"].rolling(20).min()
    df["Prev_Low_20d"] = df["Low_20d"].shift(1)
    df["Prev_Close"] = df["Close"].shift(1)
    df["ROC_20"] = df["Close"].pct_change(20)
    df["Bias_10"] = (df["Close"] - df["MA10"]) / df["MA10"]
    df["Bias_60"] = (df["Close"] - df["MA60"]) / df["MA60"]
    return df


def fetch_twse_realtime_quotes(tickers: list) -> dict:
    channels = ["tse_t00.tw", "tse_0050.tw"]
    for t in tickers:
        if t.endswith(".TW"):
            code = t.replace(".TW", "")
            channels.append(f"tse_{code}.tw")
        elif t.endswith(".TWO"):
            code = t.replace(".TWO", "")
            channels.append(f"otc_{code}.two")

    channels = sorted(list(set(channels)))
    live_map = {}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://mis.twse.com.tw/stock/fibest.jsp",
    }

    chunk_size = 40
    for i in range(0, len(channels), chunk_size):
        batch = "|".join(channels[i:i + chunk_size])
        url = (
            "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
            f"?ex_ch={batch}&json=1&delay=0"
        )
        try:
            resp = requests.get(url, headers=headers, timeout=4, verify=False)
            if resp.status_code != 200:
                continue
            payload = resp.json()
            for msg in payload.get("msgArray", []):
                code = str(msg.get("c", "")).strip()
                d_str = str(msg.get("d", "")).strip()
                if not code or len(d_str) != 8:
                    continue

                def parse_px(val):
                    try:
                        v = float(val)
                        return v if v > 0 else None
                    except Exception:
                        return None

                last_px = parse_px(msg.get("z"))
                if last_px is None:
                    bids = str(msg.get("b", "")).split("_")
                    if bids:
                        last_px = parse_px(bids[0])
                if last_px is None:
                    last_px = parse_px(msg.get("y"))

                open_px = parse_px(msg.get("o")) or last_px
                high_px = parse_px(msg.get("h")) or last_px
                low_px = parse_px(msg.get("l")) or last_px
                prev_y = parse_px(msg.get("y")) or last_px

                try:
                    vol_lots = float(msg.get("v", 0))
                except Exception:
                    vol_lots = 0.0

                if last_px and last_px > 0:
                    dt_formatted = f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:8]}"
                    key_code = "^TWII" if code == "t00" else code
                    live_map[key_code] = {
                        "date": dt_formatted,
                        "time": str(msg.get("t", "")),
                        "Open": open_px,
                        "High": max(high_px, last_px, open_px),
                        "Low": min(low_px, last_px, open_px),
                        "Close": last_px,
                        "Prev_Close": prev_y,
                        "Volume": vol_lots if code == "t00" else vol_lots * 1000.0,
                    }
        except Exception:
            continue

    return live_map


def merge_live_bar(df: pd.DataFrame, live_info: dict) -> pd.DataFrame:
    if df.empty or not live_info:
        return df
    df = df.copy()
    live_ts = pd.to_datetime(live_info["date"])
    last_hist_ts = df.index[-1]

    if live_ts < last_hist_ts:
        return df

    new_row = {
        "Open": float(live_info["Open"]),
        "High": float(live_info["High"]),
        "Low": float(live_info["Low"]),
        "Close": float(live_info["Close"]),
        "Volume": float(live_info["Volume"]) if live_info["Volume"] > 0 else float(df.iloc[-1]["Volume"]),
    }

    if live_ts == last_hist_ts:
        df.loc[live_ts, "Open"] = new_row["Open"]
        df.loc[live_ts, "High"] = max(float(df.loc[live_ts, "High"]), new_row["High"])
        df.loc[live_ts, "Low"] = min(float(df.loc[live_ts, "Low"]), new_row["Low"])
        df.loc[live_ts, "Close"] = new_row["Close"]
        if live_info["Volume"] > 0:
            df.loc[live_ts, "Volume"] = new_row["Volume"]
    else:
        add_df = pd.DataFrame([new_row], index=[live_ts])
        df = pd.concat([df, add_df])

    return df


@st.cache_data(ttl=60)
def fetch_all_market_data():
    tw_now = datetime.datetime.now(TW_TZ)
    end_dt = (tw_now.date() + datetime.timedelta(days=2)).strftime("%Y-%m-%d")
    start_dt = (tw_now.date() - datetime.timedelta(days=180)).strftime("%Y-%m-%d")

    tickers = list(STOCK_UNIVERSE.keys())
    live_map = fetch_twse_realtime_quotes(tickers)

    taiex_raw = yf.download(
        "^TWII", start=start_dt, end=end_dt, auto_adjust=False, progress=False
    )
    taiex_base = clean_df(taiex_raw)
    if "^TWII" in live_map:
        taiex_base = merge_live_bar(taiex_base, live_map["^TWII"])
    taiex = add_indicators(taiex_base)

    etf_raw = yf.download(
        CONFIG["etf_ticker"], start=start_dt, end=end_dt, auto_adjust=False, progress=False
    )
    etf_base = clean_df(etf_raw)
    if "0050" in live_map:
        etf_base = merge_live_bar(etf_base, live_map["0050"])
    etf_df = add_indicators(etf_base)

    raw_batch = yf.download(
        tickers,
        start=start_dt,
        end=end_dt,
        group_by="ticker",
        auto_adjust=False,
        progress=False,
        threads=True,
    )

    stock_dict = {}
    for t in tickers:
        if (
            isinstance(raw_batch.columns, pd.MultiIndex)
            and t in raw_batch.columns.get_level_values(0)
        ):
            cdf = clean_df(raw_batch[t])
            code = t.replace(".TW", "").replace(".TWO", "")
            if code in live_map:
                cdf = merge_live_bar(cdf, live_map[code])
            if len(cdf) >= 65:
                stock_dict[t] = add_indicators(cdf)

    now_str = tw_now.strftime("%Y-%m-%d %H:%M:%S")
    live_active = len(live_map) > 0
    live_tick_time = live_map.get("^TWII", {}).get("time", "")
    return taiex, etf_df, stock_dict, now_str, live_active, live_tick_time


# ==============================================================================
# 3. 主標題與行情載入
# ==============================================================================
st.title("📈 台股雙段順勢波段策略篩選器（v5.4 冠軍定案版）")

col_btn1, col_btn2 = st.columns([4, 1])
with col_btn1:
    st.caption(
        "已啟用【證交所／櫃買即時報價＋國泰 2.8 折精準稅費核算】，"
        "每 60 秒自動刷新一次；13:15 尾盤決策前可點擊右側按鈕立即抓取最新一盤。"
    )
with col_btn2:
    if st.button("⚡ 立即刷新即時報價", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

with st.spinner("正在連線證交所即時行情與 100 檔觀察池數據..."):
    taiex, etf_df, stock_dict, fetch_time, live_active, live_tick_time = fetch_all_market_data()

if taiex.empty:
    st.error("無法取得加權指數數據，請稍後重試。")
    st.stop()

# 依據已儲存庫存精準換算「買進總成本(含手續費)」與「賣出預估稅後淨現值」
total_buy_cost = 0
calc_net_stock_val = 0
calc_unrealized_net_pnl = 0
auto_held_sectors = []

for item in st.session_state["saved_holdings"]:
    code = item["代號"]
    buy_p = float(item["買進均價"])
    sh = int(item["目前持有股數"])
    if code and buy_p > 0 and sh > 0:
        b_detail = calc_buy_detail(buy_p, sh)
        total_buy_cost += b_detail["total_cost"]

        matched_t = next((t for t in stock_dict if t.startswith(code + ".")), None)
        if matched_t:
            latest_price = float(stock_dict[matched_t].iloc[-1]["Close"])
            sec = STOCK_UNIVERSE[matched_t][1]
            if sec not in auto_held_sectors:
                auto_held_sectors.append(sec)
        elif code == "0050" and not etf_df.empty:
            latest_price = float(etf_df.iloc[-1]["Close"])
        else:
            latest_price = buy_p

        s_detail = calc_sell_detail(code, latest_price, sh)
        calc_net_stock_val += s_detail["net_proceeds"]
        calc_unrealized_net_pnl += (s_detail["net_proceeds"] - b_detail["total_cost"])

# ==============================================================================
# 4. 側邊欄：國泰證券交割帳戶與風控同步面板
# ==============================================================================
st.sidebar.header("💼 國泰證券帳戶與風控同步")
base_cash_input = st.sidebar.number_input(
    "帳戶原始總資金（含已投入庫存成本，元）",
    min_value=0,
    value=int(st.session_state["saved_base_cash"]),
    step=1000,
)

if base_cash_input != st.session_state["saved_base_cash"]:
    st.session_state["saved_base_cash"] = int(base_cash_input)
    persist_state(
        st.session_state["saved_base_cash"],
        st.session_state["saved_holdings"],
    )

cash_avail = max(0, int(base_cash_input) - total_buy_cost)
total_equity = cash_avail + calc_net_stock_val

risk_1r = total_equity * CONFIG["risk_per_trade_pct"]
max_pos_amt = total_equity * CONFIG["max_pos_pct"]

st.sidebar.markdown("---")
c_side1, c_side2 = st.sidebar.columns(2)
c_side1.metric("可動用交割現金", f"{cash_avail:,} 元")
c_side2.metric("庫存預估淨現值", f"{calc_net_stock_val:,} 元")
st.sidebar.metric(
    "帳戶預估總淨值（稅後）",
    f"{total_equity:,} 元",
    delta=f"未實現淨損益 {calc_unrealized_net_pnl:+,} 元" if total_buy_cost > 0 else None,
)
st.sidebar.metric("單筆最大風險 1R (1.25%)", f"{risk_1r:,.0f} 元")
st.sidebar.metric("單檔資金上限 (33%)", f"{max_pos_amt:,.0f} 元")

st.sidebar.markdown("---")
if auto_held_sectors:
    st.sidebar.info(
        f"🔒 庫存已自動鎖定排除族群：{', '.join(auto_held_sectors)}"
    )

manual_held_sectors = st.sidebar.multiselect(
    "額外手動排除族群",
    options=ALL_SECTORS,
    default=[],
)
held_sectors = sorted(list(set(auto_held_sectors) | set(manual_held_sectors)))

has_holdings = len(st.session_state["saved_holdings"]) > 0
is_empty_account = st.sidebar.checkbox(
    "目前帳戶完全空手（啟用 Stage 1 0050 偵測）",
    value=(not has_holdings),
)
if has_holdings:
    is_empty_account = False

# ==============================================================================
# 5. 主畫面：報價來源狀態、大盤燈號與雙階段篩選結果
# ==============================================================================
latest_dt = taiex.index[-1].strftime("%Y-%m-%d")
idx = taiex.iloc[-1]
quote_badge = (
    f"🟢 證交所即時盤中報價（{live_tick_time}）"
    if live_active
    else "🟡 Yahoo 備援報價（非盤中或連線延遲）"
)
st.info(
    f"資料基準日：**{latest_dt}** ｜ {quote_badge} ｜ "
    f"更新時間：{fetch_time} ｜ 成功載入：**{len(stock_dict)} / 100 檔**"
)

bull_switch = (
    (idx["Close"] > idx["MA5"])
    and (idx["Close"] > idx["MA10"])
    and (idx["Close"] > idx["MA20"])
    and (idx["MA5"] > idx["MA10"])
)

col1, col2, col3, col4, col5 = st.columns(5)
col1.metric(
    "加權指數",
    f"{idx['Close']:,.2f}",
    f"{idx['Close'] - idx['Prev_Close']:+.2f}",
)
col2.metric("5MA (週線)", f"{idx['MA5']:,.2f}")
col3.metric("10MA (雙週線)", f"{idx['MA10']:,.2f}")
col4.metric("20MA (月線)", f"{idx['MA20']:,.2f}")
col5.metric("60MA (季線)", f"{idx['MA60']:,.2f}")

st.markdown("---")

if bull_switch:
    st.success(
        "🟢 **大盤多頭綠燈開啟**：站上 5MA / 10MA / 20MA 且 5MA > 10MA "
        "➔ 開放第二階段個股選股（每日限新開 1 倉）"
    )
else:
    st.error(
        "🔴 **大盤多頭開關關閉**：未同時站上短中期均線或 5MA 未大於 10MA "
        "➔ 全面禁止新開個股倉位！"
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
            if recent_taiex["Low"].iloc[i] > recent_taiex["Low"].iloc[i - 1]:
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
        c1.metric("0050 最新成交價", f"{etf_last['Close']:.2f} 元")
        c2.metric("0050 本波最低 (停損點)", f"{wave_low_etf:.2f} 元")
        c3.metric("大盤前 20 日低點", f"{prev_20d_low:,.2f}")
        c4.metric("連日未破低天數", f"{no_new_low} 天")

        stop_dist_etf = (etf_last["Close"] - wave_low_etf) / etf_last["Close"]
        alloc_pct = CONFIG["etf_target_alloc_pct"]
        budget = total_equity * alloc_pct
        if stop_dist_etf > CONFIG["etf_max_stop_pct"]:
            budget = min(
                total_equity * 0.48,
                (2 * risk_1r) / max(0.01, stop_dist_etf),
            )
            note = (
                f"⚠️ 停損距離 {stop_dist_etf*100:.2f}% 超過 5%，"
                "已自動啟動降載"
            )
        else:
            note = (
                f"✅ 停損距離 {stop_dist_etf*100:.2f}%（標準 80% 配置）"
            )

        etf_shares = math.floor(
            min(budget, cash_avail)
            / (etf_last["Close"] * (1 + CONFIG["fee_rate"]))
        )
        while etf_shares > 0 and calc_buy_detail(etf_last["Close"], etf_shares)["total_cost"] > cash_avail:
            etf_shares -= 1
        etf_buy_info = calc_buy_detail(etf_last["Close"], etf_shares)

        if (sig_a or sig_b) and is_empty_account and not bull_switch:
            st.warning(
                f"⚡ **觸發第一階段買進訊號！**"
                f"（訊號A={sig_a} / 訊號B={sig_b}）｜ {note}"
            )
            st.write(
                f"👉 建議買進 **0050 共 {etf_shares:,} 股**"
                f"（{etf_shares // 1000} 張 {etf_shares % 1000} 股），"
                f"成交價金 {etf_buy_info['gross']:,} 元＋買進手續費 {etf_buy_info['fee']:,} 元"
                f"＝**總扣款 {etf_buy_info['total_cost']:,} 元**，"
                f"停損智慧單設 **{wave_low_etf:.2f} 元**。"
            )
        else:
            st.write(
                f"目前狀態：訊號 A（破底翻站回）= `{sig_a}` ｜ "
                f"訊號 B（連2日不破低站上5MA）= `{sig_b}`。"
                "未同時滿足空手與破底翻條件，維持觀望。"
            )

# --- Stage 2 100檔候選股掃描 ---
st.subheader("🎯 第二階段（Stage 2）：100 檔主流標的五道濾網掃描")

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

    daily_chg = (r["Close"] - r["Prev_Close"]) / r["Prev_Close"] if r["Prev_Close"] > 0 else 0.0
    kline_label = classify_kline(
        float(r["Open"]),
        float(r["High"]),
        float(r["Low"]),
        float(r["Close"]),
        float(r["Prev_Close"]),
    )
    is_black_k = (r["Close"] < r["Open"]) and (daily_chg > -0.095)
    not_limit_move = (-0.095 < daily_chg < 0.095)

    init_stop = max(r["Low_5d"], r["MA20"])
    stop_dist_pct = (r["Close"] - init_stop) / r["Close"]
    valid_stop = (
        (CONFIG["min_stop_pct"] <= stop_dist_pct <= CONFIG["max_stop_pct"])
        and (r["Close"] >= init_stop)
    )

    risk_per_share = r["Close"] - init_stop
    buffered_risk = risk_per_share + (r["Close"] * CONFIG["tax_fee_buffer"])
    raw_shares = math.floor(risk_1r / buffered_risk) if buffered_risk > 0 else 0
    cap_shares = math.floor(max_pos_amt / r["Close"]) if r["Close"] > 0 else 0
    cash_shares = math.floor(
        max(0.0, cash_avail - 1.0) / (r["Close"] * (1 + CONFIG["fee_rate"]))
    )
    buy_shares = min(raw_shares, cap_shares, cash_shares)
    while buy_shares > 0 and calc_buy_detail(r["Close"], buy_shares)["total_cost"] > cash_avail:
        buy_shares -= 1

    b_info = calc_buy_detail(r["Close"], buy_shares)
    sector_blocked = sector in held_sectors

    row_info = {
        "代號": ticker.replace(".TW", "").replace(".TWO", ""),
        "名稱": name,
        "所屬族群": sector,
        "族群風控": "⛔已持有" if sector_blocked else "✅可開倉",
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

    if f1 and f2 and f3 and f4 and is_black_k and not_limit_move and valid_stop:
        passed_rows.append(row_info)
    elif f1 and f2 and f3 and f4:
        watch_rows.append(row_info)

if passed_rows:
    df_pass = (
        pd.DataFrame(passed_rows)
        .sort_values(by="_roc_sort", ascending=False)
        .drop(columns=["_roc_sort"])
    )
    st.markdown("#### ✅ 完全通過五道濾網之合格候選股（依 20 日動能強弱排序）")
    if not bull_switch:
        st.warning(
            "⚠️ 注意：目前大盤為紅燈關閉狀態，"
            "以下個股僅供觀察，嚴禁下單買進！"
        )
    st.dataframe(df_pass, use_container_width=True, hide_index=True)
else:
    st.info(
        "今日 100 檔觀察池中，尚
