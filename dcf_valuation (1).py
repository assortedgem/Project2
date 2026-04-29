"""
DCF Intrinsic Value Calculator — Streamlit App
================================================
Deploy to Streamlit Cloud alongside requirements.txt
FCF derived from: Revenue → EBIT → NOPAT → +D&A → -Capex → -ΔNWC
"""

import io
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="DCF Valuation Calculator", layout="wide")

# ─────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────

def fmt(val, decimals=2):
    if val is None: return "N/A"
    sign = "-" if val < 0 else ""
    v = abs(val)
    if v >= 1e12: return f"{sign}${v/1e12:.{decimals}f}T"
    if v >= 1e9:  return f"{sign}${v/1e9:.{decimals}f}B"
    if v >= 1e6:  return f"{sign}${v/1e6:.{decimals}f}M"
    if v >= 1e3:  return f"{sign}${v/1e3:.{decimals}f}K"
    return f"{sign}${v:.{decimals}f}"

def safe(d, *keys, default=None):
    for k in keys:
        v = d.get(k)
        if v is not None: return v
    return default

# ─────────────────────────────────────────────
#  DATA FETCH
# ─────────────────────────────────────────────

@st.cache_data(show_spinner=False)
def fetch_data(ticker_str):
    t    = yf.Ticker(ticker_str)
    info = t.info

    price      = safe(info, "currentPrice", "regularMarketPrice")
    shares     = safe(info, "sharesOutstanding")
    total_cash = safe(info, "totalCash", default=0) or 0
    total_debt = safe(info, "totalDebt", default=0) or 0
    revenue    = safe(info, "totalRevenue")
    ebitda     = safe(info, "ebitda")
    tax_rate   = safe(info, "effectiveTaxRate")
    gross_prof = safe(info, "grossProfits")
    capex      = safe(info, "capitalExpenditures")
    fcf        = safe(info, "freeCashflow")

    ebit = (safe(info, "ebit") or
            safe(info, "operatingIncome") or
            safe(info, "operatingEarnings"))
    if ebit is None and ebitda is not None:
        ebit = ebitda * 0.85

    da = (ebitda - ebit) if (ebitda is not None and ebit is not None) else None

    curr_assets = safe(info, "totalCurrentAssets")
    curr_liab   = safe(info, "totalCurrentLiabilities")
    nwc = None
    if curr_assets is not None and curr_liab is not None:
        cash_eq = safe(info, "cash", default=0) or 0
        st_debt = safe(info, "shortTermDebt", default=0) or 0
        nwc = (curr_assets - cash_eq) - (curr_liab - st_debt)
    else:
        try:
            bs = t.balance_sheet
            if bs is not None and not bs.empty:
                ca_row = [r for r in bs.index if "Current Assets" in r and "Total" in r]
                cl_row = [r for r in bs.index if "Current Liabilities" in r and "Total" in r]
                if ca_row and cl_row:
                    ca = bs.loc[ca_row[0]].iloc[0]
                    cl = bs.loc[cl_row[0]].iloc[0]
                    nwc = (ca - (safe(info, "cash", default=0) or 0)) - \
                          (cl - (safe(info, "shortTermDebt", default=0) or 0))
        except Exception:
            nwc = None

    net_cash    = total_cash - total_debt
    ebit_margin  = round(ebit / revenue * 100, 1)       if (ebit is not None and revenue) else None
    gross_margin = round(gross_prof / revenue * 100, 1)  if (gross_prof and revenue)       else None
    da_pct       = round(da / revenue * 100, 1)          if (da is not None and revenue)   else None
    capex_pct    = round(abs(capex) / revenue * 100, 1)  if (capex is not None and revenue) else None
    nwc_pct      = round(nwc / revenue * 100, 1)         if (nwc is not None and revenue)  else None

    return {
        "ticker": ticker_str, "company": safe(info, "longName", default=ticker_str),
        "sector": safe(info, "sector", default="N/A"),
        "industry": safe(info, "industry", default="N/A"),
        "price": price, "shares": shares,
        "total_cash": total_cash, "total_debt": total_debt, "net_cash": net_cash,
        "revenue": revenue, "ebit": ebit, "ebitda": ebitda, "da": da,
        "capex": capex, "fcf": fcf, "nwc": nwc,
        "tax_rate":     round((tax_rate or 0.21) * 100, 1),
        "ebit_margin":  ebit_margin,
        "gross_margin": gross_margin,
        "da_pct":       da_pct,
        "capex_pct":    capex_pct,
        "nwc_pct":      nwc_pct,
    }

