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
st.set_page_config(
    page_title="台股 v5.4 波段策略篩選器",
    page_icon="📈",
    layout="wide",
)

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
# 1.5 安全自動存檔與狀態初始化（本地 JSON + 網址參數雙備份）
# ==============================================================================
def load_saved_state():
    default_cash = 306564
    holdings = []

    try:
        qp = st.query_params
        if "cash" in qp:
            default_cash = int(float(qp["cash"]))
        if "h" in qp and qp["h"]:
            for item in str(qp["h"]).split("|"):
                parts = item.split(":")
                if len(parts) == 3:
                    code = parts[0].strip()
                    price = float(parts[1])
                    sh = int(float(parts[2]))
                    if code and price > 0 and sh > 0:
                        holdings.append({
                            "代號": code,
                            "買進均價": price,
                            "目前持有股數": sh,
                        })
            return default_cash, holdings
    except Exception:
        pass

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

    try:
        st.query_params["cash"] = str(int(base_cash))
        if holdings:
            encoded = "|".join(
                f"{h['代號']}:{h['買進均價']}:{h['目前持有股數']}"
                for h in holdings
            )
            st.query_params["h"] = encoded
        elif "h" in st.query_params:
            del st.query_params["h"]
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

    taiex_raw = yf.download(
        "^TWII", start=start_dt, end=end_dt, auto_adjust=True, progress=False
    )
    taiex = add_indicators(clean_df(taiex_raw))

    etf_raw = yf.download(
        CONFIG["etf_ticker"], start=start_dt, end=end_dt, auto_adjust=True, progress=False
    )
    etf_df = add_indicators(clean_df(etf_raw))

    tickers = list(STOCK_UNIVERSE.keys())
    raw_batch = yf.download(
        tickers,
        start=start_dt,
        end=end_dt,
        group_by="ticker",
        auto_adjust=True,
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
            if len(cdf) >= 65:
                stock_dict[t] = add_indicators(cdf)

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return taiex, etf_df, stock_dict, now_str


# ==============================================================================
# 3. 主標題與行情載入
# ==============================================================================
st.title("📈 台股雙段順勢波段策略篩選器（v5.4 冠軍定案版）")
st.caption(
    "⚠️ 提醒：Yahoo Finance 盤中報價約有 15～20 分鐘延遲，"
    "13:15 尾盤決策請核對國泰證券 App 即時價。"
)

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
    persist_state(
        st.session_state["saved_base_cash"],
        st.session_state["saved_holdings"],
    )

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
    st.sidebar.info(
        f"🔒 庫存已自動鎖定排除產業：{', '.join(auto_held_sectors)}"
    )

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
st.info(
    f"資料基準日：**{latest_dt}** ｜ 抓取時間：{fetch_time} ｜ "
    f"成功載入個股：**{len(stock_dict)} / 100 檔**"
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
        c1.metric("0050 現價", f"{etf_last['Close']:.2f} 元")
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

        if (sig_a or sig_b) and is_empty_account and not bull_switch:
            st.warning(
                f"⚡ **觸發第一階段買進訊號！**"
                f"（訊號A={sig_a} / 訊號B={sig_b}）｜ {note}"
            )
            st.write(
                f"👉 建議買進 **0050 共 {etf_shares:,} 股**"
                f"（約 {etf_shares // 1000} 張 {etf_shares % 1000} 股），"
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
    is_black_k = r["Close"] < r["Open"]
    not_limit_down = (r["Close"] - r["Prev_Close"]) / r["Prev_Close"] > -0.095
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
        max(0.0, cash_avail - 2.0) / (r["Close"] * (1 + CONFIG["fee_rate"]))
    )
    buy_shares = min(raw_shares, cap_shares, cash_shares)

    sector_blocked = sector in held_sectors

    row_info = {
        "代號": ticker.replace(".TW", "").replace(".TWO", ""),
        "名稱": name,
        "細分產業": sector,
        "產業狀態": "⛔已持有" if sector_blocked else "✅可開倉",
        "現價": round(r["Close"], 2),
        "當日K棒": "黑K(符合)" if is_black_k else "紅K/平",
        "20日漲幅(ROC)": f"{r['ROC_20']*100:+.2f}%",
        "_roc_sort": r["ROC_20"],
        "10MA乖離": f"{r['Bias_10']*100:.2f}%",
        "60MA乖離": f"{r['Bias_60']*100:.2f}%",
        "20日均量(張)": int(r["Vol_MA20"] // 1000),
        "初始停損價": round(init_stop, 2),
        "停損距離": f"{stop_dist_pct*100:.2f}%",
        "建議買進股數": buy_shares,
        "預估投入金額": int(buy_shares * r["Close"]),
    }

    if f1 and f2 and f3 and f4 and is_black_k and not_limit_down and valid_stop:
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
        "今日 100 檔觀察池中，尚無同時符合五道濾網"
        "（含收黑 K 與 3.5%~8% 停損距）的標的。"
    )

if watch_rows:
    df_watch = (
        pd.DataFrame(watch_rows)
        .sort_values(by="_roc_sort", ascending=False)
        .drop(columns=["_roc_sort"])
    )
    with st.expander(
        f"👀 準候選觀察池（已通過均線/量能/乖離濾網，"
        f"僅差收黑或停損距離，共 {len(df_watch)} 檔）"
    ):
        st.dataframe(df_watch, use_container_width=True, hide_index=True)

# ==============================================================================
# 6. 第三階段（Stage 3）：既有庫存出場檢核（表單安全存檔＋資金同步）
# ==============================================================================
st.markdown("---")
with st.expander(
    "⚖️ 第三階段（Stage 3）：既有庫存出場檢核（破 5 日出一半、破 10 日全出）",
    expanded=True,
):
    st.caption(
        "只需輸入「股票代號、買進均價、目前持有股數」，"
        "點擊下方儲存按鈕後即自動存檔、換算停損並同步更新左側資金。"
    )

    with st.form("stage3_holdings_form"):
        editor_rows = (
            st.session_state["saved_holdings"]
            if st.session_state["saved_holdings"]
            else [{"代號": "", "買進均價": 0.0, "目前持有股數": 0}]
        )
        default_holdings = pd.DataFrame(editor_rows)

        edited_holdings = st.data_editor(
            default_holdings,
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            column_config={
                "代號": st.column_config.TextColumn(
                    "股票代號 (如 2330 或 0050)", required=False
                ),
                "買進均價": st.column_config.NumberColumn(
                    "買進均價", min_value=0.0, format="%.2f"
                ),
                "目前持有股數": st.column_config.NumberColumn(
                    "目前持有股數", min_value=0, step=1
                ),
            },
            key=f"stage3_editor_{st.session_state['editor_version']}",
        )

        submitted = st.form_submit_button(
            "💾 儲存庫存並同步更新資金", use_container_width=True
        )

    if submitted:
        cleaned_holdings = []
        for _, hrow in edited_holdings.iterrows():
            raw_val = hrow.get("代號")
            raw_code = (
                ""
                if pd.isna(raw_val)
                else str(raw_val).strip().replace(".TW", "").replace(".TWO", "")
            )
            bp_val = hrow.get("買進均價")
            buy_p = 0.0 if pd.isna(bp_val) else float(bp_val)
            sh_val = hrow.get("目前持有股數")
            shares = 0 if pd.isna(sh_val) else int(float(sh_val))

            if raw_code and buy_p > 0 and shares > 0:
                cleaned_holdings.append({
                    "代號": raw_code,
                    "買進均價": round(buy_p, 2),
                    "目前持有股數": shares,
                })

        st.session_state["saved_holdings"] = cleaned_holdings
        st.session_state["editor_version"] += 1
        persist_state(st.session_state["saved_base_cash"], cleaned_holdings)
        st.rerun()

    # 依據已儲存庫存渲染出場檢核表
    exit_results = []
    for item in st.session_state["saved_holdings"]:
        raw_code = item["代號"]
        buy_p = float(item["買進均價"])
        shares = int(item["目前持有股數"])

        # 若持有 0050 的專屬檢核
        if raw_code == "0050" and not etf_df.empty:
            er = etf_df.iloc[-1]
            curr_c = float(er["Close"])
            ma20_etf = float(er["MA20"])
            wave_low_etf = float(etf_df.tail(15)["Low"].min())
            if curr_c < wave_low_etf:
                action = (
                    f"🚨 跌破破底停損線（{wave_low_etf:.2f}）："
                    f"立即全數賣出 {shares} 股"
                )
            elif curr_c < ma20_etf and idx["Close"] > idx["MA20"]:
                action = (
                    f"🚨 0050 跌破 20MA（{ma20_etf:.2f}）："
                    "13:15 轉弱停利全數出清"
                )
            else:
                action = (
                    f"🟢 0050 代打續抱：盤前掛 {wave_low_etf:.2f} 元停損智慧單，"
                    "觀察大盤季線切換"
                )

            exit_results.append({
                "代號": "0050",
                "名稱": "元大台灣50",
                "推算進場日": "Stage 1 代打",
                "自動初始停損": round(wave_low_etf, 2),
                "買進後最高價": round(curr_c, 2),
                "最高獲利(R)": "-",
                "13:15現價": round(curr_c, 2),
                "5MA / 10MA": f"20MA: {ma20_etf:.2f}",
                "當下防守底線": f"{wave_low_etf:.2f}",
                "13:15操作指令": action,
            })
            continue

        matched_ticker = next(
            (t for t in stock_dict if t.startswith(raw_code + ".")), None
        )
        if matched_ticker is None:
            fallback_stop = round(buy_p * 0.95, 2)
            exit_results.append({
                "代號": raw_code,
                "名稱": "非100檔觀察池",
                "推算進場日": "-",
                "自動初始停損": f"{fallback_stop:.2f}",
                "買進後最高價": "-",
                "最高獲利(R)": "-",
                "13:15現價": "-",
                "5MA / 10MA": "-",
                "當下防守底線": f"{fallback_stop:.2f}",
                "13:15操作指令": "⚠️ 此代號不在100檔觀察池內，請人工核對 5MA / 10MA",
            })
            continue

        s_name, _ = STOCK_UNIVERSE[matched_ticker]
        sdf = stock_dict[matched_ticker]
        sr = sdf.iloc[-1]
        curr_c = float(sr["Close"])
        ma5 = float(sr["MA5"])
        ma10 = float(sr["MA10"])

        # 1. 自動回溯推算進場日
        recent_sdf = sdf.tail(60)
        in_range = recent_sdf[
            (recent_sdf["Low"] <= buy_p) & (recent_sdf["High"] >= buy_p)
        ]
        if not in_range.empty:
            entry_dt = in_range.index[-1]
        else:
            entry_dt = (recent_sdf["Close"] - buy_p).abs().idxmin()

        # 2. 自動換算進場當日之初始停損價 max(Low_5d, MA20)
        entry_row = sdf.loc[entry_dt]
        raw_stop = max(float(entry_row["Low_5d"]), float(entry_row["MA20"]))
        if pd.isna(raw_stop) or raw_stop >= buy_p * 0.985:
            init_stp = round(buy_p * 0.95, 2)
        else:
            init_stp = round(raw_stop, 2)

        # 3. 自動統計進場後最高收盤價與最高 R 倍數
        post_df = sdf.loc[entry_dt:]
        peak_p = float(post_df["Close"].max())
        rps = buy_p - init_stp
        max_r = (peak_p - buy_p) / rps if rps > 0 else 0.0
        be_price = round(buy_p * CONFIG["breakeven_buffer"], 2)

        # 4. 自動回溯是否已曾達 +1R 後收盤跌破 5MA
        auto_half_sold = False
        half_trigger_dt = None
        running_max_r = 0.0
        if len(post_df) > 1:
            for dt_idx, brow in post_df.iloc[:-1].iterrows():
                if (
                    dt_idx > entry_dt
                    and running_max_r >= 1.0
                    and float(brow["Close"]) < float(brow["MA5"])
                ):
                    auto_half_sold = True
                    half_trigger_dt = dt_idx.strftime("%m/%d")
                    break
                bar_r = (float(brow["Close"]) - buy_p) / rps if rps > 0 else 0.0
                running_max_r = max(running_max_r, bar_r)

        if not auto_half_sold:
            floor_price = init_stp
            if curr_c < init_stp:
                action = (
                    f"🚨 觸發初始停損（跌破 {init_stp:.2f}）："
                    f"13:15 全數賣出 {shares} 股"
                )
            elif max_r >= 1.0 and curr_c < ma10:
                action = (
                    f"🚨 達 +1R 且跌破 10MA（{ma10:.2f}）："
                    f"13:15 直接全數賣出 {shares} 股"
                )
            elif max_r >= 1.0 and curr_c < ma5 and shares >= 2:
                sell_half = shares // 2
                rem_shares = shares - sell_half
                action = (
                    f"⚡ 達 +1R 且今日跌破 5MA（{ma5:.2f}）："
                    f"13:15 賣出一半 {sell_half} 股；剩餘 {rem_shares} 股"
                    f"明日盤前掛 {be_price:.2f} 元保本智慧單"
                )
            elif max_r >= 1.0:
                action = (
                    f"🟢 已達 +{max_r:.2f}R（未破 5MA）：全倉續抱，"
                    f"盤中不掛保本單，收盤破 5MA（{ma5:.2f}）再出一半"
                )
            else:
                action = (
                    f"🛡️ 初始防守期（最高 +{max_r:.2f}R，未達 +1R）："
                    f"13:15 嚴守停損價 {init_stp:.2f} 元"
                )
        else:
            floor_price = max(init_stp, be_price)
            if curr_c < floor_price:
                action = (
                    f"🚨 觸及保本停利底線（{floor_price:.2f}）："
                    f"剩餘 {shares} 股全數出清"
                )
            elif curr_c < ma10:
                action = (
                    f"🚨 跌破 10MA（{ma10:.2f}）："
                    f"13:15 剩餘 {shares} 股全數出清"
                )
            else:
                action = (
                    f"🟢 半倉鎖利續抱（{half_trigger_dt} 已觸發破 5MA 減碼）："
                    f"盤前掛 {floor_price:.2f} 元保本單，13:15 守 10MA（{ma10:.2f}）"
                )

        exit_results.append({
            "代號": raw_code,
            "名稱": s_name,
            "推算進場日": entry_dt.strftime("%Y-%m-%d"),
            "自動初始停損": round(init_stp, 2),
            "買進後最高價": round(peak_p, 2),
            "最高獲利(R)": f"+{max_r:.2f}R" if max_r >= 0 else f"{max_r:.2f}R",
            "13:15現價": round(curr_c, 2),
            "5MA / 10MA": f"{ma5:.2f} / {ma10:.2f}",
            "當下防守底線": f"{floor_price:.2f}",
            "13:15操作指令": action,
        })

    if exit_results:
        st.dataframe(
            pd.DataFrame(exit_results),
            use_container_width=True,
            hide_index=True,
        )
