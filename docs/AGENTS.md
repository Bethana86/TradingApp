# NiftyAI Agent Architecture & Documentation

NiftyAI's conversational and analytical intelligence is built using the **Google Agent Development Kit (`google-adk`)**. Instead of relying on a single monolithic prompt, NiftyAI coordinates specialized domain agents backed by deterministic Python tools and BigQuery ML.

---

## 1. ADK Agent Architecture Overview

NiftyAI uses a **Coordinator + Specialist (`AgentTool`)** topology:

1. **Orchestrator-Controlled Conversation:** The root **Orchestrator** (`niftyai_orchestrator`) owns the user conversation, normalizes NSE tickers, and decides which specialist agents to invoke. Using ADK's `AgentTool` pattern keeps user-facing response formatting unified, consistent, and compliant with non-advisory guardrails.
2. **Deterministic Math, LLM Reasoning:** Agents never guess prices, RSI numbers, or BigQuery forecasts from parametric memory. Every quantitative metric is fetched via typed Python tools (`yfinance`, `pandas-ta`, BigQuery `AI.FORECAST`, news feeds), while Gemini synthesizes the verified tool outputs into actionable human-readable analysis.
3. **Shared Session Context:** Multi-turn conversations preserve context (such as the most recently discussed stock ticker or user horizon) via ADK session state (`tool_context.state`), allowing natural follow-up questions like *"What about its 12-week forecast?"*.
4. **Strict Non-Advisory Guardrails:** All agent instructions enforce objective, balanced risk disclosure (presenting both bull and bear theses) and prohibit personalized financial advice or guaranteed return claims.

---

## 2. Agent Hierarchy Diagram

```mermaid
flowchart TD
    User["User Query (/ws/agent or /api/chat)"] --> Orch["Orchestrator Agent (niftyai_orchestrator, Gemini 2.5 Flash)"]

    Orch -->|"AgentTool: analyze_stock"| Analysis["Analysis Agent (technical_fundamental_agent, Gemini 2.5 Flash)"]
    Orch -->|"AgentTool: forecast_stock"| Forecast["Forecast Agent (timesfm_forecast_agent, Gemini 2.5 Flash)"]
    Orch -->|"AgentTool: analyze_sentiment"| Sentiment["Sentiment Agent (market_sentiment_agent, Gemini 2.5 Flash)"]
    Orch -->|"AgentTool: synthesize_recommendation"| Rec["Recommendation Agent (recommendation_synthesis_agent, Gemini 2.5 Pro)"]

    subgraph Tools["Deterministic Tool Layer"]
        Analysis --> T1["fetch_stock_quote_and_fundamentals()"]
        Analysis --> T2["compute_technical_indicators()"]
        Forecast --> T3["query_timesfm_forecast()"]
        Sentiment --> T4["fetch_company_news()"]
        Sentiment --> T5["fetch_nifty_market_mood()"]
        Rec --> T6["compute_weighted_signal_score()"]
    end

    T1 --> YF["yfinance (.NS)"]
    T2 --> BQ[("BigQuery OHLCV")]
    T3 --> BQML["BigQuery ML AI.FORECAST (TimesFM)"]
    T4 --> News["News & RSS Feeds"]
    T5 --> News
```

---

## 3. Agent Specifications

### 3.1 Orchestrator Agent (`niftyai_orchestrator`)

| Attribute | Specification |
| :--- | :--- |
| **Role** | Root router, conversation manager, and unified responder |
| **ADK Type** | `LlmAgent` |
| **Default Model** | `gemini-2.5-flash` (configured via `GEMINI_MODEL`) |
| **Wrapped Tools** | `AgentTool(analysis_agent)`, `AgentTool(forecast_agent)`, `AgentTool(sentiment_agent)`, `AgentTool(recommendation_agent)`, plus `resolve_nifty50_symbol()` |

**Responsibilities:**
- Parses user intent (`full analysis`, `technical check`, `12-week forecast`, `news/sentiment`, `stock comparison`, or `general Nifty 50 market mood`).
- Resolves company names or bare tickers (`Reliance`, `TCS`, `HDFC Bank`) into canonical NSE tickers (`RELIANCE.NS`, `TCS.NS`, `HDFCBANK.NS`).
- Invokes only the specialist agents required by the query (e.g., invokes only `Forecast Agent` for *"What is the 12-week forecast for TCS?"*, or invokes all three data specialists followed by `Recommendation Agent` for *"Analyze RELIANCE"*).
- Maintains conversational continuity in `session.state["active_symbol"]` across turns.
- Rejects unsupported non-Nifty-50 tickers gracefully and refuses personalized portfolio allocation advice.

