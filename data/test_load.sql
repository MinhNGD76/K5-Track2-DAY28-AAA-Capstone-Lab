-- Run on a fresh test database after loading a generated seed.
\set ON_ERROR_STOP on
SET plpgsql.check_asserts = on;
DO $$
BEGIN
    ASSERT (SELECT count(*) = 200 AND count(DISTINCT region) = 8
        AND count(DISTINCT display_name) = 200 FROM crm.accounts);
    ASSERT (SELECT count(*) = 2000 FROM erp.orders);
    ASSERT (SELECT count(*) = 300 FROM erp.credit_requests);
    ASSERT NOT EXISTS (
        SELECT FROM crm.accounts a
        JOIN (VALUES ('sme',400),('mid',2000),('enterprise',10000)) caps(segment, millions)
        USING (segment)
        WHERE credit_vnd > millions * 1000000::bigint OR credit_vnd % 1000000 <> 0
    );
    ASSERT NOT EXISTS (
        SELECT FROM erp.credit_requests JOIN crm.accounts ON account_id = accounts.id
        WHERE requested_vnd % 1000000 <> 0 OR requested_vnd > CASE segment
            WHEN 'sme' THEN 400000000 WHEN 'mid' THEN 2000000000 ELSE 5000000000 END
    );
    ASSERT NOT EXISTS (SELECT FROM erp.orders WHERE amount_vnd % 1000000 <> 0);
END $$;
