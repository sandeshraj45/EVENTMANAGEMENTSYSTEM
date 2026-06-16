import pymysql
from datetime import datetime
from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from db import close_db, commit, execute, fetchall, fetchone, get_connection, get_db, rollback, transaction, write_execute

app = Flask(__name__)
app.secret_key = "event-system-secret-key"
app.teardown_appcontext(close_db)
app.config["DB_READY"] = False


@app.errorhandler(pymysql.err.OperationalError)
def handle_mysql_error(error):
    code = error.args[0] if error.args else 0
    if code == 1045:
        message = (
            "MySQL Access Denied: root password galat ya empty hai. "
            "config.py me MYSQL_PASSWORD set karo ya config_local.py banao."
        )
    else:
        message = f"MySQL Error: {error}"
    return render_template("db_error.html", message=message, config=Config), 500

EVENT_CATEGORIES = ("concert", "qawali", "hackathon", "competition", "workshop", "seminar")
EDITABLE_TABLES = ("users", "events")
DEFAULT_TICKET_PRICES = {"girls": 30000, "vip": 5000, "general": 2500}


def init_db():
    conn = get_connection(use_db=False)
    cursor = conn.cursor()
    cursor.execute(f"CREATE DATABASE IF NOT EXISTS {Config.MYSQL_DB}")
    conn.commit()
    conn.close()

    conn = get_connection(use_db=True)
    cursor = conn.cursor()

    table_queries = [
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INT AUTO_INCREMENT PRIMARY KEY,
            full_name VARCHAR(120) NOT NULL,
            email VARCHAR(150) NOT NULL UNIQUE,
            password VARCHAR(255) NOT NULL,
            phone VARCHAR(20),
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS users (
            id INT AUTO_INCREMENT PRIMARY KEY,
            full_name VARCHAR(120) NOT NULL,
            email VARCHAR(150) NOT NULL UNIQUE,
            password VARCHAR(255) NOT NULL,
            phone VARCHAR(20),
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS events (
            id INT AUTO_INCREMENT PRIMARY KEY,
            title VARCHAR(180) NOT NULL,
            category ENUM('concert', 'qawali', 'hackathon', 'competition', 'workshop', 'seminar') NOT NULL,
            description TEXT NOT NULL,
            event_date DATE NOT NULL,
            event_time VARCHAR(20) NOT NULL,
            venue VARCHAR(200) NOT NULL,
            city VARCHAR(80) NOT NULL DEFAULT 'Lahore',
            price DECIMAL(10,2) NOT NULL DEFAULT 0,
            price_girls DECIMAL(10,2) DEFAULT NULL,
            price_vip DECIMAL(10,2) DEFAULT NULL,
            price_general DECIMAL(10,2) DEFAULT NULL,
            total_bookings INT NOT NULL DEFAULT 0,
            CONSTRAINT chk_events_price CHECK (price >= 0)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS event_feedback (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            event_id INT NOT NULL,
            rating INT NOT NULL,
            feedback TEXT,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_user_event_feedback (user_id, event_id),
            CONSTRAINT fk_feedback_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            CONSTRAINT fk_feedback_event FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
            CONSTRAINT chk_feedback_rating CHECK (rating BETWEEN 1 AND 5)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS ticket_orders (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            event_id INT NOT NULL,
            quantity INT NOT NULL,
            total_amount DECIMAL(10,2) NOT NULL,
            buyer_name VARCHAR(120) NOT NULL,
            buyer_email VARCHAR(150) NOT NULL,
            buyer_phone VARCHAR(20) NOT NULL,
            ticket_type ENUM('girls', 'vip', 'general') NOT NULL DEFAULT 'general',
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT fk_ticket_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            CONSTRAINT fk_ticket_event FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
            CONSTRAINT chk_ticket_quantity CHECK (quantity > 0),
            CONSTRAINT chk_ticket_amount CHECK (total_amount >= 0)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS participations (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            event_id INT NOT NULL,
            participant_name VARCHAR(120) NOT NULL,
            participant_email VARCHAR(150) NOT NULL,
            team_name VARCHAR(120),
            skill_level VARCHAR(30),
            note TEXT,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT fk_participation_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            CONSTRAINT fk_participation_event FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS joins (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            event_id INT NOT NULL,
            attendee_name VARCHAR(120) NOT NULL,
            attendee_email VARCHAR(150) NOT NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT fk_join_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            CONSTRAINT fk_join_event FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS login_logs (
            id INT AUTO_INCREMENT PRIMARY KEY,
            account_type ENUM('user', 'admin') NOT NULL,
            account_id INT NULL,
            email VARCHAR(150) NOT NULL,
            status ENUM('success', 'failed') NOT NULL,
            ip_address VARCHAR(45),
            user_agent VARCHAR(255),
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS user_event_registrations (
            registration_id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            event_id INT NOT NULL,
            registration_type ENUM('ticket_purchase', 'competition_participation', 'general_join') NOT NULL,
            registration_status ENUM('confirmed', 'pending', 'cancelled') NOT NULL DEFAULT 'confirmed',
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_user_event_registration_type (user_id, event_id, registration_type),
            CONSTRAINT fk_registration_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            CONSTRAINT fk_registration_event FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
        )
        """,
    ]

    for query in table_queries:
        cursor.execute(query)

    try:
        cursor.execute("ALTER TABLE events ADD COLUMN city VARCHAR(80) NOT NULL DEFAULT 'Lahore'")
    except pymysql.err.OperationalError:
        pass

    try:
        cursor.execute("ALTER TABLE events ADD COLUMN total_bookings INT NOT NULL DEFAULT 0")
    except pymysql.err.OperationalError:
        pass

    # TRIGGER: every time a ticket order is placed, automatically bump
    # events.total_bookings by the purchased quantity. This keeps a running
    # count at the database level instead of recalculating it in Python on
    # every page load.
    cursor.execute("DROP TRIGGER IF EXISTS trg_ticket_orders_after_insert")
    cursor.execute(
        """
        CREATE TRIGGER trg_ticket_orders_after_insert
        AFTER INSERT ON ticket_orders
        FOR EACH ROW
        UPDATE events SET total_bookings = total_bookings + NEW.quantity
        WHERE id = NEW.event_id
        """
    )

    # TRIGGER: same idea for hackathon/competition participations and
    # workshop/seminar joins, each registration counts as +1 booking.
    cursor.execute("DROP TRIGGER IF EXISTS trg_participations_after_insert")
    cursor.execute(
        """
        CREATE TRIGGER trg_participations_after_insert
        AFTER INSERT ON participations
        FOR EACH ROW
        UPDATE events SET total_bookings = total_bookings + 1
        WHERE id = NEW.event_id
        """
    )

    cursor.execute("DROP TRIGGER IF EXISTS trg_joins_after_insert")
    cursor.execute(
        """
        CREATE TRIGGER trg_joins_after_insert
        AFTER INSERT ON joins
        FOR EACH ROW
        UPDATE events SET total_bookings = total_bookings + 1
        WHERE id = NEW.event_id
        """
    )

    # VIEW: single source of truth for revenue-per-event, combining ticket
    # sales, competition participations and workshop/seminar joins. This
    # replaces the need to hand-write the same JOIN + GROUP BY in every
    # report query.
    cursor.execute("DROP VIEW IF EXISTS event_revenue_summary")
    cursor.execute(
        """
        CREATE VIEW event_revenue_summary AS
        SELECT
            e.id AS event_id,
            e.title,
            e.category,
            e.city,
            e.total_bookings,
            COALESCE(t.ticket_revenue, 0) AS ticket_revenue,
            COALESCE(p.participation_revenue, 0) AS participation_revenue,
            COALESCE(j.join_revenue, 0) AS join_revenue,
            COALESCE(t.ticket_revenue, 0) + COALESCE(p.participation_revenue, 0) + COALESCE(j.join_revenue, 0) AS total_revenue
        FROM events e
        LEFT JOIN (
            SELECT event_id, SUM(total_amount) AS ticket_revenue
            FROM ticket_orders
            GROUP BY event_id
        ) t ON t.event_id = e.id
        LEFT JOIN (
            SELECT p.event_id, COUNT(p.id) * MAX(e2.price) AS participation_revenue
            FROM participations p
            JOIN events e2 ON e2.id = p.event_id
            GROUP BY p.event_id
        ) p ON p.event_id = e.id
        LEFT JOIN (
            SELECT j.event_id, COUNT(j.id) * MAX(e3.price) AS join_revenue
            FROM joins j
            JOIN events e3 ON e3.id = j.event_id
            GROUP BY j.event_id
        ) j ON j.event_id = e.id
        """
    )

    city_map = {
        "Grand Sufi Qawali Night": "Lahore",
        "Rock Concert 2026": "Karachi",
        "National Coding Hackathon": "Islamabad",
        "AI Startup Competition": "Rawalpindi",
        "Web Development Workshop": "Lahore",
        "Career Growth Seminar": "Multan",
    }
    for title, city_name in city_map.items():
        cursor.execute("UPDATE events SET city = %s WHERE title = %s", (city_name, title))

    for index_sql in (
        "CREATE INDEX idx_events_title ON events(title)",
        "CREATE INDEX idx_events_category ON events(category)",
        "CREATE INDEX idx_events_venue ON events(venue)",
        "CREATE INDEX idx_events_description ON events(description(100))",
    ):
        try:
            cursor.execute(index_sql)
        except pymysql.err.OperationalError:
            pass

    cursor.execute("SELECT COUNT(*) AS count FROM admins")
    admin_count = cursor.fetchone()["count"]
    if admin_count == 0:
        cursor.execute(
            """
            INSERT INTO admins (full_name, email, password, phone)
            VALUES (%s, %s, %s, %s)
            """,
            ("System Admin", "admin@eventhub.com", generate_password_hash("admin123"), "0000000000"),
        )

    cursor.execute("SELECT COUNT(*) AS count FROM events")
    event_count = cursor.fetchone()["count"]
    if event_count == 0:
        seed_events = [
            ("Grand Sufi Qawali Night", "qawali", "Live qawali night with top artists.", "2026-06-10", "07:30 PM", "City Hall Arena", "Lahore", 0, 30000, 5000, 2500),
            ("Rock Concert 2026", "concert", "High energy live concert with famous bands.", "2026-06-18", "08:00 PM", "Open Air Stadium", "Karachi", 0, 30000, 5000, 2500),
            ("National Coding Hackathon", "hackathon", "24-hour coding challenge for innovators.", "2026-07-05", "10:00 AM", "Tech Park Convention Center", "Islamabad", 500, None, None, None),
            ("AI Startup Competition", "competition", "Pitch and build solutions for real-world problems.", "2026-07-12", "09:00 AM", "Innovation Hub", "Rawalpindi", 350, None, None, None),
            ("Web Development Workshop", "workshop", "Hands-on workshop on modern web stacks.", "2026-06-22", "11:00 AM", "Skill Labs Campus", "Lahore", 700, None, None, None),
            ("Career Growth Seminar", "seminar", "Industry experts share career strategies.", "2026-06-28", "03:00 PM", "Business Center Auditorium", "Multan", 300, None, None, None),
        ]
        for event in seed_events:
            cursor.execute(
                """
                INSERT INTO events (title, category, description, event_date, event_time, venue, city, price, price_girls, price_vip, price_general)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                event,
            )

    conn.commit()
    conn.close()


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return fetchone("SELECT * FROM users WHERE id = %s", (user_id,))


def current_admin():
    admin_id = session.get("admin_id")
    if not admin_id:
        return None
    return fetchone("SELECT * FROM admins WHERE id = %s", (admin_id,))


def require_user():
    user = current_user()
    if user is None:
        flash("Please login first.", "error")
        return None
    return user


def require_admin():
    admin = current_admin()
    if admin is None:
        flash("Only admin can access this page.", "error")
        return None
    return admin


def get_event_ticket_prices(event):
    return {
        "girls": float(event["price_girls"] or DEFAULT_TICKET_PRICES["girls"]),
        "vip": float(event["price_vip"] or DEFAULT_TICKET_PRICES["vip"]),
        "general": float(event["price_general"] or DEFAULT_TICKET_PRICES["general"]),
    }


def verify_password(stored_password, candidate_password):
    """Check a login attempt against a stored password.

    New rows are saved with werkzeug's salted hash (generate_password_hash).
    Older rows inserted directly via SQL/seed data may still be plain text,
    so we fall back to a direct comparison for those instead of locking
    everyone out.
    """
    if stored_password and stored_password.startswith(("scrypt:", "pbkdf2:")):
        return check_password_hash(stored_password, candidate_password)
    return stored_password == candidate_password


def save_login_log(account_type, account_id, email, status):
    write_execute(
        """
        INSERT INTO login_logs (account_type, account_id, email, status, ip_address, user_agent)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (account_type, account_id, email, status, request.remote_addr, request.headers.get("User-Agent", "")),
    )


def save_user_event_registration(user_id, event_id, registration_type):
    write_execute(
        """
        INSERT IGNORE INTO user_event_registrations (user_id, event_id, registration_type)
        VALUES (%s, %s, %s)
        """,
        (user_id, event_id, registration_type),
    )


def save_user_event_registration_no_commit(user_id, event_id, registration_type):
    """Same as save_user_event_registration but does not commit on its own,
    so it can be combined with another INSERT inside a single transaction()
    block and committed together (atomicity)."""
    execute(
        """
        INSERT IGNORE INTO user_event_registrations (user_id, event_id, registration_type)
        VALUES (%s, %s, %s)
        """,
        (user_id, event_id, registration_type),
    )


def search_events(keyword="", city=""):
    query = "SELECT * FROM events WHERE 1=1"
    params = []

    if keyword:
        like = f"%{keyword}%"
        query += """
            AND (
                title LIKE %s
                OR category LIKE %s
                OR description LIKE %s
                OR venue LIKE %s
                OR city LIKE %s
            )
        """
        params.extend([like, like, like, like, like])

    if city:
        query += " AND city = %s"
        params.append(city)

    query += " ORDER BY event_date, event_time"
    return fetchall(query, params)


def get_revenue_summary():
    ticket_revenue_rows = fetchall(
        """
        SELECT
            e.id,
            e.title,
            e.category,
            e.city,
            COALESCE(COUNT(t.id), 0) AS order_count,
            COALESCE(SUM(t.total_amount), 0) AS revenue
        FROM events e
        LEFT JOIN ticket_orders t ON e.id = t.event_id
        WHERE e.category IN ('concert', 'qawali')
        GROUP BY e.id, e.title, e.category, e.city
        ORDER BY revenue DESC, e.title
        """
    )
    participation_revenue_rows = fetchall(
        """
        SELECT
            e.id,
            e.title,
            e.category,
            e.city,
            e.price AS unit_price,
            COALESCE(COUNT(p.id), 0) AS participant_count,
            COALESCE(COUNT(p.id), 0) * e.price AS revenue
        FROM events e
        LEFT JOIN participations p ON e.id = p.event_id
        WHERE e.category IN ('hackathon', 'competition')
        GROUP BY e.id, e.title, e.category, e.city, e.price
        ORDER BY revenue DESC, e.title
        """
    )
    join_revenue_rows = fetchall(
        """
        SELECT
            e.id,
            e.title,
            e.category,
            e.city,
            e.price AS unit_price,
            COALESCE(COUNT(j.id), 0) AS join_count,
            COALESCE(COUNT(j.id), 0) * e.price AS revenue
        FROM events e
        LEFT JOIN joins j ON e.id = j.event_id
        WHERE e.category IN ('workshop', 'seminar')
        GROUP BY e.id, e.title, e.category, e.city, e.price
        ORDER BY revenue DESC, e.title
        """
    )
    ticket_total = float(
        fetchone("SELECT COALESCE(SUM(total_amount), 0) AS total FROM ticket_orders")["total"]
    )
    participation_total = float(
        fetchone(
            """
            SELECT COALESCE(SUM(e.price), 0) AS total
            FROM participations p
            JOIN events e ON p.event_id = e.id
            """
        )["total"]
    )
    join_total = float(
        fetchone(
            """
            SELECT COALESCE(SUM(e.price), 0) AS total
            FROM joins j
            JOIN events e ON j.event_id = e.id
            """
        )["total"]
    )
    overall = ticket_total + participation_total + join_total
    return {
        "ticket_revenue_rows": ticket_revenue_rows,
        "participation_revenue_rows": participation_revenue_rows,
        "join_revenue_rows": join_revenue_rows,
        "overall": overall,
        "ticket_total": ticket_total,
        "participation_total": participation_total,
        "join_total": join_total,
    }


def get_event_feedback_list(for_user_id=None):
    query = """
        SELECT f.*, e.title AS event_title, u.full_name AS user_name
        FROM event_feedback f
        JOIN events e ON f.event_id = e.id
        JOIN users u ON f.user_id = u.id
    """
    params = ()
    if for_user_id:
        query += " WHERE f.user_id = %s"
        params = (for_user_id,)
    query += " ORDER BY f.created_at DESC"
    return fetchall(query, params)


def user_has_registered(user_id, event_id):
    row = fetchone(
        """
        SELECT COUNT(*) AS count FROM user_event_registrations
        WHERE user_id = %s AND event_id = %s
        """,
        (user_id, event_id),
    )
    return row["count"] > 0


def set_success_data(data):
    session["success_data"] = data


def pop_success_data():
    return session.pop("success_data", None)


@app.before_request
def ensure_db_ready():
    if app.config.get("DB_READY"):
        return
    try:
        init_db()
        app.config["DB_READY"] = True
    except pymysql.err.OperationalError:
        return render_template(
            "db_error.html",
            message=(
                "MySQL database connect nahi ho raha. Pehle MySQL Server start karo, "
                "phir config.py me sahi MYSQL_PASSWORD set karo aur app dubara run karo."
            ),
            config=Config,
        ), 503


@app.context_processor
def inject_auth():
    return {"user": current_user(), "admin": current_admin()}
    return {"user": current_user(), "admin": current_admin()}


def parse_event_form():
    category = request.form.get("category", "").strip().lower()
    data = {
        "title": request.form.get("title", "").strip(),
        "category": category,
        "description": request.form.get("description", "").strip(),
        "event_date": request.form.get("event_date", "").strip(),
        "event_time": request.form.get("event_time", "").strip(),
        "venue": request.form.get("venue", "").strip(),
        "city": request.form.get("city", "").strip(),
        "price": float(request.form.get("price", "0") or 0),
        "price_girls": None,
        "price_vip": None,
        "price_general": None,
    }

    if category in ("concert", "qawali"):
        data["price_girls"] = float(request.form.get("price_girls", "0") or 0)
        data["price_vip"] = float(request.form.get("price_vip", "0") or 0)
        data["price_general"] = float(request.form.get("price_general", "0") or 0)
        data["price"] = data["price_general"]

    return data


@app.route("/")
def home():
    keyword = request.args.get("keyword", "").strip()
    city = request.args.get("city", "").strip()
    events = search_events(keyword, city)
    return render_template(
        "index.html",
        events=events,
        keyword=keyword,
        city=city,
        get_event_ticket_prices=get_event_ticket_prices,
    )


@app.route("/success")
def success_page():
    data = pop_success_data()
    if not data:
        return redirect(url_for("home"))
    return render_template("success.html", user=current_user(), admin=current_admin(), data=data)


@app.route("/about")
def about():
    return render_template("about.html", user=current_user(), admin=current_admin())


@app.route("/contact")
def contact():
    return render_template("contact.html", user=current_user(), admin=current_admin())


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "").strip()
        phone = request.form.get("phone", "").strip()

        if not full_name or not email or not password:
            flash("Full name, email and password are required.", "error")
            return redirect(url_for("register"))

        try:
            write_execute(
                "INSERT INTO users (full_name, email, password, phone) VALUES (%s, %s, %s, %s)",
                (full_name, email, generate_password_hash(password), phone),
            )
            flash("Registration successful. Please login.", "success")
            return redirect(url_for("login"))
        except pymysql.err.IntegrityError:
            rollback()
            flash("Email already registered. Please login.", "error")
            return redirect(url_for("register"))

    return render_template("register.html", user=current_user(), admin=current_admin())


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "").strip()

        admin = fetchone("SELECT * FROM admins WHERE email = %s", (email,))
        if admin and verify_password(admin["password"], password):
            session.clear()
            session["admin_id"] = admin["id"]
            save_login_log("admin", admin["id"], email, "success")
            flash("Admin login successful.", "success")
            return redirect(url_for("admin_events"))

        user = fetchone("SELECT * FROM users WHERE email = %s", (email,))
        if user and verify_password(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            save_login_log("user", user["id"], email, "success")
            flash("Login successful.", "success")
            return redirect(url_for("home"))

        save_login_log("user", None, email, "failed")
        flash("Invalid email or password.", "error")
        return redirect(url_for("login"))

    return render_template("login.html", user=current_user(), admin=current_admin())


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        new_password = request.form.get("new_password", "").strip()

        if not email or not phone or not new_password:
            flash("Email, phone and new password are required.", "error")
            return redirect(url_for("forgot_password"))

        user = fetchone("SELECT * FROM users WHERE email = %s AND phone = %s", (email, phone))
        if user is None:
            flash("No user found with this email and phone combination.", "error")
            return redirect(url_for("forgot_password"))

        write_execute("UPDATE users SET password = %s WHERE id = %s", (generate_password_hash(new_password), user["id"]))
        flash("Password reset successful. Please login with your new password.", "success")
        return redirect(url_for("login"))

    return render_template("forgot_password.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You are logged out.", "success")
    return redirect(url_for("home"))


@app.route("/event/<int:event_id>", methods=["GET", "POST"])
def event_detail(event_id):
    user = current_user()
    event = fetchone("SELECT * FROM events WHERE id = %s", (event_id,))
    if event is None:
        flash("Event not found.", "error")
        return redirect(url_for("home"))

    category = event["category"].lower()
    ticket_prices = get_event_ticket_prices(event)

    if request.method == "POST":
        if user is None:
            flash("Please login before submitting this form.", "error")
            return redirect(url_for("login"))
        if current_admin():
            flash("Admin can manage events from admin panel.", "error")
            return redirect(url_for("admin_events"))

        if category in ("concert", "qawali"):
            quantity = int(request.form.get("quantity", "1"))
            buyer_name = request.form.get("buyer_name", "").strip()
            buyer_email = request.form.get("buyer_email", "").strip().lower()
            buyer_phone = request.form.get("buyer_phone", "").strip()
            ticket_type = request.form.get("ticket_type", "general").strip().lower()
            unit_price = ticket_prices.get(ticket_type)
            if quantity < 1 or not buyer_name or not buyer_email or not buyer_phone or unit_price is None:
                flash("Please fill all ticket details correctly.", "error")
                return redirect(url_for("event_detail", event_id=event_id))

            total_amount = float(unit_price) * quantity
            with transaction():
                execute(
                    """
                    INSERT INTO ticket_orders (user_id, event_id, quantity, total_amount, buyer_name, buyer_email, buyer_phone, ticket_type)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (user["id"], event_id, quantity, total_amount, buyer_name, buyer_email, buyer_phone, ticket_type),
                )
                save_user_event_registration_no_commit(user["id"], event_id, "ticket_purchase")
            set_success_data(
                {
                    "action": "ticket",
                    "event_id": event_id,
                    "title": event["title"],
                    "category": category,
                    "message": f"You have successfully bought {quantity} {ticket_type.upper()} ticket(s) for {event['title']}.",
                    "details": [
                        f"Event: {event['title']}",
                        f"Ticket Type: {ticket_type.title()}",
                        f"Quantity: {quantity}",
                        f"Total Amount: Rs. {total_amount:.0f}",
                        f"Venue: {event['venue']}",
                        f"Date & Time: {event['event_date']} at {event['event_time']}",
                    ],
                }
            )
            return redirect(url_for("success_page"))

        if category in ("hackathon", "competition"):
            participant_name = request.form.get("participant_name", "").strip()
            participant_email = request.form.get("participant_email", "").strip().lower()
            team_name = request.form.get("team_name", "").strip()
            skill_level = request.form.get("skill_level", "").strip()
            note = request.form.get("note", "").strip()
            if not participant_name or not participant_email or not skill_level:
                flash("Participant name, email and members count are required.", "error")
                return redirect(url_for("event_detail", event_id=event_id))
            try:
                members = int(skill_level)
            except ValueError:
                flash("Members must be a number between 1 and 3.", "error")
                return redirect(url_for("event_detail", event_id=event_id))
            if members < 1 or members > 3:
                flash("Members must be between 1 and 3.", "error")
                return redirect(url_for("event_detail", event_id=event_id))

            with transaction():
                execute(
                    """
                    INSERT INTO participations (user_id, event_id, participant_name, participant_email, team_name, skill_level, note)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (user["id"], event_id, participant_name, participant_email, team_name, skill_level, note),
                )
                save_user_event_registration_no_commit(user["id"], event_id, "competition_participation")
            set_success_data(
                {
                    "action": "participation",
                    "event_id": event_id,
                    "title": event["title"],
                    "category": category,
                    "message": f"You have successfully registered for {event['title']}.",
                    "details": [
                        f"Event: {event['title']}",
                        f"Participant: {participant_name}",
                        f"Team Members: {members}",
                        f"Venue: {event['venue']}",
                        f"Date & Time: {event['event_date']} at {event['event_time']}",
                    ],
                }
            )
            return redirect(url_for("success_page"))

        attendee_name = request.form.get("attendee_name", "").strip()
        attendee_email = request.form.get("attendee_email", "").strip().lower()
        if not attendee_name or not attendee_email:
            flash("Name and email are required to join.", "error")
            return redirect(url_for("event_detail", event_id=event_id))

        with transaction():
            execute(
                """
                INSERT INTO joins (user_id, event_id, attendee_name, attendee_email)
                VALUES (%s, %s, %s, %s)
                """,
                (user["id"], event_id, attendee_name, attendee_email),
            )
            save_user_event_registration_no_commit(user["id"], event_id, "general_join")
        set_success_data(
            {
                "action": "join",
                "event_id": event_id,
                "title": event["title"],
                "category": category,
                "message": f"You have successfully joined {event['title']}.",
                "details": [
                    f"Event: {event['title']}",
                    f"Attendee: {attendee_name}",
                    f"Venue: {event['venue']}",
                    f"Date & Time: {event['event_date']} at {event['event_time']}",
                ],
            }
        )
        return redirect(url_for("success_page"))

    feedback_for_event = fetchall(
        """
        SELECT f.*, u.full_name AS user_name
        FROM event_feedback f
        JOIN users u ON f.user_id = u.id
        WHERE f.event_id = %s
        ORDER BY f.created_at DESC
        """,
        (event_id,),
    )

    return render_template(
        "event_detail.html",
        user=user,
        admin=current_admin(),
        event=event,
        ticket_prices=ticket_prices,
        feedback_for_event=feedback_for_event,
    )


@app.route("/event/<int:event_id>/feedback", methods=["GET", "POST"])
def event_feedback(event_id):
    user = require_user()
    if user is None:
        return redirect(url_for("login"))

    event = fetchone("SELECT * FROM events WHERE id = %s", (event_id,))
    if event is None:
        flash("Event not found.", "error")
        return redirect(url_for("home"))

    if not user_has_registered(user["id"], event_id):
        flash("You can give feedback only after completing registration for this event.", "error")
        return redirect(url_for("event_detail", event_id=event_id))

    if request.method == "POST":
        rating = int(request.form.get("rating", "0"))
        feedback_text = request.form.get("feedback", "").strip()
        if rating < 1 or rating > 5:
            flash("Rating must be between 1 and 5.", "error")
            return redirect(url_for("event_feedback", event_id=event_id))

        try:
            write_execute(
                """
                INSERT INTO event_feedback (user_id, event_id, rating, feedback)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE rating = VALUES(rating), feedback = VALUES(feedback)
                """,
                (user["id"], event_id, rating, feedback_text),
            )
            flash("Thank you! Your rating and feedback have been submitted.", "success")
            return redirect(url_for("my_feedback"))
        except pymysql.err.Error:
            rollback()
            flash("Could not save feedback.", "error")

    existing = fetchone(
        "SELECT * FROM event_feedback WHERE user_id = %s AND event_id = %s",
        (user["id"], event_id),
    )
    return render_template("event_feedback.html", user=user, event=event, existing=existing)


@app.route("/my-feedback")
def my_feedback():
    user = require_user()
    if user is None:
        return redirect(url_for("login"))
    feedback_rows = get_event_feedback_list(for_user_id=user["id"])
    return render_template("my_feedback.html", user=user, feedback_rows=feedback_rows)


@app.route("/admin/events")
def admin_events():
    admin = require_admin()
    if admin is None:
        return redirect(url_for("login"))
    events = fetchall("SELECT * FROM events ORDER BY event_date, event_time")
    revenue = get_revenue_summary()
    feedback_summary = fetchall(
        """
        SELECT e.title, AVG(f.rating) AS avg_rating, COUNT(f.id) AS total_reviews
        FROM event_feedback f
        JOIN events e ON f.event_id = e.id
        GROUP BY e.id, e.title
        ORDER BY avg_rating DESC
        """
    )
    all_feedback = get_event_feedback_list()
    return render_template(
        "admin_events.html",
        admin=admin,
        user=None,
        events=events,
        get_event_ticket_prices=get_event_ticket_prices,
        revenue=revenue,
        feedback_summary=feedback_summary,
        all_feedback=all_feedback,
    )


@app.route("/admin/events/new", methods=["GET", "POST"])
def create_event():
    admin = require_admin()
    if admin is None:
        return redirect(url_for("login"))
    if request.method == "POST":
        data = parse_event_form()
        if not data["title"] or data["category"] not in EVENT_CATEGORIES or not data["event_date"] or not data["event_time"] or not data["venue"] or not data["city"]:
            flash("Please fill all event details correctly.", "error")
            return redirect(url_for("create_event"))

        write_execute(
            """
            INSERT INTO events (title, category, description, event_date, event_time, venue, city, price, price_girls, price_vip, price_general)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                data["title"], data["category"], data["description"], data["event_date"], data["event_time"],
                data["venue"], data["city"], data["price"], data["price_girls"], data["price_vip"], data["price_general"],
            ),
        )
        flash("Event created successfully.", "success")
        return redirect(url_for("admin_events"))

    return render_template("admin_event_form.html", admin=admin, user=None, event=None, categories=EVENT_CATEGORIES)


@app.route("/admin/events/<int:event_id>/edit", methods=["GET", "POST"])
def edit_event(event_id):
    admin = require_admin()
    if admin is None:
        return redirect(url_for("login"))
    event = fetchone("SELECT * FROM events WHERE id = %s", (event_id,))
    if event is None:
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    if request.method == "POST":
        data = parse_event_form()
        if not data["title"] or data["category"] not in EVENT_CATEGORIES or not data["event_date"] or not data["event_time"] or not data["venue"] or not data["city"]:
            flash("Please fill all event details correctly.", "error")
            return redirect(url_for("edit_event", event_id=event_id))

        write_execute(
            """
            UPDATE events
            SET title = %s, category = %s, description = %s, event_date = %s, event_time = %s,
                venue = %s, city = %s, price = %s, price_girls = %s, price_vip = %s, price_general = %s
            WHERE id = %s
            """,
            (
                data["title"], data["category"], data["description"], data["event_date"], data["event_time"],
                data["venue"], data["city"], data["price"], data["price_girls"], data["price_vip"], data["price_general"], event_id,
            ),
        )
        flash("Event updated successfully.", "success")
        return redirect(url_for("admin_events"))

    return render_template("admin_event_form.html", admin=admin, user=None, event=event, categories=EVENT_CATEGORIES)


@app.route("/admin/events/<int:event_id>/delete", methods=["POST"])
def delete_event(event_id):
    admin = require_admin()
    if admin is None:
        return redirect(url_for("login"))
    write_execute("DELETE FROM events WHERE id = %s", (event_id,))
    flash("Event deleted successfully.", "success")
    return redirect(url_for("admin_events"))


@app.route("/admin/database")
def admin_database():
    admin = require_admin()
    if admin is None:
        return redirect(url_for("login"))

    tables = {
        "admins": fetchall("SELECT * FROM admins ORDER BY id DESC"),
        "users": fetchall("SELECT * FROM users ORDER BY id DESC"),
        "events": fetchall("SELECT * FROM events ORDER BY id DESC"),
        "ticket_orders": fetchall(
            """
            SELECT t.*, e.title AS event_title, u.full_name AS user_name
            FROM ticket_orders t
            JOIN events e ON t.event_id = e.id
            JOIN users u ON t.user_id = u.id
            ORDER BY t.id DESC
            """
        ),
        "participations": fetchall(
            """
            SELECT p.*, e.title AS event_title, u.full_name AS user_name
            FROM participations p
            JOIN events e ON p.event_id = e.id
            JOIN users u ON p.user_id = u.id
            ORDER BY p.id DESC
            """
        ),
        "joins": fetchall(
            """
            SELECT j.*, e.title AS event_title, u.full_name AS user_name
            FROM joins j
            JOIN events e ON j.event_id = e.id
            JOIN users u ON j.user_id = u.id
            ORDER BY j.id DESC
            """
        ),
        "login_logs": fetchall("SELECT * FROM login_logs ORDER BY id DESC"),
        "user_event_registrations": fetchall(
            """
            SELECT r.*, e.title AS event_title, u.full_name AS user_name
            FROM user_event_registrations r
            JOIN events e ON r.event_id = e.id
            JOIN users u ON r.user_id = u.id
            ORDER BY r.registration_id DESC
            """
        ),
        "event_feedback": fetchall(
            """
            SELECT f.*, e.title AS event_title, u.full_name AS user_name
            FROM event_feedback f
            JOIN events e ON f.event_id = e.id
            JOIN users u ON f.user_id = u.id
            ORDER BY f.id DESC
            """
        ),
        "event_revenue_summary (VIEW)": fetchall(
            "SELECT * FROM event_revenue_summary ORDER BY total_revenue DESC"
        ),
    }
    return render_template("admin_database.html", admin=admin, user=None, tables=tables, editable_tables=EDITABLE_TABLES)


@app.route("/admin/database/<table_name>/<int:record_id>/edit", methods=["GET", "POST"])
def edit_database_record(table_name, record_id):
    admin = require_admin()
    if admin is None:
        return redirect(url_for("login"))
    if table_name not in EDITABLE_TABLES:
        flash("This table cannot be edited from admin panel.", "error")
        return redirect(url_for("admin_database"))

    record = fetchone(f"SELECT * FROM {table_name} WHERE id = %s", (record_id,))
    if record is None:
        flash("Record not found.", "error")
        return redirect(url_for("admin_database"))

    if request.method == "POST":
        if table_name == "users":
            submitted_password = request.form.get("password", "").strip()
            if submitted_password and submitted_password != record["password"]:
                submitted_password = generate_password_hash(submitted_password)
            else:
                submitted_password = record["password"]
            write_execute(
                """
                UPDATE users SET full_name = %s, email = %s, password = %s, phone = %s
                WHERE id = %s
                """,
                (
                    request.form.get("full_name", "").strip(),
                    request.form.get("email", "").strip().lower(),
                    submitted_password,
                    request.form.get("phone", "").strip(),
                    record_id,
                ),
            )
        elif table_name == "events":
            data = parse_event_form()
            write_execute(
                """
            UPDATE events
            SET title = %s, category = %s, description = %s, event_date = %s, event_time = %s,
                venue = %s, city = %s, price = %s, price_girls = %s, price_vip = %s, price_general = %s
            WHERE id = %s
            """,
            (
                data["title"], data["category"], data["description"], data["event_date"], data["event_time"],
                data["venue"], data["city"], data["price"], data["price_girls"], data["price_vip"], data["price_general"], record_id,
            ),
        )
        flash("Record updated successfully.", "success")
        return redirect(url_for("admin_database"))

    return render_template(
        "admin_record_edit.html",
        admin=admin,
        user=None,
        table_name=table_name,
        record=record,
        categories=EVENT_CATEGORIES,
    )


@app.route("/admin/database/<table_name>/<int:record_id>/delete", methods=["POST"])
def delete_database_record(table_name, record_id):
    admin = require_admin()
    if admin is None:
        return redirect(url_for("login"))
    if table_name not in EDITABLE_TABLES:
        flash("This table cannot be deleted from admin panel.", "error")
        return redirect(url_for("admin_database"))

    if table_name == "users":
        write_execute("DELETE FROM users WHERE id = %s", (record_id,))
    elif table_name == "events":
        write_execute("DELETE FROM events WHERE id = %s", (record_id,))
    flash("Record deleted successfully.", "success")
    return redirect(url_for("admin_database"))


if __name__ == "__main__":
    import os
    import sys

    # Flask debug reloader parent process me dobara init_db na chale
    should_init = os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not app.debug
    if should_init:
        try:
            init_db()
            app.config["DB_READY"] = True
            print("MySQL connected successfully.")
            print(f"Database: {Config.MYSQL_DB}")
            print("Default admin: admin@eventhub.com / admin123")
        except pymysql.err.OperationalError as exc:
            print("MySQL connection failed:", exc)
            print("Make sure MySQL Server is running and config.py credentials are correct.")
            sys.exit(1)
        except Exception as exc:
            print("Startup error:", exc)
            sys.exit(1)
    app.run(debug=True)