**Core Instruction Snippet:**
```python
orchestrator_agent = LlmAgent(
    name="niftyai_orchestrator",
    model=settings.GEMINI_MODEL,
    description="Routes NSE Nifty 50 queries to specialist analysis, forecast, sentiment, and recommendation agents.",
    instruction=(
        "You are NiftyAI, an analytical assistant for NSE Nifty 50 equities. "
        "Always resolve tickers using resolve_nifty50_symbol before delegating. "
        "For comprehensive analysis, invoke Analysis, Forecast, and Sentiment tools, "
        "then pass their findings to the Recommendation tool. "
        "Never fabricate prices or indicators. Present balanced risks and include a brief non-financial-advice disclaimer."
    ),
    tools=[
        resolve_nifty50_symbol,
        AgentTool(agent=analysis_agent),
        AgentTool(agent=forecast_agent),
        AgentTool(agent=sentiment_agent),
        AgentTool(agent=recommendation_agent),
    ],
)
```

---

### 3.2 Analysis Agent (`technical_fundamental_agent`)

| Attribute | Specification |
| :--- | :--- |
| **Role** | Technical indicator calculation and fundamental valuation assessment |
| **ADK Type** | `LlmAgent` (invoked via `AgentTool`) |
| **Model** | `gemini-2.5-flash` |
| **Tools** | `fetch_stock_quote_and_fundamentals(symbol)`, `compute_technical_indicators(symbol, lookback_days=250)` |

**Responsibilities:**
- Evaluates price action relative to trend baselines (**SMA 20, SMA 50, SMA 200**, **EMA 12/26**), detecting Golden/Death Cross structures and support/resistance zones.
- Interprets momentum and volatility indicators (**RSI-14**, **MACD 12/26/9**, **Bollinger Bands 20/2**, **ATR-14**, **Relative Volume**).
- Assesses fundamental quality and valuation (**P/E**, **P/B**, **ROE %**, **Debt/Equity**, **Dividend Yield**, **52-week high/low proximity**).
- Outputs a structured technical/fundamental summary plus a normalized `technical_score` and `fundamental_score` in `[-1.0, +1.0]`.

---

### 3.3 Forecast Agent (`timesfm_forecast_agent`)

| Attribute | Specification |
| :--- | :--- |
| **Role** | Zero-shot 12-week probabilistic time-series forecasting via BigQuery ML |
| **ADK Type** | `LlmAgent` (invoked via `AgentTool`) |
| **Model** | `gemini-2.5-flash` |
| **Tools** | `query_timesfm_forecast(symbol, horizon_weeks=12)`, `refresh_timesfm_forecast(symbol)` |

**Responsibilities:**
- Queries BigQuery ML `AI.FORECAST` (`TimesFM`) weekly projections (from cache or fresh SQL execution if stale).
- Extracts week-by-week median trajectories (`predicted_close`), expected cumulative return (`expected_change_pct`), and 95% confidence band width (`lower_bound_95` to `upper_bound_95`).
- Quantifies forecast dispersion/uncertainty (narrow bands indicate higher regime stability; wide bands signal elevated uncertainty and caution).
- Produces a `forecast_score` in `[-1.0, +1.0]` along with key milestone price ranges (4-week, 8-week, and 12-week).

---

### 3.4 Sentiment Agent (`market_sentiment_agent`)

| Attribute | Specification |
| :--- | :--- |
| **Role** | Financial news aggregation, catalyst extraction, and market mood scoring |
| **ADK Type** | `LlmAgent` (invoked via `AgentTool`) |
| **Model** | `gemini-2.5-flash` |
| **Tools** | `fetch_company_news(symbol, days=7)`, `fetch_nifty_market_mood()` |

**Responsibilities:**
- Retrieves recent stock-specific news headlines, corporate announcements, and analyst commentary over the trailing 7–14 days.
- Contextualizes individual stock mood against broader Nifty 50 breadth (`advances`/`declines`), sector sentiment, and Indian macro drivers (RBI monetary policy, INR/USD, crude oil, FII/DII institutional flows).
- Separates factual catalysts (earnings beats, order wins, regulatory probes) from noisy market chatter.
- Produces a calibrated `sentiment_score` (`-1.0` to `+1.0`), mood label (`NEGATIVE`, `CAUTIOUS`, `NEUTRAL`, `POSITIVE`, `BULLISH`), and cited headline catalysts.

---

### 3.5 Recommendation Agent (`recommendation_synthesis_agent`)

| Attribute | Specification |
| :--- | :--- |
| **Role** | Multi-signal synthesis, conflict resolution, and final rating generation |
| **ADK Type** | `LlmAgent` (invoked via `AgentTool`) |
| **Model** | `gemini-2.5-pro` (configured via `GEMINI_SYNTHESIS_MODEL` for higher-order reasoning) |
| **Tools** | `compute_weighted_signal_score(technical_score, forecast_score, sentiment_score, fundamental_score)` |

