FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY data/pad-7/wells.csv ./data/pad-7/wells.csv
COPY data/pad-7/series.csv ./data/pad-7/series.csv
COPY data/pad-7/events.csv ./data/pad-7/events.csv

ENV PYTHONPATH=/app/src
ENV PORT=8080
ENV FASTMCP_HOST=0.0.0.0
ENV FASTMCP_PORT=8080
ENV WELL_PAD_DATA_DIR=/app/data/pad-7

RUN python -c "from well_pad_monitoring_mcp.server import mcp"

EXPOSE 8080

CMD ["python", "-m", "well_pad_monitoring_mcp", "--transport", "streamable-http"]
