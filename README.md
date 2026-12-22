import datetime
import html as _html
import math
import os

import pandas as pd
import streamlit as st

from tw_swing.alerting import DEFAULT_ALERT_MANAGER, AlertCategory, AlertLevel, make_webhook_sink
from tw_swing.backtest import BacktestConfig, precompute_backtest_data, run_backtest, run_walk_forward_validation
from tw_swing.cache import clear_backtest_cache, clear_disk_hist_cache
from tw_swing.config import (
    ALL_SECTORS,
    APP_VERSION,
    CODE_TO_TICKER,
    CONFIG,
    DATA_FILE,
    DEFAULT_BASE_CASH,
    INSTRUMENT_TXF_REGULAR,
    STOCK_UNIVERSE,
    TOTAL_OTC,
    TOTAL_UNIVERSE,
    TW_TZ,
)
from tw_swing.ledger import (
    apply_trade_delete_to_holdings,
    consume_holding_lots_fifo,
    ensure_holding_lots_all,
    gen_trade_id,
    get_holding_cost_summary,
    make_buy_lot,
    normalize_holding_record,
    normalize_trade_record,
    recalc_holding_summary,
    reconcile_portfolio_ledger,
)
from tw_swing.market_data import (
    fetch_backtest_history_raw,
    fetch_historical_base_data_raw,
    fetch_taifex_txf_front_month_raw,
    fetch_tpex_eod_quotes,
    fetch_tpex_index_eod_official,
    fetch_twse_mi_index_fallback,
    fetch_twse_realtime_quotes_parallel,
    fetch_twse_taiex_eod_official,
    get_tw_market_clock,
    is_newer_or_better_quote,
    merge_txf_bar,
)
from tw_swing.persistence import (
    LOCAL_PERSIST_LOCK,
    PersistConflictError,
    atomic_write_local,
    backup_data_file,
    gh_read_file,
    gh_write_file,
    parse_gh_config,
    raw_content_hash,
    read_json_file,
    state_signature,
)
from tw_swing.pricing import (
    calc_exact_breakeven,
    calc_sell_detail,
    norm_date_str,
    resolve_stock_name,
    round_tw_tick,
    strip_suffix,
)
from tw_swing.strategy import (
    add_indicators,
    assess_holding_quote_freshness,
    compute_initial_stop_for_holding,
    compute_synthetic_otc_benchmark,
    detect_taiex_rebound_0050,
    format_ma_checklist,
    merge_live_bar,
    precompute_universe_snapshot_vectors,
    scan_stage2_vectorized,
    validate_buy_order_rules,
)
from tw_swing.telemetry import DEFAULT_TRACKER
from tw_swing.ui_styles import get_pro_css