# ─────────────────────────────────────────────
#  DCF ENGINE
# ─────────────────────────────────────────────

def run_dcf(data, stages, wacc, tgr, tax):
    revenue      = data["revenue"]
    shares       = data["shares"]
    net_cash     = data["net_cash"]
    price        = data["price"]
    year_rows    = []
    cur_rev      = revenue
    year_num     = 0
    pv_sum       = 0.0
    prev_nwc_val = data.get("nwc") or 0

    for stage in stages:
        rev_g   = stage["rev_growth"]  / 100
        ebit_m  = stage["ebit_margin"] / 100
        da_p    = stage["da_pct"]      / 100
        capex_p = stage["capex_pct"]   / 100
        nwc_p   = stage["nwc_pct"]     / 100
        for _ in range(stage["years"]):
            year_num    += 1
            cur_rev      = cur_rev * (1 + rev_g)
            ebit         = cur_rev * ebit_m
            tax_amt      = ebit * tax
            nopat        = ebit - tax_amt
            da           = cur_rev * da_p
            capex_val    = cur_rev * capex_p
            nwc_val      = cur_rev * nwc_p
            delta_nwc    = nwc_val - prev_nwc_val
            prev_nwc_val = nwc_val
            fcf          = nopat + da - capex_val - delta_nwc
            df           = 1 / (1 + wacc) ** year_num
            pv           = fcf * df
            pv_sum      += pv
            year_rows.append({
                "year": year_num, "stage": stage["label"],
                "rev": cur_rev, "rev_g": rev_g * 100,
                "ebit": ebit, "ebit_m": ebit_m * 100,
                "tax_amt": tax_amt, "nopat": nopat,
                "da": da, "capex": capex_val,
                "delta_nwc": delta_nwc, "fcf": fcf,
                "df": df, "pv": pv,
            })

    last_fcf   = year_rows[-1]["fcf"]
    tv_nominal = last_fcf * (1 + tgr) / (wacc - tgr)
    tv_df      = 1 / (1 + wacc) ** year_num
    tv_pv      = tv_nominal * tv_df
    ev         = pv_sum + tv_pv
    equity_val = ev + net_cash
    iv         = equity_val / shares
    upside     = (iv / price - 1) * 100
    tv_pct     = tv_pv / ev * 100

    wacc_range = [round(wacc + o, 4) for o in [-0.02, -0.01, 0, 0.01, 0.02]]
    tgr_range  = [round(tgr  + o, 4) for o in [-0.01, -0.005, 0, 0.005, 0.01]]

    def calc_sens(w, g):
        if g >= w: return None
        cf, ps, yn, pn = revenue, 0.0, 0, (data.get("nwc") or 0)
        for s in stages:
            rg=s["rev_growth"]/100; em=s["ebit_margin"]/100
            dp=s["da_pct"]/100;     cp=s["capex_pct"]/100; np_=s["nwc_pct"]/100
            for _ in range(s["years"]):
                yn+=1; cf=cf*(1+rg)
                nop=cf*em*(1-tax); da2=cf*dp; cap2=cf*cp
                nwc2=cf*np_; dn=nwc2-pn; pn=nwc2
                fcf2=nop+da2-cap2-dn; ps+=fcf2/(1+w)**yn
        tv2=(fcf2*(1+g)/(w-g))/(1+w)**yn
        return (ps+tv2+net_cash)/shares

    return {
        "year_rows": year_rows, "pv_sum": pv_sum,
        "last_fcf": last_fcf, "tv_nominal": tv_nominal,
        "tv_pv": tv_pv, "tv_df": tv_df, "tv_pct": tv_pct,
        "total_years": year_num, "ev": ev,
        "equity_val": equity_val, "iv": iv, "upside": upside,
        "wacc": wacc, "tgr": tgr, "tax": tax,
        "sens_grid":  [[calc_sens(w,g) for g in tgr_range] for w in wacc_range],
        "sens_wacc":  [round(w*100,1) for w in wacc_range],
        "sens_tgr":   [round(g*100,1) for g in tgr_range],
    }

