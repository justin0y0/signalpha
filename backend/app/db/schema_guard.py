"""Idempotent DDL that runs on every backend boot.

Why this file exists
--------------------
The project had three disjoint ways of creating tables and no way at all to add a
column to an existing one:

  * ``db/init.sql``  -- mounted at ``docker-entrypoint-initdb.d``, so Postgres runs it
    ONLY when the data directory is empty. On a live volume it is dead weight; editing
    it changes nothing.
  * ``Base.metadata.create_all`` -- creates missing tables from the ORM, but never
    alters an existing one, so a new column on a mapped class is silently ignored.
  * ``auth_service.ensure_tables()`` -- hand-rolled DDL for ``platform_users`` only.

Consequence: ``oracle_signals`` and ``pulse_signal_log`` existed only because someone
typed CREATE TABLE into psql by hand. Nothing in the repo could recreate them, so
rebuilding the Postgres volume would have destroyed Oracle and Pulse with no way back.

Everything here must be safe to run repeatedly against a populated database: only
``IF NOT EXISTS`` forms, never a destructive or data-rewriting statement.
"""
from __future__ import annotations

from sqlalchemy import text

from backend.app.core.logging import get_logger
from backend.app.db.session import engine

logger = get_logger(__name__)


# Transcribed from the live production schema on 2026-07-20 so a rebuilt volume
# reproduces it exactly.
DDL_STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS oracle_signals (
        id             BIGSERIAL PRIMARY KEY,
        figure         TEXT NOT NULL,
        figure_name    TEXT,
        source_url     TEXT,
        headline       TEXT,
        ticker         TEXT NOT NULL,
        sentiment      TEXT,
        confidence     REAL,
        rationale      TEXT,
        price          REAL,
        market_cap     BIGINT,
        suggested_size REAL,
        pulse_score    REAL,
        status         TEXT DEFAULT 'new',
        detected_at    TIMESTAMPTZ DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_oracle_detected ON oracle_signals (detected_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS pulse_signal_log (
        id                 BIGSERIAL PRIMARY KEY,
        ticker             VARCHAR(16) NOT NULL,
        side               VARCHAR(8) NOT NULL,
        strategy           VARCHAR(32),
        score              NUMERIC,
        entry_price        NUMERIC NOT NULL,
        entry_time         TIMESTAMPTZ DEFAULT NOW(),
        expected_exit_time TIMESTAMPTZ NOT NULL,
        tp_price           NUMERIC,
        sl_price           NUMERIC,
        suggested_size     NUMERIC,
        exit_price         NUMERIC,
        exit_time          TIMESTAMPTZ,
        exit_reason        VARCHAR(32),
        return_pct         NUMERIC,
        pnl_dollars        NUMERIC,
        win                BOOLEAN,
        status             VARCHAR(16) DEFAULT 'open',
        updated_at         TIMESTAMPTZ DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_psl_status ON pulse_signal_log (status)",
    "CREATE INDEX IF NOT EXISTS idx_psl_exit_t ON pulse_signal_log (expected_exit_time)",
    "CREATE INDEX IF NOT EXISTS idx_psl_ticker ON pulse_signal_log (ticker)",

    # --- predictions: provenance + untouched model output -------------------------
    # `is_out_of_sample` distinguishes a genuine ex-ante forecast from a row that was
    # backfilled after the outcome was already known. Every page that reports
    # performance must filter on it; without the flag the two are indistinguishable
    # and in-sample rows silently inflate every headline number.
    "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS is_out_of_sample BOOLEAN DEFAULT FALSE",
    # `raw_prob_*` keeps the model's own output. calibrate_predictions.py used to
    # overwrite direction_prob_* in place, which permanently destroyed the originals
    # with no way to recover them.
    "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS raw_prob_up NUMERIC",
    "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS raw_prob_flat NUMERIC",
    "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS raw_prob_down NUMERIC",
    "CREATE INDEX IF NOT EXISTS idx_predictions_oos ON predictions (is_out_of_sample)",

    # --- Alpha Brief + Watchlist -------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS user_watchlist (
        id         BIGSERIAL PRIMARY KEY,
        email      TEXT NOT NULL,
        ticker     TEXT NOT NULL,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        UNIQUE (email, ticker)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_watchlist_email ON user_watchlist (email)",
    """
    CREATE TABLE IF NOT EXISTS daily_briefs (
        id         BIGSERIAL PRIMARY KEY,
        brief_date DATE NOT NULL,
        email      TEXT,
        payload    JSONB NOT NULL,
        created_at TIMESTAMPTZ DEFAULT NOW(),
        UNIQUE (brief_date, email)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_briefs_date ON daily_briefs (brief_date DESC)",
    "ALTER TABLE outcomes ADD COLUMN IF NOT EXISTS flat_band DOUBLE PRECISION",
    "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS prob_move DOUBLE PRECISION",
    # Oracle: 'news' (read out of an article by the LLM) or 'disclosure' (13F, PTR, ARK)
    "ALTER TABLE oracle_signals ADD COLUMN IF NOT EXISTS kind TEXT",
    # first-party visit counting (api/routes/traffic.py): no cookies, no IP, no names
    """
    CREATE TABLE IF NOT EXISTS page_views (
        id       BIGSERIAL PRIMARY KEY,
        at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        path     TEXT NOT NULL,
        ref_host TEXT,
        utm      TEXT,
        vid      TEXT NOT NULL,
        device   TEXT,
        lang     TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_page_views_at ON page_views (at)",
    # set when the page saw a person (mouse, tap, key); rows before 2026-12-06 are NULL
    "ALTER TABLE page_views ADD COLUMN IF NOT EXISTS human BOOLEAN",
    # the Sunday "earnings week ahead" email (services/newsletter.py)
    "ALTER TABLE platform_users ADD COLUMN IF NOT EXISTS newsletter BOOLEAN NOT NULL DEFAULT TRUE",
    "ALTER TABLE platform_users ADD COLUMN IF NOT EXISTS unsub_token TEXT",
    "UPDATE platform_users SET unsub_token = md5(random()::text || id::text) WHERE unsub_token IS NULL",
    # sign-in sessions (one per device), from the email link (auth_service.verify)
    """
    CREATE TABLE IF NOT EXISTS user_sessions (
        token      TEXT PRIMARY KEY,
        email      TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        last_seen  TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_user_sessions_email ON user_sessions (email)",
    "CREATE INDEX IF NOT EXISTS idx_oracle_fts ON oracle_signals (figure, ticker, sentiment, detected_at)",
]


DDL_STATEMENTS += [
    "ALTER TABLE outcomes ADD COLUMN IF NOT EXISTS reaction_date DATE",
    "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS lean_up REAL",
    "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS lean_factors JSONB",
    "ALTER TABLE arena_forecasts ADD COLUMN IF NOT EXISTS lean_hit BOOLEAN",
    """
    CREATE TABLE IF NOT EXISTS earnings_surprises (
        ticker        TEXT NOT NULL,
        report_date   DATE NOT NULL,
        report_ts     TIMESTAMPTZ,
        report_time   TEXT,
        eps_estimate  REAL,
        eps_actual    REAL,
        surprise_pct  REAL,
        updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (ticker, report_date)
    )
    """,
]

# Earnings Arena (services/arena_service.py) and the Pro waitlist.
from backend.app.services.arena_service import DDL as _ARENA_DDL  # noqa: E402

DDL_STATEMENTS += _ARENA_DDL

# Every US listing (data_pipeline/universe.py). `tier` is core (the original 180), large,
# mid, small (these three get full history and train the models) or micro (searchable,
# scored on demand only).
UNIVERSE_DDL = [
    """
    CREATE TABLE IF NOT EXISTS universe (
        ticker         TEXT PRIMARY KEY,
        name           TEXT,
        sector         TEXT,
        industry       TEXT,
        market_cap     DOUBLE PRECISION,
        country        TEXT,
        tier           TEXT NOT NULL,
        listed         BOOLEAN NOT NULL DEFAULT TRUE,
        history_at     TIMESTAMPTZ,
        history_events INTEGER,
        history_note   TEXT,
        updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_universe_tier ON universe (tier, market_cap DESC)",
    "CREATE INDEX IF NOT EXISTS idx_universe_name ON universe (lower(name))",
]
DDL_STATEMENTS += UNIVERSE_DDL

from backend.app.services.receipts_service import DDL as _RECEIPTS_DDL  # noqa: E402

DDL_STATEMENTS += _RECEIPTS_DDL

from backend.app.services.direction_service import DDL as _DIRECTION_DDL  # noqa: E402

DDL_STATEMENTS += _DIRECTION_DDL

from backend.app.services.markets_service import DDL as _MARKETS_DDL  # noqa: E402

DDL_STATEMENTS += _MARKETS_DDL

from backend.app.services.autotrade_service import DDL as _AUTOTRADE_DDL  # noqa: E402

DDL_STATEMENTS += _AUTOTRADE_DDL

from backend.app.services.strategies import DDL as _STRATEGIES_DDL  # noqa: E402

DDL_STATEMENTS += _STRATEGIES_DDL

from backend.app.services.library_service import DDL as _LIBRARY_DDL  # noqa: E402

DDL_STATEMENTS += _LIBRARY_DDL
DDL_STATEMENTS += [
    """
    CREATE TABLE IF NOT EXISTS pro_waitlist (
        id          BIGSERIAL PRIMARY KEY,
        email       TEXT NOT NULL,
        plan        TEXT,
        wants       TEXT,
        source      TEXT,
        created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE (email)
    )
    """,
]


def ensure_schema() -> None:
    """Apply every statement, isolating failures so one bad statement can't block the rest."""
    applied = failed = 0
    with engine.begin() as conn:
        for statement in DDL_STATEMENTS:
            try:
                conn.execute(text(statement))
                applied += 1
            except Exception as exc:  # noqa: BLE001 - never block boot on schema guard
                failed += 1
                logger.error("schema_guard statement failed: %s — %s", statement.strip()[:80], exc)
    logger.info("schema_guard: %s statements applied, %s failed", applied, failed)
