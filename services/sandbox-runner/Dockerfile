FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py smoke_test.py ./

# Chạy root vì cần docker.sock; giữ socket đã tương đương root trên Docker host nên user thường không giảm rủi ro (ghi trong báo cáo).
EXPOSE 28117
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "28117", "--no-access-log"]
