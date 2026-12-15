"""Run inside mcp-data. Compare MCP responses with the published pipeline snapshot."""
import asyncio
import os
import sys

import httpx

from selftest import call, issue


async def verify(phase, account, *ids):
    token = issue("pipeline-test", "viewer")

    async def read(tool, **args):
        error, data, text = await call(token, tool, args)
        assert not error, (phase, tool, text[:160])
        return data

    headers = {"Authorization": "Bearer " + os.environ["PIPELINE_TOKEN"]}
    with httpx.Client(base_url=os.environ["PIPELINE_URL"], headers=headers, timeout=30) as client:
        version = client.get("/publication").raise_for_status().json()["gold_version"]
        facts = client.get("/gold/account_facts?limit=500").raise_for_status().json()
        regions = client.get("/gold/region_summary").raise_for_status().json()

    gold = await read("query_gold", view="account_facts", limit=500)
    summary = await read("query_gold", view="region_summary")
    lineage = await read("get_lineage", limit=3)
    for result in (facts, regions, gold, summary, lineage):
        assert result["gold_version"] == version, (phase, version, result["gold_version"])
    assert gold["total"] == facts["total"] == len(gold["rows"])
    assert gold["rows"] == facts["rows"] and summary["rows"] == regions["rows"]
    assert lineage["events"] and all(e["step"] and e["run_id"] for e in lineage["events"])

    if account:
        crm = await read("read_crm", account_id=account)
        if phase == "actions":
            analyst = issue("pipeline-test-analyst", "analyst")
            error, requests, text = await call(analyst, "read_erp", {
                "kind": "credit_requests", "account_id": account, "limit": 100})
            assert not error, text[:160]
            assert {r["id"] for r in requests if r["status"] == "submitted"} >= set(ids)
            single = await read("query_gold", account_id=account)
            assert single["gold_version"] == version
            assert single["rows"] == [r for r in gold["rows"] if r["account_id"] == account]
            assert single["rows"][0]["open_requests"] == sum(r["status"] == "submitted" for r in requests)
        elif phase == "delete":
            error, _, text = await call(token, "query_gold", {"account_id": account})
            assert not crm and error and account in text
            assert all(row["account_id"] != account for row in gold["rows"])
            print(f"Demo {phase}: {account} absent from CRM and Gold v{version}")
        else:
            row = next(r for r in gold["rows"] if r["account_id"] == account)
            single = await read("query_gold", account_id=account)
            assert single["gold_version"] == version and single["rows"] == [row]
            assert row["confirmed_total_vnd"] == 0
            # CRM reflects the source immediately. A failed contract must keep serving prior Gold.
            assert len(crm) == 1 and crm[0]["id"] == account
            assert (crm[0]["credit_vnd"] != row["credit_vnd"]) == (phase == "invalid")
            print(f"Demo {phase}: {account} CRM={crm[0]['credit_vnd']} VND, "
                  f"Gold v{version}={row['credit_vnd']} VND, lineage v{lineage['gold_version']}")
    print(f"MCP {phase} OK: version={version}, accounts={gold['total']}, regions={len(summary['rows'])}")


asyncio.run(verify(*sys.argv[1:]))
