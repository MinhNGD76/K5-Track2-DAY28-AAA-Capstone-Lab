#!/usr/bin/env bash
set -eu
# Use the same signing key in the webserver and scheduler for log access.
export AIRFLOW__WEBSERVER__SECRET_KEY="$(python -c 'import hashlib,hmac,os; print(hmac.digest(os.environ["AIRFLOW_DB_PASSWORD"].encode(), b"day28-airflow-logs", hashlib.sha256).hex())')"
export AIRFLOW__DATABASE__SQL_ALCHEMY_CONN="$(python -c 'import os,urllib.parse; print("postgresql+psycopg2://airflow:" + urllib.parse.quote(os.environ["AIRFLOW_DB_PASSWORD"], safe="") + "@postgres:5432/airflow")')"
unset AIRFLOW_DB_PASSWORD
exec /entrypoint "$@"