# ─────────────────────────────────────────────
#  EXCEL EXPORT
# ─────────────────────────────────────────────

def build_excel(data, stages, res):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb   = Workbook()
    thin = Side(style="thin", color="CCCCCC")
    bdr  = Border(left=thin, right=thin, top=thin, bottom=thin)
    HDR  = PatternFill("solid", start_color="1F3864")
    SUB  = PatternFill("solid", start_color="D6E4F7")
    TOT  = PatternFill("solid", start_color="E8F0FE")
    GRN  = PatternFill("solid", start_color="E8F5E9")
    M    = 1e6

    def hcell(ws,r,c,v):
        x=ws.cell(r,c,v); x.font=Font(name="Arial",bold=True,color="FFFFFF")
        x.fill=HDR; x.border=bdr; x.alignment=Alignment(horizontal="center",wrap_text=True)
    def scell(ws,r,c,v):
        x=ws.cell(r,c,v); x.font=Font(name="Arial",bold=True); x.fill=SUB; x.border=bdr
    def bcell(ws,r,c,v,fmt="General"):
        x=ws.cell(r,c,v); x.font=Font(name="Arial",color="0000FF")
        x.number_format=fmt; x.border=bdr
    def ccell(ws,r,c,v,fmt="General"):
        x=ws.cell(r,c,v); x.font=Font(name="Arial"); x.number_format=fmt; x.border=bdr; return x
    def tcell(ws,r,c,v,fmt="General"):
        x=ws.cell(r,c,v); x.font=Font(name="Arial",bold=True)
        x.fill=TOT; x.number_format=fmt; x.border=bdr

    # Sheet 1 — Assumptions
    ws1=wb.active; ws1.title="Assumptions"
    ws1.column_dimensions["A"].width=32; ws1.column_dimensions["B"].width=18
    ws1.merge_cells("A1:B1")
    c=ws1.cell(1,1,f"DCF Assumptions — {data['ticker']} ({data['company']})")
    c.font=Font(name="Arial",bold=True,size=13,color="FFFFFF"); c.fill=HDR
    c.alignment=Alignment(horizontal="center")
    r=3
    scell(ws1,r,1,"Company Data (auto-fetched)"); ws1.merge_cells(f"A{r}:B{r}"); r+=1
    for lbl,val,fmt in [
        ("Ticker",          data["ticker"],            "General"),
        ("Company",         data["company"],           "General"),
        ("Sector",          data["sector"],            "General"),
        ("Current price",   data["price"],             '"$"#,##0.00'),
        ("Revenue (TTM)",   (data["revenue"] or 0)/M,  '"$"#,##0.00" M"'),
        ("Shares (M)",      (data["shares"]  or 0)/1e6,'#,##0.00'),
        ("Net cash/(debt)", data["net_cash"]/M,        '"$"#,##0.00" M"'),
    ]:
        ws1.cell(r,1,lbl).font=Font(name="Arial"); bcell(ws1,r,2,val,fmt); r+=1
    r+=1
    scell(ws1,r,1,"Valuation Assumptions"); ws1.merge_cells(f"A{r}:B{r}"); r+=1
    for lbl,val,fmt in [
        ("WACC",                res["wacc"],"0.0%"),
        ("Tax rate",            res["tax"], "0.0%"),
        ("Terminal growth rate",res["tgr"], "0.0%"),
    ]:
        ws1.cell(r,1,lbl).font=Font(name="Arial"); bcell(ws1,r,2,val,fmt); r+=1
    r+=1
    scell(ws1,r,1,"Stage Assumptions"); ws1.merge_cells(f"A{r}:B{r}"); r+=1
    for ci,h in enumerate(["Stage","Years","Rev Growth","EBIT Margin","D&A %","Capex %","NWC %"],1):
        ws1.column_dimensions[get_column_letter(ci)].width=14; hcell(ws1,r,ci,h)
    r+=1
    for s in stages:
        for ci,(v,f) in enumerate(zip(
            [s["label"],s["years"],s["rev_growth"]/100,s["ebit_margin"]/100,
             s["da_pct"]/100,s["capex_pct"]/100,s["nwc_pct"]/100],
            ["General","0","0.0%","0.0%","0.0%","0.0%","0.0%"]),1):
            bcell(ws1,r,ci,v,f)
        r+=1

    # Sheet 2 — FCF Projections
    ws2=wb.create_sheet("FCF Projections")
    hdrs=["Year","Stage","Revenue ($M)","Rev Growth","EBIT ($M)","EBIT Margin",
          "Tax ($M)","NOPAT ($M)","D&A ($M)","Capex ($M)","ΔNWC ($M)","FCF ($M)",
          "Discount Factor","PV of FCF ($M)"]
    widths=[7,14,15,12,14,13,13,14,13,13,13,13,15,16]
    for ci,(h,w) in enumerate(zip(hdrs,widths),1):
        ws2.column_dimensions[get_column_letter(ci)].width=w; hcell(ws2,1,ci,h)
    r2=2; last_stage=None; pvc=14
    for yr in res["year_rows"]:
        if yr["stage"]!=last_stage:
            ws2.merge_cells(f"A{r2}:{get_column_letter(len(hdrs))}{r2}")
            c=ws2.cell(r2,1,f"── {yr['stage']} ──")
            c.font=Font(name="Arial",bold=True,color="1F3864"); c.fill=SUB
            last_stage=yr["stage"]; r2+=1
        for ci,(v,f) in enumerate(zip(
            [yr["year"],yr["stage"],yr["rev"]/M,yr["rev_g"]/100,
             yr["ebit"]/M,yr["ebit_m"]/100,yr["tax_amt"]/M,yr["nopat"]/M,
             yr["da"]/M,yr["capex"]/M,yr["delta_nwc"]/M,yr["fcf"]/M,
             yr["df"],yr["pv"]/M],
            ["0","General",'"$"#,##0.00',"0.0%",'"$"#,##0.00',"0.0%",
             '"$"#,##0.00','"$"#,##0.00','"$"#,##0.00','"$"#,##0.00',
             '"$"#,##0.00','"$"#,##0.00',"0.0000",'"$"#,##0.00']),1):
            ccell(ws2,r2,ci,v,f)
        r2+=1
    ws2.merge_cells(f"A{r2}:{get_column_letter(pvc-1)}{r2}")
    tcell(ws2,r2,1,"Sum of PV(FCF)")
    tcell(ws2,r2,pvc,f"=SUM({get_column_letter(pvc)}2:{get_column_letter(pvc)}{r2-1})",'"$"#,##0.00')

    # Sheet 3 — Valuation Summary
    ws3=wb.create_sheet("Valuation Summary")
    ws3.column_dimensions["A"].width=36; ws3.column_dimensions["B"].width=22
    ws3.column_dimensions["C"].width=42
    ws3.merge_cells("A1:C1")
    c=ws3.cell(1,1,f"DCF Valuation Summary — {data['ticker']}")
    c.font=Font(name="Arial",bold=True,size=13,color="FFFFFF"); c.fill=HDR
    c.alignment=Alignment(horizontal="center")
    r3=3
    scell(ws3,r3,1,"Terminal Value"); ws3.merge_cells(f"A{r3}:C{r3}"); r3+=1
    for lbl,val,fmt,note in [
        ("Final year FCF ($M)",         res["last_fcf"]/M,   '"$"#,##0.00',"FCF in last forecast year"),
        ("Terminal growth rate",         res["tgr"],          "0.0%",       "Perpetual growth (< WACC)"),
        ("WACC",                         res["wacc"],         "0.0%",       "Discount rate"),
        ("Nominal terminal value ($M)",  res["tv_nominal"]/M, '"$"#,##0.00',"FCF_last × (1+g) ÷ (WACC−g)"),
        ("Discount factor",              res["tv_df"],        "0.0000",     f"1÷(1+WACC)^{res['total_years']}"),
        ("PV of terminal value ($M)",    res["tv_pv"]/M,      '"$"#,##0.00',"TV discounted to today"),
        ("TV as % of enterprise value",  res["tv_pct"]/100,   "0.0%",       "If >75-80%, extend forecast"),
    ]:
        ws3.cell(r3,1,lbl).font=Font(name="Arial")
        ccell(ws3,r3,2,val,fmt)
        ws3.cell(r3,3,note).font=Font(name="Arial",color="6B6860",italic=True); r3+=1
    r3+=1
    scell(ws3,r3,1,"Equity Bridge"); ws3.merge_cells(f"A{r3}:C{r3}"); r3+=1
    for lbl,val,fmt,note in [
        ("PV of forecast FCFs ($M)",    res["pv_sum"]/M,     '"$"#,##0.00',"Sum of discounted FCFs"),
        ("+ PV of terminal value ($M)", res["tv_pv"]/M,      '"$"#,##0.00',"Discounted terminal value"),
        ("= Enterprise value ($M)",     res["ev"]/M,         '"$"#,##0.00',"PV of FCFs + PV of TV"),
        ("± Net cash / (debt) ($M)",    data["net_cash"]/M,  '"$"#,##0.00',"Cash asset; debt liability"),
        ("= Equity value ($M)",         res["equity_val"]/M, '"$"#,##0.00',"Enterprise value ± net cash"),
        ("÷ Shares outstanding (M)",    (data["shares"] or 0)/1e6,'#,##0.00',"Diluted shares"),
    ]:
        ws3.cell(r3,1,lbl).font=Font(name="Arial")
        ccell(ws3,r3,2,val,fmt)
        ws3.cell(r3,3,note).font=Font(name="Arial",color="6B6860",italic=True); r3+=1

    c=ws3.cell(r3,1,"= Intrinsic value per share")
    c.font=Font(name="Arial",bold=True,size=12)
    x=ws3.cell(r3,2,res["iv"]); x.font=Font(name="Arial",bold=True,size=14,color="1A5FB4")
    x.number_format='"$"#,##0.00'; x.fill=GRN; x.border=bdr; r3+=1

    ws3.cell(r3,1,"Price per share").font=Font(name="Arial")
    ccell(ws3,r3,2,data["price"],'"$"#,##0.00'); r3+=1

    ws3.cell(r3,1,"Upside / (premium)").font=Font(name="Arial")
    ux=ccell(ws3,r3,2,res["upside"]/100,"0.0%")
    ux.font=Font(name="Arial",bold=True,color=("2E7D32" if res["upside"]>0 else "C62828")); r3+=1

    verdict=("UNDERVALUED" if res["upside"]>15 else "OVERVALUED" if res["upside"]<-15 else "FAIRLY VALUED")
    ws3.cell(r3,1,"Verdict").font=Font(name="Arial")
    ws3.cell(r3,2,verdict).font=Font(name="Arial",bold=True)

    buf=io.BytesIO(); wb.save(buf); buf.seek(0)
    return buf

