"""Compteur de tentatives de connexion commun (Redis), déc. 2026."""

import importlib.util

import config as module_config
from app import create_app, limiter


def test_redis_injoignable_le_site_repond_et_la_limite_tient(monkeypatch):
    """Redis en panne : la page de connexion répond, et la limite par
    adresse s'applique quand même (compteur du processus)."""
    reglages = module_config.TestingConfig
    monkeypatch.setattr(reglages, "RATELIMIT_STORAGE_URI", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(reglages, "RATELIMIT_STORAGE_OPTIONS", {"socket_connect_timeout": 0.2, "socket_timeout": 0.2})
    app = create_app("testing")
    try:
        with app.app_context():
            from app.extensions import db
            db.create_all()
        client = app.test_client()
        codes = [client.post("/auth/connexion", data={"email": "x@y.z", "password": "faux"}).status_code for _ in range(12)]
        assert 500 not in codes
        assert codes[0] != 429
        assert 429 in codes
    finally:
        monkeypatch.undo()
        create_app("testing")  # le limiteur partagé retrouve le compteur en mémoire


def test_adresse_redis_lue_dans_l_environnement(monkeypatch):
    # Une copie du module : les réglages déjà chargés ne sont pas touchés.
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "redis://127.0.0.1:6379/0")
    specification = importlib.util.spec_from_file_location("config_copie", module_config.__file__)
    copie = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(copie)
    assert copie.Config.RATELIMIT_STORAGE_URI == "redis://127.0.0.1:6379/0"
    assert copie.Config.RATELIMIT_STORAGE_OPTIONS["socket_timeout"] == 1
    assert copie.Config.RATELIMIT_IN_MEMORY_FALLBACK_ENABLED is True
    # Les tests, eux, ne touchent jamais au Redis du serveur.
    assert copie.TestingConfig.RATELIMIT_STORAGE_URI == "memory://"
