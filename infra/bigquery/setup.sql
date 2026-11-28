-- ==============================================================================
-- NiftyAI - Google BigQuery Schema, Tables, Views & ML Reference Queries
-- ==============================================================================
-- Region: asia-south1 (Mumbai)
-- Execute DDL via:
--   bq --project_id=<PROJECT_ID> --location=asia-south1 query \
--     --use_legacy_sql=false < infra/bigquery/setup.sql
-- ==============================================================================

-- ------------------------------------------------------------------------------
-- 1. Dataset / Schema Creation
-- ------------------------------------------------------------------------------
CREATE SCHEMA IF NOT EXISTS niftyai
OPTIONS (
  location = 'asia-south1',
  description = 'NiftyAI Indian Stock Market (NSE Nifty 50) analytics, fundamentals, sentiment, and ML forecasts'
);

-- ------------------------------------------------------------------------------
-- 2. Core Tables
-- ------------------------------------------------------------------------------

-- Daily OHLCV prices and precomputed technical indicators for Nifty 50 symbols
CREATE TABLE IF NOT EXISTS niftyai.stock_prices (
  symbol STRING NOT NULL OPTIONS (description = 'NSE ticker symbol with .NS suffix (e.g., RELIANCE.NS)'),
  date DATE NOT NULL OPTIONS (description = 'NSE trading session date (IST)'),
  open FLOAT64 OPTIONS (description = 'Session opening price in INR'),
  high FLOAT64 OPTIONS (description = 'Session intraday high price in INR'),
  low FLOAT64 OPTIONS (description = 'Session intraday low price in INR'),
  close FLOAT64 OPTIONS (description = 'Session closing price in INR'),
  adj_close FLOAT64 OPTIONS (description = 'Split/dividend adjusted close price in INR'),
  volume INT64 OPTIONS (description = 'Total traded share volume'),
  daily_return FLOAT64 OPTIONS (description = 'Daily percentage return relative to prior close'),
  sma_20 FLOAT64 OPTIONS (description = '20-day Simple Moving Average of close price'),
  sma_50 FLOAT64 OPTIONS (description = '50-day Simple Moving Average of close price'),
  rsi_14 FLOAT64 OPTIONS (description = '14-day Relative Strength Index (0-100)'),
  currency STRING OPTIONS (description = 'Trading currency code (INR)'),
  ingested_at TIMESTAMP NOT NULL OPTIONS (description = 'UTC timestamp when record was loaded/merged')
)
PARTITION BY DATE_TRUNC(date, MONTH)
CLUSTER BY symbol, date
OPTIONS (
  description = 'Historical and daily EOD OHLCV market data and technical indicators for Nifty 50 stocks'
);

-- Fundamental valuation & financial health snapshots
CREATE TABLE IF NOT EXISTS niftyai.stock_fundamentals (
  symbol STRING NOT NULL OPTIONS (description = 'NSE ticker symbol with .NS suffix'),
  as_of_date DATE NOT NULL OPTIONS (description = 'Snapshot effective date'),
  company_name STRING OPTIONS (description = 'Registered company name'),
  sector STRING OPTIONS (description = 'NSE/GICS sector classification'),
  industry STRING OPTIONS (description = 'Industry sub-classification'),
  market_cap FLOAT64 OPTIONS (description = 'Market capitalization in INR'),
  pe_ratio FLOAT64 OPTIONS (description = 'Trailing Price-to-Earnings ratio'),
  forward_pe FLOAT64 OPTIONS (description = 'Forward Price-to-Earnings ratio'),
  pb_ratio FLOAT64 OPTIONS (description = 'Price-to-Book ratio'),
  roe FLOAT64 OPTIONS (description = 'Return on Equity (decimal)'),
  roce FLOAT64 OPTIONS (description = 'Return on Capital Employed (decimal)'),
  debt_to_equity FLOAT64 OPTIONS (description = 'Total Debt to Equity ratio'),
  dividend_yield FLOAT64 OPTIONS (description = 'Annualized dividend yield (decimal)'),
  eps FLOAT64 OPTIONS (description = 'Trailing 12-month Earnings Per Share in INR'),
  beta FLOAT64 OPTIONS (description = 'Historical beta relative to Nifty 50'),
  fifty_two_week_high FLOAT64 OPTIONS (description = '52-week high price in INR'),
  fifty_two_week_low FLOAT64 OPTIONS (description = '52-week low price in INR'),
  updated_at TIMESTAMP NOT NULL OPTIONS (description = 'UTC timestamp of fundamental snapshot')
)
PARTITION BY DATE_TRUNC(as_of_date, MONTH)
CLUSTER BY sector, symbol
OPTIONS (
  description = 'Company valuation multiples and financial ratios for Nifty 50 constituents'
);

