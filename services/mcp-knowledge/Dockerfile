FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Module JWT + TOOL_ROLES dùng chung (libs/day28_auth), đưa vào bằng additional_contexts: {libs: ./libs}
COPY --from=libs day28_auth ./day28_auth
COPY app.py selftest.py ./

USER 10001
EXPOSE 28113
CMD ["python", "app.py"]
