from flask import Flask, render_template, request, redirect, flash, session, url_for, jsonify
import os
from datetime import datetime
from functools import wraps

import mysql.connector
from mysql.connector import Error
from werkzeug.security import generate_password_hash, check_password_hash

try:
    from zoneinfo import ZoneInfo
    TIMEZONE = ZoneInfo("Asia/Jakarta")
except Exception:
    TIMEZONE = None

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "ganti-dengan-secret-yang-lebih-aman")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", "020307"),
    "database": os.getenv("DB_NAME", "rt_rw"),
}


def get_db_connection():
    return mysql.connector.connect(**DB_CONFIG)


def get_now():
    if TIMEZONE:
        return datetime.now(TIMEZONE)
    return datetime.now()


def get_time_data():
    now = get_now()

    hari_indo = {
        "Monday": "Senin",
        "Tuesday": "Selasa",
        "Wednesday": "Rabu",
        "Thursday": "Kamis",
        "Friday": "Jumat",
        "Saturday": "Sabtu",
        "Sunday": "Minggu",
    }

    bulan_indo = {
        1: "Januari",
        2: "Februari",
        3: "Maret",
        4: "April",
        5: "Mei",
        6: "Juni",
        7: "Juli",
        8: "Agustus",
        9: "September",
        10: "Oktober",
        11: "November",
        12: "Desember",
    }

    hour = now.hour
    if 4 <= hour < 11:
        period = "pagi"
        icon = "sun"
    elif 11 <= hour < 15:
        period = "siang"
        icon = "sun"
    elif 15 <= hour < 18:
        period = "sore"
        icon = "sun"
    else:
        period = "malam"
        icon = "moon"

    return {
        "current_day_name": hari_indo[now.strftime("%A")],
        "current_day": now.day,
        "current_month_name": bulan_indo[now.month],
        "current_year": now.year,
        "current_time_only": now.strftime("%H:%M:%S"),
        "current_period": period,
        "time_icon": icon,
    }


def format_rupiah(value):
    return "{:,.0f}".format(float(value or 0)).replace(",", ".")


def normalize_phone(phone: str) -> str:
    return "".join(ch for ch in (phone or "") if ch.isdigit())


def safe_close(cursor=None, conn=None):
    try:
        if cursor:
            cursor.close()
    except Exception:
        pass
    try:
        if conn and conn.is_connected():
            conn.close()
    except Exception:
        pass


def parse_positive_amount(raw_value: str):
    raw_value = (raw_value or "").strip().replace(",", ".")
    try:
        amount = float(raw_value)
    except ValueError:
        return None
    if amount <= 0:
        return None
    return amount


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "id_user" not in session:
            flash("Silakan login dulu.", "danger")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "id_user" not in session:
            flash("Silakan login dulu.", "danger")
            return redirect(url_for("login"))
        if session.get("role") != "ketua_rt":
            flash("Akses ditolak.", "danger")
            return redirect(url_for("dashboard_warga"))
        return f(*args, **kwargs)
    return wrapper


def warga_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "id_user" not in session:
            flash("Silakan login dulu.", "danger")
            return redirect(url_for("login"))
        if session.get("role") == "ketua_rt":
            return redirect(url_for("dashboard_admin"))
        return f(*args, **kwargs)
    return wrapper


def column_exists(cursor, table_name, column_name):
    cursor.execute(
        """
        SELECT COUNT(*)
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = %s
          AND TABLE_NAME = %s
          AND COLUMN_NAME = %s
        """,
        (DB_CONFIG["database"], table_name, column_name),
    )
    result = cursor.fetchone()
    return bool(result and result[0] > 0)


def ensure_feedback_table():
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS feedback (
                id_feedback INT AUTO_INCREMENT PRIMARY KEY,
                id_user INT NULL,
                nama VARCHAR(120) NOT NULL DEFAULT 'Anonim',
                kategori VARCHAR(100) NOT NULL,
                isi TEXT NOT NULL,
                is_anonymous TINYINT(1) NOT NULL DEFAULT 1,
                status ENUM('baru', 'diproses', 'selesai') NOT NULL DEFAULT 'baru',
                balasan_admin TEXT NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )

        if not column_exists(cursor, "feedback", "is_anonymous"):
            cursor.execute(
                """
                ALTER TABLE feedback
                ADD COLUMN is_anonymous TINYINT(1) NOT NULL DEFAULT 1
                AFTER isi
                """
            )

        cursor.execute(
            """
            UPDATE feedback
            SET nama = 'Anonim'
            WHERE nama IS NULL OR TRIM(nama) = ''
            """
        )

        conn.commit()
    finally:
        safe_close(cursor, conn)


