FROM python:3.11-slim
WORKDIR /app
COPY src /app/src
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
EXPOSE 8080
CMD ["python3", "-m", "recoverwatch", "--root", "/ledger", "serve", "--host", "0.0.0.0"]
