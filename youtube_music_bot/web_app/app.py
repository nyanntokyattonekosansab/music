from flask import Flask, jsonify


def create_app() -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def index():
        return "YouTube Music Bot is running.", 200

    @app.get("/health")
    def health():
        return jsonify(status="ok", service="youtube-music-bot"), 200

    return app
