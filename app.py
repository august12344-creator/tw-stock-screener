# --- Stage 1 檢核面板（修正破底基準與連日不破低計算） ---
with st.expander(
    "🛡️ 第一階段（Stage 1）：空頭破底翻 0050 代打檢核",
    expanded=(not bull_switch and is_empty_account),
):
    if not etf_df.empty:
        etf_last = etf_df.iloc[-1]
        recent_taiex = taiex.tail(15)
        min_pos = int(recent_taiex["Low"].argmin())
        wave_low_idx = float(
            recent_taiex["Low"].iloc[min_pos]
        )
        wave_low_dt = recent_taiex.index[min_pos]
        wave_low_etf = float(etf_df.tail(15)["Low"].min())

        # 鎖定「創下本波最低點之前」的 20 日低點（避免被破底當天的新低覆蓋）
        prior_hist = taiex.loc[:wave_low_dt].iloc[:-1]
        if len(prior_hist) >= 5:
            pre_break_20d_low = float(
                prior_hist.tail(20)["Low"].min()
            )
            pre_break_10d_low = float(
                prior_hist.tail(10)["Low"].min()
            )
        else:
            pre_break_20d_low = float(idx["Prev_Low_20d"])
            pre_break_10d_low = pre_break_20d_low

        # 計算自波段最低點（wave_low_dt）之後，已連續幾個交易日未再破底
        bars_after_low = taiex.loc[wave_low_dt:].iloc[1:]
        no_new_low = len(bars_after_low)

        did_break_20d = wave_low_idx < pre_break_20d_low

        # 訊號 A：近期剛破 20 日低點（3 日內），且今日收紅 K 站回破底前低點之上
        sig_a = (
            did_break_20d
            and (no_new_low <= 3)
            and (idx["Close"] > idx["Open"])
            and (idx["Close"] > pre_break_20d_low)
        )
        # 訊號 B：已破 20 日低點，連續 2 個交易日未再破本波低點，且收盤站上 5MA
        sig_b = (
            did_break_20d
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
                f"""目前狀態：破20日低前提=`{did_break_20d}` ｜
                訊號 A（破底翻站回）=`{sig_a}` ｜
                訊號 B（連2日不破低站上5MA）=`{sig_b}`。"""
            )
