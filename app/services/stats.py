from datetime import datetime, timedelta, timezone
from io import StringIO
import csv

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Booking, Master, User, Review


async def get_stats(session: AsyncSession, period: str = "day") -> dict:
    now = datetime.now(timezone.utc)
    start = now - ({"day": timedelta(days=1), "week": timedelta(days=7), "month": timedelta(days=30)}.get(period, timedelta(days=1)))
    rows = await session.execute(select(Booking.status, func.count(Booking.id)).where(Booking.created_at >= start).group_by(Booking.status))
    statuses = {status: count for status, count in rows.all()}
    revenue = await session.execute(select(func.coalesce(func.sum(Booking.price - Booking.discount), 0)).where(Booking.status == "done", Booking.created_at >= start))
    no_show = statuses.get("no_show", 0)
    total = sum(statuses.values())
    rating = await session.execute(select(func.coalesce(func.avg(Review.rating), 0)))
    top = await session.execute(select(Master.name, func.count(Booking.id)).join(Booking, Booking.master_id == Master.id).where(Booking.status == "done", Booking.created_at >= start).group_by(Master.id, Master.name).order_by(func.count(Booking.id).desc()).limit(5))
    clients = await session.execute(select(func.count(User.id)).where(User.created_at >= start))
    return {
        "statuses": statuses,
        "revenue": int(revenue.scalar_one() or 0),
        "no_show_percent": round(no_show * 100 / total, 1) if total else 0,
        "average_rating": round(float(rating.scalar_one() or 0), 2),
        "top_masters": top.all(),
        "new_clients": int(clients.scalar_one() or 0),
    }


async def export_stats_csv(session: AsyncSession, period: str = "day") -> bytes:
    stats = await get_stats(session, period)
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["metric", "value"])
    writer.writerow(["revenue", stats["revenue"]])
    writer.writerow(["no_show_percent", stats["no_show_percent"]])
    writer.writerow(["average_rating", stats["average_rating"]])
    writer.writerow(["new_clients", stats["new_clients"]])
    for status, count in stats["statuses"].items():
        writer.writerow([f"status_{status}", count])
    for name, count in stats["top_masters"]:
        writer.writerow(["top_master", f"{name}:{count}"])
    return output.getvalue().encode("utf-8")