st.set_page_config(
    page_title=f"台股量化波段交易終端 {APP_VERSION}",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _render_stage_header(title: str, tag: str = "") -> None:
    tag_html = f'<span class="stage-header-tag">{tag}</span>' if tag else ""
    st.markdown(
        f'<div class="stage-header"><div class="stage-header-title">{title}</div>{tag_html}</div>',
        unsafe_allow_html=True,
    )


def _flash(level: str, message: str) -> None:
    st.session_state["_flash_msg"] = (level, message)


def _consume_flash() -> None:
    item = st.session_state.pop("_flash_msg", None)
    if not item:
        return
    level, msg = item
    if level == "success":
        st.success(msg)
    elif level == "warning":
        st.warning(msg)
    elif level == "error":
        st.error(msg)
    else:
        st.info(msg)


def _init_alert_webhook() -> None:
    if st.session_state.get("_webhook_ready"):
        return
    webhook_url = os.environ.get("ALERT_WEBHOOK_URL", "").strip()
    if not webhook_url:
        try:
            webhook_url = str(st.secrets.get("ALERT_WEBHOOK_URL", "") or "").strip()
        except Exception:
            webhook_url = ""
    if webhook_url.startswith("https://"):
        DEFAULT_ALERT_MANAGER.add_sink(make_webhook_sink(webhook_url))
    st.session_state["_webhook_ready"] = True


def _gh_cfg():
    try:
        return parse_gh_config(st.secrets)
    except Exception:
        return None


def load_saved_state() -> tuple[int, list, list]:
    st.session_state["_data_conflict"] = False
    st.session_state["_data_conflict_msg"] = ""
    gh_cfg = _gh_cfg()
    if gh_cfg:
        try:
            res, sha = gh_read_file(gh_cfg)
        except Exception as exc:
            st.session_state["_data_load_ok"] = False
            st.session_state["_data_load_err"] = f"{type(exc).__name__}: {exc}"
            DEFAULT_ALERT_MANAGER.emit(
                AlertCategory.PERSISTENCE,
                AlertLevel.CRITICAL,
                "GitHub 雲端存檔讀取失敗",
                str(exc),
                dedupe_key="gh_load_fail",
            )
            return DEFAULT_BASE_CASH, [], []
        if res is not None:
            cash, holdings, hist, updated_at, raw_hash = res
            st.session_state["_gh_file_sha"] = sha
            st.session_state["_gh_remote_exists"] = True
            st.session_state["_last_saved_sig"] = state_signature(cash, holdings, hist)
            st.session_state["_loaded_updated_at"] = updated_at
            st.session_state["_disk_state_hash"] = raw_hash
            st.session_state["_data_load_ok"] = True
            st.session_state["_data_load_err"] = ""
            return cash, holdings, hist
        st.session_state["_gh_file_sha"] = ""
        st.session_state["_gh_remote_exists"] = False

    if not os.path.exists(DATA_FILE):
        st.session_state["_data_load_ok"] = True
        st.session_state["_data_load_err"] = ""
        st.session_state["_last_saved_sig"] = ""
        st.session_state["_local_file_existed"] = False
        st.session_state["_disk_state_hash"] = ""
        st.session_state["_loaded_updated_at"] = ""
        return DEFAULT_BASE_CASH, [], []

    try:
        cash, holdings, hist, updated_at, raw_hash = read_json_file(DATA_FILE)
        st.session_state["_local_file_existed"] = True
        st.session_state["_disk_state_hash"] = raw_hash
        st.session_state["_last_saved_sig"] = "" if gh_cfg else state_signature(cash, holdings, hist)
        st.session_state["_loaded_updated_at"] = updated_at
        st.session_state["_data_load_ok"] = True
        st.session_state["_data_load_err"] = ""
        return cash, holdings, hist
    except Exception as exc:
        st.session_state["_data_load_ok"] = False
        st.session_state["_data_load_err"] = f"{type(exc).__name__}: {exc}"
        DEFAULT_ALERT_MANAGER.emit(
            AlertCategory.PERSISTENCE,
            AlertLevel.CRITICAL,
            "本地存檔讀取失敗",
            str(exc),
            dedupe_key="local_load_fail",
        )
        return DEFAULT_BASE_CASH, [], []


def persist_state(base_cash: int, holdings: list, trade_history: list, allow_clear: bool = False) -> bool:
    if not st.session_state.get("_data_load_ok", True):
        st.error("⛔ 先前存檔讀取失敗，已鎖定寫入。")
        return False
    if st.session_state.get("_data_conflict", False):
        st.error("⛔ 存檔處於衝突鎖定狀態，請先重新載入最新存檔。")
        return False

    clean_holdings = ensure_holding_lots_all(holdings, trade_history)
    clean_history = [normalize_trade_record(tr) for tr in trade_history]
    recon = reconcile_portfolio_ledger(base_cash, clean_holdings, clean_history)
    DEFAULT_ALERT_MANAGER.check_ledger_integrity(recon)
    if not recon["ok"]:
        st.error(f"⛔ 帳本對帳核驗未通過，已阻止存檔：{'; '.join(recon['issues'][:5])}")
        return False

    updated_at_str = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S")
    payload = {
        "base_cash": int(base_cash),
        "holdings": clean_holdings,
        "trade_history": clean_history,
        "updated_at": updated_at_str,
    }
    sig = state_signature(base_cash, clean_holdings, clean_history)
    new_hash = raw_content_hash(payload)
    gh_cfg = _gh_cfg()

    if gh_cfg:
        try:
            new_sha = gh_write_file(
                gh_cfg,
                payload,
                expected_sha=st.session_state.get("_gh_file_sha", "") if st.session_state.get("_gh_remote_exists") else "",
                remote_existed=bool(st.session_state.get("_gh_remote_exists", False)),
            )
        except PersistConflictError as c_exc:
            st.session_state["_data_conflict"] = True
            st.session_state["_data_conflict_msg"] = str(c_exc)
            DEFAULT_ALERT_MANAGER.emit(AlertCategory.PERSISTENCE, AlertLevel.CRITICAL, "雲端存檔衝突", str(c_exc))
            st.error(f"⛔ {c_exc}")
            return False
        except Exception as exc:
            st.error(f"⛔ GitHub 寫入失敗：{exc}")
            return False
        st.session_state["_gh_file_sha"] = new_sha
        st.session_state["_gh_remote_exists"] = True
        st.session_state["_last_saved_sig"] = sig
        st.session_state["_disk_state_hash"] = new_hash
        st.session_state["_loaded_updated_at"] = updated_at_str
        with LOCAL_PERSIST_LOCK:
            backup_data_file()
            atomic_write_local(payload)
        return True

    with LOCAL_PERSIST_LOCK:
        if os.path.exists(DATA_FILE) and st.session_state.get("_local_file_existed"):
            _, _, _, _, disk_hash = read_json_file(DATA_FILE)
            if disk_hash != st.session_state.get("_disk_state_hash", ""):
                msg = "本地 portfolio_data.json 已被外部修改，已拒絕覆寫！"
                st.session_state["_data_conflict"] = True
                st.session_state["_data_conflict_msg"] = msg
                st.error(f"⛔ {msg}")
                return False
        backup_data_file()
        atomic_write_local(payload)
        st.session_state["_local_file_existed"] = True
        st.session_state["_disk_state_hash"] = new_hash
        st.session_state["_last_saved_sig"] = sig
        st.session_state["_loaded_updated_at"] = updated_at_str
        return True


@st.cache_data(ttl=14400, show_spinner=False)
def _load_hist_cached():
    pkg = fetch_historical_base_data_raw(tracker=DEFAULT_TRACKER, use_disk_cache=True)
    pkg["universe_vectors"] = precompute_universe_snapshot_vectors(pkg["stock_hist_dict"])
    return pkg


@st.cache_data(ttl=5, show_spinner=False)
def _load_fast_cached(held_codes: tuple):
    tw_now, is_pre_open, is_off_hours = get_tw_market_clock()
    fast_map = {} if is_off_hours else fetch_twse_realtime_quotes_parallel(
        only_codes=tuple(dict.fromkeys(["^TWII", "^TWOII", "0050"] + list(held_codes))),
        tracker=DEFAULT_TRACKER,
    )
    txf_quote = fetch_taifex_txf_front_month_raw(tracker=DEFAULT_TRACKER)
    return fast_map, txf_quote, tw_now.strftime("%Y-%m-%d %H:%M:%S"), is_pre_open, is_off_hours


@st.cache_data(ttl=60, show_spinner=False)
def _load_slow_cached(extra_codes: tuple):
    tw_now, is_pre_open, is_off_hours = get_tw_market_clock()
    live_map = {} if is_off_hours else fetch_twse_realtime_quotes_parallel(
        extra_codes_tuple=extra_codes,
        tracker=DEFAULT_TRACKER,
    )
    if is_off_hours or len(live_map) < int(TOTAL_UNIVERSE * 0.5):
        eod_map = {}
        eod_map.update(fetch_twse_mi_index_fallback(tracker=DEFAULT_TRACKER))
        eod_map.update(fetch_tpex_eod_quotes(tracker=DEFAULT_TRACKER))
        for k, v in eod_map.items():
            if k not in live_map:
                live_map[k] = v
        tw_idx = fetch_twse_taiex_eod_official(tracker=DEFAULT_TRACKER)
        if tw_idx:
            live_map["^TWII"] = tw_idx
        otc_idx = fetch_tpex_index_eod_official(tracker=DEFAULT_TRACKER)
        if otc_idx:
            live_map["^TWOII"] = otc_idx
    return live_map, tw_now.strftime("%Y-%m-%d %H:%M:%S"), is_pre_open, is_off_hours


def _render_market_grid_row(primary_card, status_card, ma_cards, is_sub_row: bool = False) -> None:
    marker_cls = "mkt-grid-marker mkt-grid-sub" if is_sub_row else "mkt-grid-marker"
    st.markdown(f'<span class="{marker_cls}"></span>', unsafe_allow_html=True)
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric(primary_card[0], primary_card[1], primary_card[2])
    c2.metric(status_card[0], status_card[1], status_card[2])
    c3.metric("5MA (週線)", ma_cards[0])
    c4.metric("10MA (雙週線)", ma_cards[1])
    c5.metric("20MA (月線)", ma_cards[2])
    c6.metric("60MA (季線)", ma_cards[3])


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
) -> tuple[dict, dict]:
    h = normalize_holding_record(item)
    code = strip_suffix(h["代號"])
    nm = str(h.get("名稱", "")).strip() or resolve_stock_name(code, live_map)
    strat_tag = str(h.get("策略標籤", "趨勢") or "趨勢").strip()
    shares = int(h["目前持有股數"])
    cost_sum = get_holding_cost_summary(h)
    buy_avg = float(h["買進均價"])
    init_stp = float(h.get("初始停損價", 0.0) or 0.0)
    entry_dt_s = norm_date_str(h.get("進場日期"))
    track_start_s = norm_date_str(h.get("高點追蹤起算日") or entry_dt_s)

    ticker = CODE_TO_TICKER.get(code)
    bar_df = None
    if code == "0050" and etf_df is not None and not etf_df.empty:
        bar_df = etf_df
    elif ticker and ticker in held_stock_dfs and not held_stock_dfs[ticker].empty:
        bar_df = held_stock_dfs[ticker]
    elif ticker and ticker in stock_hist_dict and not stock_hist_dict[ticker].empty:
        raw_df = stock_hist_dict[ticker]
        bar_df = add_indicators(merge_live_bar(raw_df, live_map[code], prev_trade_date)[0]) if code in live_map else add_indicators(raw_df)

    fresh = assess_holding_quote_freshness(
        code=code,
        live_map=live_map,
        bar_df=bar_df,
        latest_dt_str=latest_dt_str,
        is_off_hours=is_off_hours,
        is_pre_open=is_pre_open,
    )

    if code in live_map and float(live_map[code].get("Close", 0) or 0) > 0:
        cur_px = float(live_map[code]["Close"])
    elif bar_df is not None and not bar_df.empty:
        cur_px = float(bar_df.iloc[-1]["Close"])
    else:
        cur_px = buy_avg

    ma20 = float(bar_df.iloc[-1].get("MA20", 0.0) or 0.0) if (bar_df is not None and not bar_df.empty and "MA20" in bar_df.columns) else 0.0
    if init_stp <= 0:
        _, init_stp = compute_initial_stop_for_holding(
            code=code,
            buy_price=buy_avg,
            entry_date_str=entry_dt_s,
            held_stock_dfs=held_stock_dfs,
            etf_df=etf_df,
            stock_hist_dict=stock_hist_dict,
            live_map=live_map,
            prev_trade_date=prev_trade_date,
            strategy_tag=strat_tag,
        )

    peak_px = max(buy_avg, cur_px)
    if bar_df is not None and not bar_df.empty:
        try:
            sub_peak = bar_df.loc[pd.to_datetime(track_start_s):] if track_start_s else bar_df
            if not sub_peak.empty:
                peak_px = max(peak_px, float(sub_peak["High"].max()), float(sub_peak["Close"].max()))
        except Exception:
            pass

    rps = float(h.get("初始風險距", 0.0) or 0.0)
    if rps <= 0 and init_stp > 0 and buy_avg > init_stp:
        rps = buy_avg - init_stp
    max_r = ((peak_px - buy_avg) / rps) if rps > 0 else 0.0

    be_exact = calc_exact_breakeven(code, buy_avg, shares, cost_sum["total_cost"])
    be_px = max(be_exact, round_tw_tick(buy_avg * CONFIG["breakeven_buffer"], mode="ceil"))

    if strat_tag == "搶反彈0050":
        if max_r >= 1.0 and rps > 0:
            eff_def = max(init_stp, be_px)
            stage_lbl = "階段二：+1R含稅保本"
        else:
            eff_def = init_stp
            stage_lbl = "階段一：守15日低點"
    else:
        if max_r >= 2.0 and rps > 0:
            eff_def = max(
                init_stp,
                be_px,
                round_tw_tick(buy_avg + rps, "floor"),
                round_tw_tick(ma20, "floor") if ma20 > 0 else 0.0,
            )
            stage_lbl = "階段三：+2R沿20MA鎖利"
        elif max_r >= 1.0 and rps > 0:
            eff_def = max(init_stp, be_px)
            stage_lbl = "階段二：+1R全倉保本"
        else:
            eff_def = init_stp
            stage_lbl = "階段一：守初始停損"

    s_det = calc_sell_detail(code, cur_px, shares)
    unrealized_pnl = int(s_det["net_proceeds"]) - int(cost_sum["total_cost"])
    roi_pct = (unrealized_pnl / cost_sum["total_cost"] * 100.0) if cost_sum["total_cost"] > 0 else 0.0

    if not fresh["is_fresh"]:
        action_txt = f"⏸️ {fresh['badge']}｜暫停確定指令（{fresh['reason']}）"
    elif cur_px < eff_def:
        action_txt = f"🚨 跌破有效防守價 {eff_def:.2f} ➔ 尾盤(13:15)全倉紀律出場"
    elif max_r >= 2.0 and strat_tag != "搶反彈0050":
        action_txt = f"🟢 續抱鎖利｜智慧單上移至 {eff_def:.2f}"
    elif max_r >= 1.0:
        action_txt = f"🟡 {stage_lbl}｜智慧單鎖定 {eff_def:.2f}"
    else:
        action_txt = f"🟢 續抱觀察｜嚴守停損 {eff_def:.2f}"

    row = {
        "代號": code,
        "名稱": nm,
        "策略標籤": strat_tag,
        "進場日期": entry_dt_s,
        "持有股數": shares,
        "買進均價": round(buy_avg, 2),
        "最新成交價": round(cur_px, 2),
        "稅後損益": unrealized_pnl,
        "報酬率(%)": round(roi_pct, 2),
        "最高R倍數": round(max_r, 2),
        "鎖定初始停損": round(init_stp, 2),
        "含稅損益兩平價": round(be_px, 2),
        "目前有效防守價": round(eff_def, 2),
        "報價狀態": fresh["badge"],
        "尾盤決策指令(13:15)": action_txt,
    }
    return row, fresh