-- News & social market sentiment records scored per symbol
CREATE TABLE IF NOT EXISTS niftyai.sentiment_scores (
  sentiment_id STRING NOT NULL OPTIONS (description = 'Deterministic hash or UUID for deduplication'),
  symbol STRING NOT NULL OPTIONS (description = 'NSE ticker symbol with .NS suffix'),
  published_at TIMESTAMP NOT NULL OPTIONS (description = 'UTC publication timestamp of article/signal'),
  trade_date DATE NOT NULL OPTIONS (description = 'Mapped NSE trading date (IST)'),
  source STRING OPTIONS (description = 'News publisher or data feed source'),
  headline STRING OPTIONS (description = 'News headline or summary text'),
  sentiment_label STRING OPTIONS (description = 'Discrete polarity label: BULLISH, NEUTRAL, or BEARISH'),
  sentiment_score FLOAT64 OPTIONS (description = 'Continuous sentiment polarity score in [-1.0, 1.0]'),
  confidence FLOAT64 OPTIONS (description = 'Model confidence score in [0.0, 1.0]'),
  model_name STRING OPTIONS (description = 'NLP/LLM model identifier used for scoring'),
  ingested_at TIMESTAMP NOT NULL OPTIONS (description = 'UTC ingestion timestamp')
)
PARTITION BY trade_date
CLUSTER BY symbol, sentiment_label
OPTIONS (
  description = 'Financial news and market sentiment scores linked to Nifty 50 symbols'
);

-- Persisted price & signal forecasts generated by TimesFM / ARIMA_PLUS / TabFM
CREATE TABLE IF NOT EXISTS niftyai.forecasts (
  forecast_id STRING NOT NULL OPTIONS (description = 'Unique identifier for symbol + run_date + target_date + model'),
  symbol STRING NOT NULL OPTIONS (description = 'NSE ticker symbol with .NS suffix'),
  forecast_run_date DATE NOT NULL OPTIONS (description = 'Date when forecast batch executed (IST)'),
  target_date DATE NOT NULL OPTIONS (description = 'Future trading date being predicted'),
  horizon_days INT64 NOT NULL OPTIONS (description = 'Forecast step offset in days from forecast_run_date'),
  model_name STRING NOT NULL OPTIONS (description = 'Forecasting model identifier (e.g., TimesFM-2.5, ARIMA_PLUS, TabFM)'),
  predicted_close FLOAT64 NOT NULL OPTIONS (description = 'Point prediction for closing price in INR'),
  prediction_lower_bound FLOAT64 OPTIONS (description = 'Lower prediction interval bound in INR'),
  prediction_upper_bound FLOAT64 OPTIONS (description = 'Upper prediction interval bound in INR'),
  confidence_level FLOAT64 OPTIONS (description = 'Confidence level of prediction interval (e.g., 0.95)'),
  signal STRING OPTIONS (description = 'Derived trading signal: BUY, HOLD, or SELL'),
  created_at TIMESTAMP NOT NULL OPTIONS (description = 'UTC creation timestamp')
)
PARTITION BY forecast_run_date
CLUSTER BY symbol, model_name, target_date
OPTIONS (
  description = 'Stored AI/ML price forecasts, confidence intervals, and trading signals'
);

