FROM quay.io/debezium/connect:3.2.0.Final
COPY postgres.json /config/postgres.json
ENTRYPOINT ["curl", "--fail", "--silent", "--show-error", "--output", "/dev/null", "--retry", "5", "--retry-connrefused", "--max-time", "30", "-X", "PUT", "-H", "Content-Type: application/json", "--data-binary", "@/config/postgres.json", "http://connect:8083/connectors/day28-postgres/config"]
