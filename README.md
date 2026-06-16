# EVENT MANAGEMENT SYSTEM

Simple Flask-based event management system. Includes event listing, registration, feedback, and basic admin pages.

## Requirements
- Python 3.8+
- See `requirements.txt` for Python dependencies

## Quick start

1. Create a virtual environment and activate it:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

2. Install dependencies:

```powershell
pip install -r requirements.txt
```

3. Configure app (edit `config.py` or copy `config_local.example.py`):

4. Run the app:

```powershell
python app.py
```

Open http://127.0.0.1:5000 in your browser.

## Notes
- Uploaded files live in the `uploads/` folder — ensure it's writeable.
- Database files are in `database/` (SQLite) or use `database/event_system_mysql.sql` for MySQL schema.

## CI
A basic GitHub Actions workflow runs a dependency install and a quick syntax/lint check.

## License
Add a license file if needed.
# EVENTMANAGEMENTSYSTEM