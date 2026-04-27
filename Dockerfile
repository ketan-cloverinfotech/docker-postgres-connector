# Small, modern base. slim gives us libc + Python without the bloat.
FROM python:3.12-slim

WORKDIR /app

# Copy requirements first so layer is cached when only app.py changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

# Document the port — actual publish happens at `docker run`
EXPOSE 5000

# Run as non-root (good practice; not strictly required for demo)
RUN useradd -m appuser
USER appuser

CMD ["python", "app.py"]
