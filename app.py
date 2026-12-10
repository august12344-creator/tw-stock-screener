import os
import io
import json
import math
import base64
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
# 1. 網頁基本設定與 v5.4 策略常數（國泰證券 2.8 折精準費率）
# ==========================================================
st.set_page_config(
    page_title="台股 v5.4 波段策略篩選器",
    page_icon="📈",
    layout="wide",
)

TW_TZ = datetime.timezone(datetime.timedelta(hours=8))
INITIAL_CAPITAL = 306564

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
}

ALL_SECTORS = sorted(
    list({v[1] for v in STOCK_UNIVERSE.values()})
)
DATA_FILE = "portfolio_data.json"


# ==========================================================
# 2. K線型態精準判讀、國泰證券稅費核算與 CSV 解析模組
# ==========================================================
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


def normalize_stock_code(raw_val) -> str:
    if pd.isna(raw_val):
        return ""
    c = (
        str(raw_val)
        .strip()
        .replace(".TW", "")
        .replace(".TWO", "")
    )
    if c.endswith(".0"):
        c = c[:-2]
    if c.isdigit() and len(c) < 4:
        c = c.zfill(4)
    return c


def is_etf_code(code: str) -> bool:
    c = normalize_stock_code(code)
    return c.startswith("00")


def lookup_stock_name(code: str) -> str:
    c = normalize_stock_code(code)
    if c == "0050":
        return "元大台灣50"
    for t, (nm, _) in STOCK_UNIVERSE.items():
        if t.startswith(c + "."):
            return nm
    return "自選標的"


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


def parse_clean_num(val, is_int: bool = False):
    if pd.isna(val):
        return 0 if is_int else 0.0
    s = (
        str(val)
        .replace(",", "")
        .replace("+", "")
        .replace("%", "")
        .replace("元", "")
        .strip()
    )
    try:
        f = float(s)
        return int(round(f)) if is_int else f
    except Exception:
        return 0 if is_int else 0.0


def parse_pnl_csv(file_bytes: bytes):
    df_raw = None
    for enc in ("utf-8-sig", "utf-8", "cp950", "big5"):
        try:
            df_raw = pd.read_csv(
                io.BytesIO(file_bytes),
                dtype={"代號": str},
                encoding=enc,
            )
            break
        except Exception:
            continue

    if df_raw is None or df_raw.empty:
        return [], "無法讀取 CSV 檔案內容或檔案為空。"

    df_raw.columns = [
        str(col).strip() for col in df_raw.columns
    ]
    req_cols = {
        "平倉日期",
        "代號",
        "賣出股數",
        "買進均價",
        "賣出均價",
        "稅後淨損益",
    }
    missing = req_cols - set(df_raw.columns)
    if missing:
        miss_str = ", ".join(sorted(list(missing)))
        return (
            [],
            f"CSV 缺少必要欄位：{miss_str}。請確認上傳的是本系統匯出的損益表。",
        )

    records = []
    for _, row in df_raw.iterrows():
        code = normalize_stock_code(row.get("代號"))
        sh = parse_clean_num(
            row.get("賣出股數"), is_int=True
        )
        buy_p = parse_clean_num(
            row.get("買進均價"), is_int=False
        )
        sell_p = parse_clean_num(
            row.get("賣出均價"), is_int=False
        )
        if not code or sh <= 0 or buy_p <= 0 or sell_p <= 0:
            continue

        dt_str = str(row.get("平倉日期", "")).strip()
        if not dt_str or dt_str.lower() == "nan":
            dt_str = datetime.datetime.now(TW_TZ).strftime(
                "%Y-%m-%d"
            )

        raw_name = row.get("名稱")
        if pd.isna(raw_name) or not str(raw_name).strip():
            s_name = lookup_stock_name(code)
        else:
            s_name = str(raw_name).strip()

        if "買進總成本" in df_raw.columns and not pd.isna(
            row.get("買進總成本")
        ):
            b_cost = parse_clean_num(
                row.get("買進總成本"), is_int=True
            )
        else:
            b_cost = calc_buy_detail(buy_p, sh)[
                "total_cost"
            ]

        if "賣出淨入帳" in df_raw.columns and not pd.isna(
            row.get("賣出淨入帳")
        ):
            s_net = parse_clean_num(
                row.get("賣出淨入帳"), is_int=True
            )
        else:
            s_net = calc_sell_detail(code, sell_p, sh)[
                "net_proceeds"
            ]

        r_pnl = parse_clean_num(
            row.get("稅後淨損益"), is_int=True
        )

        if "報酬率(%)" in df_raw.columns and not pd.isna(
            row.get("報酬率(%)")
        ):
            roi_pct = parse_clean_num(
                row.get("報酬率(%)"), is_int=False
            )
        else:
            roi_pct = (
                (r_pnl / b_cost * 100)
                if b_cost > 0
                else 0.0
            )

        raw_reason = row.get("出場原因")
        if (
            pd.isna(raw_reason)
            or not str(raw_reason).strip()
        ):
            reason_str = "CSV還原紀錄"
        else:
            reason_str = str(raw_reason).strip()

        records.append({
            "平倉日期": dt_str,
            "代號": code,
            "名稱": s_name,
            "賣出股數": int(sh),
            "買進均價": round(buy_p, 2),
            "賣出均價": round(sell_p, 2),
            "買進總成本": int(b_cost),
            "賣出淨入帳": int(s_net),
            "稅後淨損益": int(r_pnl),
            "報酬率(%)": round(roi_pct, 2),
            "出場原因": reason_str,
        })

    if not records:
        return [], "CSV 內未解析出任何有效的已平倉交易列。"

    records_sorted = sorted(
        records[::-1], key=lambda x: x["平倉日期"]
    )
    return records_sorted, None