@app.before_request
def boot_feedback_table():
    if not getattr(app, "_feedback_bootstrapped", False):
        try:
            ensure_feedback_table()
        except Exception:
            pass
        app._feedback_bootstrapped = True


@app.route("/", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        phone = normalize_phone(request.form.get("phone", ""))
        password = request.form.get("password", "")

        if not phone or not password:
            flash("No HP dan password wajib diisi.", "danger")
            return render_template("login.html")

        conn = None
        cursor = None
        try:
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM users WHERE phone = %s LIMIT 1", (phone,))
            user = cursor.fetchone()

            if user and check_password_hash(user["password"], password):
                session.clear()
                session["id_user"] = user["id_user"]
                session["name"] = user["name"]
                session["role"] = user["role"]
                flash("Login berhasil.", "success")

                if user["role"] == "ketua_rt":
                    return redirect(url_for("dashboard_admin"))
                return redirect(url_for("dashboard_warga"))

            flash("No HP atau password salah.", "danger")
        except Error as e:
            flash(f"Error database: {e}", "danger")
        finally:
            safe_close(cursor, conn)

    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        gender = request.form.get("gender", "").strip()
        phone = normalize_phone(request.form.get("phone", ""))
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not name or not gender or not phone or not password:
            flash("Semua field wajib diisi.", "danger")
            return render_template("register.html")

        if len(phone) < 10:
            flash("No HP tidak valid.", "danger")
            return render_template("register.html")

        if len(password) < 6:
            flash("Password minimal 6 karakter.", "danger")
            return render_template("register.html")

        if confirm_password and password != confirm_password:
            flash("Konfirmasi password tidak sama.", "danger")
            return render_template("register.html")

        conn = None
        cursor = None
        try:
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT id_user FROM users WHERE phone = %s LIMIT 1", (phone,))
            existing = cursor.fetchone()

            if existing:
                flash("No HP sudah terdaftar.", "danger")
                return redirect(url_for("register"))

            hashed_password = generate_password_hash(password)
            cursor.execute(
                """
                INSERT INTO users (name, gender, phone, password, role)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (name, gender, phone, hashed_password, "warga"),
            )
            conn.commit()
            flash("Registrasi berhasil. Silakan login.", "success")
            return redirect(url_for("login"))
        except Error as e:
            flash(f"Error database: {e}", "danger")
        finally:
            safe_close(cursor, conn)

    return render_template("register.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Anda berhasil logout.", "success")
    return redirect(url_for("login"))


@app.route("/api/time")
@login_required
def api_time():
    time_data = get_time_data()
    return jsonify(
        {
            "day_name": time_data["current_day_name"],
            "day": time_data["current_day"],
            "month": time_data["current_month_name"],
            "year": time_data["current_year"],
            "time": time_data["current_time_only"],
            "period": time_data["current_period"],
            "icon": time_data["time_icon"],
        }
    )


@app.route("/dashboard/admin")
@admin_required
def dashboard_admin():
    dashboard_stats = {
        "total_kategori": 3,
        "kegiatan": {"total": 0, "rencana": 0, "proses": 0, "selesai": 0},
        "keuangan": {
            "total": 0,
            "total_masuk": 0,
            "total_keluar": 0,
            "saldo": 0,
            "total_masuk_fmt": "0",
            "saldo_fmt": "0",
        },
        "feedback": {"total": 0, "baru": 0, "selesai": 0},
    }

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN status = 'rencana' THEN 1 ELSE 0 END), 0) AS rencana,
                COALESCE(SUM(CASE WHEN status = 'proses' THEN 1 ELSE 0 END), 0) AS proses,
                COALESCE(SUM(CASE WHEN status = 'selesai' THEN 1 ELSE 0 END), 0) AS selesai
            FROM laporan_kegiatan
            """
        )
        kegiatan = cursor.fetchone() or {}

        cursor.execute(
            """
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN jenis = 'masuk' THEN jumlah ELSE 0 END), 0) AS total_masuk,
                COALESCE(SUM(CASE WHEN jenis = 'keluar' THEN jumlah ELSE 0 END), 0) AS total_keluar
            FROM laporan_keuangan
            """
        )
        keuangan = cursor.fetchone() or {}

        cursor.execute(
            """
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN status = 'baru' THEN 1 ELSE 0 END), 0) AS baru,
                COALESCE(SUM(CASE WHEN status = 'selesai' THEN 1 ELSE 0 END), 0) AS selesai
            FROM feedback
            """
        )
        feedback = cursor.fetchone() or {}

        dashboard_stats["kegiatan"] = {
            "total": int(kegiatan.get("total", 0) or 0),
            "rencana": int(kegiatan.get("rencana", 0) or 0),
            "proses": int(kegiatan.get("proses", 0) or 0),
            "selesai": int(kegiatan.get("selesai", 0) or 0),
        }

        total_masuk = float(keuangan.get("total_masuk", 0) or 0)
        total_keluar = float(keuangan.get("total_keluar", 0) or 0)
        saldo = total_masuk - total_keluar
        dashboard_stats["keuangan"] = {
            "total": int(keuangan.get("total", 0) or 0),
            "total_masuk": total_masuk,
            "total_keluar": total_keluar,
            "saldo": saldo,
            "total_masuk_fmt": format_rupiah(total_masuk),
            "saldo_fmt": format_rupiah(saldo),
        }

        dashboard_stats["feedback"] = {
            "total": int(feedback.get("total", 0) or 0),
            "baru": int(feedback.get("baru", 0) or 0),
            "selesai": int(feedback.get("selesai", 0) or 0),
        }
    except Error as e:
        flash(f"Gagal memuat rekap dashboard: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return render_template(
        "dashboard_admin.html",
        name=session["name"],
        role=session["role"],
        dashboard_stats=dashboard_stats,
        **get_time_data(),
    )


@app.route("/dashboard/warga")
@warga_required
def dashboard_warga():
    feedback_user = []
    kegiatan_terbaru = []
    total_feedback = 0

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT id_feedback, kategori, isi, status, balasan_admin, created_at, is_anonymous
            FROM feedback
            WHERE id_user = %s
            ORDER BY id_feedback DESC
            LIMIT 10
            """,
            (session["id_user"],),
        )
        feedback_user = cursor.fetchall() or []

        for item in feedback_user:
            if item.get("created_at"):
                item["created_at_fmt"] = item["created_at"].strftime("%d-%m-%Y %H:%M")
            else:
                item["created_at_fmt"] = "-"

        total_feedback = len(feedback_user)

        cursor.execute(
            """
            SELECT judul_kegiatan, tanggal_kegiatan, waktu_kegiatan, lokasi, status
            FROM laporan_kegiatan
            ORDER BY tanggal_kegiatan DESC, waktu_kegiatan DESC, id_kegiatan DESC
            LIMIT 5
            """
        )
        kegiatan_terbaru = cursor.fetchall() or []

        for item in kegiatan_terbaru:
            if item.get("tanggal_kegiatan"):
                item["tanggal_kegiatan"] = item["tanggal_kegiatan"].strftime("%d-%m-%Y")
            if item.get("waktu_kegiatan"):
                item["waktu_kegiatan"] = str(item["waktu_kegiatan"])[:5]

    except Error as e:
        flash(f"Gagal memuat dashboard warga: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return render_template(
        "dashboard_warga.html",
        name=session["name"],
        role=session["role"],
        feedback_user=feedback_user,
        total_feedback=total_feedback,
        kegiatan_terbaru=kegiatan_terbaru,
        **get_time_data(),
    )


@app.route("/feedback-warga")
@warga_required
def feedback_warga():
    feedback_user = []
    total_feedback = 0

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT id_feedback, kategori, isi, status, balasan_admin, created_at, is_anonymous
            FROM feedback
            WHERE id_user = %s
            ORDER BY id_feedback DESC
            LIMIT 10
            """,
            (session["id_user"],),
        )
        feedback_user = cursor.fetchall() or []

        for item in feedback_user:
            if item.get("created_at"):
                item["created_at_fmt"] = item["created_at"].strftime("%d-%m-%Y %H:%M")
            else:
                item["created_at_fmt"] = "-"

        total_feedback = len(feedback_user)

    except Error as e:
        flash(f"Gagal memuat halaman feedback warga: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return render_template(
        "feedback_warga.html",
        name=session["name"],
        role=session["role"],
        feedback_user=feedback_user,
        total_feedback=total_feedback,
        **get_time_data(),
    )


