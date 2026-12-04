from flask import Flask
from jinja2 import filters

from .blueprints import api, api_v1, settings 

from .constants import ENV
from .version import __version__
from . import auth, database, frontend
from .server import server_settings, updater, logbuffer
from .server import scanner, library_paths
from .blueprints import manga

import os, tomllib, secrets
from datetime import datetime, timezone

from werkzeug.middleware.proxy_fix import ProxyFix

def get(app: Flask, key: str, default_value=None):
    return app.config.get(key, default_value)

def create_app(config_file=None):
    # The supervisor passes the installed copy's instance folder, so an update unpacked elsewhere keeps
    # using the same config and database
    app = Flask(__name__, instance_relative_config=True,
                instance_path=os.environ.get("MYMANGALIB_INSTANCE_PATH") or None)

    app.config.from_prefixed_env()

    os.makedirs(app.instance_path, exist_ok=True)

    print(f"Instance path is at {app.instance_path}")

    if config_file is None:
        config_path = get(app, "CONFIG_PATH", f'{app.instance_path}/{ENV.CONFIG_NAME}')
        config_loaded = app.config.from_file(config_path, load=tomllib.load, text=False, silent=True)
        if not config_loaded:
            if get(app, "CREATE_MISSING_CONFIG", True):
                create_default_config(config_path, get(app, "PROMPT_ON_CONFIG_CREATE", False))
                config_loaded = app.config.from_file(config_path, load=tomllib.load, text=False)
            else:
                print(f"Config does not exist at {config_path}")
                exit()
    else:
        config_loaded = app.config.from_file(config_file, load=tomllib.load, text=False)

    # ENV has priority
    app.config.from_prefixed_env()

    # Older config files don't have these
    app.config.setdefault("AUTO_UPDATE", True)
    app.config.setdefault("UPDATE_CHECKS", True)  # The owner's switch in Settings (saved, see server_settings)
    app.config.setdefault("SCAN_INTERVAL", 0)  # Minutes between scheduled library scans, 0 = off (scan_schedule)
    # Feedback screenshots are the only uploads: 3 images of up to 5 MB plus the report itself
    app.config.setdefault("MAX_CONTENT_LENGTH", 20 * 1024 * 1024)
    app.config.setdefault("MAX_FORM_MEMORY_SIZE", 1024 * 1024)  # The report's JSON, including the app's log

    logbuffer.install()
    # Running an update installed from Settings: serve the front end that came with it
    bundled_frontend = os.environ.get("MYMANGALIB_BUNDLE_FRONTEND")
    if bundled_frontend and app.config.get("FRONTEND_PATH"):
        app.config["FRONTEND_PATH"] = bundled_frontend

    warn_if_placeholder_secret(app)

    # Inside ProxyFix so a reverse proxy's X-Forwarded-Prefix still applies to /classic
    frontend.install(app)
    frontend.install_url_prefix(app)

    if app.config["BEHIND_PROXY"]:
        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=1, x_port=1, x_host=1, x_prefix=1
        )

    create_filters()

    @app.context_processor
    def site_name_for_templates():
        # The classic pages show the owner's site name in the browser tab
        return {"site_name": server_settings.site_name(), "app_version": __version__}

    # models_old.init_app(app)
    database.init_app(app)
    server_settings.load(app)  # Saved settings override the config file before anything reads them
    auth.init_app(app)
    api.init_app(app)
    api_v1.init_app(app)
    updater.init_app(app)
    manga.init_app(app)
    settings.init_app(app)
    library_paths.apply_configured_moves(app)  # Before the scan, so moved manga aren't added again
    scanner.add_configured_paths(app)

    app.register_blueprint(auth.bp)
    app.register_blueprint(manga.bp)
    app.register_blueprint(settings.bp)
    app.register_blueprint(api.bp)
    app.register_blueprint(api_v1.bp)

    app.add_url_rule('/manga/manga-image', endpoint='manga_image')
    app.add_url_rule('/manga/manga-cover', endpoint='manga_cover')
    app.add_url_rule('/manga', endpoint='manga')
    app.add_url_rule('/all', endpoint='manga.all')
    app.add_url_rule('/latest', endpoint='manga.latest')
    app.add_url_rule('/random', endpoint='manga.random')
    app.add_url_rule('/settings', endpoint='settings')
    app.add_url_rule('/search', endpoint='manga.search')

    @app.route('/')
    def index():
        return manga.home()
    
    app.add_url_rule('/', endpoint='manga.home')

    format="%b %d %Y at %I:%M %p"
    print(datetime.now(timezone.utc).strftime(format))
    print(datetime.now(timezone.utc).astimezone().strftime(format))

    with app.app_context():
        database.db.Manga.update_manga_count()

    return app

def create_filters():
    def tolocaltime(utc_time: datetime, format="%d/%m/%Y, %H:%M:%S"):
        if type(utc_time) == str:
            utc_time = datetime.fromisoformat(utc_time)
        return utc_time.astimezone().strftime(format)

    filters.FILTERS[tolocaltime.__name__] = tolocaltime

def warn_if_placeholder_secret(app: Flask):
    secret_key = app.config.get("SECRET_KEY")
    if not secret_key or str(secret_key).upper().startswith("REPLACE"):
        print("WARNING: SECRET_KEY is missing or still a placeholder. Anyone who knows it can forge a login.")
        print(f"WARNING: Set SECRET_KEY in your config to a random value, for example: {secrets.token_hex(32)}")

def create_default_config(config_path: str, prompt_when_created):
    print(f"Config does not exist. Creating at {config_path}")
    with open(config_path, "w") as config:
        # Each install gets its own random key. A shared, known key would let anyone forge a login.
        config.write(ENV.DEFAULT_CONFIG.replace(ENV.PLACEHOLDER_SECRET_KEY, secrets.token_hex(32)))
    
    if prompt_when_created:
        should_exit = None
        while should_exit is None:
            should_exit = input("A default config was created. Would you like to edit the config? (y/n): ")
            if should_exit.lower() == "y":
                should_exit = True
            elif should_exit.lower() == "n":
                should_exit = False
            else:
                should_exit = None
        
        if should_exit:
            exit()