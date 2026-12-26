import hmac
import io
import os
import secrets
import uuid
from datetime import datetime
from urllib.parse import urlparse
import qrcode
from PIL import Image, UnidentifiedImageError
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

from analytics import calculate_consumption_analytics
from config import WIB, build_config_dict
from db import close_db, format_db_timestamp, get_db, init_db, now_wib

FORMAT_TO_EXT = {
    "JPEG": "jpg",
    "PNG": "png",
    "WEBP": "webp",
}


def parse_db_timestamp(ts_str: str) -> datetime:
    """Parse 'YYYY-MM-DD HH:MM:SS' stored in DB as an Asia/Jakarta aware datetime."""
    naive = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
    return naive.replace(tzinfo=WIB)


def format_display_datetime(ts_str: str | None) -> str:
    """Format DB timestamp string into a friendly WIB string, e.g. '24 Nov 2026, 15:31 WIB'."""
    if not ts_str:
        return "Never"
    try:
        dt = parse_db_timestamp(ts_str)
        return f"{dt.strftime('%d %b %Y, %H:%M')} WIB"
    except ValueError:
        return ts_str


def format_time_ago(ts_str: str | None, reference: datetime | None = None) -> str:
    """Return a concise relative duration string such as 'Just now', '3 hours ago', or '2 days ago'."""
    if not ts_str:
        return "No purchases yet"
    try:
        dt = parse_db_timestamp(ts_str)
    except ValueError:
        return ""

    ref = reference or now_wib()
    seconds = max(0, int((ref - dt).total_seconds()))

    if seconds < 60:
        return "Just now"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = hours // 24
    if days < 30:
        return f"{days} day{'s' if days != 1 else ''} ago"
    months = days // 30
    if months < 12:
        return f"{months} month{'s' if months != 1 else ''} ago"
    years = days // 365
    return f"{years} year{'s' if years != 1 else ''} ago"


def calculate_rotation_state(db) -> dict:
    """
    Calculate current rotation and employee statuses purely from actual purchase history
    and the configured employee rotation order (sort_order ASC, id ASC).
    """
    now = now_wib()

    all_employees = db.execute(
        "SELECT id, name, is_active, sort_order, created_at FROM employees ORDER BY sort_order ASC, id ASC"
    ).fetchall()
    active_employees = [emp for emp in all_employees if emp["is_active"]]

    total_purchases = db.execute("SELECT COUNT(*) AS cnt FROM purchases").fetchone()["cnt"]

    latest_purchase = db.execute(
        """
        SELECT p.id, p.employee_id, p.purchased_at, p.photo_path, e.name AS employee_name
        FROM purchases p
        JOIN employees e ON e.id = p.employee_id
        ORDER BY p.purchased_at DESC, p.id DESC
        LIMIT 1
        """
    ).fetchone()

    latest_by_emp_rows = db.execute(
        """
        SELECT p.employee_id, p.purchased_at, p.id
        FROM purchases p
        WHERE p.id = (
            SELECT p2.id
            FROM purchases p2
            WHERE p2.employee_id = p.employee_id
            ORDER BY p2.purchased_at DESC, p2.id DESC
            LIMIT 1
        )
        """
    ).fetchall()
    latest_by_emp = {row["employee_id"]: row["purchased_at"] for row in latest_by_emp_rows}

    next_employee = None
    rotation_position = 0
    rotation_total = len(active_employees)

    if active_employees:
        if latest_purchase is None:
            next_idx = 0
        else:
            last_emp_id = latest_purchase["employee_id"]
            all_ids = [emp["id"] for emp in all_employees]
            active_ids = [emp["id"] for emp in active_employees]

            if last_emp_id in active_ids:
                next_idx = (active_ids.index(last_emp_id) + 1) % rotation_total
            elif last_emp_id in all_ids:
                # If the latest purchaser was deactivated, pick the next active employee after them in sort order
                last_full_idx = all_ids.index(last_emp_id)
                wrapped = all_employees[last_full_idx + 1 :] + all_employees[:last_full_idx]
                next_active = next((emp for emp in wrapped if emp["is_active"]), active_employees[0])
                next_idx = active_ids.index(next_active["id"])
            else:
                next_idx = 0

        next_employee = active_employees[next_idx]
        rotation_position = next_idx + 1

    employee_statuses = []
    for idx, emp in enumerate(active_employees):
        emp_last_ts = latest_by_emp.get(emp["id"])
        is_latest = bool(latest_purchase and latest_purchase["employee_id"] == emp["id"])
        is_next = bool(next_employee and next_employee["id"] == emp["id"])
        employee_statuses.append(
            {
                "id": emp["id"],
                "name": emp["name"],
                "order_num": idx + 1,
                "last_purchased_at": emp_last_ts,
                "last_purchased_display": format_display_datetime(emp_last_ts),
                "time_ago": format_time_ago(emp_last_ts, now),
                "is_latest": is_latest,
                "is_next": is_next,
            }
        )

    return {
        "employee_statuses": employee_statuses,
        "total_purchases": total_purchases,
        "latest_purchase": latest_purchase,
        "latest_purchase_display": format_display_datetime(
            latest_purchase["purchased_at"] if latest_purchase else None
        ),
        "latest_purchase_ago": format_time_ago(
            latest_purchase["purchased_at"] if latest_purchase else None, now
        ),
        "next_employee": next_employee,
        "rotation_position": rotation_position,
        "rotation_total": rotation_total,
    }


