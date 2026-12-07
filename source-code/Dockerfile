FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY config.json aliases.csv ./
COPY product_sync ./product_sync
# Everything stateful (logs, ledger, aliases, outputs) lives in /data, which you mount.
# Passing --config /data/config.json makes /data the working home of the tool.
VOLUME /data
ENTRYPOINT ["python", "-m", "product_sync"]