@app.route("/feedback/create", methods=["POST"])
@warga_required
def create_feedback():
    kategori = request.form.get("kategori", "").strip()
    isi = request.form.get("isi", "").strip()

    anonymous_raw = request.form.get("is_anonymous", "1").strip().lower()
    is_anonymous = 0 if anonymous_raw in {"0", "false", "off", "tidak"} else 1

    if not kategori or not isi:
        flash("Kategori dan isi feedback wajib diisi.", "danger")
        return redirect(url_for("feedback_warga"))

    nama_pengirim = "Anonim" if is_anonymous else session["name"]

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO feedback (id_user, nama, kategori, isi, is_anonymous, status)
            VALUES (%s, %s, %s, %s, %s, 'baru')
            """,
            (session["id_user"], nama_pengirim, kategori, isi, is_anonymous),
        )
        conn.commit()
        flash("Feedback berhasil dikirim ke admin.", "success")
    except Error as e:
        flash(f"Gagal mengirim feedback: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return redirect(url_for("feedback_warga"))


@app.route("/laporan-kegiatan")
@admin_required
def laporan_kegiatan():
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip().lower()
    edit_id = request.args.get("edit")

    kegiatan = []
    stats = {"total": 0, "rencana": 0, "proses": 0, "selesai": 0}
    edit_data = None

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        query = """
            SELECT *
            FROM laporan_kegiatan
            WHERE (%s = '' OR judul_kegiatan LIKE %s OR lokasi LIKE %s OR penanggung_jawab LIKE %s)
              AND (%s = '' OR status = %s)
            ORDER BY tanggal_kegiatan DESC, waktu_kegiatan DESC, id_kegiatan DESC
        """
        like_q = f"%{q}%"
        cursor.execute(query, (q, like_q, like_q, like_q, status_filter, status_filter))
        kegiatan = cursor.fetchall() or []

        cursor.execute(
            """
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN status = 'rencana' THEN 1 ELSE 0 END), 0) AS rencana,
                COALESCE(SUM(CASE WHEN status = 'proses' THEN 1 ELSE 0 END), 0) AS proses,
                COALESCE(SUM(CASE WHEN status = 'selesai' THEN 1 ELSE 0 END), 0) AS selesai
            FROM laporan_kegiatan
            """
        )
        stats = cursor.fetchone() or stats

        if edit_id:
            cursor.execute("SELECT * FROM laporan_kegiatan WHERE id_kegiatan = %s", (edit_id,))
            edit_data = cursor.fetchone()
            if edit_data and edit_data.get("tanggal_kegiatan"):
                edit_data["tanggal_kegiatan"] = edit_data["tanggal_kegiatan"].strftime("%Y-%m-%d")
            if edit_data and edit_data.get("waktu_kegiatan"):
                edit_data["waktu_kegiatan"] = str(edit_data["waktu_kegiatan"])[:5]

        for item in kegiatan:
            if item.get("tanggal_kegiatan"):
                item["tanggal_kegiatan"] = item["tanggal_kegiatan"].strftime("%d-%m-%Y")
            if item.get("waktu_kegiatan"):
                item["waktu_kegiatan"] = str(item["waktu_kegiatan"])[:5]
    except Error as e:
        flash(f"Gagal memuat data kegiatan: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return render_template(
        "laporan_kegiatan_admin.html",
        name=session["name"],
        role=session["role"],
        kegiatan=kegiatan,
        stats={
            "total": int(stats.get("total", 0) or 0),
            "rencana": int(stats.get("rencana", 0) or 0),
            "proses": int(stats.get("proses", 0) or 0),
            "selesai": int(stats.get("selesai", 0) or 0),
        },
        edit_data=edit_data,
        q=q,
        status_filter=status_filter,
        **get_time_data(),
    )


@app.route("/laporan-kegiatan-warga")
@warga_required
def laporan_kegiatan_warga():
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip().lower()

    kegiatan = []
    stats = {"total": 0, "rencana": 0, "proses": 0, "selesai": 0}

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        query = """
            SELECT *
            FROM laporan_kegiatan
            WHERE (%s = '' OR judul_kegiatan LIKE %s OR lokasi LIKE %s OR penanggung_jawab LIKE %s)
              AND (%s = '' OR status = %s)
            ORDER BY tanggal_kegiatan DESC, waktu_kegiatan DESC, id_kegiatan DESC
        """
        like_q = f"%{q}%"
        cursor.execute(query, (q, like_q, like_q, like_q, status_filter, status_filter))
        kegiatan = cursor.fetchall() or []

        cursor.execute(
            """
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN status = 'rencana' THEN 1 ELSE 0 END), 0) AS rencana,
                COALESCE(SUM(CASE WHEN status = 'proses' THEN 1 ELSE 0 END), 0) AS proses,
                COALESCE(SUM(CASE WHEN status = 'selesai' THEN 1 ELSE 0 END), 0) AS selesai
            FROM laporan_kegiatan
            """
        )
        stats = cursor.fetchone() or stats

        for item in kegiatan:
            if item.get("tanggal_kegiatan"):
                item["tanggal_kegiatan"] = item["tanggal_kegiatan"].strftime("%d-%m-%Y")
            if item.get("waktu_kegiatan"):
                item["waktu_kegiatan"] = str(item["waktu_kegiatan"])[:5]
    except Error as e:
        flash(f"Gagal memuat data kegiatan warga: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return render_template(
        "laporan_kegiatan_warga.html",
        name=session["name"],
        role=session["role"],
        kegiatan=kegiatan,
        stats={
            "total": int(stats.get("total", 0) or 0),
            "rencana": int(stats.get("rencana", 0) or 0),
            "proses": int(stats.get("proses", 0) or 0),
            "selesai": int(stats.get("selesai", 0) or 0),
        },
        q=q,
        status_filter=status_filter,
        **get_time_data(),
    )


@app.route("/laporan-kegiatan/create", methods=["POST"])
@admin_required
def create_laporan_kegiatan():
    data = {
        "judul_kegiatan": request.form.get("judul_kegiatan", "").strip(),
        "tanggal_kegiatan": request.form.get("tanggal_kegiatan", "").strip(),
        "waktu_kegiatan": request.form.get("waktu_kegiatan", "").strip(),
        "lokasi": request.form.get("lokasi", "").strip(),
        "penanggung_jawab": request.form.get("penanggung_jawab", "").strip(),
        "status": request.form.get("status", "").strip().lower(),
        "deskripsi": request.form.get("deskripsi", "").strip(),
    }

    if not all([
        data["judul_kegiatan"],
        data["tanggal_kegiatan"],
        data["waktu_kegiatan"],
        data["lokasi"],
        data["penanggung_jawab"],
        data["status"],
    ]):
        flash("Semua field utama kegiatan wajib diisi.", "danger")
        return redirect(url_for("laporan_kegiatan"))

    if data["status"] not in {"rencana", "proses", "selesai"}:
        flash("Status kegiatan tidak valid.", "danger")
        return redirect(url_for("laporan_kegiatan"))

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO laporan_kegiatan
            (judul_kegiatan, tanggal_kegiatan, waktu_kegiatan, lokasi, penanggung_jawab, status, deskripsi)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                data["judul_kegiatan"],
                data["tanggal_kegiatan"],
                data["waktu_kegiatan"],
                data["lokasi"],
                data["penanggung_jawab"],
                data["status"],
                data["deskripsi"],
            ),
        )
        conn.commit()
        flash("Laporan kegiatan berhasil ditambahkan.", "success")
    except Error as e:
        flash(f"Gagal menambahkan data kegiatan: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return redirect(url_for("laporan_kegiatan"))


@app.route("/laporan-kegiatan/update/<int:id_kegiatan>", methods=["POST"])
@admin_required
def update_laporan_kegiatan(id_kegiatan):
    data = {
        "judul_kegiatan": request.form.get("judul_kegiatan", "").strip(),
        "tanggal_kegiatan": request.form.get("tanggal_kegiatan", "").strip(),
        "waktu_kegiatan": request.form.get("waktu_kegiatan", "").strip(),
        "lokasi": request.form.get("lokasi", "").strip(),
        "penanggung_jawab": request.form.get("penanggung_jawab", "").strip(),
        "status": request.form.get("status", "").strip().lower(),
        "deskripsi": request.form.get("deskripsi", "").strip(),
    }

    if not all([
        data["judul_kegiatan"],
        data["tanggal_kegiatan"],
        data["waktu_kegiatan"],
        data["lokasi"],
        data["penanggung_jawab"],
        data["status"],
    ]):
        flash("Semua field utama kegiatan wajib diisi.", "danger")
        return redirect(url_for("laporan_kegiatan"))

    if data["status"] not in {"rencana", "proses", "selesai"}:
        flash("Status kegiatan tidak valid.", "danger")
        return redirect(url_for("laporan_kegiatan"))

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE laporan_kegiatan
            SET judul_kegiatan = %s,
                tanggal_kegiatan = %s,
                waktu_kegiatan = %s,
                lokasi = %s,
                penanggung_jawab = %s,
                status = %s,
                deskripsi = %s
            WHERE id_kegiatan = %s
            """,
            (
                data["judul_kegiatan"],
                data["tanggal_kegiatan"],
                data["waktu_kegiatan"],
                data["lokasi"],
                data["penanggung_jawab"],
                data["status"],
                data["deskripsi"],
                id_kegiatan,
            ),
        )
        conn.commit()
        if cursor.rowcount:
            flash("Laporan kegiatan berhasil diperbarui.", "success")
        else:
            flash("Data kegiatan tidak ditemukan.", "danger")
    except Error as e:
        flash(f"Gagal memperbarui data kegiatan: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return redirect(url_for("laporan_kegiatan"))


@app.route("/laporan-kegiatan/delete/<int:id_kegiatan>", methods=["POST"])
@admin_required
def delete_laporan_kegiatan(id_kegiatan):
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM laporan_kegiatan WHERE id_kegiatan = %s", (id_kegiatan,))
        conn.commit()
        if cursor.rowcount:
            flash("Laporan kegiatan berhasil dihapus.", "success")
        else:
            flash("Data kegiatan tidak ditemukan.", "danger")
    except Error as e:
        flash(f"Gagal menghapus data kegiatan: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return redirect(url_for("laporan_kegiatan"))


@app.route("/laporan-keuangan")
@admin_required
def laporan_keuangan():
    q = request.args.get("q", "").strip()
    jenis_filter = request.args.get("jenis", "").strip().lower()
    edit_id = request.args.get("edit")

    keuangan = []
    stats = {"total": 0, "total_masuk": 0, "total_keluar": 0, "saldo": 0}
    edit_data = None

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        query = """
            SELECT *
            FROM laporan_keuangan
            WHERE (%s = '' OR keterangan LIKE %s OR kategori LIKE %s OR penanggung_jawab LIKE %s)
              AND (%s = '' OR jenis = %s)
            ORDER BY tanggal_transaksi DESC, id_keuangan DESC
        """
        like_q = f"%{q}%"
        cursor.execute(query, (q, like_q, like_q, like_q, jenis_filter, jenis_filter))
        keuangan = cursor.fetchall() or []

        cursor.execute(
            """
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN jenis = 'masuk' THEN jumlah ELSE 0 END), 0) AS total_masuk,
                COALESCE(SUM(CASE WHEN jenis = 'keluar' THEN jumlah ELSE 0 END), 0) AS total_keluar
            FROM laporan_keuangan
            """
        )
        stats_raw = cursor.fetchone() or {}
        total_masuk = float(stats_raw.get("total_masuk", 0) or 0)
        total_keluar = float(stats_raw.get("total_keluar", 0) or 0)
        stats = {
            "total": int(stats_raw.get("total", 0) or 0),
            "total_masuk": total_masuk,
            "total_keluar": total_keluar,
            "saldo": total_masuk - total_keluar,
        }

        if edit_id:
            cursor.execute("SELECT * FROM laporan_keuangan WHERE id_keuangan = %s", (edit_id,))
            edit_data = cursor.fetchone()
            if edit_data and edit_data.get("tanggal_transaksi"):
                edit_data["tanggal_transaksi"] = edit_data["tanggal_transaksi"].strftime("%Y-%m-%d")

        for item in keuangan:
            if item.get("tanggal_transaksi"):
                item["tanggal_transaksi"] = item["tanggal_transaksi"].strftime("%d-%m-%Y")
            if item.get("jumlah") is not None:
                item["jumlah"] = float(item["jumlah"])
    except Error as e:
        flash(f"Gagal memuat data keuangan: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return render_template(
        "laporan_keuangan_admin.html",
        name=session["name"],
        role=session["role"],
        keuangan=keuangan,
        stats=stats,
        edit_data=edit_data,
        q=q,
        jenis_filter=jenis_filter,
        **get_time_data(),
    )


@app.route("/laporan-keuangan-warga")
@warga_required
def laporan_keuangan_warga():
    q = request.args.get("q", "").strip()
    jenis_filter = request.args.get("jenis", "").strip().lower()

    keuangan = []
    stats = {"total": 0, "total_masuk": 0, "total_keluar": 0, "saldo": 0}

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        query = """
            SELECT *
            FROM laporan_keuangan
            WHERE (%s = '' OR keterangan LIKE %s OR kategori LIKE %s OR penanggung_jawab LIKE %s)
              AND (%s = '' OR jenis = %s)
            ORDER BY tanggal_transaksi DESC, id_keuangan DESC
        """
        like_q = f"%{q}%"
        cursor.execute(query, (q, like_q, like_q, like_q, jenis_filter, jenis_filter))
        keuangan = cursor.fetchall() or []

        cursor.execute(
            """
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN jenis = 'masuk' THEN jumlah ELSE 0 END), 0) AS total_masuk,
                COALESCE(SUM(CASE WHEN jenis = 'keluar' THEN jumlah ELSE 0 END), 0) AS total_keluar
            FROM laporan_keuangan
            """
        )
        stats_raw = cursor.fetchone() or {}
        total_masuk = float(stats_raw.get("total_masuk", 0) or 0)
        total_keluar = float(stats_raw.get("total_keluar", 0) or 0)
        stats = {
            "total": int(stats_raw.get("total", 0) or 0),
            "total_masuk": total_masuk,
            "total_keluar": total_keluar,
            "saldo": total_masuk - total_keluar,
        }

        for item in keuangan:
            if item.get("tanggal_transaksi"):
                item["tanggal_transaksi"] = item["tanggal_transaksi"].strftime("%d-%m-%Y")
            if item.get("jumlah") is not None:
                item["jumlah"] = float(item["jumlah"])
    except Error as e:
        flash(f"Gagal memuat data keuangan warga: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return render_template(
        "laporan_keuangan_warga.html",
        name=session["name"],
        role=session["role"],
        keuangan=keuangan,
        stats=stats,
        q=q,
        jenis_filter=jenis_filter,
        **get_time_data(),
    )


@app.route("/laporan-keuangan/create", methods=["POST"])
@admin_required
def create_laporan_keuangan():
    data = {
        "keterangan": request.form.get("keterangan", "").strip(),
        "tanggal_transaksi": request.form.get("tanggal_transaksi", "").strip(),
        "jumlah": request.form.get("jumlah", "").strip(),
        "jenis": request.form.get("jenis", "").strip().lower(),
        "kategori": request.form.get("kategori", "").strip(),
        "penanggung_jawab": request.form.get("penanggung_jawab", "").strip(),
        "catatan": request.form.get("catatan", "").strip(),
    }

    if not all([
        data["keterangan"],
        data["tanggal_transaksi"],
        data["jumlah"],
        data["jenis"],
        data["kategori"],
        data["penanggung_jawab"],
    ]):
        flash("Semua field utama transaksi wajib diisi.", "danger")
        return redirect(url_for("laporan_keuangan"))

    if data["jenis"] not in {"masuk", "keluar"}:
        flash("Jenis transaksi tidak valid.", "danger")
        return redirect(url_for("laporan_keuangan"))

    jumlah_numeric = parse_positive_amount(data["jumlah"])
    if jumlah_numeric is None:
        flash("Jumlah transaksi harus berupa angka yang valid dan lebih dari 0.", "danger")
        return redirect(url_for("laporan_keuangan"))

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO laporan_keuangan
            (keterangan, tanggal_transaksi, jumlah, jenis, kategori, penanggung_jawab, catatan)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                data["keterangan"],
                data["tanggal_transaksi"],
                jumlah_numeric,
                data["jenis"],
                data["kategori"],
                data["penanggung_jawab"],
                data["catatan"],
            ),
        )
        conn.commit()
        flash("Transaksi keuangan berhasil ditambahkan.", "success")
    except Error as e:
        flash(f"Gagal menambahkan transaksi: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return redirect(url_for("laporan_keuangan"))


@app.route("/laporan-keuangan/update/<int:id_keuangan>", methods=["POST"])
@admin_required
def update_laporan_keuangan(id_keuangan):
    data = {
        "keterangan": request.form.get("keterangan", "").strip(),
        "tanggal_transaksi": request.form.get("tanggal_transaksi", "").strip(),
        "jumlah": request.form.get("jumlah", "").strip(),
        "jenis": request.form.get("jenis", "").strip().lower(),
        "kategori": request.form.get("kategori", "").strip(),
        "penanggung_jawab": request.form.get("penanggung_jawab", "").strip(),
        "catatan": request.form.get("catatan", "").strip(),
    }

    if not all([
        data["keterangan"],
        data["tanggal_transaksi"],
        data["jumlah"],
        data["jenis"],
        data["kategori"],
        data["penanggung_jawab"],
    ]):
        flash("Semua field utama transaksi wajib diisi.", "danger")
        return redirect(url_for("laporan_keuangan"))

    if data["jenis"] not in {"masuk", "keluar"}:
        flash("Jenis transaksi tidak valid.", "danger")
        return redirect(url_for("laporan_keuangan"))

    jumlah_numeric = parse_positive_amount(data["jumlah"])
    if jumlah_numeric is None:
        flash("Jumlah transaksi harus berupa angka yang valid dan lebih dari 0.", "danger")
        return redirect(url_for("laporan_keuangan"))

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE laporan_keuangan
            SET keterangan = %s,
                tanggal_transaksi = %s,
                jumlah = %s,
                jenis = %s,
                kategori = %s,
                penanggung_jawab = %s,
                catatan = %s
            WHERE id_keuangan = %s
            """,
            (
                data["keterangan"],
                data["tanggal_transaksi"],
                jumlah_numeric,
                data["jenis"],
                data["kategori"],
                data["penanggung_jawab"],
                data["catatan"],
                id_keuangan,
            ),
        )
        conn.commit()
        if cursor.rowcount:
            flash("Transaksi keuangan berhasil diperbarui.", "success")
        else:
            flash("Data transaksi tidak ditemukan.", "danger")
    except Error as e:
        flash(f"Gagal memperbarui transaksi: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return redirect(url_for("laporan_keuangan"))


@app.route("/laporan-keuangan/delete/<int:id_keuangan>", methods=["POST"])
@admin_required
def delete_laporan_keuangan(id_keuangan):
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM laporan_keuangan WHERE id_keuangan = %s", (id_keuangan,))
        conn.commit()
        if cursor.rowcount:
            flash("Transaksi keuangan berhasil dihapus.", "success")
        else:
            flash("Data transaksi tidak ditemukan.", "danger")
    except Error as e:
        flash(f"Gagal menghapus transaksi: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return redirect(url_for("laporan_keuangan"))


@app.route("/feedback")
@admin_required
def feedback():
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip().lower()

    feedback_list = []
    feedback_baru = 0
    feedback_selesai = 0

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        like_q = f"%{q}%"
        cursor.execute(
            """
            SELECT
                id_feedback,
                CASE
                    WHEN is_anonymous = 1 THEN 'Anonim'
                    ELSE nama
                END AS nama_tampil,
                kategori,
                isi,
                status,
                balasan_admin,
                created_at,
                is_anonymous
            FROM feedback
            WHERE (%s = '' OR nama LIKE %s OR kategori LIKE %s OR isi LIKE %s)
              AND (%s = '' OR status = %s)
            ORDER BY id_feedback DESC
            """,
            (q, like_q, like_q, like_q, status_filter, status_filter),
        )
        feedback_list = cursor.fetchall() or []

        for item in feedback_list:
            if item.get("created_at"):
                item["tanggal"] = item["created_at"].strftime("%d-%m-%Y %H:%M")
            else:
                item["tanggal"] = "-"
            if not item.get("nama_tampil"):
                item["nama_tampil"] = "Anonim"

        cursor.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN status = 'baru' THEN 1 ELSE 0 END), 0) AS baru,
                COALESCE(SUM(CASE WHEN status = 'selesai' THEN 1 ELSE 0 END), 0) AS selesai
            FROM feedback
            """
        )
        stats = cursor.fetchone() or {}
        feedback_baru = int(stats.get("baru", 0) or 0)
        feedback_selesai = int(stats.get("selesai", 0) or 0)
    except Error as e:
        flash(f"Gagal memuat feedback: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return render_template(
        "feedback_admin.html",
        name=session["name"],
        role=session["role"],
        feedback_list=feedback_list,
        feedback_baru=feedback_baru,
        feedback_selesai=feedback_selesai,
        q=q,
        status_filter=status_filter,
        **get_time_data(),
    )


