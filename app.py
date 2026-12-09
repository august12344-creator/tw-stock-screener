import os
import json
import math
import datetime
import numpy as np
import pandas as pd
import yfinance as yf
import streamlit as st

# ==============================================================================
# 1. 網頁基本設定與 v5.4 策略常數
# ==============================================================================
st.set_page_config(page_title="台股 v5.4 波段策略篩選器", page_icon="📈", layout="wide")

CONFIG = {
    "etf_ticker": "0050.TW",
    "fee_rate": 0.001425 * 0.28,   # 國泰 2.8 折
    "min_fee": 1,
    "stock_tax_rate": 0.003,
    "etf_tax_rate": 0.001,
    "risk_per_trade_pct": 0.0125,  # 1R = 1.25%
    "max_pos_pct": 0.33,           # 單檔上限 33%
    "min_avg_vol_shares": 800000,  # 20日均量 >= 800張
    "max_bias_10ma": 0.06,         # 10MA 乖離 <= 6%
    "max_bias_60ma": 0.25,         # 60MA 乖離 <= 25%
    "min_stop_pct": 0.035,         # 停損距下限 3.5%
    "max_stop_pct": 0.08,          # 停損距上限 8.0%
    "tax_fee_buffer": 0.0038,      # 雙邊稅費緩衝 0.38%
    "etf_target_alloc_pct": 0.80,  # 0050 標準配置 80%
    "etf_max_stop_pct": 0.05,      # 0050 停損降載門檻 5%
    "breakeven_buffer": 1.005,     # +0.5% 含稅保本線（破5MA賣一半後啟用）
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
# 1.5 安全本地存檔與狀態初始化（無網址重繪衝突）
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
                    holdings.append({"代號": code, "買進均價": price, "目前持有股數": sh})
        except Exception:
            pass
    return default_cash, holdings


def persist_state(base_cash: int, holdings: list):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump({"base_cash": int(base_cash), "holdings": holdings}, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


if "saved_base_cash" not in st.session_state:
    init_cash, init_holdings = load_saved_state()
    st.session_state["saved_base_cash"] = init_cash
    st.session_state["saved_holdings"] = init_holdings
if "editor_version" not in st.session_state:
    st.session_state["editor_version"] = 0


# ==============================================================================
# 2. 數據抓取與指標計算函式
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


@st.cache_data(ttl=300)
def fetch_all_market_data():
    end_dt = (datetime.date.today() + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    start_dt = (datetime.date.today() - datetime.timedelta(days=180)).strftime("%Y-%m-%d")

    taiex_raw = yf.download("^TWII", start=start_dt, end=end_dt, auto_adjust=True, progress=False)
    taiex = add_indicators(clean_df(taiex_raw))

    etf_raw = yf.download(CONFIG["etf_ticker"], start=start_dt, end=end_dt, auto_adjust=True, progress=False)
    etf_df = add_indicators(clean_df(etf_raw))

    tickers = list(STOCK_UNIVERSE.keys())
    raw_batch = yf.download(
        tickers, start=start_dt, end=end_dt, group_by="ticker",
        auto_adjust=True, progress=False, threads=True
    )

    stock_dict = {}
    for t in tickers:
        if isinstance(raw_batch.columns, pd.MultiIndex) and t in raw_batch.columns.get_level_values(0):
            cdf = clean_df(raw_batch[t])
            if len(cdf) >= 65:
                stock_dict[t] = add_indicators(cdf)

    return taiex, etf_df, stock_dict, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ==============================================================================
# 3. 主標題與行情載入
# ==============================================================================
st.title("📈 台股雙段順勢波段策略篩選器（v5.4 冠軍定案版）")
st.caption("⚠️ 提醒：Yahoo Finance 盤中報價約有 15～20 分鐘延遲，13:15 尾盤決策請核對國泰證券 App 即時價。")

with st.spinner("正在連線抓取加權指數、0050 與 100 檔主流標的數據..."):
    taiex, etf_df, stock_dict, fetch_time = fetch_all_market_data()

if taiex.empty:
    st.error("無法取得加權指數數據，請稍後重試。")
    st.stop()

# 依據已儲存庫存即時換算「已扣買進成本」與「最新持股現值」
total_buy_cost = 0.0
calc_stock_val = 0.0
auto_held_sectors = []

for item in st.session_state["saved_holdings"]:
    code = item["代號"]
    buy_p = float(item["買進均價"])
    sh = int(item["目前持有股數"])
    if code and buy_p > 0 and sh > 0:
        amt = buy_p * sh
        fee = max(CONFIG["min_fee"], round(amt * CONFIG["fee_rate"]))
        total_buy_cost += (amt + fee)

        matched_t = next((t for t in stock_dict if t.startswith(code + ".")), None)
        if matched_t:
            latest_price = float(stock_dict[matched_t].iloc[-1]["Close"])
            calc_stock_val += latest_price * sh
            sec = STOCK_UNIVERSE[matched_t][1]
            if sec not in auto_held_sectors:
                auto_held_sectors.append(sec)
        elif code == "0050" and not etf_df.empty:
            latest_price = float(etf_df.iloc[-1]["Close"])
            calc_stock_val += latest_price * sh
        else:
            calc_stock_val += amt

# ==============================================================================
# 4. 側邊欄：帳戶資金與風控設定（與第三階段即時同步）
# ==============================================================================
st.sidebar.header("💼 帳戶資金與風控設定")
base_cash_input = st.sidebar.number_input(
    "基準總現金（未扣庫存成本前，元）",
    min_value=0,
    value=int(st.session_state["saved_base_cash"]),
    step=1000,
)

if base_cash_input != st.session_state["saved_base_cash"]:
    st.session_state["saved_base_cash"] = int(base_cash_input)
    persist_state(st.session_state["saved_base_cash"], st.session_state["saved_holdings"])

cash_avail = max(0.0, float(base_cash_input) - total_buy_cost)
stock_val = float(calc_stock_val)
total_equity = cash_avail + stock_val

risk_1r = total_equity * CONFIG["risk_per_trade_pct"]
max_pos_amt = total_equity * CONFIG["max_pos_pct"]

st.sidebar.markdown("---")
c_side1, c_side2 = st.sidebar.columns(2)
c_side1.metric("可動用現金", f"{cash_avail:,.0f} 元")
c_side2.metric("現有持股現值", f"{stock_val:,.0f} 元")
st.sidebar.metric("波段池總淨值", f"{total_equity:,.0f} 元")
st.sidebar.metric("單筆最大風險 1R (1.25%)", f"{risk_1r:,.0f} 元")
st.sidebar.metric("單檔資金上限 (33%)", f"{max_pos_amt:,.0f} 元")

st.sidebar.markdown("---")
if auto_held_sectors:
    st.sidebar.info(f"🔒 庫存已自動鎖定排除產業：{', '.join(auto_held_sectors)}")

manual_held_sectors = st.sidebar.multiselect(
    "額外手動排除產業",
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

if st.sidebar.button("🔄 強制重新抓取最新報價", use_container_width=True):
    st.cache_data.clear()

# ==============================================================================
# 5. 主畫面：大盤燈號與雙階段篩選結果
# ==============================================================================
latest_dt = taiex.index[-1].strftime("%Y-%m-%d")
idx = taiex.iloc[-1]
st.info(f"資料基準日：**{latest_dt}** ｜ 抓取時間：{fetch_time} ｜ 成功載入個股：**{len(stock_dict)} / 100 檔**")

bull_switch = (
    (idx["Close"] > idx["MA5"])
    and (idx["Close"] > idx["MA10"])
    and (idx["Close"] > idx["MA20"])
    and (idx["MA5"] > idx["MA10"])
)

col1, col2, col3, col4, col5 = st.columns(5)
col1.metric("加權指數", f"{idx['Close']:,.2f}", f"{idx['Close'] - idx['Prev_Close']:+.2f}")
col2.metric("5MA (週線)", f"{idx['MA5']:,.2f}")
col3.metric("10MA (雙週線)", f"{idx['MA10']:,.2f}")
col4.metric("20MA (月線)", f"{idx['MA20']:,.2f}")
col5.metric("60MA (季線)", f"{idx['MA60']:,.2f}")

st.markdown("---")

if bull_switch:
    st.success("🟢 **大盤多頭綠燈開啟**：站上 5MA / 10MA / 20MA 且 5MA > 10MA ➔ 開放第二階段個股選股（每日限新開 1 倉）")
else:
    st.error("🔴 **大盤多頭開關關閉**：未同時站上短中期均線
