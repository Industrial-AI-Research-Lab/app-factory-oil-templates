FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY heat_operator/ heat_operator/
ENV OPENBLAS_NUM_THREADS=1
CMD ["python", "-m", "heat_operator.server", "--transport", "stdio"]
