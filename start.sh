#!/bin/sh
# One container: the stand-in client systems on :8100 (internal only) and the app on $PORT.
set -e
cd /srv/stubs && uvicorn app:app --host 127.0.0.1 --port 8100 &
cd /srv/backend
python ../data/generate.py --out ../data/generated
python -m app.seed --if-empty
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
