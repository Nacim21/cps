FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /tool
# Build context is ONLY this directory. The examiner and answer key stay out.
COPY *.py /tool/
ENTRYPOINT ["python"]