def main() -> None:
    st.markdown(get_pro_css(), unsafe_allow_html=True)
    _init_alert_webhook()

    if "saved_base_cash" not in st.session_state:
        c, h, hist = load_saved_state()
        st.session_state["saved_base_cash"] = c
        st.session_state["saved_holdings"] = h
        st.session_state["trade_history"] = hist

    # ================= 側邊欄控制中心 =================
    st.sidebar.markdown(f"### ⚡ 量化終端 {APP_VERSION}")
    st.sidebar.caption("HTTPS 憑證驗證：已啟用 (certifi)｜磁碟快取：Parquet + SHA-256")
    ui_refresh_sec = st.sidebar.selectbox("核心報價刷新週期 (秒)", options=[5, 10], index=1)
    slow_track_ttl = st.sidebar.selectbox("全池掃描快取 TTL (秒)", options=[30, 60, 120], index=1)
    auto_refresh_on = st.sidebar.toggle("啟用盤中自動刷新提醒", value=False)
    enable_rebound_0050 = st.sidebar.toggle("啟用 0050 破底翻搶反彈觀察", value=False)

    if st.sidebar.button("🗄️ 清除快取並重載歷史基期", use_container_width=True):
        clear_disk_hist_cache()
        _load_hist_cached.clear()
        _load_fast_cached.clear()
        _load_slow_cached.clear()
        st.rerun()

    st.sidebar.markdown("---")
    st.sidebar.markdown("### 🏦 國泰證券交割與風控中心")
    new_base_cash = st.sidebar.number_input(
        "固定原始本金（元）",
        min_value=0,
        step=10000,
        value=int(st.session_state["saved_base_cash"]),
    )
    if st.sidebar.button("💾 更新本金並寫入存檔", use_container_width=True):
        if persist_state(int(new_base_cash), st.session_state["saved_holdings"], st.session_state["trade_history"]):
            st.session_state["saved_base_cash"] = int(new_base_cash)
            _flash("success", f"已更新固定原始本金為 {int(new_base_cash):,} 元。")
            st.rerun()

    _store_mode = "GitHub 雲端 + 本地雙備援" if _gh_cfg() else "本地原子存檔 (JSON)"
    _ver_tag = st.session_state.get("_loaded_updated_at") or "尚未存檔"
    st.sidebar.caption(f"💾 存檔模式：{_store_mode}｜版本：`{_ver_tag}`")
    if st.sidebar.button("🔄 重新載入最新存檔（解除衝突）", use_container_width=True):
        c, h, hist = load_saved_state()
        st.session_state["saved_base_cash"] = c
        st.session_state["saved_holdings"] = h
        st.session_state["trade_history"] = hist
        st.rerun()

    sidebar_metrics_box = st.sidebar.container()
    manual_held_sectors = st.sidebar.multiselect(
        "手動額外鎖定族群（避免同族群重複開倉）",
        options=sorted(ALL_SECTORS),
        default=[],
    )
    sidebar_sector_lock_box = st.sidebar.empty()

    # ================= 載入歷史基期與即時行情 =================
    hist_pkg = _load_hist_cached()
    taiex_hist = hist_pkg["taiex_base"]
    otc_hist = hist_pkg["otc_base"]
    txf_hist = hist_pkg["txf_base"]
    etf_hist = hist_pkg["etf_base"]
    stock_hist_dict = hist_pkg["stock_hist_dict"]
    vec = hist_pkg["universe_vectors"]
    provenance = hist_pkg.get("provenance") or {}

    if taiex_hist.empty:
        st.error("無法取得加權指數歷史數據，請檢查網路或 SSL 憑證狀態。")
        st.stop()

    held_codes = tuple(sorted({strip_suffix(h["代號"]) for h in st.session_state["saved_holdings"] if h.get("代號")}))
    slow_map, slow_ts, slow_pre, slow_off = _load_slow_cached(held_codes)
    fast_map, txf_quote, fast_ts, fast_pre, fast_off = _load_fast_cached(held_codes)
    is_off_hours = slow_off and fast_off
    is_pre_open = slow_pre or fast_pre

    live_map = dict(slow_map)
    for k, v in fast_map.items():
        if is_newer_or_better_quote(live_map.get(k), v, is_off_hours=is_off_hours):
            live_map[k] = v

    taiex_base = merge_live_bar(taiex_hist, live_map["^TWII"], is_index=True)[0] if "^TWII" in live_map else taiex_hist.copy()
    taiex = add_indicators(taiex_base)
    latest_dt_ts = taiex.index[-1]
    latest_dt = latest_dt_ts.strftime("%Y-%m-%d")
    prev_td = taiex.index[-2] if len(taiex) >= 2 else None

    otc_base = merge_live_bar(otc_hist, live_map["^TWOII"], prev_td, is_index=True)[0] if ("^TWOII" in live_map and not otc_hist.empty) else otc_hist.copy()
    otc_df = add_indicators(otc_base)

    etf_base_merged = merge_live_bar(etf_hist, live_map["0050"], prev_td)[0] if ("0050" in live_map and not etf_hist.empty) else etf_hist.copy()
    etf_df = add_indicators(etf_base_merged) if not etf_base_merged.empty else pd.DataFrame()

    # 嚴格分離臺指期：絕不混用加權現貨或夜盤至日盤均線
    txf_hist_inst = str(provenance.get("txf_instrument", INSTRUMENT_TXF_REGULAR))
    txf_merged_df, txf_merge_status = merge_txf_bar(txf_hist, txf_quote, hist_instrument=txf_hist_inst)
    txf_df = add_indicators(txf_merged_df) if not txf_merged_df.empty else pd.DataFrame()
    if txf_merge_status.get("reason", "").startswith("instrument_mismatch"):
        DEFAULT_ALERT_MANAGER.emit(
            AlertCategory.PRODUCT_MISMATCH,
            AlertLevel.INFO,
            "臺指期盤別已自動隔離",
            f"即時盤別 ({txf_merge_status['quote_instrument']}) 與歷史基期 ({txf_hist_inst}) 不同，已禁止混入日盤均線。",
            dedupe_key=f"txf_sep:{txf_merge_status['quote_instrument']}",
        )

    held_stock_dfs: dict[str, pd.DataFrame] = {}
    for h_item in st.session_state["saved_holdings"]:
        hc = strip_suffix(h_item.get("代號", ""))
        tk = CODE_TO_TICKER.get(hc)
        if tk and tk in stock_hist_dict and not stock_hist_dict[tk].empty:
            raw_sdf = stock_hist_dict[tk]
            merged_sdf = merge_live_bar(raw_sdf, live_map[hc], prev_td)[0] if hc in live_map else raw_sdf
            held_stock_dfs[tk] = add_indicators(merged_sdf)

    # ================= 頂部橫幅與篩選列 =================
    _badge_cls = "badge-eod" if is_off_hours else "badge-live"
    _badge_txt = "盤後收盤" if is_off_hours else ("盤前試撮" if is_pre_open else "盤中即時")
    st.markdown(
        f"""
        <div class="terminal-banner">
            <div class="terminal-title">
                <span class="badge-pill {_badge_cls}">{_badge_txt}</span>
                📈 台股順勢波段量化終端 <span style="font-size:0.95rem; color:#38bdf8;">{APP_VERSION}</span>
            </div>
            <div class="terminal-sub">
                基準交易日：<b>{latest_dt}</b> ｜ 載入：<b>{len(stock_hist_dict)}/{TOTAL_UNIVERSE} 檔</b> ｜
                快軌：<b>{fast_ts}</b> ｜ 慢軌：<b>{slow_ts}</b> ｜
                TXF來源：<b>{provenance.get('txf_source', '-')}</b>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    _consume_flash()

    if auto_refresh_on and not is_off_hours:
        st.caption(f"⏱️ 盤中刷新週期設定：{ui_refresh_sec}s（核心）/ {slow_track_ttl}s（全池）")

    # ================= 大盤指標與三列儀表板 =================
    idx = taiex.iloc[-1]
    bull_switch = bool(
        idx["Close"] > idx["MA5"]
        and idx["Close"] > idx["MA10"]
        and idx["Close"] > idx["MA20"]
        and idx["MA5"] > idx["MA10"]
    )
    otc_bench = compute_synthetic_otc_benchmark(stock_hist_dict, live_map, prev_td, vec=vec)
    otc_bull = bool(
        otc_df.iloc[-1]["Close"] > otc_df.iloc[-1]["MA5"]
        and otc_df.iloc[-1]["Close"] > otc_df.iloc[-1]["MA10"]
        and otc_df.iloc[-1]["Close"] > otc_df.iloc[-1]["MA20"]
        and otc_df.iloc[-1]["MA5"] > otc_df.iloc[-1]["MA10"]
    ) if len(otc_df) >= 20 else bool(otc_bench["bull"])
    tw_only_defense = bool(bull_switch and (not otc_bull))

    # 第 1 列：加權指數主卡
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
    taiex_bias20 = ((float(idx["Close"]) - float(idx["MA20"])) / float(idx["MA20"]) * 100.0) if float(idx["MA20"]) > 0 else 0.0

    _render_market_grid_row(
        primary_card=("加權指數 (TAIEX)", f"{idx['Close']:,.2f}", f"{idx_chg:+.2f} ({idx_chg_pct:+.2f}%)"),
        status_card=("大盤多空位階", "🟢 多頭綠燈" if bull_switch else "🔴 偏空紅燈", f"距月線 {taiex_bias20:+.2f}%"),
        ma_cards=(f"{idx['MA5']:,.2f}", f"{idx['MA10']:,.2f}", f"{idx['MA20']:,.2f}", f"{idx['MA60']:,.2f}"),
        is_sub_row=False,
    )

    _otc_sum_px = f"櫃買 {float(otc_df.iloc[-1]['Close']):,.2f}" if not otc_df.empty else f"櫃買基準 {otc_bench['close']:,.2f}"
    _otc_sum_light = "🟢" if otc_bull else "🔴"
    if txf_quote and float(txf_quote.get("price", 0) or 0) > 0:
        _txf_sum_px = f"{txf_quote.get('name', '臺指期')}({txf_quote.get('session', '')}) {float(txf_quote['price']):,.0f}"
    elif not txf_df.empty:
        _txf_sum_px = f"臺指期 {float(txf_df.iloc[-1]['Close']):,.0f}"
    else:
        _txf_sum_px = "臺指期 暫無報價"

    with st.expander(f"📊 櫃買與臺指期明細（{_otc_sum_light} {_otc_sum_px} ｜ {_txf_sum_px}）", expanded=False):
        # 第 2 列：櫃買指數 (TPEx)
        if not otc_df.empty:
            otc_idx = otc_df.iloc[-1]
            twoii_live = live_map.get("^TWOII", {})
            otc_latest_dt = otc_df.index[-1].strftime("%Y-%m-%d")
            otc_prev = (
                float(twoii_live["Prev_Close"])
                if (
                    twoii_live.get("has_ref")
                    and float(twoii_live.get("Prev_Close", 0)) > 0
                    and str(twoii_live.get("date", "")).strip() == otc_latest_dt
                )
                else float(otc_idx["Prev_Close"])
            )
            otc_chg_v = float(otc_idx["Close"]) - otc_prev
            otc_chg_p = (otc_chg_v / otc_prev * 100.0) if otc_prev > 0 else 0.0
            otc_bias20 = ((float(otc_idx["Close"]) - float(otc_idx["MA20"])) / float(otc_idx["MA20"]) * 100.0) if float(otc_idx["MA20"]) > 0 else 0.0
            _render_market_grid_row(
                primary_card=("櫃買指數 (TPEx)", f"{otc_idx['Close']:,.2f}", f"{otc_chg_v:+.2f} ({otc_chg_p:+.2f}%)"),
                status_card=(
                    "櫃買濾網燈號",
                    ("🟢 相對抗跌 (0R 禁開)" if otc_bull else "🔴 轉弱 (0R 禁開)") if not bull_switch else ("🟢 多頭 (1.0R)" if otc_bull else "🔴 轉弱 (0.75R)"),
                    f"距月線 {otc_bias20:+.2f}%",
                ),
                ma_cards=(f"{otc_idx['MA5']:,.2f}", f"{otc_idx['MA10']:,.2f}", f"{otc_idx['MA20']:,.2f}", f"{otc_idx['MA60']:,.2f}"),
                is_sub_row=True,
            )
        else:
            _render_market_grid_row(
                primary_card=(f"櫃買基準 ({TOTAL_OTC}檔合成)", f"{otc_bench['close']:,.2f}", f"{otc_bench['chg_pct']:+.2f}%"),
                status_card=(
                    "櫃買濾網燈號",
                    ("🟢 相對抗跌 (0R 禁開)" if otc_bull else "🔴 轉弱 (0R 禁開)") if not bull_switch else ("🟢 多頭 (1.0R)" if otc_bull else "🔴 轉弱 (0.75R)"),
                    f"{TOTAL_OTC}檔 .TWO 等權",
                ),
                ma_cards=(f"{otc_bench['ma5']:,.2f}", f"{otc_bench['ma10']:,.2f}", f"{otc_bench['ma20']:,.2f}", "載入中"),
                is_sub_row=True,
            )

        # 第 3 列：臺指期近月（嚴格區分盤別，絕不混用加權現貨）
        if not txf_df.empty:
            txf_idx = txf_df.iloc[-1]
            txf_price = float(txf_quote["price"]) if (txf_quote and float(txf_quote.get("price", 0) or 0) > 0) else float(txf_idx["Close"])
            txf_diff_v = float(txf_quote["diff"]) if (txf_quote and "diff" in txf_quote) else (float(txf_idx["Close"]) - float(txf_idx["Prev_Close"]))
            txf_prev_ref = txf_price - txf_diff_v
            txf_diff_p = (txf_diff_v / txf_prev_ref * 100.0) if txf_prev_ref > 0 else 0.0
            txf_title = f"{txf_quote.get('name', '臺指期')} ({txf_quote.get('session', '')})" if txf_quote else "臺指期近月 (日盤收盤)"
            spread = txf_price - float(idx["Close"])
            spread_pct = (spread / float(idx["Close"]) * 100.0) if float(idx["Close"]) > 0 else 0.0
            spread_label = "正價差" if spread >= 0 else "逆價差"
            _render_market_grid_row(
                primary_card=(txf_title, f"{txf_price:,.0f}", f"{txf_diff_v:+.0f} ({txf_diff_p:+.2f}%)"),
                status_card=("期現貨價差", f"{spread:+.0f} 點", f"{spread_label} ({spread_pct:+.2f}%)"),
                ma_cards=(f"{txf_idx['MA5']:,.0f}", f"{txf_idx['MA10']:,.0f}", f"{txf_idx['MA20']:,.0f}", f"{txf_idx['MA60']:,.0f}"),
                is_sub_row=True,
            )
        elif txf_quote and float(txf_quote.get("price", 0) or 0) > 0:
            txf_price = float(txf_quote["price"])
            txf_diff_v = float(txf_quote.get("diff", 0.0) or 0.0)
            spread = txf_price - float(idx["Close"])
            spread_pct = (spread / float(idx["Close"]) * 100.0) if float(idx["Close"]) > 0 else 0.0
            _render_market_grid_row(
                primary_card=(f"{txf_quote.get('name', '臺指期')} ({txf_quote.get('session', '')})", f"{txf_price:,.0f}", f"{txf_diff_v:+.0f}"),
                status_card=("期現貨價差（隔離顯示）", f"{spread:+.0f} 點", f"盤別 {txf_quote.get('instrument', '')} ({spread_pct:+.2f}%)"),
                ma_cards=("無歷史基期", "禁止混用", "加權現貨", "-"),
                is_sub_row=True,
            )
        else:
            _render_market_grid_row(
                primary_card=("臺指期近月", "暫無報價", "禁止混用現貨"),
                status_card=("期現貨價差", "-", "待報價同步"),
                ma_cards=("-", "-", "-", "-"),
                is_sub_row=True,
            )

    if is_pre_open:
        st.info("⏳ **目前為盤前模擬試撮時段（08:30～08:59）**：已鎖定前一交易日收盤基準，將於 **09:00 正式開盤**自動切換盤中即時報價。")

    # ================= 彩色多空燈號判斷區 =================
    otc_light = "🟢 多頭" if otc_bull else "🔴 轉弱"
    taiex_status_line = f"加權檢核：<code>{format_ma_checklist(idx)}</code>"
    if not otc_df.empty:
        _or_b = otc_df.iloc[-1]
        otc_status_line = (
            f"櫃買指數（TPEx）：<b>{otc_light}</b> ｜ 點位 <b>{_or_b['Close']:.2f}</b>"
            f" ｜ 5MA {_or_b['MA5']:.2f} / 10MA {_or_b['MA10']:.2f} / 20MA {_or_b['MA20']:.2f} / 60MA {_or_b['MA60']:.2f}"
            f"（檢核：<code>{format_ma_checklist(_or_b)}</code>）"
        )
    else:
        otc_status_line = (
            f"櫃買基準（{otc_bench['count']} 檔 .TWO 合成）：<b>{otc_light}</b>"
            f" ｜ 指數 <b>{otc_bench['close']:.2f}</b>（{otc_bench['chg_pct']:+.2f}%）"
        )

    if bull_switch and otc_bull:
        regime_tag = "雙綠燈 1.0R 全池開放"
        st.markdown(
            f"""
            <div class="regime-box regime-bull">
                <b>🟢 大盤綠燈 ＋ 🟢 櫃買基準綠燈 ➔ 雙綠燈全攻模式（單筆風險 1.0R｜全池 {TOTAL_UNIVERSE} 檔開放）</b><br>
                加權指數與櫃買基準同步站上 5MA / 10MA / 20MA 且 5MA &gt; 10MA ➔ 開放上市 <code>.TW</code> 與上櫃 <code>.TWO</code> 全池五道濾網開倉。<br>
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
                <b>🟢 大盤綠燈 ＋ 🔴 櫃買基準轉弱 ➔ 上市防禦模式（單筆風險降為 0.75R｜僅限上市 <code>.TW</code> 開倉）</b><br>
                加權指數維持多頭排列，但櫃買基準轉弱 ➔ 自動過濾排除上櫃 <code>.TWO</code> 開倉並將單筆風險降檔至 <b>0.75R</b>。<br>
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
                    "若手動買進請於庫存登記將策略標籤選為 `搶反彈0050`。"
                )
            else:
                st.caption(f"⚡ 選配觀察｜0050 搶反彈條件未齊：{reb_info['summary']}")

    # ================= 帳戶資金與族群鎖定計算 =================
    auto_held_sectors = sorted(
        {
            STOCK_UNIVERSE[CODE_TO_TICKER[strip_suffix(h["代號"])]][1]
            for h in st.session_state["saved_holdings"]
            if strip_suffix(h.get("代號", "")) in CODE_TO_TICKER
        }
    )
    held_sectors = sorted(set(auto_held_sectors) | set(manual_held_sectors))
    total_buy_cost = sum(get_holding_cost_summary(h)["total_cost"] for h in st.session_state["saved_holdings"])
    realized_sum = sum(int(x.get("稅後已實現損益", 0)) for x in st.session_state["trade_history"] if x.get("類別") == "賣出")
    cash_avail = max(0, int(st.session_state["saved_base_cash"]) + realized_sum - total_buy_cost)

    calc_net_stock_val = 0
    unrealized_rows = []
    for h_raw in st.session_state["saved_holdings"]:
        hn = normalize_holding_record(h_raw)
        hc = strip_suffix(hn["代號"])
        cs = get_holding_cost_summary(hn)
        cur_px = float(live_map.get(hc, {}).get("Close", hn["買進均價"]) or hn["買進均價"])
        s_det = calc_sell_detail(hc, cur_px, int(hn["目前持有股數"]))
        net_val = int(s_det["net_proceeds"])
        calc_net_stock_val += net_val
        u_pnl = net_val - int(cs["total_cost"])
        unrealized_rows.append(
            {
                "代號": hc,
                "名稱": resolve_stock_name(hc, live_map),
                "策略標籤": hn.get("策略標籤", "趨勢"),
                "持有股數": int(hn["目前持有股數"]),
                "買進均價": round(float(hn["買進均價"]), 2),
                "最新市價": round(cur_px, 2),
                "持倉總成本": int(cs["total_cost"]),
                "稅後淨現值": net_val,
                "未實現損益": u_pnl,
                "報酬率(%)": round((u_pnl / cs["total_cost"] * 100.0) if cs["total_cost"] > 0 else 0.0, 2),
            }
        )

    calc_unrealized_net_pnl = calc_net_stock_val - total_buy_cost
    total_equity = cash_avail + calc_net_stock_val
    risk_mult = 0.75 if tw_only_defense else (1.0 if bull_switch else 0.0)
    risk_1r = total_equity * CONFIG["risk_per_trade_pct"] * (0.75 if tw_only_defense else 1.0)
    max_pos_amt = total_equity * CONFIG["max_pos_pct"]

    with sidebar_metrics_box:
        st.metric("預估總淨值（含庫存）", f"{total_equity:,.0f} 元")
        st.metric("可用交割現金", f"{cash_avail:,.0f} 元")
        st.metric("單筆最大風險 (1R)", f"{risk_1r:,.0f} 元", f"係數 {risk_mult:.2f}R")
        st.metric("累計已實現損益", f"{realized_sum:+,} 元")
        st.metric("目前未實現損益", f"{calc_unrealized_net_pnl:+,} 元")
    sidebar_sector_lock_box.caption(f"🔒 已鎖定族群：{', '.join(held_sectors) if held_sectors else '無'}")

    # ================= 篩選列 =================
    f1, f2, f3 = st.columns([1.6, 1.4, 1.0])
    kw_filter = f1.text_input("🔍 關鍵字篩選（代號／名稱）", placeholder="例如：2330 或 台積電")
    sec_filter = f2.selectbox("🏷️ 細分族群篩選", options=["全部族群"] + sorted(ALL_SECTORS), index=0)
    only_open_sec = f3.toggle("僅顯示未鎖定族群", value=False)

    # ================= Stage 1 向量選股雷達 =================
    passed_rows, watch_rows, stale_stocks, _, _gap_fill, fresh_stats = scan_stage2_vectorized(
        vec=vec,
        stock_hist_dict=stock_hist_dict,
        live_map=live_map,
        latest_dt_ts=latest_dt_ts,
        prev_trade_date=prev_td,
        held_sectors=held_sectors,
        kw_filter=kw_filter,
        sec_filter=sec_filter,
        only_open_sec=only_open_sec,
        risk_1r=risk_1r,
        max_pos_amt=max_pos_amt,
        cash_avail=cash_avail,
        tw_only_defense=tw_only_defense,
        is_off_hours=is_off_hours,
    )

    health = DEFAULT_TRACKER.summarize_health()
    cov_ratio = (fresh_stats["synced_today"] / fresh_stats["total"]) if fresh_stats["total"] else 0.0
    DEFAULT_ALERT_MANAGER.check_data_health(
        health,
        coverage_ratio=cov_ratio,
        stale_count=fresh_stats["stale"],
        missing_count=fresh_stats["missing"],
    )
    recon = reconcile_portfolio_ledger(
        st.session_state["saved_base_cash"],
        st.session_state["saved_holdings"],
        st.session_state["trade_history"],
    )
    DEFAULT_ALERT_MANAGER.check_ledger_integrity(recon)

    st.caption(
        f"📡 個股覆蓋率（基準 {latest_dt}）：同步當日 {fresh_stats['synced_today']}/{fresh_stats['total']} 檔"
        f"（即時命中 {fresh_stats['live_today']}｜真實成交 {fresh_stats['real_trade']}）"
        f"｜逾期隔離 {fresh_stats['stale']}｜缺報價 {fresh_stats['missing']}｜缺開盤 {fresh_stats['no_open']}"
    )

    _render_stage_header(
        f"🎯 選股雷達（Stage 1）：{TOTAL_UNIVERSE} 檔主流標的五道濾網掃描",
        f"基準日 {latest_dt} ｜ {regime_tag} ｜ 排序：ROC_20",
    )

    today_str = datetime.datetime.now(TW_TZ).strftime("%Y-%m-%d")
    opened_today_codes = sorted(
        list(
            {
                strip_suffix(h["代號"])
                for h in st.session_state["saved_holdings"]
                if str(h.get("進場日期", "")).strip() == today_str
            }
            | {
                strip_suffix(t["代號"])
                for t in st.session_state["trade_history"]
                if str(t.get("交易日期", "")).strip() == today_str and t.get("類別") == "買進"
            }
        )
    )
    if opened_today_codes:
        st.error(f"🛑 **今日開倉額度已用罄（已進場：{', '.join(opened_today_codes)}）** ➔ 今日禁止再開第 2 倉！")
    if stale_stocks:
        st.warning(
            f"🛡️ 已自動隔離 {len(stale_stocks)} 檔資料未同步至 {latest_dt} 之舊報價標的："
            f"{', '.join(stale_stocks[:12])}" + (" ..." if len(stale_stocks) > 12 else "")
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
        if not bull_switch:
            st.warning("⚠️ 目前大盤為紅燈關閉狀態，以下標的僅供列入觀察，嚴禁下單買進！")
        st.dataframe(
            pd.DataFrame(passed_rows),
            use_container_width=True,
            hide_index=True,
            column_config=stage2_col_cfg,
            key="df_stage2_pass",
        )
    else:
        st.info("目前無同時符合五道濾網（含實體收黑與 3.5%～8.0% 停損距離）之標的。")

    with st.expander(f"👀 準候選觀察池（已過四均線與乖離濾網，共 {len(watch_rows)} 檔）", expanded=False):
        if watch_rows:
            st.dataframe(
                pd.DataFrame(watch_rows),
                use_container_width=True,
                hide_index=True,
                column_config=stage2_col_cfg,
                key="df_stage2_watch",
            )
        else:
            st.caption("目前篩選條件下無準候選觀察標的。")

    # ================= Stage 2 出場監控表 =================
    _render_stage_header(
        "⚖️ 移動停利監控（Stage 2）：v5.1 三階段全倉移動停利決策",
        "13:15 尾盤決策優先順序：先執行出場，再評估開新倉",
    )
    h_m1, h_m2, h_m3, h_m4 = st.columns(4)
    h_m1.metric("目前持有檔數", f"{len(st.session_state['saved_holdings'])} 檔")
    h_m2.metric("庫存投入總成本", f"{total_buy_cost:,} 元")
    h_m3.metric("庫存稅後淨現值", f"{calc_net_stock_val:,} 元")
    h_m4.metric("庫存稅後未實現損益", f"{calc_unrealized_net_pnl:+,} 元")

    exit_results = []
    stale_holding_msgs = []
    holding_fresh_map: dict[str, dict] = {}
    for item in st.session_state["saved_holdings"]:
        row_ex, f_info = _evaluate_exit_decision_row(
            item=item,
            live_map=live_map,
            held_stock_dfs=held_stock_dfs,
            etf_df=etf_df,
            stock_hist_dict=stock_hist_dict,
            prev_trade_date=prev_td,
            latest_dt_str=latest_dt,
            is_off_hours=is_off_hours,
            is_pre_open=is_pre_open,
        )
        exit_results.append(row_ex)
        holding_fresh_map[row_ex["代號"]] = f_info
        if not f_info["is_fresh"]:
            stale_holding_msgs.append(f"{row_ex['代號']} {row_ex['名稱']}（{f_info['reason']}）")

    if stale_holding_msgs:
        st.warning(f"⏸️ **偵測到 {len(stale_holding_msgs)} 檔持倉行情過期或待確認**：{'、'.join(stale_holding_msgs)}")

    if exit_results:
        price_cols = {"買進均價", "最新成交價", "鎖定初始停損", "含稅損益兩平價", "目前有效防守價"}
        left_cols = {"代號", "名稱", "策略標籤", "進場日期", "報價狀態"}
        cols = list(exit_results[0].keys())
        thead = "".join(
            f'<th class="{"exit-col-action" if "指令" in c else ("exit-col-left" if c in left_cols else "exit-col-num")}">{_html.escape(str(c))}</th>'
            for c in cols
        )
        tbody_rows = []
        for r in exit_results:
            act = str(r.get("尾盤決策指令(13:15)", ""))
            if "⏸️" in act or "過期" in act or "盤前" in act:
                r_cls = "exit-row-stale"
            elif "🚨" in act or "跌破" in act:
                r_cls = "exit-row-danger"
            elif "階段二" in act or "🟡" in act:
                r_cls = "exit-row-warn"
            else:
                r_cls = "exit-row-normal"
            tds = []
            for c in cols:
                v = r.get(c, "-")
                if c in price_cols:
                    try:
                        fv = float(v)
                        txt = f"{fv:.2f}" if math.isfinite(fv) else "-"
                    except Exception:
                        txt = str(v)
                elif c in ("持有股數", "稅後損益"):
                    try:
                        txt = f"{int(round(float(v))):+,}" if c == "稅後損益" else f"{int(round(float(v))):,}"
                    except Exception:
                        txt = str(v)
                else:
                    txt = str(v)
                td_cls = "exit-col-action" if "指令" in c else ("exit-col-left" if c in left_cols else "exit-col-num")
                tds.append(f'<td class="{td_cls}">{_html.escape(txt)}</td>')
            tbody_rows.append(f'<tr class="{r_cls}">{"".join(tds)}</tr>')
        st.markdown(
            f'<div class="exit-table-wrap"><table class="exit-table"><thead><tr>{thead}</tr></thead><tbody>{"".join(tbody_rows)}</tbody></table></div>',
            unsafe_allow_html=True,
        )
    else:
        st.info("目前無持有庫存。可在下方「庫存登記與平倉執行」分頁新增買進紀錄。")

    # ================= 底部五大功能分頁 =================
    snap = {
        "bull_switch": bull_switch,
        "otc_bull": otc_bull,
        "tw_only_defense": tw_only_defense,
        "opened_today_codes": opened_today_codes,
        "cash_avail": cash_avail,
        "total_equity": total_equity,
        "max_pos_amt": max_pos_amt,
        "risk_1r": risk_1r,
        "held_sectors": held_sectors,
    }

    tab1, tab2, tab_bt, tab_spec, tab_ops = st.tabs(
        [
            "📦 庫存登記與平倉執行",
            "📊 Stage 4 帳戶損益總表與買賣交易帳本",
            "📈 回測與走勢外驗證",
            "📐 策略風控與費率規格",
            "🛡️ 來源追蹤與告警",
        ]
    )

    # ---------- Tab 1: 庫存登記與平倉執行 ----------
    with tab1:
        gate_regime = (
            "🟢 雙綠燈 (1.0R 全池)"
            if (bull_switch and otc_bull)
            else ("🟡 上市防禦 (0.75R 限.TW)" if tw_only_defense else "🔴 大盤紅燈 (禁新開倉)")
        )
        quota_lbl = f"今日已開 {len(opened_today_codes)} 檔 ({', '.join(opened_today_codes)})" if opened_today_codes else "今日剩餘 1 倉"
        st.caption(
            f"🛡️ **下單風控閘門**：{gate_regime} ｜ {quota_lbl} ｜ "
            f"可用現金：**{cash_avail:,}** 元 ｜ 單檔上限(33%)：**{max_pos_amt:,.0f}** 元 ｜ "
            f"單筆風險上限：**{risk_1r:,.0f}** 元 ｜ 鎖定族群：{', '.join(held_sectors) or '無'}"
        )

        col_buy, col_sell = st.columns(2)
        with col_buy:
            st.markdown("#### ➕ 新倉買進登記（強制風控檢核＋逐筆批次記帳）")
            buy_seq = int(st.session_state.get("_buy_form_seq", 0))
            with st.form(f"form_new_buy_{buy_seq}", clear_on_submit=False):
                b_code = st.text_input("股票代號", placeholder="例如：2330 或 0050").strip()
                b_date = st.date_input("進場交易日", value=datetime.datetime.now(TW_TZ).date())
                b_price = st.number_input("買進成交均價（元）", min_value=0.0, step=0.5, format="%.2f")
                b_shares = st.number_input("買進股數（股）", min_value=0, step=100)
                b_stop_manual = st.number_input(
                    "鎖定初始停損價（留 0 自動計算：趨勢取 max(5日低,20MA)／搶反彈0050 取 15日低）",
                    min_value=0.0,
                    step=0.5,
                    format="%.2f",
                )
                b_strat_tag = st.selectbox("策略標籤", options=["趨勢", "搶反彈0050"], index=0)
                b_backfill = st.checkbox(
                    "歷史補登模式（補登過去已成交紀錄：略過今日大盤紅燈、當日開倉上限與族群鎖定，仍保留國泰 2.8 折手續費與 FIFO 對帳）",
                    value=False,
                )
                sub_buy = st.form_submit_button("✅ 確認買進並寫入庫存", type="primary", use_container_width=True)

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
                    prev_trade_date=prev_td,
                    enable_rebound_0050=bool(enable_rebound_0050),
                    data_load_ok=bool(st.session_state.get("_data_load_ok", True)),
                    data_conflict=bool(st.session_state.get("_data_conflict", False)),
                    backfill_mode=bool(b_backfill),
                )
                if not chk["ok"]:
                    st.error("⛔ **買進登記已被風控規則阻擋**：\n" + "\n".join(f"- {e}" for e in chk["errors"]))
                else:
                    nm_str = resolve_stock_name(c_clean, live_map)
                    eff_tag = chk["eff_tag"]
                    lock_stp = float(chk["lock_stp"])
                    b_det = chk["b_det"]
                    trade_id = gen_trade_id("BUY")

                    cand_holdings = [normalize_holding_record(h) for h in st.session_state["saved_holdings"]]
                    existing = next((h for h in cand_holdings if strip_suffix(h["代號"]) == c_clean), None)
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
                        existing["初始停損價"] = lock_stp if b_stop_manual > 0 else max(old_stp, lock_stp)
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
                    if b_backfill:
                        note_parts.append("歷史補登")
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
                    if persist_state(st.session_state["saved_base_cash"], cand_holdings, cand_history):
                        st.session_state["saved_holdings"] = cand_holdings
                        st.session_state["trade_history"] = cand_history
                        st.session_state["_buy_form_seq"] = buy_seq + 1
                        warn_sfx = f"（提醒：{'；'.join(chk['warnings'])}）" if chk.get("warnings") else ""
                        _flash(
                            "success",
                            f"✅ 已{'補登' if b_backfill else '買進'} {c_clean} {nm_str} {int(b_shares):,} 股（總扣款 {b_det['total_cost']:,} 元，停損 {final_stp_note:.2f}）。{warn_sfx}",
                        )
                        st.rerun()

        with col_sell:
            st.markdown("#### ➖ 庫存減碼／平倉賣出執行（FIFO 逐批攤銷）")
            holdings_list = st.session_state["saved_holdings"]
            if not holdings_list:
                st.info("目前無持有庫存可供平倉賣出。")
            else:
                opt_labels = [
                    f"{h['代號']} {resolve_stock_name(h['代號'], live_map)}"
                    f"（持有 {h['目前持有股數']:,} 股｜{len(h.get('批次') or [])}批｜均價 {h['買進均價']:.2f}）"
                    for h in holdings_list
                ]
                sel_idx = st.selectbox("選擇欲賣出標的", options=range(len(opt_labels)), format_func=lambda i: opt_labels[i], key="sell_target_sel")
                target_h = normalize_holding_record(holdings_list[sel_idx])
                t_code = target_h["代號"]
                max_sh = int(target_h["目前持有股數"])
                t_fresh = holding_fresh_map.get(t_code, {})
                if t_fresh and not t_fresh.get("is_fresh", True):
                    st.warning(f"⚠️ {t_code} 市價狀態為「{t_fresh.get('badge', '過期')}」，請務必改填券商實際成交價！")
                raw_default_px = (
                    float(live_map[t_code]["Close"])
                    if (t_code in live_map and float(live_map[t_code].get("Close", 0) or 0) > 0)
                    else float(target_h["買進均價"])
                )
                default_px = max(0.01, float(round(raw_default_px, 2)))
                sell_key_suffix = f"{sel_idx}_{t_code}_{max_sh}"
                with st.form(f"form_exec_sell_{sell_key_suffix}"):
                    s_date = st.date_input("賣出交割日期", value=datetime.datetime.now(TW_TZ).date(), key=f"sell_date_{sell_key_suffix}")
                    s_price = st.number_input("賣出成交均價（元）", min_value=0.01, value=default_px, step=0.5, format="%.2f", key=f"sell_price_{sell_key_suffix}")
                    s_shares = st.number_input("賣出股數（股）", min_value=1, max_value=max_sh, value=max_sh, step=100 if max_sh >= 100 else 1, key=f"sell_shares_{sell_key_suffix}")
                    sub_sell = st.form_submit_button("💰 確認賣出並結算損益", type="primary", use_container_width=True)

                if sub_sell:
                    dt_str = s_date.strftime("%Y-%m-%d")
                    nm_str = resolve_stock_name(t_code, live_map)
                    s_det = calc_sell_detail(t_code, float(s_price), int(s_shares))
                    cand_holdings = [normalize_holding_record(h) for h in st.session_state["saved_holdings"]]
                    sell_h = cand_holdings[sel_idx]
                    fifo_out = consume_holding_lots_fifo(sell_h, int(s_shares))
                    cost_portion = int(fifo_out["total_cost"])
                    realized_pnl = int(s_det["net_proceeds"]) - cost_portion
                    sell_roi = round(realized_pnl / cost_portion * 100.0, 2) if cost_portion > 0 else 0.0
                    if int(sell_h["目前持有股數"]) <= 0:
                        cand_holdings.pop(sel_idx)
                    else:
                        sell_h["已減碼"] = True
                    sell_note = ("部分減碼" if int(s_shares) < max_sh else "全數平倉") + f"｜FIFO沖銷 {len(fifo_out['consumed'])} 批"
                    cand_history = [normalize_trade_record(t) for t in st.session_state["trade_history"]] + [
                        {
                            "交易ID": gen_trade_id("SELL"),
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
                    if persist_state(st.session_state["saved_base_cash"], cand_holdings, cand_history):
                        st.session_state["saved_holdings"] = cand_holdings
                        st.session_state["trade_history"] = cand_history
                        _flash("success", f"✅ 已賣出 {t_code} {nm_str} {int(s_shares):,} 股（稅後已實現損益：{realized_pnl:+,} 元，{sell_roi:+.2f}%）。")
                        st.rerun()

    # ---------- Tab 2: Stage 4 帳戶損益總表與交易帳本 ----------
    with tab2:
        st.markdown("#### 📊 Stage 4 帳戶損益總表與買賣交易帳本")
        st.caption(f"FIFO 帳本自動對帳：{'✅ 通過（零誤差）' if recon['ok'] else '⛔ 異常：' + '；'.join(recon['issues'])}")
        fixed_base = int(st.session_state["saved_base_cash"])
        sell_records = [x for x in st.session_state["trade_history"] if x.get("類別") == "賣出"]
        win_cnt = sum(1 for x in sell_records if int(x.get("稅後已實現損益", 0)) > 0)
        win_rate = (win_cnt / len(sell_records) * 100.0) if sell_records else 0.0

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("固定原始本金", f"{fixed_base:,} 元")
        m2.metric("累計稅後已實現損益", f"{realized_sum:+,} 元")
        m3.metric("目前庫存未實現損益", f"{calc_unrealized_net_pnl:+,} 元")
        m4.metric("已平倉勝率", f"{win_rate:.1f}% ({win_cnt}/{len(sell_records)})")

        if unrealized_rows:
            st.markdown("##### 📦 目前庫存稅後損益明細（逐筆 FIFO 批次彙總）")
            st.dataframe(pd.DataFrame(unrealized_rows), use_container_width=True, hide_index=True, key="df_tab2_unrealized")
            with st.expander("🧾 檢視持倉逐筆買進批次（FIFO 成本與手續費明細）", expanded=False):
                lot_view_rows = []
                for h_raw in st.session_state["saved_holdings"]:
                    hn = normalize_holding_record(h_raw)
                    for lt in (hn.get("批次") or []):
                        lot_view_rows.append(
                            {
                                "代號": hn["代號"],
                                "名稱": resolve_stock_name(hn["代號"], live_map),
                                "策略標籤": hn.get("策略標籤", "趨勢"),
                                "進場日期": lt["進場日期"],
                                "買進價": lt["買進價"],
                                "原始股數": lt["原始股數"],
                                "剩餘股數": lt["剩餘股數"],
                                "剩餘價金": lt["剩餘價金"],
                                "剩餘手續費": lt["剩餘手續費"],
                                "剩餘總成本": lt["剩餘總成本"],
                                "批次停損": lt.get("初始停損價", 0.0),
                                "批次1R": lt.get("初始風險距", 0.0),
                            }
                        )
                if lot_view_rows:
                    st.dataframe(pd.DataFrame(lot_view_rows), use_container_width=True, hide_index=True, key="df_tab2_lots_detail")

        st.markdown("##### 🧾 歷史買賣交割帳本")
        norm_hist = [normalize_trade_record(tr) for tr in st.session_state["trade_history"] if isinstance(tr, dict)]
        disp_cols = [
            "交易日期", "類別", "代號", "名稱", "策略標籤", "成交均價", "股數",
            "成交價金", "手續費", "證交稅", "現金流淨額", "買進成本", "稅後已實現損益", "報酬率(%)", "備註",
        ]
        df_hist = pd.DataFrame()
        if norm_hist:
            disp_hist = [{col: tr.get(col, "趨勢" if col == "策略標籤" else "") for col in disp_cols} for tr in norm_hist]
            df_hist = pd.DataFrame(disp_hist)
            df_hist.insert(0, "編號", range(1, len(df_hist) + 1))
            st.dataframe(df_hist, use_container_width=True, hide_index=True, key="df_tab2_history")
        else:
            st.info("尚無歷史買賣交易紀錄。")

        h_cnt = len(st.session_state["saved_holdings"])
        if norm_hist or h_cnt > 0:
            with st.expander("🗑️ 一鍵刪除（庫存批次＋交易明細同步）", expanded=False):
                if norm_hist:
                    del_opts = list(range(len(norm_hist)))
                    del_idx = st.selectbox(
                        "選取要刪除的單筆交易（預設最新一筆）",
                        options=del_opts,
                        index=len(del_opts) - 1,
                        format_func=lambda i: (
                            f"#{i + 1}｜{norm_hist[i].get('交易日期', '')}｜{norm_hist[i].get('類別', '')}｜"
                            f"{norm_hist[i].get('代號', '')} {norm_hist[i].get('名稱', '')}｜"
                            f"{int(norm_hist[i].get('股數', 0)):,} 股 @ {float(norm_hist[i].get('成交均價', 0.0)):.2f}"
                        ),
                        key=f"sel_del_trade_{len(norm_hist)}",
                    )
                    if st.button("🗑️ 一鍵刪除此筆（同步還原庫存）", type="primary", use_container_width=True):
                        target_tr = norm_hist[del_idx]
                        new_hist = [tr for j, tr in enumerate(norm_hist) if j != del_idx]
                        del_ok, new_holdings, del_err, del_warn = apply_trade_delete_to_holdings(
                            target_tr, st.session_state["saved_holdings"], new_hist, live_map
                        )
                        if not del_ok:
                            st.error(del_err)
                        elif persist_state(st.session_state["saved_base_cash"], new_holdings, new_hist, allow_clear=True):
                            st.session_state["saved_holdings"] = new_holdings
                            st.session_state["trade_history"] = new_hist
                            _flash("warning" if del_warn else "success", f"🗑️ 已刪除交易紀錄並同步更新批次庫存。{del_warn}")
                            st.rerun()

                if h_cnt > 0:
                    st.markdown("---")
                    h_list = [normalize_holding_record(h) for h in st.session_state["saved_holdings"]]
                    del_h_idx = st.selectbox(
                        "或直接選取庫存股票（刪除該檔庫存＋該檔全部明細）",
                        options=list(range(len(h_list))),
                        format_func=lambda i: f"{strip_suffix(h_list[i]['代號'])} {resolve_stock_name(h_list[i]['代號'], live_map)}｜{int(h_list[i]['目前持有股數']):,} 股",
                        key=f"sel_del_hold_{len(h_list)}",
                    )
                    if st.button("🗑️ 一鍵刪除此檔股票（庫存＋該檔全部明細）", use_container_width=True):
                        target_code = strip_suffix(h_list[del_h_idx]["代號"])
                        new_holdings = [h for j, h in enumerate(h_list) if j != del_h_idx]
                        new_hist = [tr for tr in norm_hist if strip_suffix(tr.get("代號", "")) != target_code]
                        if persist_state(st.session_state["saved_base_cash"], new_holdings, new_hist, allow_clear=True):
                            st.session_state["saved_holdings"] = new_holdings
                            st.session_state["trade_history"] = new_hist
                            _flash("success", f"🗑️ 已刪除 {target_code} 庫存與全部歷史明細。")
                            st.rerun()

                st.markdown("---")
                confirm_clear = st.checkbox("我確定要清空全部（所有庫存＋所有交易明細）", key=f"chk_clear_all_{len(norm_hist)}_{h_cnt}")
                if st.button("🧹 一鍵清空全部（庫存＋交易明細）", disabled=not confirm_clear, use_container_width=True):
                    if persist_state(st.session_state["saved_base_cash"], [], [], allow_clear=True):
                        st.session_state["saved_holdings"] = []
                        st.session_state["trade_history"] = []
                        _flash("success", "🧹 已清空所有庫存與交易明細。")
                        st.rerun()

        if norm_hist and not df_hist.empty:
            csv_bytes = df_hist.drop(columns=["編號"]).to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                "⬇️ 匯出交易帳本 CSV",
                data=csv_bytes,
                file_name=f"tw_swing_ledger_{datetime.datetime.now(TW_TZ).strftime('%Y%m%d')}.csv",
                mime="text/csv",
                use_container_width=True,
            )

    # ---------- Tab 3: 獨立長天期回測與 Walk-Forward 驗證 ----------
    with tab_bt:
        _render_stage_header("策略回測與 Walk-Forward 走勢外驗證", "獨立抓取 1～3 年歷史日線（Parquet + SHA-256 快取）")
        bc1, bc2, bc3, bc4 = st.columns(4)
        bt_years = bc1.selectbox("回測歷史期間（年）", options=[1, 2, 3], index=1)
        bt_capital = bc2.number_input("初始資金（元）", min_value=100_000, step=100_000, value=1_000_000)
        bt_slippage = bc3.number_input("單邊滑價 (bps)", min_value=0.0, max_value=50.0, value=10.0, step=1.0)
        bt_anchored = bc4.toggle("擴張視窗 (Anchored WF)", value=False)

        bt_mode = st.radio(
            "執行模式",
            options=["單次完整回測（快速）", "完整回測 + Walk-Forward 盲測"],
            index=1,
            horizontal=True,
        )
        wc1, wc2, wc3, wc4 = st.columns(4)
        bt_is_bars = wc1.number_input("樣本內視窗 IS (交易日)", min_value=60, max_value=400, value=120, step=20)
        bt_oos_bars = wc2.number_input("樣本外視窗 OOS (交易日)", min_value=20, max_value=160, value=40, step=10)
        bt_min_order = wc3.number_input("最低單筆下單金額（元）", min_value=0, step=5000, value=10000)
        bt_force_refresh = wc4.checkbox("強制重新抓取（忽略快取）", value=False)

        run_col1, run_col2 = st.columns([3, 1])
        btn_run_bt = run_col1.button("🚀 開始執行回測", type="primary", use_container_width=True)
        if run_col2.button("🗑️ 清除回測快取", use_container_width=True):
            clear_backtest_cache()
            st.session_state.pop("_bt_result_pkg", None)
            st.success("已清除長天期回測 Parquet 快取。")

        if btn_run_bt:
            prog_bar = st.progress(0, text="準備載入歷史資料...")

            def _dl_cb(done: int, total: int, msg: str) -> None:
                pct = int((done / max(1, total)) * 45)
                prog_bar.progress(min(45, pct), text=msg)

            bt_data = fetch_backtest_history_raw(
                years=int(bt_years),
                tracker=DEFAULT_TRACKER,
                use_disk_cache=True,
                force_refresh=bool(bt_force_refresh),
                progress_cb=_dl_cb,
            )
            taiex_bt = bt_data["taiex_df"]
            otc_bt = bt_data["otc_df"]
            stocks_bt = bt_data["stock_dfs"]
            if taiex_bt.empty or not stocks_bt:
                prog_bar.empty()
                st.error("無法取得長天期回測資料，請確認網路連線或稍後再試（可至「🛡️ 來源追蹤與告警」查看錯誤原因）。")
            else:
                bcfg = BacktestConfig(initial_capital=int(bt_capital), slippage_bps=float(bt_slippage), min_order_ntd=int(bt_min_order))
                prog_bar.progress(50, text="預計算 201 檔均線與技術指標（僅計算一次）...")
                pre_bt = precompute_backtest_data(stocks_bt, taiex_bt, otc_bt)
                prog_bar.progress(60, text="執行完整期間無前視偏差回測...")
                full_res = run_backtest(stocks_bt, taiex_bt, otc_bt, config=bcfg, _precomputed=pre_bt)
                wf_res = None
                wf_err = ""
                if bt_mode == "完整回測 + Walk-Forward 盲測":
                    if len(taiex_bt) >= int(bt_is_bars) + int(bt_oos_bars):
                        def _wf_cb(done: int, total: int, msg: str) -> None:
                            pct = 65 + int((done / max(1, total)) * 35)
                            prog_bar.progress(min(100, pct), text=msg)

                        wf_res = run_walk_forward_validation(
                            stocks_bt,
                            taiex_bt,
                            otc_bt,
                            base_config=bcfg,
                            is_bars=int(bt_is_bars),
                            oos_bars=int(bt_oos_bars),
                            anchored=bool(bt_anchored),
                            _precomputed=pre_bt,
                            progress_cb=_wf_cb,
                        )
                    else:
                        wf_err = f"資料共 {len(taiex_bt)} 根，不足以執行 Walk-Forward（需要 >= {int(bt_is_bars) + int(bt_oos_bars)} 根）。"
                prog_bar.progress(100, text="回測完成！")
                st.session_state["_bt_result_pkg"] = {
                    "provenance": bt_data["provenance"],
                    "from_cache": bt_data.get("from_cache", False),
                    "full_res": full_res,
                    "wf_res": wf_res,
                    "wf_err": wf_err,
                }

        bt_pkg = st.session_state.get("_bt_result_pkg")
        if bt_pkg:
            prov = bt_pkg["provenance"]
            full_res = bt_pkg["full_res"]
            wf_res = bt_pkg["wf_res"]
            fm = full_res["metrics"]
            cache_tag = "命中 Parquet 快取" if bt_pkg["from_cache"] else "即時抓取並已寫入快取"
            st.caption(
                f"📦 回測資料來源：`{prov.get('source', '-')}`（{cache_tag}）｜"
                f"區間：`{prov.get('start_date', '-')} ~ {prov.get('end_date', '-')}`｜"
                f"大盤 K 棒：**{prov.get('bars_taiex', 0)} 根**｜載入個股：**{prov.get('tickers_loaded', 0)} 檔**"
            )

            st.markdown("##### 📊 完整期間回測績效（t 日收盤訊號 → t+1 日開盤成交，含國泰 2.8 折費率與滑價）")
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("總報酬率", f"{fm['total_return_pct']:+.2f}%", f"期末 {fm['final_equity']:,.0f} 元")
            k2.metric("年化報酬率 (CAGR)", f"{fm['cagr_pct']:+.2f}%")
            k3.metric("最大回撤 (MDD)", f"-{fm['max_drawdown_pct']:.2f}%")
            k4.metric("夏普比率 (Sharpe)", f"{fm['sharpe']:.3f}")

            k5, k6, k7, k8 = st.columns(4)
            k5.metric("總交易次數", f"{fm['trade_count']} 筆")
            k6.metric("勝率", f"{fm['win_rate_pct']:.1f}%")
            k7.metric("獲利因子 (PF)", f"{fm['profit_factor']:.2f}")
            k8.metric("平均 R 倍數", f"{fm['avg_r_multiple']:+.2f}R")

            if not full_res["equity_curve"].empty:
                st.markdown("##### 📈 完整回測淨值曲線")
                st.line_chart(full_res["equity_curve"], use_container_width=True)

            if wf_res:
                om = wf_res["oos_metrics"]
                st.markdown("##### 🔬 Walk-Forward 樣本外（OOS）盲測驗證")
                o1, o2, o3, o4 = st.columns(4)
                o1.metric("OOS 總報酬率", f"{om['total_return_pct']:+.2f}%")
                o2.metric("OOS Sharpe", f"{om['sharpe']:.3f}", f"IS 平均 {wf_res['avg_is_sharpe']:.3f}")
                o3.metric("衰退比率 (OOS/IS)", f"{wf_res['oos_degradation_ratio']:.2f}")
                o4.metric("Walk-Forward 效率 (WFE)", f"{wf_res['walk_forward_efficiency']:.2f}")
                if not wf_res["oos_equity_curve"].empty:
                    st.line_chart(wf_res["oos_equity_curve"], use_container_width=True)
                if wf_res["folds"]:
                    st.dataframe(pd.DataFrame(wf_res["folds"]), use_container_width=True, hide_index=True)
            elif bt_pkg["wf_err"]:
                st.warning(bt_pkg["wf_err"])

            if full_res["trades"]:
                with st.expander(f"🧾 檢視完整回測交易明細（共 {len(full_res['trades'])} 筆）", expanded=True):
                    st.dataframe(pd.DataFrame(full_res["trades"]), use_container_width=True, hide_index=True)
            else:
                st.info("此期間內未觸發任何完整進出交易。")

    # ---------- Tab 4: 策略風控與費率規格 ----------
    with tab_spec:
        _render_stage_header("📘 策略風控參數與國泰證券費率規格表", "系統內建風控常數、逐筆 FIFO 帳務與每日 13:15 執行紀律")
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

    # ---------- Tab 5: 來源追蹤與告警 ----------
    with tab_ops:
        _render_stage_header("行情來源健康狀態與告警中心", "TLS 憑證驗證、資料中斷與盤別隔離稽核")
        st.json({"health": health, "provenance": provenance, "txf_merge_status": txf_merge_status})
        recent_alerts = DEFAULT_ALERT_MANAGER.get_recent(limit=20)
        if recent_alerts:
            st.dataframe(pd.DataFrame(recent_alerts), use_container_width=True, hide_index=True)
        else:
            st.success("目前無資料中斷或交易異常告警。")
        recent_errs = DEFAULT_TRACKER.get_recent_events(limit=30, errors_only=True)
        if recent_errs:
            st.markdown("##### 最近錯誤紀錄")
            st.dataframe(pd.DataFrame(recent_errs), use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
