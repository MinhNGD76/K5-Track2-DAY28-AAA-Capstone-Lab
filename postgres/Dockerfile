FROM python:3.12-slim-bookworm AS seed
COPY data/seed.py /seed.py
ARG DATA_SEED=28
RUN python /seed.py --seed "$DATA_SEED" > /20-seed.sql

FROM pgvector/pgvector:pg16
COPY postgres/init/ /docker-entrypoint-initdb.d/
COPY --from=seed /20-seed.sql /docker-entrypoint-initdb.d/20-seed.sql