# ─────────────────────────────────────────────
#  STREAMLIT UI
# ─────────────────────────────────────────────

st.title("DCF Intrinsic Value Calculator")
st.markdown(
    "**Income statement approach** — Revenue → EBIT → NOPAT → +D&A → −Capex → −ΔNWC = FCF  \n"
    "Financial data fetched automatically via yfinance. You set the forward-looking assumptions."
)

# Step 1
st.subheader("Step 1 — Fetch company data")
col_t, col_b = st.columns([2, 1])
ticker_input = col_t.text_input("Ticker symbol", placeholder="e.g. AAPL", max_chars=10,
                                 label_visibility="collapsed").upper().strip()
fetch_clicked = col_b.button("Fetch data", type="primary", use_container_width=True)

if fetch_clicked and ticker_input:
    with st.spinner(f"Fetching {ticker_input} from Yahoo Finance..."):
        try:
            d = fetch_data(ticker_input)
            if d["price"] is None or d["shares"] is None or d["revenue"] is None:
                st.error("Could not retrieve key fields. Try a large-cap ticker like AAPL, MSFT, GOOGL.")
            else:
                st.session_state["data"] = d
                st.success(f"Loaded: **{d['company']}** ({d['ticker']}) — {d['sector']}, {d['industry']}")
        except Exception as e:
            st.error(f"Error: {e}")