# ==========================================================
# 3. GitHub 雲端永久存檔引擎 + 本機備援初始化
# ==========================================================
def get_github_cfg():
    try:
        token = str(
            st.secrets.get("GITHUB_TOKEN", "")
        ).strip()
        repo = str(
            st.secrets.get("GITHUB_REPO", "")
        ).strip()
        branch = str(
            st.secrets.get("GITHUB_BRANCH", "main")
        ).strip()
        if token and repo:
            return {
                "token": token,
                "repo": repo,
                "branch": branch or "main",
            }
    except Exception:
        pass
    return None


def gh_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def github_load_json(cfg: dict):
    url = (
        f"https://api.github.com/repos/{cfg['repo']}"
        f"/contents/{DATA_FILE}?ref={cfg['branch']}"
    )
    try:
        resp = requests.get(
            url, headers=gh_headers(cfg["token"]), timeout=6
        )
        if resp.status_code == 200:
            res = resp.json()
            sha = res.get("sha")
            raw_b64 = res.get("content", "")
            decoded = base64.b64decode(raw_b64).decode(
                "utf-8"
            )
            return json.loads(decoded), sha, "ok"
        if resp.status_code == 404:
            return None, None, "not_found"
        return None, None, f"http_{resp.status_code}"
    except Exception as e:
        return None, None, f"err_{e}"


