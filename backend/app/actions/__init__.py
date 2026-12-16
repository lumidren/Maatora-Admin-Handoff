"""Actions package (Layer 2).

FastAPI route handlers parse/validate input, enforce authentication, call a
Layer 3 service, and shape the HTTP response. Actions never import repositories
or SQLAlchemy models.
"""