if "data" not in st.session_state:
    st.info("Enter a ticker above and click **Fetch data** to begin.")
    st.stop()

data = st.session_state["data"]

m1,m2,m3,m4,m5,m6 = st.columns(6)
m1.metric("Current price",   f"${data['price']:.2f}")
m2.metric("Revenue (TTM)",   fmt(data["revenue"]))
m3.metric("EBIT (TTM)",      fmt(data["ebit"]))
m4.metric("Shares",          fmt(data["shares"]))
m5.metric("Total cash",      fmt(data["total_cash"]))
m6.metric("Net cash/(debt)", fmt(data["net_cash"]))

with st.expander("Historical metrics — pre-filled as defaults below", expanded=True):
    e1,e2,e3,e4,e5,e6 = st.columns(6)
    e1.metric("EBIT margin",   f"{data['ebit_margin']}%" if data['ebit_margin'] is not None else "N/A",
              help="Operating profit ÷ revenue. Ceiling is gross margin.")
    e2.metric("Gross margin",  f"{data['gross_margin']}%" if data['gross_margin'] is not None else "N/A",
              help="Gross profit ÷ revenue. Max possible EBIT margin.")
    e3.metric("D&A % of rev",  f"{data['da_pct']}%" if data['da_pct'] is not None else "N/A",
              help="Non-cash charge — added back to NOPAT.")
    e4.metric("Capex % of rev",f"{data['capex_pct']}%" if data['capex_pct'] is not None else "N/A",
              help="Real cash spent on PP&E.")
    e5.metric("NWC % of rev",  f"{data['nwc_pct']}%" if data['nwc_pct'] is not None else "N/A",
              help="ΔNWC consumes cash as revenue grows.")
    e6.metric("Tax rate",      f"{data['tax_rate']}%",
              help="Effective rate applied to EBIT → NOPAT.")

