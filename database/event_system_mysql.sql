-- ============================================================
-- Event Management System - MySQL Database Script
-- Run this file in MySQL Workbench before starting the Flask app
--
-- NOTE: the Flask app (app.py -> init_db) also creates/updates this
-- schema automatically on first run, so this file is kept in sync
-- with it and can be used as a standalone reference / lab submission
-- script, or to set the database up before ever starting app.py.
--
-- Added for DBMS lab requirements on top of the original design:
--   1. CHECK constraints   -> chk_events_price, chk_ticket_quantity,
--                              chk_ticket_amount, chk_feedback_rating
--   2. AFTER INSERT TRIGGERS -> trg_ticket_orders_after_insert,
--                              trg_participations_after_insert,
--                              trg_joins_after_insert
--      (these keep events.total_bookings updated automatically)
--   3. VIEW                -> event_revenue_summary
--      (single source of truth for revenue per event, used in the
--       admin database panel instead of repeating the same JOIN +
--       GROUP BY query everywhere)
--   4. Passwords are now stored as salted hashes (werkzeug
--      generate_password_hash) instead of plain text. The default
--      admin password below is therefore a hash of "admin123".
-- ============================================================

CREATE DATABASE IF NOT EXISTS event_management_system;
USE event_management_system;

-- Separate admin table (only ONE admin should exist)
CREATE TABLE IF NOT EXISTS admins (
    id INT AUTO_INCREMENT PRIMARY KEY,
    full_name VARCHAR(120) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    password VARCHAR(255) NOT NULL,
    phone VARCHAR(20),
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Regular users only (no admin role here)
CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    full_name VARCHAR(120) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    password VARCHAR(255) NOT NULL,
    phone VARCHAR(20),
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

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
);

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
);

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
);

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
);

CREATE TABLE IF NOT EXISTS joins (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    event_id INT NOT NULL,
    attendee_name VARCHAR(120) NOT NULL,
    attendee_email VARCHAR(150) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_join_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_join_event FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS login_logs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    account_type ENUM('user', 'admin') NOT NULL,
    account_id INT NULL,
    email VARCHAR(150) NOT NULL,
    status ENUM('success', 'failed') NOT NULL,
    ip_address VARCHAR(45),
    user_agent VARCHAR(255),
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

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
);

-- SQL INDEX for Search by Keyword
CREATE INDEX idx_events_title ON events(title);
CREATE INDEX idx_events_category ON events(category);
CREATE INDEX idx_events_venue ON events(venue);
CREATE INDEX idx_events_description ON events(description(100));

-- ============================================================
-- TRIGGERS
-- Keep events.total_bookings in sync automatically whenever a
-- new ticket order / participation / join row is inserted, instead
-- of recalculating the count in Python on every page load.
-- ============================================================

DELIMITER //

DROP TRIGGER IF EXISTS trg_ticket_orders_after_insert//
CREATE TRIGGER trg_ticket_orders_after_insert
AFTER INSERT ON ticket_orders
FOR EACH ROW
BEGIN
    UPDATE events SET total_bookings = total_bookings + NEW.quantity
    WHERE id = NEW.event_id;
END//

DROP TRIGGER IF EXISTS trg_participations_after_insert//
CREATE TRIGGER trg_participations_after_insert
AFTER INSERT ON participations
FOR EACH ROW
BEGIN
    UPDATE events SET total_bookings = total_bookings + 1
    WHERE id = NEW.event_id;
END//

DROP TRIGGER IF EXISTS trg_joins_after_insert//
CREATE TRIGGER trg_joins_after_insert
AFTER INSERT ON joins
FOR EACH ROW
BEGIN
    UPDATE events SET total_bookings = total_bookings + 1
    WHERE id = NEW.event_id;
END//

DELIMITER ;

-- ============================================================
-- VIEW
-- Single source of truth for revenue-per-event, combining ticket
-- sales, competition participations, and workshop/seminar joins.
-- ============================================================

DROP VIEW IF EXISTS event_revenue_summary;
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
) j ON j.event_id = e.id;

-- Default single admin (only insert if admins table is empty)
-- Password below is the werkzeug scrypt hash of "admin123" so it matches
-- exactly what the Flask app expects when checking the password on login.
INSERT INTO admins (full_name, email, password, phone)
SELECT 'System Admin', 'admin@eventhub.com',
       'scrypt:32768:8:1$7274WySqa55gAJTA$023974b3faa7a6f14979e9890b23e76f82930802d8eee52d875a835f928544e61451a15e3b0f9d2aac9d4f000b783ef3331e087bebee26138255b7e9c303565b',
       '0000000000'
WHERE NOT EXISTS (SELECT 1 FROM admins);

INSERT INTO events (title, category, description, event_date, event_time, venue, city, price, price_girls, price_vip, price_general) VALUES
('Grand Sufi Qawali Night', 'qawali', 'Live qawali night with top artists.', '2026-06-10', '07:30 PM', 'City Hall Arena', 'Lahore', 0, 30000, 5000, 2500),
('Rock Concert 2026', 'concert', 'High energy live concert with famous bands.', '2026-06-18', '08:00 PM', 'Open Air Stadium', 'Karachi', 0, 30000, 5000, 2500),
('National Coding Hackathon', 'hackathon', '24-hour coding challenge for innovators.', '2026-07-05', '10:00 AM', 'Tech Park Convention Center', 'Islamabad', 500, NULL, NULL, NULL),
('AI Startup Competition', 'competition', 'Pitch and build solutions for real-world problems.', '2026-07-12', '09:00 AM', 'Innovation Hub', 'Rawalpindi', 350, NULL, NULL, NULL),
('Web Development Workshop', 'workshop', 'Hands-on workshop on modern web stacks.', '2026-06-22', '11:00 AM', 'Skill Labs Campus', 'Lahore', 700, NULL, NULL, NULL),
('Career Growth Seminar', 'seminar', 'Industry experts share career strategies.', '2026-06-28', '03:00 PM', 'Business Center Auditorium', 'Multan', 300, NULL, NULL, NULL);

SHOW TABLES;
DESCRIBE admins;
DESCRIBE users;
DESCRIBE events;
DESCRIBE event_feedback;
DESCRIBE ticket_orders;
DESCRIBE participations;
DESCRIBE joins;
DESCRIBE login_logs;
DESCRIBE user_event_registrations;
SHOW TRIGGERS;
SELECT * FROM event_revenue_summary;
