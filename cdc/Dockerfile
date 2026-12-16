FROM quay.io/debezium/connect:3.2.0.Final
COPY postgres.json /config/postgres.json
COPY --chmod=755 register.sh /register.sh
ENTRYPOINT ["/register.sh"]