st.divider()

# Step 2
st.subheader("Step 2 — Valuation assumptions")

with st.expander("How FCF is derived each forecast year"):
    st.markdown("""
| Step | Formula | Explanation |
|---|---|---|
| **Revenue** | Prior year × (1 + growth rate) | Grows at your stage rate |
| **EBIT** | Revenue × EBIT margin % | Operating profit before interest & tax |
| **Tax** | EBIT × tax rate | Applied to convert to cash operating profit |
| **NOPAT** | EBIT − Tax | Net operating profit after tax |
| **+ D&A** | Revenue × D&A % | Non-cash charge, added back |
| **− Capex** | Revenue × Capex % | Real cash outflow for assets |
| **− ΔNWC** | Change in (Revenue × NWC %) | Cash tied up as business scales |
| **= FCF** | | Free cash flow to the firm |
    """)

st.markdown("**Global parameters**")
gc1,gc2,gc3 = st.columns(3)
wacc_in = gc1.number_input("WACC — discount rate (%)", 1.0, 30.0, 10.0, 0.1,
                            help="Weighted average cost of capital. Typical: 8–12%.")
tax_in  = gc2.number_input("Effective tax rate (%)", 0.0, 50.0,
                            float(data["tax_rate"] or 21), 0.5,
                            help="Applied to EBIT → NOPAT. US statutory is 21%.")
