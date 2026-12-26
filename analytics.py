from collections import defaultdict
from datetime import datetime, timedelta
from statistics import median

from config import WIB

EWMA_ALPHA = 0.4
GLASS_VOLUME_ML = 250.0
MIN_RATE_DAYS_FLOOR = 1.0 / 24.0  # Guard against division-by-zero on back-to-back entries
MAX_CHART_INTERVALS = 10
MAX_MONTHLY_ROWS = 6


def _parse_wib_timestamp(ts_str: str) -> datetime:
    naive = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
    return naive.replace(tzinfo=WIB)


def _format_liters_label(value: float) -> str:
    return f"{int(value)}" if float(value).is_integer() else f"{value:.1f}"


def _format_countdown(days_until: float) -> str:
    if days_until < -0.5:
        overdue = max(1, round(abs(days_until)))
        return f"{overdue} day{'s' if overdue != 1 else ''} overdue"
    if days_until <= 0.5:
        return "Due today"
    if days_until <= 1.5:
        return "Due tomorrow"
    return f"Est. in {round(days_until)} days"


def _compute_ewma(values: list[float], alpha: float = EWMA_ALPHA) -> float:
    estimate = values[0]
    for val in values[1:]:
        estimate = alpha * val + (1.0 - alpha) * estimate
    return estimate


