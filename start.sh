#!/bin/bash

# Configuration
VENV_PATH="/Users/pradhyun/Movies/myenv/bin/activate"
NODE_DIR="node-renderer"

echo "========================================="
echo "  Starting Framebloom Services..."
echo "========================================="

# Helper function to clean up old processes
cleanup_old() {
    echo "[Cleanup] Stopping old processes..."
    
    # 1. Kill anything hanging onto our ports 
    fapi_pid=$(lsof -ti:8000)
    if [ ! -z "$fapi_pid" ]; then kill -9 $fapi_pid 2>/dev/null || true; fi
    
    node_pid=$(lsof -ti:3000)
    if [ ! -z "$node_pid" ]; then kill -9 $node_pid 2>/dev/null || true; fi

    # 2. Process name fallbacks (with -9 for stubborn background jobs)
    pkill -9 -f "uvicorn app.main:app" 2>/dev/null || true
    pkill -9 -f "celery.*celery_tasks" 2>/dev/null || true
    pkill -9 -f "node.*src/index.js" 2>/dev/null || true
    pkill -9 -f "nodemon" 2>/dev/null || true
}

cleanup_old
sleep 1

# Setup trap to catch Ctrl+C and kill background processes
trap 'echo -e "\n[Shutdown] Stopping all services..."; kill 0; exit 0' SIGINT SIGTERM

# Start FastAPI
echo "[1/3] Starting FastAPI..."
if [ -f "$VENV_PATH" ]; then
    source "$VENV_PATH"
fi
uvicorn app.main:app --reload --port 8000 2>&1 | sed -e 's/^/[FastAPI] /' &

# Start Celery
echo "[2/3] Starting Celery Worker..."
celery -A celery_tasks.celery_app worker --loglevel=info --concurrency=4 2>&1 | sed -e 's/^/[Celery]  /' &

# Start Node Renderer
echo "[3/3] Starting Node Renderer..."
if [ -d "$NODE_DIR" ]; then
    cd "$NODE_DIR" && npm run dev 2>&1 | sed -e 's/^/[Node]    /' &
    cd ..
else
    echo "[Warning] node-renderer directory not found!"
fi

echo "========================================="
echo "  All processes started. Press Ctrl+C to stop."
echo "========================================="

# Wait for all background processes
wait