tgr_in  = gc3.number_input("Terminal growth rate (%)", 0.0, 8.0, 3.0, 0.1,
                            help="Perpetual FCF growth after all stages. Must be < WACC. Typically 2–3%.")

st.markdown("**Growth stages**")
if "num_stages" not in st.session_state:
    st.session_state["num_stages"] = 2
bc1,bc2,_ = st.columns([1,1,4])
if bc1.button("+ Add stage"):
    st.session_state["num_stages"] = min(5, st.session_state["num_stages"] + 1)
if bc2.button("− Remove last"):
    st.session_state["num_stages"] = max(1, st.session_state["num_stages"] - 1)

default_labels = ["High growth","Transition","Mature","Slowdown","Decline"]
default_revg   = [12, 6, 4, 3, 2]
def_ebitm = data["ebit_margin"]  or 20.0
def_da    = data["da_pct"]       or 4.0
def_capex = data["capex_pct"]    or 4.0
def_nwc   = data["nwc_pct"]      or 10.0

stages = []
for i in range(st.session_state["num_stages"]):
    st.markdown(f"**Stage {i+1}**")
    s1,s2,s3,s4,s5,s6,s7 = st.columns(7)
    stages.append({
        "label":       s1.text_input("Label",          default_labels[i],        key=f"lbl{i}"),
        "years":   int(s2.number_input("Years",     1, 20, 5, 1,                  key=f"yrs{i}")),
        "rev_growth":  s3.number_input("Rev growth %", value=float(default_revg[i]), step=0.5, key=f"rg{i}",
                                        help="Annual revenue growth in this stage."),
        "ebit_margin": s4.number_input("EBIT margin %", value=def_ebitm,          step=0.5, key=f"em{i}",
                                        help="EBIT ÷ Revenue. Can't exceed gross margin."),
        "da_pct":      s5.number_input("D&A % rev",     value=def_da,             step=0.1, key=f"da{i}",
                                        help="Non-cash charge, added back to NOPAT."),
        "capex_pct":   s6.number_input("Capex % rev",   value=def_capex,          step=0.1, key=f"cx{i}",
                                        help="Cash spent on PP&E — real outflow."),
        "nwc_pct":     s7.number_input("NWC % rev",     value=def_nwc,            step=0.1, key=f"nw{i}",
                                        help="ΔNWC = cash absorbed as revenue grows."),
    })

st.divider()

# Run
if st.button("Run DCF valuation", type="primary"):
    if tgr_in >= wacc_in:
        st.error("Terminal growth rate must be less than WACC.")
        st.stop()
    with st.spinner("Calculating..."):
        res = run_dcf(data, stages, wacc_in/100, tgr_in/100, tax_in/100)
    st.session_state["res"]    = res
    st.session_state["stages_snap"] = stages

if "res" not in st.session_state:
    st.stop()

res    = st.session_state["res"]
stages = st.session_state["stages_snap"]

# ── RESULTS ──────────────────────────────────────────────────────
st.divider()
up = res["upside"]
v1,v2,v3,v4 = st.columns(4)
v1.metric("Intrinsic value per share", f"${res['iv']:.2f}")
v2.metric("Price per share",           f"${data['price']:.2f}")
v3.metric("Upside / (premium)",        f"{'+' if up>=0 else ''}{up:.1f}%")
if up > 15:   v4.success("✓ UNDERVALUED")
elif up < -15: v4.error("✗ OVERVALUED")
else:          v4.warning("~ FAIRLY VALUED")

