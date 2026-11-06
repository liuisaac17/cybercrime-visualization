# Built from the repo root (see docker-compose.yml). The image mirrors the repo layout
# (/srv/backend, /srv/frontend, /srv/db, /srv/data) so paths resolve the same as on a laptop.
FROM python:3.12-slim
WORKDIR /srv/backend
COPY backend/requirements.txt backend/requirements-full.txt ./
RUN pip install --no-cache-dir -r requirements-full.txt
COPY backend/app ./app
COPY frontend /srv/frontend
COPY docs /srv/docs
EXPOSE 8000
# 1) fill Postgres from db/cti.sqlite if empty  2) push the graph into Neo4j and verify  3) serve
CMD ["sh", "-c", "python -m app.dbcopy ensure && (python -m app.pipeline graph-sync || echo 'graph-sync failed: the graph is served from Postgres until it succeeds') && exec uvicorn app.api:app --host 0.0.0.0 --port 8000"]
