-- One-time bootstrap for a fresh pgvector/pgvector:pg16 volume.
\set ON_ERROR_STOP on
\getenv cdc_pass CDC_PASSWORD
\getenv ingest_pass INGEST_DB_PASSWORD
\getenv app_pass APP_DB_PASSWORD
\getenv airflow_pass AIRFLOW_DB_PASSWORD
\getenv litellm_pass LITELLM_DB_PASSWORD
\getenv langfuse_pass LANGFUSE_DB_PASSWORD
\getenv agent_pass AGENT_DB_PASSWORD

BEGIN;
CREATE ROLE cdc LOGIN REPLICATION PASSWORD :'cdc_pass';
CREATE ROLE ingest LOGIN PASSWORD :'ingest_pass';
CREATE ROLE agent_app LOGIN PASSWORD :'app_pass';
CREATE ROLE airflow LOGIN PASSWORD :'airflow_pass';
CREATE ROLE litellm LOGIN PASSWORD :'litellm_pass';
CREATE ROLE langfuse LOGIN PASSWORD :'langfuse_pass';
CREATE ROLE agent_state LOGIN PASSWORD :'agent_pass';
COMMIT;

-- The entrypoint may have already created POSTGRES_DB=capstone.
SELECT 'CREATE DATABASE capstone'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'capstone') \gexec
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE litellm OWNER litellm;
CREATE DATABASE langfuse OWNER langfuse;
CREATE DATABASE agent OWNER agent_state;
REVOKE ALL ON DATABASE capstone, airflow, litellm, langfuse, agent FROM PUBLIC;
GRANT CONNECT ON DATABASE capstone TO cdc, ingest, agent_app;

\connect capstone
BEGIN;
CREATE EXTENSION vector;
CREATE SCHEMA crm;
CREATE SCHEMA erp;
CREATE SCHEMA serving;

-- Segment caps are enforced in Silver so invalid updates reach quarantine.
CREATE TABLE crm.accounts (
    id text PRIMARY KEY CHECK (id ~ '^C-[0-9]+$'),
    display_name text NOT NULL CHECK (btrim(display_name) <> ''),
    region text NOT NULL CHECK (btrim(region) <> ''),
    segment text NOT NULL CHECK (segment IN ('sme','mid','enterprise')),
    status text NOT NULL CHECK (status IN ('active','paused','pending')),
    credit_vnd bigint NOT NULL CHECK (credit_vnd >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE erp.orders (
    id text PRIMARY KEY CHECK (id ~ '^O-[0-9]+$'),
    account_id text NOT NULL REFERENCES crm.accounts(id),
    amount_vnd bigint NOT NULL CHECK (amount_vnd >= 0),
    status text NOT NULL CHECK (status IN ('draft','confirmed','paid')),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX orders_account_idx ON erp.orders(account_id);

CREATE TABLE erp.credit_requests (
    id text PRIMARY KEY CHECK (id ~ '^R-[0-9]+$'),
    account_id text NOT NULL REFERENCES crm.accounts(id),
    requested_vnd bigint NOT NULL CHECK (requested_vnd > 0),
    reason text NOT NULL CHECK (btrim(reason) <> ''),
    status text NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted','approved','rejected')),
    idempotency_key text NOT NULL UNIQUE CHECK (btrim(idempotency_key) <> ''),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX requests_account_idx ON erp.credit_requests(account_id);

-- No FK to live CRM: a source delete must not mutate a published snapshot.
CREATE TABLE serving.account_features (
    account_id text PRIMARY KEY,
    region text NOT NULL,
    credit_vnd bigint NOT NULL CHECK (credit_vnd >= 0),
    confirmed_count bigint NOT NULL CHECK (confirmed_count >= 0),
    confirmed_total_vnd bigint NOT NULL CHECK (confirmed_total_vnd >= 0),
    open_requests bigint NOT NULL CHECK (open_requests >= 0),
    gold_version bigint NOT NULL CHECK (gold_version >= 0)
);

GRANT USAGE ON SCHEMA crm, erp TO cdc, agent_app;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests TO cdc, agent_app;
GRANT INSERT ON erp.credit_requests TO agent_app;
GRANT USAGE ON SCHEMA serving TO ingest, agent_app;
GRANT SELECT ON serving.account_features TO agent_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON serving.account_features TO ingest;

CREATE PUBLICATION day28_publication FOR TABLE crm.accounts, erp.orders, erp.credit_requests;
COMMIT;
