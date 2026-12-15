FROM apache/airflow:2.11.1-python3.11
COPY --chown=airflow:root dags/ /opt/airflow/dags/
COPY --chown=airflow:root start.sh /opt/airflow/start.sh
ENTRYPOINT ["/usr/bin/dumb-init", "--", "/bin/bash", "/opt/airflow/start.sh"]
