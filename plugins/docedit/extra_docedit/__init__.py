"""Document editor: edit Word, Excel, PowerPoint and PDF files in OneNAS (ONLYOFFICE Docs, in a
container of its own that OneNAS starts: compose.json)."""
from onenas.extras import Extra

from . import docedit

EXTRA = Extra(
    id="docedit",
    routers=[docedit.router],
    read=[r"/api/docedit/(status|config/\d+)$"],
    edit=[r"/api/docedit/convert/\d+$"],
    limited=[r"/api/docedit/(status|config/\d+)$"],
    activity=[("POST", r"/api/docedit/convert/(\d+)$", "edit", "Saved a copy of file {} in a modern format")],
    hooks={"installed": docedit.installed},
    services=True,
)