def github_save_json(cfg: dict, payload_obj: dict):
    url = (
        f"https://api.github.com/repos/{cfg['repo']}"
        f"/contents/{DATA_FILE}"
    )
    json_str = json.dumps(
        payload_obj, ensure_ascii=False, indent=2
    )
    b64_str = base64.b64encode(
        json_str.encode("utf-8")
    ).decode("ascii")
    ts_now = datetime.datetime.now(TW_TZ).strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    sha = st.session_state.get("gh_file_sha")
    if not sha:
        _, fetched_sha, _ = github_load_json(cfg)
        sha = fetched_sha

    for attempt in range(2):
        body = {
            "message": f"chore: sync {DATA_FILE} ({ts_now})",
            "content": b64_str,
            "branch": cfg["branch"],
        }
        if sha:
            body["sha"] = sha

        try:
            resp = requests.put(
                url,
                headers=gh_headers(cfg["token"]),
                json=body,
                timeout=8,
            )
            if resp.status_code in (200, 201):
                new_sha = (
                    resp.json()
                    .get("content", {})
                    .get("sha")
                )
                st.session_state["gh_file_sha"] = new_sha
                st.session_state["gh_sync_status"] = (
                    f"🟢 GitHub 雲端已同步（{ts_now[11:]}）"
                )
                return True
            if resp.status_code == 409 and attempt == 0:
                _, latest_sha, _ = github_load_json(cfg)
                sha = latest_sha
                continue
            st.session_state["gh_sync_status"] = (
                f"⚠️ GitHub 同步失敗（HTTP {resp.status_code}）"
            )
            return False
        except Exception:
            st.session_state["gh_sync_status"] = (
                "⚠️ GitHub 連線逾時，已暫存本機"
            )
            return False
    return False


def parse_state_dict(data: dict):
    cash_val = int(
        data.get("base_cash", INITIAL_CAPITAL)
    )
    holdings = []
    for item in data.get("holdings", []):
        code = normalize_stock_code(item.get("代號", ""))
        price = float(item.get("買進均價", 0.0))
        sh = int(item.get("目前持有股數", 0))
        if code and price > 0 and sh > 0:
            holdings.append({
                "代號": code,
                "買進均價": price,
                "目前持有股數": sh,
            })
    raw_hist = data.get("trade_history", [])
    trade_history = (
        raw_hist if isinstance(raw_hist, list) else []
    )
    return cash_val, holdings, trade_history


def load_saved_state():
    gh_cfg = get_github_cfg()
    if gh_cfg:
        gh_data, sha, status = github_load_json(gh_cfg)
        st.session_state["gh_file_sha"] = sha
        if gh_data is not None:
            st.session_state["gh_sync_status"] = (
                "🟢 GitHub 雲端永久同步已連線"
            )
            try:
                with open(
                    DATA_FILE, "w", encoding="utf-8"
                ) as f:
                    json.dump(
                        gh_data,
                        f,
                        ensure_ascii=False,
                        indent=2,
                    )
            except Exception:
                pass
            return parse_state_dict(gh_data)
        if status == "not_found":
            st.session_state["gh_sync_status"] = (
                "🟢 GitHub 已連線（待首次寫入建立存檔）"
            )
        else:
            st.session_state["gh_sync_status"] = (
                f"⚠️ GitHub 讀取異常（{status}），改用本機檔"
            )
    else:
        st.session_state["gh_sync_status"] = (
            "🟡 本機暫存模式（未設定 GitHub Secrets）"
        )

    if os.path.exists(DATA_FILE):
        try:
            with open(
                DATA_FILE, "r", encoding="utf-8"
            ) as f:
                data = json.load(f)
            return parse_state_dict(data)
        except Exception:
            pass

    return INITIAL_CAPITAL, [], []


def persist_state(
    base_cash: int, holdings: list, trade_history: list
):
    payload_obj = {
        "base_cash": int(base_cash),
        "holdings": holdings,
        "trade_history": trade_history,
    }
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(
                payload_obj,
                f,
                ensure_ascii=False,
                indent=2,
            )
    except Exception:
        pass

    gh_cfg = get_github_cfg()
    if gh_cfg:
        github_save_json(gh_cfg, payload_obj)


if "saved_base_cash" not in st.session_state:
    c0, h0, th0 = load_saved_state()
    st.session_state["saved_base_cash"] = c0
    st.session_state["saved_holdings"] = h0
    st.session_state["saved_trade_history"] = th0
if "editor_version" not in st.session_state:
    st.session_state["editor_version"] = 0