def calculate_consumption_analytics(
    db,
    gallon_liters: float = 19.0,
    reference_dt: datetime | None = None,
    next_employee=None,
) -> dict:
    """
    Compute water consumption statistics and refill forecasts from purchase history.

    Uses lightweight statistical methods (mean, median, and EWMA smoothing with alpha=0.4)
    that stay accurate on small office datasets without heavy ML dependencies.
    """
    now = reference_dt.astimezone(WIB) if reference_dt is not None else datetime.now(WIB)
    volume = max(1.0, float(gallon_liters))

    all_employees = db.execute(
        "SELECT id, name, is_active, sort_order FROM employees ORDER BY sort_order ASC, id ASC"
    ).fetchall()
    active_employee_count = sum(1 for emp in all_employees if emp["is_active"])

    purchases = db.execute(
        """
        SELECT p.id, p.employee_id, p.purchased_at, e.name AS employee_name
        FROM purchases p
        JOIN employees e ON e.id = p.employee_id
        ORDER BY p.purchased_at ASC, p.id ASC
        """
    ).fetchall()

    total_purchases = len(purchases)
    completed_gallons = max(0, total_purchases - 1)
    total_liters_purchased = round(total_purchases * volume, 1)
    total_liters_consumed = round(completed_gallons * volume, 1)

    # Employee purchase share breakdown (all active + any inactive with purchases)
    counts_by_emp: dict[int, int] = defaultdict(int)
    for row in purchases:
        counts_by_emp[row["employee_id"]] += 1

    employee_breakdown = []
    for emp in all_employees:
        cnt = counts_by_emp.get(emp["id"], 0)
        if not emp["is_active"] and cnt == 0:
            continue
        share_pct = round((cnt / total_purchases) * 100.0, 1) if total_purchases > 0 else 0.0
        employee_breakdown.append(
            {
                "id": emp["id"],
                "name": emp["name"],
                "is_active": bool(emp["is_active"]),
                "sort_order": emp["sort_order"],
                "purchase_count": cnt,
                "liters": round(cnt * volume, 1),
                "share_pct": share_pct,
            }
        )
    employee_breakdown.sort(key=lambda item: (-item["purchase_count"], item["sort_order"], item["id"]))

    # Monthly breakdown (newest first, up to last 6 active months)
    monthly_counts: dict[str, int] = defaultdict(int)
    monthly_labels: dict[str, str] = {}
    parsed_purchases: list[tuple[dict, datetime]] = []
    for row in purchases:
        dt = _parse_wib_timestamp(row["purchased_at"])
        parsed_purchases.append((dict(row), dt))
        month_key = dt.strftime("%Y-%m")
        monthly_counts[month_key] += 1
        monthly_labels[month_key] = dt.strftime("%b %Y")

    recent_month_keys = sorted(monthly_counts.keys(), reverse=True)[:MAX_MONTHLY_ROWS]
    max_month_count = max((monthly_counts[k] for k in recent_month_keys), default=1)
    monthly_breakdown = [
        {
            "month_key": key,
            "month_label": monthly_labels[key],
            "count": monthly_counts[key],
            "liters": round(monthly_counts[key] * volume, 1),
            "width_pct": round((monthly_counts[key] / max_month_count) * 100.0, 1),
        }
        for key in recent_month_keys
    ]

    base = {
        "gallon_liters": volume,
        "gallon_liters_label": _format_liters_label(volume),
        "total_purchases": total_purchases,
        "completed_gallons": completed_gallons,
        "total_liters_purchased": total_liters_purchased,
        "total_liters_consumed": total_liters_consumed,
        "active_employee_count": active_employee_count,
        "employee_breakdown": employee_breakdown,
        "monthly_breakdown": monthly_breakdown,
        "next_employee": next_employee,
        "has_enough_data": False,
        "insufficient_reason": "",
        "interval_count": 0,
        "intervals_chart": [],
        "avg_line_pct": 0.0,
        "avg_days_per_gallon": None,
        "median_days_per_gallon": None,
        "min_days_per_gallon": None,
        "max_days_per_gallon": None,
        "predicted_days_per_gallon": None,
        "team_liters_per_day": None,
        "team_liters_per_week": None,
        "gallons_per_month": None,
        "liters_per_person_per_day": None,
        "ml_per_person_per_day": None,
        "glasses_per_person_per_day": None,
        "predicted_next_dt": None,
        "predicted_next_display": None,
        "days_until_next": None,
        "countdown_label": None,
        "forecast_status": "insufficient",
        "forecast_status_label": "Waiting for data",
        "elapsed_days": None,
        "estimated_remaining_liters": None,
        "estimated_remaining_pct": 0,
        "estimated_used_pct": 0,
        "confidence_level": "None",
        "confidence_label": "No intervals yet",
        "trend_direction": "insufficient",
        "trend_label": "Need more data",
        "trend_delta_pct": None,
    }

    if total_purchases == 0:
        base["insufficient_reason"] = "No purchases recorded yet. Record at least 2 purchases to unlock averages and refill forecasts."
        return base

    if total_purchases == 1:
        base["insufficient_reason"] = "1 purchase recorded so far. Record 1 more purchase to calculate average days per gallon and refill forecasts."
        return base

    # Build positive intervals (days between consecutive purchases)
    raw_intervals = []
    for idx in range(1, len(parsed_purchases)):
        prev_row, prev_dt = parsed_purchases[idx - 1]
        curr_row, curr_dt = parsed_purchases[idx]
        delta_days = (curr_dt - prev_dt).total_seconds() / 86400.0
        if delta_days <= 0:
            continue
        safe_delta = max(delta_days, MIN_RATE_DAYS_FLOOR)
        raw_intervals.append(
            {
                "index": len(raw_intervals) + 1,
                "from_date": prev_dt.strftime("%d %b"),
                "to_date": curr_dt.strftime("%d %b"),
                "buyer_name": curr_row["employee_name"],
                "days_raw": delta_days,
                "days": round(delta_days, 1),
                "liters_per_day": round(volume / safe_delta, 2),
            }
        )

    if not raw_intervals:
        base["insufficient_reason"] = "All recorded purchases share the same timestamp. Record another purchase on a later date to calculate consumption rates."
        return base

    days_list = [item["days_raw"] for item in raw_intervals]
    interval_count = len(days_list)

    avg_days_raw = sum(days_list) / interval_count
    median_days_raw = float(median(days_list))
    ewma_days_raw = _compute_ewma(days_list, alpha=EWMA_ALPHA)

    safe_avg_days = max(avg_days_raw, MIN_RATE_DAYS_FLOOR)
    safe_ewma_days = max(ewma_days_raw, MIN_RATE_DAYS_FLOOR)

    team_l_per_day = volume / safe_avg_days
    team_l_per_week = team_l_per_day * 7.0
    gallons_per_month = 30.0 / safe_avg_days

    per_person_l_day = (team_l_per_day / active_employee_count) if active_employee_count > 0 else None
    per_person_ml_day = round(per_person_l_day * 1000) if per_person_l_day is not None else None
    per_person_glasses = round(per_person_ml_day / GLASS_VOLUME_ML, 1) if per_person_ml_day is not None else None

    # Forecast next refill from latest purchase + EWMA interval
    _latest_row, latest_dt = parsed_purchases[-1]
    predicted_next_dt = latest_dt + timedelta(days=safe_ewma_days)
    days_until_next = (predicted_next_dt - now).total_seconds() / 86400.0
    elapsed_days = max(0.0, (now - latest_dt).total_seconds() / 86400.0)

    used_fraction = min(1.0, elapsed_days / safe_ewma_days)
    estimated_used_pct = round(used_fraction * 100)
    estimated_remaining_pct = max(0, 100 - estimated_used_pct)
    estimated_remaining_liters = round(volume * (1.0 - used_fraction), 1)

    if days_until_next < 0:
        forecast_status = "overdue"
        forecast_status_label = "Overdue"
    elif days_until_next <= 2.0:
        forecast_status = "due_soon"
        forecast_status_label = "Refill Soon"
    else:
        forecast_status = "on_track"
        forecast_status_label = "On Track"

    # Confidence level based on completed interval count
    if interval_count == 1:
        confidence_level = "Low"
        confidence_label = "Low (1 interval)"
    elif interval_count <= 4:
        confidence_level = "Medium"
        confidence_label = f"Medium ({interval_count} intervals)"
    else:
        confidence_level = "Good"
        confidence_label = f"Good ({interval_count} intervals)"

    # Trend detection (compare last 2 intervals against earlier intervals when >= 4 intervals exist)
    trend_direction = "insufficient"
    trend_label = "Need 4+ intervals"
    trend_delta_pct = None
    if interval_count >= 4:
        recent_avg = sum(days_list[-2:]) / 2.0
        earlier_avg = sum(days_list[:-2]) / len(days_list[:-2])
        if earlier_avg > 0:
            delta_pct = ((recent_avg - earlier_avg) / earlier_avg) * 100.0
            trend_delta_pct = round(delta_pct, 1)
            if delta_pct <= -10.0:
                trend_direction = "faster"
                trend_label = f"Drinking faster ({abs(trend_delta_pct):.0f}% shorter)"
            elif delta_pct >= 10.0:
                trend_direction = "slower"
                trend_label = f"Drinking slower ({trend_delta_pct:.0f}% longer)"
            else:
                trend_direction = "steady"
                trend_label = "Steady pace"

    # Prepare bar chart data (last N completed intervals, chronological)
    chart_slice = raw_intervals[-MAX_CHART_INTERVALS:]
    max_chart_days = max(max(item["days_raw"] for item in chart_slice), avg_days_raw, 1.0)
    intervals_chart = [
        {
            "index": item["index"],
            "from_date": item["from_date"],
            "to_date": item["to_date"],
            "buyer_name": item["buyer_name"],
            "days": item["days"],
            "liters_per_day": item["liters_per_day"],
            "height_pct": round(max(10.0, (item["days_raw"] / max_chart_days) * 100.0), 1),
        }
        for item in chart_slice
    ]
    avg_line_pct = round(min(96.0, max(8.0, (avg_days_raw / max_chart_days) * 100.0)), 1)

    base.update(
        {
            "has_enough_data": True,
            "interval_count": interval_count,
            "intervals_chart": intervals_chart,
            "avg_line_pct": avg_line_pct,
            "avg_days_per_gallon": round(avg_days_raw, 1),
            "median_days_per_gallon": round(median_days_raw, 1),
            "min_days_per_gallon": round(min(days_list), 1),
            "max_days_per_gallon": round(max(days_list), 1),
            "predicted_days_per_gallon": round(ewma_days_raw, 1),
            "team_liters_per_day": round(team_l_per_day, 2),
            "team_liters_per_week": round(team_l_per_week, 1),
            "gallons_per_month": round(gallons_per_month, 1),
            "liters_per_person_per_day": round(per_person_l_day, 2) if per_person_l_day is not None else None,
            "ml_per_person_per_day": per_person_ml_day,
            "glasses_per_person_per_day": per_person_glasses,
            "predicted_next_dt": predicted_next_dt,
            "predicted_next_display": predicted_next_dt.strftime("%a, %d %b %Y"),
            "days_until_next": round(days_until_next, 1),
            "countdown_label": _format_countdown(days_until_next),
            "forecast_status": forecast_status,
            "forecast_status_label": forecast_status_label,
            "elapsed_days": round(elapsed_days, 1),
            "estimated_remaining_liters": estimated_remaining_liters,
            "estimated_remaining_pct": estimated_remaining_pct,
            "estimated_used_pct": estimated_used_pct,
            "confidence_level": confidence_level,
            "confidence_label": confidence_label,
            "trend_direction": trend_direction,
            "trend_label": trend_label,
            "trend_delta_pct": trend_delta_pct,
        }
    )
    return base
