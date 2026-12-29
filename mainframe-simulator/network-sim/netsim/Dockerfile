FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py hostsim.py topology.yaml ./

ENV PYTHONUNBUFFERED=1
EXPOSE 8080 1161-1165/udp

CMD ["python", "app.py"]