def issue_form_token(bucket: str = "purchase_tokens") -> str:
    """Create and store a single-use token in session to block duplicate form submissions."""
    token = uuid.uuid4().hex
    tokens = list(session.get(bucket, []))
    tokens.append(token)
    session[bucket] = tokens[-10:]
    session.modified = True
    return token


def consume_form_token(token: str, bucket: str = "purchase_tokens") -> bool:
    """Consume a single-use form token; returns True only on first use."""
    if not token:
        return False
    tokens = list(session.get(bucket, []))
    if token not in tokens:
        return False
    tokens.remove(token)
    session[bucket] = tokens
    session.modified = True
    return True


def get_reorder_token() -> str:
    """Return a stable per-session CSRF token for drag-and-drop reorder requests."""
    token = session.get("reorder_token")
    if not token:
        token = secrets.token_hex(32)
        session["reorder_token"] = token
        session.modified = True
    return token


def verify_reorder_token(provided: str) -> bool:
    """Verify the session CSRF token for reorder requests in constant time."""
    expected = session.get("reorder_token", "")
    if not expected or not provided or not isinstance(provided, str):
        return False
    return hmac.compare_digest(expected, provided)


def validate_and_save_photo(
    file_storage, upload_folder: str, allowed_exts: set[str], timestamp: datetime
) -> tuple[str | None, str | None]:
    """
    Validate uploaded image extension & actual binary image content, then save with a unique filename.
    Returns (saved_filename, error_message).
    """
    if file_storage is None or not file_storage.filename or not file_storage.filename.strip():
        return None, "Please upload a photo of the water gallon."

    original_name = secure_filename(file_storage.filename)
    if "." not in original_name:
        return None, "Invalid image filename. Allowed formats: JPG, JPEG, PNG, WEBP."

    ext = original_name.rsplit(".", 1)[1].lower()
    if ext not in allowed_exts:
        return None, "Unsupported file format. Please upload a JPG, PNG, or WEBP image."

    try:
        file_storage.stream.seek(0)
        with Image.open(file_storage.stream) as img:
            detected_format = (img.format or "").upper()
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        return None, "The uploaded file is not a valid or readable image."

    if detected_format not in FORMAT_TO_EXT:
        return None, "Unsupported image content. Please upload a genuine JPG, PNG, or WEBP photo."

    canonical_ext = FORMAT_TO_EXT[detected_format]
    unique_filename = f"gallon_{timestamp.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}.{canonical_ext}"
    os.makedirs(upload_folder, exist_ok=True)
    destination = os.path.join(upload_folder, unique_filename)

    file_storage.stream.seek(0)
    file_storage.save(destination)

    if os.path.getsize(destination) == 0:
        os.remove(destination)
        return None, "Uploaded photo was empty. Please try taking the photo again."

    return unique_filename, None


