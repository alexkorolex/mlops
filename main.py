import argparse
import sys

from flask import Flask
from flask_cors import CORS

from service.app import CORS_ORIGIN, MODEL_NAME, bp, load_predictor

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": CORS_ORIGIN}})
app.register_blueprint(bp)
app.config["predict"] = load_predictor(MODEL_NAME)

if __name__ == "__main__":
    """Parse arguments and run lifecycle steps"""
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "-m",
        "--model",
        help="Имя модели из service/predict.py или путь к сохранённой .pkl модели",
        default=MODEL_NAME,
    )
    parser.add_argument("-p", "--port", type=int, default=5000, help="Порт сервера")
    args = parser.parse_args()

    app.config["predict"] = load_predictor(args.model)
    app.logger.info(f"Use model: {args.model}")
    # Под отладчиком reloader запускает приложение в дочернем процессе,
    # и брейкпоинты в ручках не срабатывают — отключаем его.
    under_debugger = "debugpy" in sys.modules
    app.run(port=args.port, debug=True, use_reloader=not under_debugger)