-- ------------------------------------------------------------------------------
-- 3. Analytical & API Serving Views
-- ------------------------------------------------------------------------------

-- Latest trading session snapshot with day-over-day price change per symbol
CREATE OR REPLACE VIEW niftyai.v_latest_prices AS
WITH lagged AS (
  SELECT
    symbol,
    date,
    open,
    high,
    low,
    close,
    adj_close,
    volume,
    daily_return,
    sma_20,
    sma_50,
    rsi_14,
    currency,
    ingested_at,
    LAG(close) OVER (PARTITION BY symbol ORDER BY date ASC) AS prev_close
  FROM niftyai.stock_prices
)
SELECT
  symbol,
  date AS latest_date,
  open,
  high,
  low,
  close,
  adj_close,
  prev_close,
  ROUND(close - prev_close, 2) AS price_change,
  ROUND(SAFE_DIVIDE(close - prev_close, prev_close) * 100, 2) AS price_change_pct,
  volume,
  daily_return,
  sma_20,
  sma_50,
  rsi_14,
  currency,
  ingested_at
FROM lagged
QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) = 1;

-- Unified stock overview joining latest price, fundamentals, 7d sentiment, and latest forecast
CREATE OR REPLACE VIEW niftyai.v_stock_summary AS
WITH latest_fundamentals AS (
  SELECT *
  FROM niftyai.stock_fundamentals
  QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY as_of_date DESC) = 1
),
recent_sentiment AS (
  SELECT
    symbol,
    ROUND(AVG(sentiment_score), 4) AS avg_sentiment_7d,
    COUNT(*) AS sentiment_articles_7d,
    COUNTIF(sentiment_label = 'BULLISH') AS bullish_count_7d,
    COUNTIF(sentiment_label = 'BEARISH') AS bearish_count_7d
  FROM niftyai.sentiment_scores
  WHERE trade_date >= DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL 7 DAY)
  GROUP BY symbol
),
latest_forecast AS (
  SELECT
    symbol,
    forecast_run_date,
    target_date AS next_target_date,
    model_name AS forecast_model,
    predicted_close,
    prediction_lower_bound,
    prediction_upper_bound,
    signal AS ai_signal
  FROM niftyai.forecasts
  WHERE target_date >= CURRENT_DATE('Asia/Kolkata')
  QUALIFY ROW_NUMBER() OVER (
    PARTITION BY symbol
    ORDER BY forecast_run_date DESC, target_date ASC
  ) = 1
)
SELECT
  p.symbol,
  f.company_name,
  f.sector,
  f.industry,
  p.latest_date,
  p.close AS current_price,
  p.prev_close,
  p.price_change,
  p.price_change_pct,
  p.volume,
  p.sma_20,
  p.sma_50,
  p.rsi_14,
  f.market_cap,
  f.pe_ratio,
  f.pb_ratio,
  f.roe,
  f.dividend_yield,
  f.fifty_two_week_high,
  f.fifty_two_week_low,
  COALESCE(s.avg_sentiment_7d, 0.0) AS avg_sentiment_7d,
  COALESCE(s.sentiment_articles_7d, 0) AS sentiment_articles_7d,
  COALESCE(s.bullish_count_7d, 0) AS bullish_count_7d,
  COALESCE(s.bearish_count_7d, 0) AS bearish_count_7d,
  fc.forecast_run_date,
  fc.next_target_date,
  fc.forecast_model,
  fc.predicted_close,
  ROUND(SAFE_DIVIDE(fc.predicted_close - p.close, p.close) * 100, 2) AS forecast_upside_pct,
  fc.prediction_lower_bound,
  fc.prediction_upper_bound,
  fc.ai_signal
FROM niftyai.v_latest_prices p
LEFT JOIN latest_fundamentals f USING (symbol)
LEFT JOIN recent_sentiment s USING (symbol)
LEFT JOIN latest_forecast fc USING (symbol);

