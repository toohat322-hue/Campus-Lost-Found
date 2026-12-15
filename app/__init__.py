"""Application factory: gunicorn and `flask run` call create_app()."""
import logging

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from app import config
from app.db import close_db, init_db
from app.logging_config import LOGGER_NAME, setup_logging
from app.metrics import init_metrics
from app.routes import bp


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(DB_PATH=config.DB_PATH, SEED_DEMO=config.SEED_DEMO)
    if test_config:
        app.config.update(test_config)

    log = setup_logging()
    seeded = init_db(app.config["DB_PATH"], seed_demo=app.config["SEED_DEMO"])
    if seeded:
        log.info("Demo data seeded", extra={"fields": {"items": seeded}})

    app.register_blueprint(bp)
    app.teardown_appcontext(close_db)
    init_metrics(app, config.VERSION, config.STUDENT_INFO)
    register_error_handlers(app)

    # Names/IDs appear in this log line → visible in Loki screenshots.
    log.info("Application started", extra={"fields": {
        "student_info": config.STUDENT_INFO, "version": config.VERSION}})
    return app


def register_error_handlers(app):
    log = logging.getLogger(LOGGER_NAME)

    @app.errorhandler(HTTPException)
    def http_error(e):
        # Unknown URL / wrong method under /api → JSON instead of an HTML page.
        if request.path.startswith("/api/"):
            if e.code == 404:
                log.warning("Resource not found", extra={"fields": {"path": request.path}})
            return jsonify({"error": e.name.lower()}), e.code
        return e

    @app.errorhandler(Exception)
    def unhandled_error(e):
        log.error("Unhandled error", exc_info=e, extra={"fields": {
            "method": request.method, "path": request.path}})
        return jsonify({"error": "internal error"}), 500
