FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
ENV PYTHONPATH=/app/src
ENV PORT=8080
ENV SUPPLY_DB_URL=http://10.0.15.21:18091/supply.sqlite

EXPOSE 8080

CMD ["python", "-m", "supply_analytics_mcp", "--transport", "streamable-http"]
