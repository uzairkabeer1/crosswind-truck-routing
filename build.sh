#!/usr/bin/env bash
# Production build: React bundle + Python dependencies. Used by deploy/render.yaml.
set -o errexit

cd frontend
npm ci
npm run build
cd ..

pip install -r backend/requirements.txt