-- Backtest view evaluating stored forecasts against realized closing prices
CREATE OR REPLACE VIEW niftyai.v_forecast_accuracy AS
SELECT
  fc.forecast_id,
  fc.symbol,
  fc.model_name,
  fc.forecast_run_date,
  fc.target_date,
  fc.horizon_days,
  fc.signal,
  base.close AS baseline_close,
  fc.predicted_close,
  fc.prediction_lower_bound,
  fc.prediction_upper_bound,
  actual.close AS actual_close,
  ROUND(ABS(actual.close - fc.predicted_close), 4) AS absolute_error,
  ROUND(
    SAFE_DIVIDE(ABS(actual.close - fc.predicted_close), actual.close) * 100,
    4
  ) AS absolute_percentage_error,
  ROUND(POW(actual.close - fc.predicted_close, 2), 4) AS squared_error,
  (
    actual.close >= fc.prediction_lower_bound
    AND actual.close <= fc.prediction_upper_bound
  ) AS within_confidence_interval,
  (
    SIGN(fc.predicted_close - base.close) = SIGN(actual.close - base.close)
  ) AS directional_accuracy_hit
FROM niftyai.forecasts fc
INNER JOIN niftyai.stock_prices actual
  ON fc.symbol = actual.symbol
  AND fc.target_date = actual.date
LEFT JOIN niftyai.stock_prices base
  ON fc.symbol = base.symbol
  AND fc.forecast_run_date = base.date;

-- ==============================================================================
-- 4. Example BigQuery ML & Foundation Model Queries (Run After Data Load)
-- ==============================================================================
-- Note: The statements below are intentionally commented out so initial schema
-- provisioning succeeds on empty tables before daily_batch.py loads data.
-- ------------------------------------------------------------------------------

-- ------------------------------------------------------------------------------
-- 4A. Example CREATE MODEL Statement for Time-Series Forecasting
-- ------------------------------------------------------------------------------
-- In BigQuery, Google's TimesFM foundation model runs zero-shot directly via
-- AI.FORECAST() without requiring CREATE MODEL. When you want a persistent,
-- trainable BigQuery ML model object for ML.FORECAST(), create an ARIMA_PLUS
-- (or ARIMA_PLUS_XREG) model as shown below:
--
-- CREATE OR REPLACE MODEL niftyai.stock_price_timesfm_model
-- OPTIONS (
--   MODEL_TYPE = 'ARIMA_PLUS',
--   TIME_SERIES_TIMESTAMP_COL = 'date',
--   TIME_SERIES_DATA_COL = 'close',
--   TIME_SERIES_ID_COL = 'symbol',
--   HORIZON = 30,
--   AUTO_ARIMA = TRUE,
--   DATA_FREQUENCY = 'DAILY',
--   HOLIDAY_REGION = 'IN'
-- ) AS
-- SELECT
--   symbol,
--   date,
--   close
-- FROM niftyai.stock_prices
-- WHERE date >= DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL 730 DAY);

-- ------------------------------------------------------------------------------
-- 4B. Example ML.FORECAST & TimesFM AI.FORECAST Queries
-- ------------------------------------------------------------------------------
-- Query 1: Standard BigQuery ML.FORECAST against the trained ARIMA_PLUS model:
--
-- SELECT
--   symbol,
--   DATE(forecast_timestamp) AS target_date,
--   ROUND(forecast_value, 2) AS predicted_close,
--   ROUND(prediction_interval_lower_bound, 2) AS lower_bound,
--   ROUND(prediction_interval_upper_bound, 2) AS upper_bound,
--   confidence_level
-- FROM ML.FORECAST(
--   MODEL niftyai.stock_price_timesfm_model,
--   STRUCT(7 AS horizon, 0.95 AS confidence_level)
-- )
-- ORDER BY symbol, target_date;
--
-- Query 2: Native Zero-Shot TimesFM Forecast via AI.FORECAST:
--
-- SELECT
--   symbol,
--   DATE(forecast_timestamp) AS target_date,
--   ROUND(forecast_value, 2) AS predicted_close,
--   ROUND(prediction_interval_lower_bound, 2) AS lower_bound,
--   ROUND(prediction_interval_upper_bound, 2) AS upper_bound,
--   confidence_level,
--   ai_forecast_status
-- FROM AI.FORECAST(
--   (
--     SELECT symbol, date, close
--     FROM niftyai.stock_prices
--     WHERE date >= DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL 365 DAY)
--   ),
--   data_col => 'close',
--   timestamp_col => 'date',
--   model => 'TimesFM 2.5',
--   id_cols => ['symbol'],
--   horizon => 7,
--   confidence_level => 0.95
-- )
-- ORDER BY symbol, target_date;

