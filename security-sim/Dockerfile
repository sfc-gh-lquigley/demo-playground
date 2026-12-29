FROM python:3.12-slim
WORKDIR /app
COPY runner.py .
RUN pip install --no-cache-dir boto3==1.35.95
USER 65532:65532
ENV PYTHONUNBUFFERED=1
CMD ["python", "runner.py"]