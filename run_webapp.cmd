call .venv/Scripts/activate  
uvicorn webapp.backend:app --host 0.0.0.0 --port 8000 --reload
deactivate
