#!/bin/bash
cd "$(dirname "$0")"
pip install -r ../../requirements.txt
uvicorn server:app --host 0.0.0.0 --port 8000