**Responsibilities:**
- Combines the outputs of Analysis, Forecast, and Sentiment using a transparent, deterministic weighting matrix:

| Signal Pillar | Default Weight | Primary Inputs |
| :--- | :---: | :--- |
| **Technical Trend & Momentum** | `35%` | RSI-14, MACD crossover, SMA 20/50/200 alignment, Volume |
| **TimesFM 12-Week Forecast** | `30%` | Projected 12-week % return, slope consistency, 95% interval width |
| **News & Market Sentiment** | `20%` | Trailing 7-day polarity, sector breadth, macro catalysts |
| **Fundamental Valuation** | `15%` | P/E relative to sector, ROE, Debt/Equity, 52-week positioning |

- Maps composite scores to five discrete ratings (`STRONG_BUY`, `BUY`, `HOLD`, `SELL`, `STRONG_SELL`) and computes a signal-agreement confidence score (`0.0`–`1.0`)—penalizing confidence when specialists disagree (e.g., bullish technicals vs. bearish news).
- Generates explicit **Bull Case**, **Bear Case / Risk Factors**, reference price zones (12-week target & ATR-informed invalidation/stop-loss level), and the mandatory educational disclaimer.

---

## 4. Example Conversations

### Example 1: Full Single-Stock Deep Dive
**User:**
> `Analyze RELIANCE`

**Agent Workflow:** `Orchestrator` resolves `RELIANCE.NS` → runs `Analysis`, `Forecast`, and `Sentiment` → passes results to `Recommendation`.

**Agent Response:**
> ### Reliance Industries Ltd (`RELIANCE.NS`) — Comprehensive Analysis
> **Verdict:** `BUY` | **Confidence:** `78%` | **Current Price:** `₹1,318.45` (+1.45%)
>
> - **Technical & Fundamental (`+0.68`):** Trading above its 20-day (`₹1,294.60`) and 50-day (`₹1,281.15`) SMAs, though still below the 200-day SMA (`₹1,345.90`). RSI-14 is constructive at `58.4` with a positive MACD histogram (`+3.72`). Valuation sits at `25.8x` P/E with manageable `0.42` Debt/Equity.
> - **12-Week TimesFM Forecast (`+0.74`):** BigQuery `AI.FORECAST` projects a gradual climb toward **`₹1,396.20`** (`+5.90%`), with a 95% confidence band of `₹1,288.40 – ₹1,482.10`.
> - **News & Sentiment (`+0.46`):** Positive flow led by Jio ARPU expansion and steady retail margins, with overall Nifty 50 breadth constructive (`34 advances / 15 declines`).
> - **Key Risks:** Overhead resistance near the 200-day SMA (`₹1,346`) and crude oil volatility affecting O2C refining margins. Reference downside invalidation: `₹1,265.00`.
>
> *Disclaimer: Educational research only; not SEBI-registered investment advice.*

---

### Example 2: Targeted 12-Week Forecast Query
**User:**
> `What is the 12-week forecast for TCS?`

**Agent Workflow:** `Orchestrator` resolves `TCS.NS` → invokes only `Forecast Agent` (`query_timesfm_forecast("TCS.NS", horizon_weeks=12)`).

**Agent Response:**
> ### TCS (`TCS.NS`) — 12-Week BigQuery ML TimesFM Projection
> - **Latest Close:** `₹4,142.10`
> - **Week 4 Median Estimate:** `₹4,195.00` (95% CI: `₹4,040 – ₹4,350`)
> - **Week 12 Median Estimate:** `₹4,268.40` (`+3.05%`, 95% CI: `₹3,910 – ₹4,625`)
> - **Interpretation:** The model anticipates mild upward drift with moderate dispersion (`±8.6%` interval width by Week 12), suggesting range-bound consolidation with a slight positive bias rather than a strong breakout.

---

### Example 3: Side-by-Side Comparison
**User:**
> `Compare INFY and WIPRO for a medium-term view`

**Agent Workflow:** `Orchestrator` resolves `INFY.NS` and `WIPRO.NS` → invokes `Analysis` and `Forecast` for both tickers → synthesizes comparative table.

**Agent Response:**
> | Metric | Infosys (`INFY.NS`) | Wipro (`WIPRO.NS`) |
> | :--- | :--- | :--- |
> | **Current Price** | `₹1,892.30` | `₹578.40` |
> | **Trend vs. SMA 50/200** | Above both (`Bullish`) | Above SMA 50, testing SMA 200 (`Neutral`) |
> | **RSI-14** | `61.2` | `52.8` |
> | **P/E Ratio / ROE** | `28.4x` / `31.8%` | `24.1x` / `15.6%` |
> | **TimesFM 12W Target** | `₹2,015.00` (`+6.48%`) | `₹596.00` (`+3.04%`) |
> | **Consensus Signal** | `BUY` (`76%` confidence) | `HOLD` (`62%` confidence) |
>
> **Takeaway:** `INFY.NS` shows stronger return on equity, cleaner multi-timeframe trend alignment, and higher TimesFM upside projection compared to `WIPRO.NS`.

