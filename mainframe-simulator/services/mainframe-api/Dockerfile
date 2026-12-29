FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py netfault.py ./

EXPOSE 8005

# Set Python to unbuffered mode for immediate log output
ENV PYTHONUNBUFFERED=1

CMD ["python", "-u", "app.py"]
