#!/usr/bin/env sh
set -eu

# Run database migrations before starting the API server
alembic upgrade head

# Single worker is intentional for Phase 1 in-process task registry
# and low RAM footprint on a 2 vCPU / 3.6 GiB host.
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