if "uploader_version" not in st.session_state:
    st.session_state["uploader_version"] = 0


# ==========================================================
# 4. 證交所／櫃買即時報價 + Yahoo 歷史日線雙引擎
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
            c = t.replace(".TW", "")
            channels.append(f"tse_{c}.tw")
        elif t.endswith(".TWO"):
            c = t.replace(".TWO", "")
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

    return live_map


def merge_live_bar(
    df: pd.DataFrame, live_info: dict
) -> pd.DataFrame:
    if df.empty or not live_info:
        return df
    df = df.copy()
    live_ts = pd.to_datetime(live_info["date"])
    last_ts = df.index[-1]

    if live_ts < last_ts:
        return df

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
    else:
        add_df = pd.DataFrame([new_row], index=[live_ts])
        df = pd.concat([df, add_df])

    return df


@st.cache_data(ttl=60)
def fetch_all_market_data():
    tw_now = datetime.datetime.now(TW_TZ)
    end_dt = (
        tw_now.date() + datetime.timedelta(days=2)
    ).strftime("%Y-%m-%d")
    start_dt = (
        tw_now.date() - datetime.timedelta(days=180)
    ).strftime("%Y-%m-%d")

    tickers = list(STOCK_UNIVERSE.keys())
    live_map = fetch_twse_realtime_quotes(tickers)

    taiex_raw = yf.download(
        "^TWII",
        start=start_dt,
        end=end_dt,
        auto_adjust=False,
        progress=False,
    )
    taiex_base = clean_df(taiex_raw)
    if "^TWII" in live_map:
        taiex_base = merge_live_bar(
            taiex_base, live_map["^TWII"]
        )
    taiex = add_indicators(taiex_base)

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
            etf_base, live_map["0050"]
        )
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
            c = t.replace(".TW", "").replace(".TWO", "")
            if c in live_map:
                cdf = merge_live_bar(cdf, live_map[c])
            if len(cdf) >= 65:
                stock_dict[t] = add_indicators(cdf)

    now_str = tw_now.strftime("%Y-%m-%d %H:%M:%S")
    live_ok = len(live_map) > 0
    tick_t = live_map.get("^TWII", {}).get("time", "")
    return taiex, etf_df, stock_dict, now_str, live_ok, tick_t


# ==========================================================
# 5. 主標題與行情載入
# ==========================================================
st.title("📈 台股雙段順勢波段策略篩選器（v5.4 定案版）")

col_b1, col_b2 = st.columns([4, 1])
with col_b1:
    st.caption(
        """已啟用【證交所即時報價＋國泰 2.8 折精準稅費核算】，
        每 60 秒自動刷新一次；13:15 尾盤決策前可點擊右側按鈕
        立即抓取最新一盤。"""
    )
with col_b2:
    if st.button(
        "⚡ 立即刷新即時報價", use_container_width=True
    ):
        st.cache_data.clear()
        st.rerun()

with st.spinner("正在連線證交所即時行情與 100 檔觀察池..."):
    (
        taiex,
        etf_df,
        stock_dict,
        fetch_time,
        live_active,
        live_tick_time,
    ) = fetch_all_market_data()

if taiex.empty:
    st.error("無法取得加權指數數據，請稍後重試。")
    st.stop()

total_buy_cost = 0
calc_net_stock_val = 0
calc_unrealized_net_pnl = 0
auto_held_sectors = []

