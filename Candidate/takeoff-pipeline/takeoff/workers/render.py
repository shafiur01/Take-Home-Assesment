"""Page renderer.

Production rasterises the uploaded PDF page by page. The local fixture
builds each page from the sheet size, drawing scale, page count, and sheet
label.

Pages whose number is a multiple of CORRUPT_EVERY cannot be rendered. That
models the corrupt pages real plan sets contain.
"""

from ..core.errors import RenderError
from ..core.models import PageImage

CORRUPT_EVERY = 97
SHEETS_PER_SERIES = 100


def render_page(job, page_no):
    if page_no < 1 or page_no > job.total_pages:
        raise RenderError("page {} is outside the set".format(page_no))
    if page_no % CORRUPT_EVERY == 0:
        raise RenderError("page {} is corrupt and cannot be rendered".format(page_no))
    label = sheet_label(page_no)
    data = "{}|{}|{}|{}".format(job.sheet_size, job.scale, job.total_pages, label).encode("ascii")
    return PageImage(
        page_no=page_no, sheet_size=job.sheet_size, scale=job.scale, data=data, label=label
    )


def sheet_label(page_no):
    """Number sheets in groups of 100, starting with A-01."""
    series_index, position = divmod(page_no - 1, SHEETS_PER_SERIES)
    series = chr(ord("A") + series_index)
    return "{}-{:02d}".format(series, position + 1)