def build_purchase_qr_url(app: Flask) -> str:
    """Resolve the full URL to /purchase for QR code encoding."""
    custom_base = request.args.get("base_url", "").strip().rstrip("/")
    if custom_base:
        parsed = urlparse(custom_base)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}{url_for('purchase')}"

    configured_base = app.config.get("APP_BASE_URL", "").strip().rstrip("/")
    if configured_base:
        return f"{configured_base}{url_for('purchase')}"

    return url_for("purchase", _external=True)


def generate_qr_png_bytes(target_url: str) -> io.BytesIO:
    """Generate a high-contrast PNG QR code in memory."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(target_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def validate_employee_name(raw_name: str) -> tuple[str | None, str | None]:
    """Validate and normalize an employee display name."""
    name = " ".join((raw_name or "").strip().split())
    if not name:
        return None, "Employee name cannot be empty."
    if len(name) > 100:
        return None, "Employee name must be 100 characters or fewer."
    return name, None


def create_app(test_config: dict | None = None) -> Flask:
    """Application factory for Office Gallon Tracker."""
    app = Flask(__name__)
    app.config.update(build_config_dict())

    if test_config:
        app.config.update(test_config)

    app.config["DATABASE_PATH"] = os.path.abspath(app.config["DATABASE_PATH"])
    app.config["UPLOAD_FOLDER"] = os.path.abspath(app.config["UPLOAD_FOLDER"])

    # Honor X-Forwarded-Proto / X-Forwarded-Host behind PythonAnywhere's HTTPS reverse proxy
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    app.teardown_appcontext(close_db)
    init_db(app)

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.context_processor
    def inject_globals():
        return {
            "current_wib": now_wib().strftime("%d %b %Y, %H:%M WIB"),
            "format_display_datetime": format_display_datetime,
            "format_time_ago": format_time_ago,
        }

    @app.errorhandler(RequestEntityTooLarge)
    @app.errorhandler(413)
    def handle_file_too_large(_err):
        max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        flash(f"Photo file is too large. Maximum allowed upload size is {max_mb} MB.", "danger")
        return redirect(url_for("purchase")), 303

    @app.errorhandler(404)
    def handle_not_found(_err):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page or record you requested could not be found.",
            ),
            404,
        )

    @app.errorhandler(500)
    def handle_server_error(_err):
        return (
            render_template(
                "error.html",
                code=500,
                title="Server Error",
                message="Something went wrong on our end. Please try again.",
            ),
            500,
        )

    @app.get("/")
    def index():
        db = get_db()
        state = calculate_rotation_state(db)
        analytics_data = calculate_consumption_analytics(
            db,
            gallon_liters=app.config.get("GALLON_VOLUME_LITERS", 19.0),
            next_employee=state["next_employee"],
        )
        return render_template("dashboard.html", **state, analytics=analytics_data)

    @app.get("/analytics")
    def analytics():
        db = get_db()
        state = calculate_rotation_state(db)
        analytics_data = calculate_consumption_analytics(
            db,
            gallon_liters=app.config.get("GALLON_VOLUME_LITERS", 19.0),
            next_employee=state["next_employee"],
        )
        return render_template("analytics.html", analytics=analytics_data)

    @app.route("/purchase", methods=["GET", "POST"])
    def purchase():
        db = get_db()
        active_employees = db.execute(
            "SELECT id, name FROM employees WHERE is_active = 1 ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        rotation = calculate_rotation_state(db)
        next_emp = rotation["next_employee"]

        if request.method == "POST":
            form_token = request.form.get("form_token", "")
            if not consume_form_token(form_token):
                flash(
                    "This purchase form was already submitted or expired. Please check before submitting again.",
                    "warning",
                )
                return redirect(url_for("purchase")), 303

            employee_id_raw = request.form.get("employee_id", "").strip()
            try:
                employee_id = int(employee_id_raw)
            except ValueError:
                flash("Please select your name from the employee list.", "danger")
                return (
                    render_template(
                        "purchase.html",
                        employees=active_employees,
                        selected_employee_id=None,
                        next_employee=next_emp,
                        form_token=issue_form_token(),
                    ),
                    400,
                )

            employee = db.execute(
                "SELECT id, name FROM employees WHERE id = ? AND is_active = 1",
                (employee_id,),
            ).fetchone()
            if employee is None:
                flash("Selected employee is invalid or inactive.", "danger")
                return (
                    render_template(
                        "purchase.html",
                        employees=active_employees,
                        selected_employee_id=None,
                        next_employee=next_emp,
                        form_token=issue_form_token(),
                    ),
                    400,
                )

            purchase_dt = now_wib()

            cooldown = app.config.get("DUPLICATE_COOLDOWN_SECONDS", 60)
            if cooldown > 0:
                latest_same = db.execute(
                    "SELECT purchased_at FROM purchases WHERE employee_id = ? ORDER BY purchased_at DESC, id DESC LIMIT 1",
                    (employee_id,),
                ).fetchone()
                if latest_same is not None:
                    elapsed = (purchase_dt - parse_db_timestamp(latest_same["purchased_at"])).total_seconds()
                    if 0 <= elapsed < cooldown:
                        flash(
                            f"A purchase by {employee['name']} was just recorded {int(elapsed)} seconds ago. Duplicate submission prevented.",
                            "warning",
                        )
                        return redirect(url_for("index")), 303

            photo_file = request.files.get("photo")
            saved_filename, error_msg = validate_and_save_photo(
                photo_file,
                app.config["UPLOAD_FOLDER"],
                app.config["ALLOWED_IMAGE_EXTENSIONS"],
                purchase_dt,
            )
            if error_msg:
                flash(error_msg, "danger")
                return (
                    render_template(
                        "purchase.html",
                        employees=active_employees,
                        selected_employee_id=employee_id,
                        next_employee=next_emp,
                        form_token=issue_form_token(),
                    ),
                    400,
                )

            ts_str = format_db_timestamp(purchase_dt)
            db.execute(
                "INSERT INTO purchases (employee_id, purchased_at, photo_path, created_at) VALUES (?, ?, ?, ?)",
                (employee_id, ts_str, saved_filename, ts_str),
            )
            db.commit()

            flash(
                f"Gallon purchase recorded for {employee['name']} at {purchase_dt.strftime('%d %b %Y, %H:%M')} WIB!",
                "success",
            )
            return redirect(url_for("index")), 303

        selected_employee_id = request.args.get("employee_id", type=int)
        return render_template(
            "purchase.html",
            employees=active_employees,
            selected_employee_id=selected_employee_id,
            next_employee=next_emp,
            form_token=issue_form_token(),
        )

    @app.get("/history")
    def history():
        db = get_db()
        now = now_wib()
        rows = db.execute(
            """
            SELECT p.id, p.employee_id, p.purchased_at, p.photo_path, p.created_at,
                   e.name AS employee_name
            FROM purchases p
            JOIN employees e ON e.id = p.employee_id
            ORDER BY p.purchased_at DESC, p.id DESC
            """
        ).fetchall()

        purchases = [
            {
                "id": r["id"],
                "employee_name": r["employee_name"],
                "purchased_at": r["purchased_at"],
                "purchased_display": format_display_datetime(r["purchased_at"]),
                "time_ago": format_time_ago(r["purchased_at"], now),
                "photo_filename": r["photo_path"].removeprefix("uploads/"),
            }
            for r in rows
        ]
        return render_template("history.html", purchases=purchases)

    @app.get("/history/<int:purchase_id>")
    def purchase_detail(purchase_id: int):
        db = get_db()
        row = db.execute(
            """
            SELECT p.id, p.employee_id, p.purchased_at, p.photo_path, p.created_at,
                   e.name AS employee_name
            FROM purchases p
            JOIN employees e ON e.id = p.employee_id
            WHERE p.id = ?
            """,
            (purchase_id,),
        ).fetchone()

        if row is None:
            abort(404)

        record = {
            "id": row["id"],
            "employee_name": row["employee_name"],
            "purchased_at": row["purchased_at"],
            "purchased_display": format_display_datetime(row["purchased_at"]),
            "time_ago": format_time_ago(row["purchased_at"]),
            "photo_filename": row["photo_path"].removeprefix("uploads/"),
        }
        return render_template("purchase_detail.html", record=record)

    @app.route("/admin/employees", methods=["GET", "POST"])
    def admin_employees():
        db = get_db()

        if request.method == "POST":
            token = request.form.get("form_token", "")
            if not consume_form_token(token, bucket="admin_tokens"):
                flash("Form expired or already submitted. Please try again.", "warning")
                return redirect(url_for("admin_employees")), 303

            name, err = validate_employee_name(request.form.get("name", ""))
            if err:
                flash(err, "danger")
                return redirect(url_for("admin_employees")), 303

            duplicate = db.execute(
                "SELECT id FROM employees WHERE LOWER(name) = LOWER(?)",
                (name,),
            ).fetchone()
            if duplicate is not None:
                flash(f"An employee named '{name}' already exists.", "danger")
                return redirect(url_for("admin_employees")), 303

            max_order = db.execute(
                "SELECT COALESCE(MAX(sort_order), 0) AS max_ord FROM employees"
            ).fetchone()["max_ord"]
            ts_str = format_db_timestamp()
            db.execute(
                "INSERT INTO employees (name, is_active, sort_order, created_at) VALUES (?, 1, ?, ?)",
                (name, max_order + 1, ts_str),
            )
            db.commit()
            flash(f"Added employee '{name}' to the rotation.", "success")
            return redirect(url_for("admin_employees")), 303

        rotation_state = calculate_rotation_state(db)
        latest_purchase = rotation_state["latest_purchase"]
        next_employee = rotation_state["next_employee"]

        raw_employees = db.execute(
            """
            SELECT e.id, e.name, e.is_active, e.sort_order, e.created_at,
                   COUNT(p.id) AS purchase_count
            FROM employees e
            LEFT JOIN purchases p ON p.employee_id = e.id
            GROUP BY e.id
            ORDER BY e.sort_order ASC, e.id ASC
            """
        ).fetchall()

        employees = []
        active_pos = 0
        for row in raw_employees:
            order_num = None
            if row["is_active"]:
                active_pos += 1
                order_num = active_pos
            employees.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "is_active": row["is_active"],
                    "sort_order": row["sort_order"],
                    "purchase_count": row["purchase_count"],
                    "order_num": order_num,
                    "is_latest": bool(latest_purchase and latest_purchase["employee_id"] == row["id"]),
                    "is_next": bool(next_employee and next_employee["id"] == row["id"]),
                }
            )

        return render_template(
            "employees.html",
            employees=employees,
            rotation_state=rotation_state,
            form_token=issue_form_token(bucket="admin_tokens"),
            reorder_token=get_reorder_token(),
        )

    @app.post("/admin/employees/reorder")
    def reorder_employees():
        payload = request.get_json(silent=True) or {}
        token = payload.get("token") or request.headers.get("X-CSRF-Token", "")
        if not verify_reorder_token(token):
            return jsonify({"ok": False, "error": "Session expired. Please reload the page and try again."}), 403

        raw_order = payload.get("order")
        if not isinstance(raw_order, list) or not raw_order:
            return jsonify({"ok": False, "error": "Invalid rotation order payload."}), 400

        try:
            ordered_ids = [int(eid) for eid in raw_order if not isinstance(eid, bool)]
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Employee IDs must be valid integers."}), 400

        if len(ordered_ids) != len(raw_order) or len(set(ordered_ids)) != len(ordered_ids):
            return jsonify({"ok": False, "error": "Rotation order contains invalid or duplicate entries."}), 400

        db = get_db()
        existing_ids = {
            row["id"] for row in db.execute("SELECT id FROM employees").fetchall()
        }
        if set(ordered_ids) != existing_ids:
            return jsonify(
                {
                    "ok": False,
                    "error": "Employee list has changed. Please reload the page and try reordering again.",
                }
            ), 400

        db.executemany(
            "UPDATE employees SET sort_order = ? WHERE id = ?",
            [(idx, emp_id) for idx, emp_id in enumerate(ordered_ids, start=1)],
        )
        db.commit()

        state = calculate_rotation_state(db)
        next_emp = state["next_employee"]
        return jsonify(
            {
                "ok": True,
                "message": (
                    f"Rotation saved — Next: {next_emp['name']} "
                    f"(Turn {state['rotation_position']} of {state['rotation_total']})"
                    if next_emp
                    else "Rotation order saved."
                ),
                "order": ordered_ids,
                "next_employee_id": next_emp["id"] if next_emp else None,
                "next_employee_name": next_emp["name"] if next_emp else None,
                "rotation_position": state["rotation_position"],
                "rotation_total": state["rotation_total"],
            }
        )

    @app.post("/admin/employees/<int:employee_id>")
    def update_employee(employee_id: int):
        db = get_db()
        token = request.form.get("form_token", "")
        if not consume_form_token(token, bucket="admin_tokens"):
            flash("Form expired or already submitted. Please try again.", "warning")
            return redirect(url_for("admin_employees")), 303

        existing = db.execute(
            "SELECT id, name, is_active FROM employees WHERE id = ?",
            (employee_id,),
        ).fetchone()
        if existing is None:
            abort(404)

        action = request.form.get("action", "update").strip()

        if action == "toggle_active":
            new_active = 0 if existing["is_active"] else 1
            if new_active == 0:
                active_count = db.execute(
                    "SELECT COUNT(*) AS cnt FROM employees WHERE is_active = 1"
                ).fetchone()["cnt"]
                if active_count <= 1:
                    flash("At least one employee must remain active in the rotation.", "danger")
                    return redirect(url_for("admin_employees")), 303

            db.execute(
                "UPDATE employees SET is_active = ? WHERE id = ?",
                (new_active, employee_id),
            )
            db.commit()
            status_label = "activated" if new_active else "deactivated"
            flash(f"Employee '{existing['name']}' {status_label}.", "success")
            return redirect(url_for("admin_employees")), 303

        # Default action: rename employee
        name, err = validate_employee_name(request.form.get("name", ""))
        if err:
            flash(err, "danger")
            return redirect(url_for("admin_employees")), 303

        duplicate = db.execute(
            "SELECT id FROM employees WHERE LOWER(name) = LOWER(?) AND id != ?",
            (name, employee_id),
        ).fetchone()
        if duplicate is not None:
            flash(f"Another employee named '{name}' already exists.", "danger")
            return redirect(url_for("admin_employees")), 303

        db.execute("UPDATE employees SET name = ? WHERE id = ?", (name, employee_id))
        db.commit()
        flash(f"Updated employee name to '{name}'.", "success")
        return redirect(url_for("admin_employees")), 303

    @app.get("/admin/qr")
    def admin_qr():
        target_url = build_purchase_qr_url(app)
        custom_base = request.args.get("base_url", "").strip()
        return render_template(
            "qr.html",
            target_url=target_url,
            custom_base=custom_base,
        )

    @app.get("/admin/qr/image.png")
    def admin_qr_image():
        target_url = build_purchase_qr_url(app)
        buf = generate_qr_png_bytes(target_url)
        as_download = request.args.get("download") == "1"
        return send_file(
            buf,
            mimetype="image/png",
            as_attachment=as_download,
            download_name="office-gallon-tracker-qr.png",
        )

    @app.get("/uploads/<path:filename>")
    def uploaded_file(filename: str):
        clean_name = filename.removeprefix("uploads/").lstrip("/\\")
        if not clean_name or ".." in clean_name or "/" in clean_name or "\\" in clean_name:
            abort(404)
        return send_from_directory(app.config["UPLOAD_FOLDER"], clean_name)

    return app


if __name__ == "__main__":
    local_app = create_app()
    local_app.run(host="0.0.0.0", port=5000, debug=True)
