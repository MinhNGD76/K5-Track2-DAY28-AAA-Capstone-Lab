\set ON_ERROR_STOP on
BEGIN;
SET LOCAL plpgsql.check_asserts = on;
DO $$
BEGIN
    ASSERT current_setting('wal_level') = 'logical';
    ASSERT EXISTS (SELECT FROM pg_extension WHERE extname = 'vector');
    ASSERT (SELECT count(*) FROM pg_database WHERE datname IN
        ('capstone','airflow','litellm','langfuse','agent')) = 5;
    ASSERT (SELECT array_agg(schemaname || '.' || tablename ORDER BY schemaname, tablename)
        FROM pg_publication_tables WHERE pubname = 'day28_publication')
        IS NOT DISTINCT FROM ARRAY['crm.accounts','erp.credit_requests','erp.orders'];
    ASSERT (SELECT rolreplication AND NOT rolsuper FROM pg_roles WHERE rolname = 'cdc');
    ASSERT NOT has_database_privilege('agent_app','airflow','CONNECT');
    ASSERT NOT has_table_privilege('cdc','crm.accounts','UPDATE');
    ASSERT NOT has_table_privilege('ingest','erp.orders','INSERT');
END $$;

INSERT INTO crm.accounts VALUES ('C-900001','Test','Huế','sme','active',401000000,now());
SET LOCAL ROLE cdc;
SELECT * FROM crm.accounts, erp.orders, erp.credit_requests LIMIT 0;
SET LOCAL ROLE ingest;
INSERT INTO serving.account_features
    (account_id, region, credit_vnd, confirmed_count, confirmed_total_vnd, open_requests, gold_version)
VALUES ('C-900001','Huế',0,0,0,0,0);
SET LOCAL ROLE agent_app;
SELECT * FROM crm.accounts, erp.orders, erp.credit_requests, serving.account_features LIMIT 0;
INSERT INTO erp.credit_requests (id,account_id,requested_vnd,reason,idempotency_key)
VALUES ('R-900001','C-900001',1000000,'Test','test-key-1');
DO $$
BEGIN
    BEGIN
        UPDATE erp.credit_requests SET status = 'approved';
        RAISE EXCEPTION 'unexpected UPDATE';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        DELETE FROM erp.credit_requests;
        RAISE EXCEPTION 'unexpected DELETE';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        INSERT INTO erp.credit_requests (id,account_id,requested_vnd,reason,idempotency_key)
        VALUES ('R-900002','C-900001',1,'Test','test-key-1');
        RAISE EXCEPTION 'duplicate idempotency key';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
END $$;
RESET ROLE;
DO $$
BEGIN
    BEGIN
        INSERT INTO erp.orders VALUES ('O-900001','C-900001',-1,'paid',now());
        RAISE EXCEPTION 'negative amount';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO erp.orders VALUES ('O-900001','C-900002',1,'paid',now());
        RAISE EXCEPTION 'missing account';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
END $$;
ROLLBACK;
