import argparse
import logging
import sys

from service.app import create_app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "-m", "--model", help="Имя модели из service/predict.py или путь к .pkl"
    )
    parser.add_argument("-p", "--port", type=int, default=5000, help="Порт сервера")
    args = parser.parse_args()
    application = create_app({"MODEL_NAME": args.model} if args.model else None)
    under_debugger = "debugpy" in sys.modules
    application.run(port=args.port, debug=True, use_reloader=not under_debugger)


logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
if __name__ == "__main__":
    main()
else:
    # Preserve the main:app entry point used by Gunicorn and Flask CLI.
    app = create_app()
