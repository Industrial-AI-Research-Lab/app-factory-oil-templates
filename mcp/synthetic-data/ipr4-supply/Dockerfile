FROM python:3.11-slim

WORKDIR /app

COPY schema.sql generate.py serve.py ./
RUN python /app/generate.py --out /data/supply.sqlite

ENV DATA_DIR=/data
ENV DATA_PORT=8090
EXPOSE 8090

CMD ["python", "/app/serve.py"]