# FCF table
import pandas as pd
st.subheader("Step 3 — Income statement build-up & FCF projection")
st.caption("Each row: Revenue → EBIT → Tax → NOPAT → +D&A → −Capex → −ΔNWC → FCF → discounted to today")
rows = []
for yr in res["year_rows"]:
    rows.append({
        "Year":      f"Yr {yr['year']}",
        "Stage":     yr["stage"],
        "Revenue":   fmt(yr["rev"]),
        "Rev g%":    f"{yr['rev_g']:.1f}%",
        "EBIT":      fmt(yr["ebit"]),
        "Margin":    f"{yr['ebit_m']:.1f}%",
        "Tax":       f"({fmt(yr['tax_amt'])})",
        "NOPAT":     fmt(yr["nopat"]),
        "+D&A":      fmt(yr["da"]),
        "−Capex":    f"({fmt(yr['capex'])})",
        "−ΔNWC":     f"({fmt(yr['delta_nwc'])})",
        "FCF":       fmt(yr["fcf"]),
        "Disc.f":    f"{yr['df']:.4f}",
        "PV(FCF)":   fmt(yr["pv"]),
    })
st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
st.markdown(f"**Sum of PV(FCF): {fmt(res['pv_sum'])}**")

# Terminal value
st.subheader("Step 4 — Terminal value")
st.markdown(f"""
**Gordon Growth Model:** TV = FCF_last × (1+g) ÷ (WACC−g)

| Item | Value | Explanation |
|---|---|---|
| Final year FCF | {fmt(res['last_fcf'])} | FCF in year {res['total_years']} |
| Calculation | {fmt(res['last_fcf'])} × (1+{res['tgr']*100:.1f}%) ÷ ({res['wacc']*100:.1f}%−{res['tgr']*100:.1f}%) | Gordon Growth |
| Nominal terminal value | {fmt(res['tv_nominal'])} | Before discounting |
| Discount factor | {res['tv_df']:.4f} | 1÷(1+{res['wacc']*100:.1f}%)^{res['total_years']} |
| **PV of terminal value** | **{fmt(res['tv_pv'])}** | Discounted to today |
| TV % of enterprise value | {res['tv_pct']:.1f}% | {'⚠️ Consider longer forecast' if res['tv_pct']>75 else 'Within normal range'} |
""")

# Equity bridge
st.subheader("Step 5 — Equity bridge to intrinsic value")
nc = data["net_cash"]
st.markdown(f"""
| Item | Value | Explanation |
|---|---|---|
| PV of forecast FCFs | {fmt(res['pv_sum'])} | Sum of all discounted FCFs |
| + PV of terminal value | {fmt(res['tv_pv'])} | Discounted terminal value |
| = Enterprise value | {fmt(res['ev'])} | Total business value |
| ± Net cash / (debt) | {fmt(nc)} | Cash adds; debt subtracts |
| = Equity value | {fmt(res['equity_val'])} | Value belonging to shareholders |
| ÷ Shares outstanding | {fmt(data['shares'])} | Diluted share count |
| **= Intrinsic value per share** | **${res['iv']:.2f}** | vs. ${data['price']:.2f} market price |
""")

# Sensitivity
st.subheader("Step 6 — Sensitivity analysis")
st.caption("Intrinsic value per share across WACC × terminal growth rate combinations. ★ = your inputs.")
sens_rows = []
for wi,w in enumerate(res["sens_wacc"]):
    row = {"WACC \\ TGR": f"{'★ ' if abs(w - res['wacc']*100)<0.01 else ''}{w:.1f}%"}
    for gi,g in enumerate(res["sens_tgr"]):
        iv_s = res["sens_grid"][wi][gi]
        col_label = f"{'★' if abs(g - res['tgr']*100)<0.01 else ''}{g:.1f}%"
        row[col_label] = f"${iv_s:.2f}" if iv_s else "N/A"
    sens_rows.append(row)
st.dataframe(pd.DataFrame(sens_rows), use_container_width=True, hide_index=True)

# Export
st.divider()
excel_buf = build_excel(data, stages, res)
st.download_button(
    label="⬇️ Export to Excel",
    data=excel_buf,
    file_name=f"DCF_{data['ticker']}.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    type="primary",
)