for item in st.session_state["saved_holdings"]:
    code = item["代號"]
    buy_p = float(item["買進均價"])
    sh = int(item["目前持有股數"])
    if code and buy_p > 0 and sh > 0:
        b_det = calc_buy_detail(buy_p, sh)
        total_buy_cost += b_det["total_cost"]

        matched_t = next(
            (t for t in stock_dict if t.startswith(code + ".")),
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
        else:
            latest_px = buy_p

        s_det = calc_sell_detail(code, latest_px, sh)
        calc_net_stock_val += s_det["net_proceeds"]
        calc_unrealized_net_pnl += (
            s_det["net_proceeds"] - b_det["total_cost"]
        )

# ==========================================================
# 6. 側邊欄：國泰證券交割帳戶、風控同步與雲端備份狀態
# ==========================================================
st.sidebar.header("💼 國泰證券帳戶與風控同步")
st.sidebar.caption(
    st.session_state.get(
        "gh_sync_status", "🟡 本機暫存模式"
    )
)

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
        st.session_state["saved_trade_history"],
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

st.sidebar.markdown("---")
if get_github_cfg():
    if st.sidebar.button(
        "☁️ 立即強制同步至 GitHub",
        use_container_width=True,
    ):
        persist_state(
            st.session_state["saved_base_cash"],
            st.session_state["saved_holdings"],
            st.session_state["saved_trade_history"],
        )
        st.rerun()

full_backup_json = json.dumps(
    {
        "base_cash": int(
            st.session_state["saved_base_cash"]
        ),
        "holdings": st.session_state["saved_holdings"],
        "trade_history": st.session_state[
            "saved_trade_history"
        ],
    },
    ensure_ascii=False,
    indent=2,
).encode("utf-8")

st.sidebar.download_button(
    "📦 下載完整帳戶備份 (JSON)",
    data=full_backup_json,
    file_name="portfolio_data_backup.json",
    mime="application/json",
    use_container_width=True,
)

# ==========================================================
# 7. 主畫面：報價來源狀態、大盤燈號與雙階段篩選結果
# ==========================================================
latest_dt = taiex.index[-1].strftime("%Y-%m-%d")
idx = taiex.iloc[-1]
quote_badge = (
    f"🟢 證交所即時盤中報價（{live_tick_time}）"
    if live_active
    else "🟡 Yahoo 備援報價（非盤中或連線延遲）"
)
st.info(
    f"""資料基準日：**{latest_dt}** ｜ {quote_badge} ｜
    更新時間：{fetch_time} ｜ 成功載入：**{len(stock_dict)} / 100 檔**"""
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

# --- Stage 2 100檔候選股掃描 ---
st.subheader(
    "🎯 第二階段（Stage 2）：100 檔主流標的五道濾網掃描"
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
        "代號": ticker.replace(".TW", "").replace(".TWO", ""),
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
    st.markdown(
        "#### ✅ 完全通過五道濾網之合格候選股"
    )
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
        """今日 100 檔觀察池中，尚無同時符合五道濾網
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
    "⚖️ 第三階段（Stage 3）：既有庫存出場檢核與稅費試算",
    expanded=True,
):
    st.caption(
        """只需輸入「股票代號、買進均價、目前持有股數」，
        系統會自動計入 2.8 折手續費與證交稅（個股 0.3% / ETF 0.1%），
        並同步更新左側現金、淨值與雲端存檔。"""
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

        submitted = st.form_submit_button(
            "💾 儲存庫存並同步更新資金",
            use_container_width=True,
        )

    if submitted:
        cleaned = []
        for _, hrow in edited_holdings.iterrows():
            raw_code = normalize_stock_code(
                hrow.get("代號")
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

        st.session_state["saved_holdings"] = cleaned
        st.session_state["editor_version"] += 1
        persist_state(
            st.session_state["saved_base_cash"],
            cleaned,
            st.session_state["saved_trade_history"],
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
                "名稱": "元大台灣50",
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
                if t.startswith(raw_code + ".")
            ),
            None,
        )
        if matched_t is None:
            fb_stop = round(buy_p * 0.95, 2)
            s_det = calc_sell_detail(
                raw_code, buy_p, shares
            )
            exit_results.append({
                "代號": raw_code,
                "名稱": "非100檔觀察池",
                "買進總成本(含費)": f"{b_det['total_cost']:,}",
                "最新成交價": "-",
                "預估賣出稅費": f"{s_det['total_deduct']:,}",
                "預估淨現值": f"{s_det['net_proceeds']:,}",
                "稅後未實現損益": "-",
                "自動初始停損": fb_stop,
                "含稅損益兩平價": exact_be,
                "尾盤決策指令(13:15)": (
                    "⚠️ 不在觀察池內，請人工核對 5MA/10MA"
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
            "##### 💰 賣出平倉入帳（同步寫入已實現損益表）"
        )
        with st.form("settle_sell_form"):
            sc1, sc2, sc3, sc4, sc5 = st.columns(
                [2.2, 1.5, 1.5, 2.0, 1.8]
            )
            hold_opts = [
                f"{h['代號']} ({h['目前持有股數']}股 @ {h['買進均價']})"
                for h in st.session_state["saved_holdings"]
            ]
            sel_i = sc1.selectbox(
                "選擇賣出庫存",
                options=list(range(len(hold_opts))),
                format_func=lambda i: hold_opts[i],
            )
            tgt_h = st.session_state["saved_holdings"][sel_i]
            sell_sh_in = sc2.number_input(
                "賣出股數",
                min_value=1,
                max_value=int(tgt_h["目前持有股數"]),
                value=int(tgt_h["目前持有股數"]),
                step=1,
            )
            sell_px_in = sc3.number_input(
                "實際賣出成交價",
                min_value=0.01,
                value=float(tgt_h["買進均價"]),
                step=0.05,
                format="%.2f",
            )
            exit_reason = sc4.selectbox(
                "出場原因",
                options=[
                    "破5MA減碼鎖利",
                    "破10MA／20MA移動停利",
                    "觸及保本智慧單",
                    "初始停損出場",
                    "0050轉弱／無縫換股",
                    "手動調節出場",
                ],
            )
            st.markdown("<br>", unsafe_allow_html=True)
            settle_btn = sc5.form_submit_button(
                "確認賣出並入帳",
                use_container_width=True,
            )

        if settle_btn:
            c_sold = tgt_h["代號"]
            s_name_sold = lookup_stock_name(c_sold)
            o_buy = float(tgt_h["買進均價"])
            o_sh = int(tgt_h["目前持有股數"])

            s_info = calc_sell_detail(
                c_sold, sell_px_in, sell_sh_in
            )
            b_cost = calc_buy_detail(o_buy, sell_sh_in)[
                "total_cost"
            ]
            r_pnl = s_info["net_proceeds"] - b_cost
            roi_pct = (
                (r_pnl / b_cost * 100)
                if b_cost > 0
                else 0.0
            )
            sell_dt_str = datetime.datetime.now(
                TW_TZ
            ).strftime("%Y-%m-%d")

            new_record = {
                "平倉日期": sell_dt_str,
                "代號": c_sold,
                "名稱": s_name_sold,
                "賣出股數": int(sell_sh_in),
                "買進均價": round(o_buy, 2),
                "賣出均價": round(sell_px_in, 2),
                "買進總成本": int(b_cost),
                "賣出淨入帳": int(s_info["net_proceeds"]),
                "稅後淨損益": int(r_pnl),
                "報酬率(%)": round(roi_pct, 2),
                "出場原因": exit_reason,
            }

            upd_history = list(
                st.session_state["saved_trade_history"]
            )
            upd_history.append(new_record)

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

            st.session_state["saved_base_cash"] = new_cash
            st.session_state["saved_holdings"] = upd_list
            st.session_state["saved_trade_history"] = (
                upd_history
            )
            st.session_state["editor_version"] += 1
            persist_state(
                new_cash, upd_list, upd_history
            )
            st.rerun()

# ==========================================================
# 9. 第四區塊：已實現損益表紀錄、CSV 匯出與還原備份
# ==========================================================
st.markdown("---")
with st.expander(
    "📊 已實現損益表紀錄與實盤績效統計",
    expanded=True,
):
    hist_list = st.session_state["saved_trade_history"]
    if not hist_list:
        st.info(
            """尚無已平倉損益紀錄。完成設定 GitHub Secrets 後，
            每次平倉都會永久保留；也可於下方上傳 CSV 或 JSON 還原。"""
        )
    else:
        df_hist = pd.DataFrame(hist_list)
        total_realized = int(df_hist["稅後淨損益"].sum())
        total_trades = len(df_hist)
        win_df = df_hist[df_hist["稅後淨損益"] > 0]
        loss_df = df_hist[df_hist["稅後淨損益"] < 0]
        win_rate = (
            (len(win_df) / total_trades * 100)
            if total_trades > 0
            else 0.0
        )

        if len(win_df) > 0 and len(loss_df) > 0:
            avg_w = float(win_df["稅後淨損益"].mean())
            avg_l = abs(float(loss_df["稅後淨損益"].mean()))
            pf_str = f"{(avg_w / avg_l):.2f}"
        elif len(win_df) > 0:
            pf_str = "∞ (全勝)"
        else:
            pf_str = "0.00"

        hm1, hm2, hm3, hm4 = st.columns(4)
        hm1.metric(
            "累計稅後已實現損益",
            f"{total_realized:+,} 元",
        )
        hm2.metric("累計平倉筆數", f"{total_trades} 筆")
        hm3.metric("實盤勝率", f"{win_rate:.1f}%")
        hm4.metric("實盤盈虧比", pf_str)

        df_display = df_hist.iloc[::-1].copy()
        df_display["稅後淨損益"] = df_display[
            "稅後淨損益"
        ].apply(lambda x: f"{int(x):+,}")
        df_display["報酬率(%)"] = df_display[
            "報酬率(%)"
        ].apply(lambda x: f"{float(x):+.2f}%")
        df_display["買進總成本"] = df_display[
            "買進總成本"
        ].apply(lambda x: f"{int(x):,}")
        df_display["賣出淨入帳"] = df_display[
            "賣出淨入帳"
        ].apply(lambda x: f"{int(x):,}")

        st.dataframe(
            df_display,
            use_container_width=True,
            hide_index=True,
        )

        col_dl, col_del = st.columns([1.5, 3.5])
        with col_dl:
            csv_bytes = df_hist.iloc[::-1].to_csv(
                index=False
            ).encode("utf-8-sig")
            st.download_button(
                "📥 下載損益表 CSV",
                data=csv_bytes,
                file_name="tw_swing_pnl_records.csv",
                mime="text/csv",
                use_container_width=True,
            )

        with col_del:
            with st.form("delete_pnl_form"):
                dc1, dc2, dc3 = st.columns([2.5, 1.5, 1.2])
                rev_indices = list(
                    range(len(hist_list) - 1, -1, -1)
                )
                del_idx = dc1.selectbox(
                    "刪除誤記平倉紀錄",
                    options=rev_indices,
                    format_func=lambda i: (
                        f"{hist_list[i]['平倉日期']} | "
                        f"{hist_list[i]['代號']} "
                        f"{hist_list[i]['名稱']} | "
                        f"{int(hist_list[i]['稅後淨損益']):+,}元"
                    ),
                )
                revert_cash = dc2.checkbox(
                    "同步回沖資金", value=True
                )
                st.markdown(
                    "<br>", unsafe_allow_html=True
                )
                del_btn = dc3.form_submit_button(
                    "刪除紀錄", use_container_width=True
                )

            if del_btn:
                target_rec = hist_list[del_idx]
                adj_cash = int(
                    st.session_state["saved_base_cash"]
                )
                if revert_cash:
                    adj_cash -= int(
                        target_rec["稅後淨損益"]
                    )
                new_hist = [
                    r
                    for idx_r, r in enumerate(hist_list)
                    if idx_r != del_idx
                ]
                st.session_state["saved_base_cash"] = (
                    adj_cash
                )
                st.session_state["saved_trade_history"] = (
                    new_hist
                )
                persist_state(
                    adj_cash,
                    st.session_state["saved_holdings"],
                    new_hist,
                )
                st.rerun()

    st.markdown("---")
    st.markdown(
        "##### 📤 上傳備份還原紀錄（支援損益表 CSV 或完整帳戶 JSON）"
    )
    uploaded_file = st.file_uploader(
        "選擇 tw_swing_pnl_records.csv 或 portfolio_data_backup.json",
        type=["csv", "json"],
        key=f"pnl_up_{st.session_state['uploader_version']}",
    )

    if uploaded_file is not None:
        fname = uploaded_file.name.lower()
        if fname.endswith(".json"):
            try:
                j_obj = json.loads(
                    uploaded_file.getvalue().decode("utf-8")
                )
                j_cash, j_hold, j_hist = parse_state_dict(
                    j_obj
                )
                st.success(
                    f"""已解析完整備份檔：資金 **{j_cash:,} 元**、
                    庫存 **{len(j_hold)} 檔**、平倉紀錄 **{len(j_hist)} 筆**"""
                )
                if st.button(
                    "確認還原完整帳戶（含資金＋庫存＋損益）",
                    type="primary",
                ):
                    st.session_state["saved_base_cash"] = (
                        j_cash
                    )
                    st.session_state["saved_holdings"] = (
                        j_hold
                    )
                    st.session_state[
                        "saved_trade_history"
                    ] = j_hist
                    st.session_state["editor_version"] += 1
                    st.session_state[
                        "uploader_version"
                    ] += 1
                    persist_state(
                        j_cash, j_hold, j_hist
                    )
                    st.rerun()
            except Exception as e:
                st.error(f"JSON 備份檔解析失敗：{e}")
        else:
            parsed_recs, parse_err = parse_pnl_csv(
                uploaded_file.getvalue()
            )
            if parse_err:
                st.error(parse_err)
            else:
                parsed_sum = sum(
                    int(r["稅後淨損益"])
                    for r in parsed_recs
                )
                st.success(
                    f"""已成功解析 **{len(parsed_recs)} 筆** 平倉紀錄，
                    檔案內累計稅後淨損益：**{parsed_sum:+,} 元**"""
                )
                st.dataframe(
                    pd.DataFrame(parsed_recs[::-1]).head(5),
                    use_container_width=True,
                    hide_index=True,
                )

                rc1, rc2, rc3 = st.columns([2.2, 2.3, 1.5])
                restore_mode = rc1.selectbox(
                    "還原模式",
                    options=[
                        "覆蓋現有紀錄",
                        "合併附加至現有紀錄",
                    ],
                )
                sync_cash_opt = rc2.checkbox(
                    f"同步重算總資金（{INITIAL_CAPITAL:,}＋累計損益）",
                    value=(len(hist_list) == 0),
                )
                st.markdown("<br>", unsafe_allow_html=True)
                if rc3.button(
                    "確認還原紀錄",
                    type="primary",
                    use_container_width=True,
                ):
                    if restore_mode.startswith("覆蓋"):
                        final_hist = parsed_recs
                    else:
                        final_hist = (
                            list(hist_list) + parsed_recs
                        )

                    final_cash = int(
                        st.session_state["saved_base_cash"]
                    )
                    if sync_cash_opt:
                        tot_pnl = sum(
                            int(r["稅後淨損益"])
                            for r in final_hist
                        )
                        final_cash = (
                            INITIAL_CAPITAL + tot_pnl
                        )

                    st.session_state["saved_base_cash"] = (
                        final_cash
                    )
                    st.session_state[
                        "saved_trade_history"
                    ] = final_hist
                    st.session_state[
                        "uploader_version"
                    ] += 1
                    persist_state(
                        final_cash,
                        st.session_state["saved_holdings"],
                        final_hist,
                    )
                    st.rerun()