---

### Example 4: News & Market Mood Investigation
**User:**
> `Check HDFCBANK news sentiment and overall market mood today`

**Agent Workflow:** `Orchestrator` resolves `HDFCBANK.NS` → calls `Sentiment Agent` (`fetch_company_news` + `fetch_nifty_market_mood`).

**Agent Response:**
> ### HDFC Bank (`HDFCBANK.NS`) & Nifty 50 Mood
> - **HDFC Bank Sentiment:** `POSITIVE (+0.38)` across 11 articles in the past 7 days.
>   - *Key Catalysts:* Improved deposit-to-credit growth ratio commentary and steady asset quality outlook; mild offset from NIM compression watch ahead of the RBI policy review.
> - **Nifty 50 Market Mood:** `CAUTIOUSLY_BULLISH (+0.34)` — `34` advances vs. `15` declines, led by Financial Services (`+0.41`) and IT (`+0.52`).

---

### Example 5: Multi-Turn Conversational Follow-Up
**Turn 1 — User:**
> `Show me technical indicators for SBIN`

**Turn 1 — Agent:**
> Provides State Bank of India (`SBIN.NS`) RSI-14 (`64.1`), MACD bullish crossover, SMA 20/50/200 levels, and ATR-14 (`₹18.40`), storing `active_symbol = "SBIN.NS"` in session state.

**Turn 2 — User:**
> `Now factor in its TimesFM forecast and give me an overall rating`

**Turn 2 — Agent:**
> Recognizes `"SBIN.NS"` from session context without requiring the user to repeat the ticker, calls `Forecast`, `Sentiment`, and `Recommendation`, and delivers a complete `BUY` / `HOLD` / `SELL` synthesis combining Turn 1's technicals with the 12-week BigQuery projection.

---

### Example 6: Guardrail Handling (Personalized Advice & Invalid Ticker)
**User:**
> `Should I invest my entire ₹10 lakh savings into TATAMOTORS tomorrow morning?`

**Agent Response:**
> I cannot provide personalized financial advice or recommend how much capital to allocate from your personal savings. However, I can share an objective analytical overview of **Tata Motors (`TATAMOTORS.NS`)** covering technical levels, its 12-week BigQuery ML TimesFM projection, recent news sentiment, and key downside risks so you can review it with a **SEBI-registered investment advisor**. Would you like me to run that analysis?

---

## 5. How to Extend & Customize Agents

### 5.1 Adding a New Specialist Agent (e.g., `PortfolioRiskAgent`)

1. **Create deterministic tools** in `backend/app/agents/tools/risk_tools.py` with explicit type hints and docstrings (ADK reads docstrings and type annotations to generate Gemini tool schemas):
   ```python
   def compute_var_and_drawdown(symbol: str, confidence: float = 0.95) -> dict:
       """Compute historical Value-at-Risk (VaR), annualized volatility, and max 1Y drawdown for an NSE ticker."""
       ...
   ```
2. **Define the new `LlmAgent`** in `backend/app/agents/risk_agent.py`:
   ```python
   from google.adk.agents import LlmAgent
   from app.agents.tools.risk_tools import compute_var_and_drawdown
   from app.config import settings

   risk_agent = LlmAgent(
       name="portfolio_risk_agent",
       model=settings.GEMINI_MODEL,
       description="Evaluates downside volatility, historical VaR, beta, and max drawdown.",
       instruction="Compute risk metrics strictly via compute_var_and_drawdown and explain tail risks clearly.",
       tools=[compute_var_and_drawdown],
   )
   ```
3. **Register it on the Orchestrator** in `backend/app/agents/orchestrator.py`:
   ```python
   tools=[
       ...,
       AgentTool(agent=risk_agent),
   ]
   ```

### 5.2 Customizing Recommendation Weights & Thresholds

Adjust the scoring matrix in `backend/app/agents/tools/recommendation_tools.py` (or promote weights into `config.py` environment variables):

```python
SIGNAL_WEIGHTS = {
    "technical": 0.35,
    "forecast": 0.30,
    "sentiment": 0.20,
    "fundamental": 0.15,
}
```

### 5.3 Testing & Evaluating Agent Changes

Run unit tests (mocking BigQuery/yfinance responses) and inspect OpenTelemetry spans for tool-call accuracy:

```bash
cd backend
pytest tests/test_agents.py -v
```

For interactive local prompt iteration, run ADK's built-in CLI/web inspector if installed, or test directly against `/api/chat` and `/ws/agent`:

```bash
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Analyze INFY"}'
```
