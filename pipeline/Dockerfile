FROM python:3.12-slim-bookworm
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY requirements-gold.txt .
RUN pip install --no-cache-dir -r requirements-gold.txt
ENV PYTHONUNBUFFERED=1 RAYON_NUM_THREADS=2 TOKIO_WORKER_THREADS=2
COPY *.py ./
COPY contracts/ contracts/
USER 10001
EXPOSE 28116
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "28116"]
