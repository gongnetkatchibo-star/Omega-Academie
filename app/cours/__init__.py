from flask import Blueprint

cours_bp = Blueprint("cours", __name__, url_prefix="/cours")

from app.cours import routes  # noqa: E402,F401
