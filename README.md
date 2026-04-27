# Wildfire Detection Prototype

Full-stack starter prototype with a Django backend and React frontend using Tailwind CSS.

## Project Structure

- `backend/` Django project (`config`) and app (`detection`)
- `frontend/` React + Vite + Tailwind CSS frontend
- `.env` environment variables (includes `GEMINI_API_KEY`)

## Backend Setup

```powershell
Set-Location backend
../.venv/Scripts/python.exe manage.py migrate
../.venv/Scripts/python.exe manage.py runserver
```

Backend API health check:

- `http://127.0.0.1:8000/api/health/`

## Frontend Setup

```powershell
Set-Location frontend
npm run dev
```

Frontend app:

- `http://localhost:5173`

## Installed Python Libraries

- `django`
- `google-generativeai`
- `pillow`

Dependencies are also exported to `backend/requirements.txt`.
