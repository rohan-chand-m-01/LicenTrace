-- =============================================================================
-- Migration 002: Content-Addressed Rule Pack Registry + Hash-Chained CAAL
-- =============================================================================
-- Run after 001_initial_schema.sql.
-- Safe to apply multiple times (IF NOT EXISTS / DO $$ EXCEPTION guards).
-- =============================================================================

-- ---------------------------------------------------------------------------
-- 1. Add prev_hash + rule_pack_id to caal_ledger (hash-chain columns)
-- ---------------------------------------------------------------------------
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name='caal_ledger' AND column_name='prev_hash'
    ) THEN
        ALTER TABLE caal_ledger ADD COLUMN prev_hash VARCHAR(64) DEFAULT NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name='caal_ledger' AND column_name='rule_pack_id'
    ) THEN
        ALTER TABLE caal_ledger ADD COLUMN rule_pack_id UUID DEFAULT NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name='caal_ledger' AND column_name='rule_pack_slug'
    ) THEN
        ALTER TABLE caal_ledger ADD COLUMN rule_pack_slug VARCHAR(128) DEFAULT NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name='caal_ledger' AND column_name='rule_pack_version'
    ) THEN
        ALTER TABLE caal_ledger ADD COLUMN rule_pack_version VARCHAR(32) DEFAULT NULL;
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 2. Rule Pack object registry
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS rule_packs (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug          VARCHAR(128) NOT NULL,
    content_id    VARCHAR(64)  NOT NULL UNIQUE,    -- SHA-256 of canonical JSON
    version       VARCHAR(32)  NOT NULL,
    domain        VARCHAR(64)  NOT NULL,
    jurisdiction  VARCHAR(16)  NOT NULL DEFAULT 'IN',
    title         TEXT         NOT NULL,
    description   TEXT         NOT NULL DEFAULT '',
    status        VARCHAR(32)  NOT NULL DEFAULT 'draft'
                  CHECK (status IN ('draft','in_review','approved','active','deprecated','rejected')),
    effective_date DATE         NOT NULL,
    deprecated_date DATE        DEFAULT NULL,
    published_by  VARCHAR(255) NOT NULL DEFAULT '',
    published_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    object_path   TEXT         NOT NULL DEFAULT '',  -- relative path in rulepacks/objects/
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_rule_packs_slug   ON rule_packs (slug);
CREATE INDEX IF NOT EXISTS idx_rule_packs_status ON rule_packs (status);
CREATE INDEX IF NOT EXISTS idx_rule_packs_domain ON rule_packs (domain);

-- ---------------------------------------------------------------------------
-- 3. Rule Pack versions table (one row per published version)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS rulepack_versions (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_pack_id      UUID NOT NULL REFERENCES rule_packs(id) ON DELETE CASCADE,
    slug              VARCHAR(128) NOT NULL,
    version           VARCHAR(32)  NOT NULL,
    content_id        VARCHAR(64)  NOT NULL,
    is_active         BOOLEAN NOT NULL DEFAULT FALSE,
    published_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_by      VARCHAR(255) NOT NULL DEFAULT '',
    activation_notes  TEXT DEFAULT '',
    UNIQUE (slug, version)
);

CREATE INDEX IF NOT EXISTS idx_rulepack_versions_slug    ON rulepack_versions (slug);
CREATE INDEX IF NOT EXISTS idx_rulepack_versions_active  ON rulepack_versions (is_active);

-- ---------------------------------------------------------------------------
-- 4. Regulatory sources (primary sources backing Rule Pack citations)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS regulatory_sources (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_title     TEXT NOT NULL,
    issuing_authority TEXT NOT NULL,
    notification_number VARCHAR(128) DEFAULT '',
    issue_date       DATE DEFAULT NULL,
    url              TEXT DEFAULT '',
    source_sha256    VARCHAR(64) DEFAULT '',   -- SHA-256 of the PDF/HTML source
    domain           VARCHAR(64) DEFAULT '',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_regulatory_sources_sha ON regulatory_sources (source_sha256);

-- ---------------------------------------------------------------------------
-- 5. Reviews (HITL approval records for Rule Packs)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reviews (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_pack_id    UUID NOT NULL REFERENCES rule_packs(id) ON DELETE CASCADE,
    content_id      VARCHAR(64) NOT NULL,
    reviewer_id     VARCHAR(255) NOT NULL,
    decision        VARCHAR(16) NOT NULL CHECK (decision IN ('approved','rejected','changes_requested')),
    notes           TEXT DEFAULT '',
    reviewed_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- 6. Jobs (async ingest / validation / regression jobs)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS jobs (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_type    VARCHAR(64) NOT NULL
                CHECK (job_type IN ('ingest','validate','regression','activate','rollback','fork')),
    status      VARCHAR(32) NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued','running','completed','failed','cancelled')),
    rule_pack_id UUID DEFAULT NULL REFERENCES rule_packs(id) ON DELETE SET NULL,
    slug         VARCHAR(128) DEFAULT NULL,
    params       JSONB DEFAULT '{}',
    result       JSONB DEFAULT NULL,
    error        TEXT DEFAULT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at   TIMESTAMPTZ DEFAULT NULL,
    completed_at TIMESTAMPTZ DEFAULT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status   ON jobs (status);
CREATE INDEX IF NOT EXISTS idx_jobs_job_type ON jobs (job_type);

-- ---------------------------------------------------------------------------
-- 7. Audit chain (separate from caal_ledger — pack-level audit events only)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_chain (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    seq          BIGSERIAL,              -- monotonic sequence for ordering
    actor        VARCHAR(255) NOT NULL,
    action       VARCHAR(64)  NOT NULL,  -- publish, activate, deactivate, rollback, fork, diff
    slug         VARCHAR(128) DEFAULT NULL,
    content_id   VARCHAR(64)  DEFAULT NULL,
    from_version VARCHAR(32)  DEFAULT NULL,
    to_version   VARCHAR(32)  DEFAULT NULL,
    validation_summary JSONB  DEFAULT NULL,
    timestamp_utc TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    prev_hash    VARCHAR(64)  DEFAULT NULL,  -- prev entry's entry_hash
    entry_hash   VARCHAR(64)  NOT NULL        -- sha256(prev_hash || canonical_payload)
);

CREATE INDEX IF NOT EXISTS idx_audit_chain_slug   ON audit_chain (slug);
CREATE INDEX IF NOT EXISTS idx_audit_chain_actor  ON audit_chain (actor);
CREATE INDEX IF NOT EXISTS idx_audit_chain_seq    ON audit_chain (seq);