@app.route("/feedback/update/<int:id_feedback>", methods=["POST"])
@admin_required
def update_feedback(id_feedback):
    status = request.form.get("status", "baru").strip().lower()
    balasan_admin = request.form.get("balasan_admin", "").strip()

    if status not in {"baru", "diproses", "selesai"}:
        flash("Status feedback tidak valid.", "danger")
        return redirect(url_for("feedback"))

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE feedback
            SET status = %s, balasan_admin = %s
            WHERE id_feedback = %s
            """,
            (status, balasan_admin, id_feedback),
        )
        conn.commit()
        if cursor.rowcount:
            flash("Feedback berhasil diperbarui.", "success")
        else:
            flash("Feedback tidak ditemukan.", "danger")
    except Error as e:
        flash(f"Gagal memperbarui feedback: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return redirect(url_for("feedback"))


@app.route("/feedback/delete/<int:id_feedback>", methods=["POST"])
@admin_required
def delete_feedback(id_feedback):
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM feedback WHERE id_feedback = %s", (id_feedback,))
        conn.commit()
        if cursor.rowcount:
            flash("Feedback berhasil dihapus.", "success")
        else:
            flash("Feedback tidak ditemukan.", "danger")
    except Error as e:
        flash(f"Gagal menghapus feedback: {e}", "danger")
    finally:
        safe_close(cursor, conn)

    return redirect(url_for("feedback"))


@app.errorhandler(404)
def not_found(_error):
    flash("Halaman tidak ditemukan.", "danger")
    if session.get("role") == "ketua_rt":
        return redirect(url_for("dashboard_admin"))
    if session.get("id_user"):
        return redirect(url_for("dashboard_warga"))
    return redirect(url_for("login"))


@app.errorhandler(500)
def internal_error(_error):
    flash("Terjadi kesalahan pada server.", "danger")
    if session.get("role") == "ketua_rt":
        return redirect(url_for("dashboard_admin"))
    if session.get("id_user"):
        return redirect(url_for("dashboard_warga"))
    return redirect(url_for("login"))


if __name__ == "__main__":
    app.run(debug=True)