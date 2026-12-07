"""Flask 应用工厂。"""

from __future__ import annotations

import os

from flask import Flask

from . import db as db_module


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)

    default_db = os.path.abspath(
        os.environ.get(
            "DATABASE_PATH",
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "app.db"),
        )
    )
    app.config.update(
        DATABASE_PATH=default_db,
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-secret-key-change-in-production"),
        JSON_AS_ASCII=False,
    )
    if config:
        app.config.update(config)

    # Flask 3: 让 JSON 响应直接输出中文
    try:
        app.json.ensure_ascii = False
    except Exception:  # pragma: no cover
        pass

    db_module.init_app(app)

    from .routes import bp

    app.register_blueprint(bp)
    return app
