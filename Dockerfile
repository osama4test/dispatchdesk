FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY api api
COPY agent agent
COPY sandbox sandbox
COPY scripts scripts
COPY evals evals
RUN useradd --create-home desk && mkdir /data && chown desk /data
USER desk
ENV DB_PATH=/data/dispatchdesk.db
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
