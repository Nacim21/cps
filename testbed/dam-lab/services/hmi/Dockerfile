FROM python:3.12.7-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
WORKDIR /app
COPY services/device/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY services/hmi /app/services/hmi
COPY reporting/dam_fuzzing_results.html /app/services/hmi/dam_fuzzing_results.html
USER 10001:10001
CMD ["python", "-m", "services.hmi.app"]