-- ------------------------------------------------------------------------------
-- 4C. Example TabFM Prediction & ML.GLOBAL_EXPLAIN Query
-- ------------------------------------------------------------------------------
-- Note: BigQuery's zero-shot TabFM tabular foundation model runs via
-- AI.PREDICT(TABLE train, TABLE test, label_col => 'next_day_return') without
-- a CREATE MODEL step. To inspect global Shapley feature attributions using
-- ML.GLOBAL_EXPLAIN, train a tabular model with ENABLE_GLOBAL_EXPLAIN = TRUE:
--
-- CREATE OR REPLACE MODEL niftyai.stock_tabfm_explain_model
-- OPTIONS (
--   MODEL_TYPE = 'BOOSTED_TREE_REGRESSOR',
--   INPUT_LABEL_COLS = ['next_day_return'],
--   ENABLE_GLOBAL_EXPLAIN = TRUE,
--   MAX_ITERATIONS = 50
-- ) AS
-- WITH features AS (
--   SELECT
--     p.symbol,
--     p.daily_return,
--     SAFE_DIVIDE(p.close - p.sma_20, p.sma_20) AS dist_sma_20,
--     SAFE_DIVIDE(p.close - p.sma_50, p.sma_50) AS dist_sma_50,
--     p.rsi_14,
--     p.volume,
--     f.pe_ratio,
--     f.pb_ratio,
--     f.roe,
--     COALESCE(s.avg_sentiment, 0.0) AS avg_sentiment,
--     LEAD(p.daily_return) OVER (PARTITION BY p.symbol ORDER BY p.date) AS next_day_return
--   FROM niftyai.stock_prices p
--   LEFT JOIN niftyai.stock_fundamentals f
--     ON p.symbol = f.symbol
--   LEFT JOIN (
--     SELECT symbol, trade_date, AVG(sentiment_score) AS avg_sentiment
--     FROM niftyai.sentiment_scores
--     GROUP BY symbol, trade_date
--   ) s
--     ON p.symbol = s.symbol AND p.date = s.trade_date
-- )
-- SELECT * EXCEPT (symbol)
-- FROM features
-- WHERE next_day_return IS NOT NULL;
--
-- Retrieve global feature importance rankings (ML.GLOBAL_EXPLAIN):
--
-- SELECT
--   feature,
--   ROUND(attribution, 6) AS global_attribution
-- FROM ML.GLOBAL_EXPLAIN(MODEL niftyai.stock_tabfm_explain_model)
-- ORDER BY global_attribution DESC;
--
-- Zero-shot TabFM inference example via AI.PREDICT:
--
-- SELECT *
-- FROM AI.PREDICT(
--   (
--     SELECT daily_return, rsi_14, sma_20, sma_50,
--            LEAD(daily_return) OVER (PARTITION BY symbol ORDER BY date) AS target_return
--     FROM niftyai.stock_prices
--     WHERE date < DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL 7 DAY)
--     QUALIFY target_return IS NOT NULL
--   ),
--   (
--     SELECT symbol, date, daily_return, rsi_14, sma_20, sma_50
--     FROM niftyai.v_latest_prices
--   ),
--   label_col => 'target_return'
-- );
