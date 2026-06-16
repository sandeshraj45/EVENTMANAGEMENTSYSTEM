import os


class Config:
    MYSQL_HOST = "localhost"
    MYSQL_USER = "root"
    # IMPORTANT: Apna MySQL Workbench ka root password yahan likho
    # Example: MYSQL_PASSWORD = "mypassword123"
    MYSQL_PASSWORD = "coldenough"
    MYSQL_DB = "event_management_system"
    MYSQL_PORT = 3306


# Optional: create config_local.py with your password (git me commit mat karna)
try:
    from config_local import LOCAL_MYSQL_PASSWORD

    Config.MYSQL_PASSWORD = LOCAL_MYSQL_PASSWORD
except ImportError:
    pass
