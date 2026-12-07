from ..core.models import Measurement


def record(db, receipt, job_id, page_no, area_sqft, source="vision"):
    """Store a page result. Returns True if this call stored a new row,
    False if the receipt had already been recorded."""
    result = db.execute(
        "INSERT INTO results (receipt, job_id, page_no, area_sqft, source) "
        "SELECT ?, ?, ?, ?, ? WHERE NOT EXISTS ("
        "SELECT 1 FROM results WHERE (job_id = ? AND page_no = ?) OR receipt = ?)",
        (receipt, job_id, page_no, area_sqft, source, job_id, page_no, receipt),
    )
    return result.rowcount == 1


def get(db, job_id, page_no):
    row = db.query_one(
        "SELECT area_sqft, source FROM results WHERE job_id = ? AND page_no = ? "
        "ORDER BY rowid LIMIT 1",
        (job_id, page_no),
    )
    if row is None:
        return None
    return Measurement(*row)


def rows(db, job_id):
    return db.query(
        "SELECT page_no, area_sqft FROM results WHERE job_id = ? ORDER BY page_no", (job_id,)
    )


def count(db, job_id):
    return db.query_one("SELECT COUNT(*) FROM results WHERE job_id = ?", (job_id,))[0]


def sum_area(db, job_id):
    return db.query_one(
        "SELECT COALESCE(SUM(area_sqft), 0) FROM results WHERE job_id = ?", (job_id,)
    )[0]
