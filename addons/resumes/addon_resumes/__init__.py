"""Resumes: resumes and cover letters by person, versions compared, a check against a job posting,
and job applications with follow-ups in Coming up."""
from pathlib import Path

from onenas.addons import Addon

from . import resumes

ADDON = Addon(
    id="resumes",
    routers=[resumes.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["job_apps", "resume_marks"],
    hooks={"coming_up": resumes.coming_up},
)
