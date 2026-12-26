# Курс MLOps
Это учебный проект, направленный на создание модели машинного обучения для прогнозирования цен на жилье. 
Папка с [лекциями курса](https://drive.google.com/drive/folders/1HsI7IYoc-BrBrA6SRhxm1tzyCLtwnKht?usp=sharing).  
Модель использует различные характеристики объектов недвижимости для предсказания их рыночной стоимости.

## Защита семинаров

Отчет по семинарам сдается в личной беседе.  
Сделайте форк репозитория или заведите свой. 
Под каждую тему заводите отдельную ветку, merge в main через pull request. 
Ветки после PR не удалять! 
После прохождения курса ваш репо помимо main должен содержать следующие dev ветки: 
1. Разработка дизайн документа
2. Внедрение DVC
3. Внедрение MLflow
4. Внедрение дашборда мониторинга, CI/CD github actions
5. Внедрение чата Haystack + Ollama


### Архитектура сервиса 
![](img/arch.png)


### Как запустить
1. Клонируйте репозиторий:
```bash
git clone https://github.com/labintsev/mlops.git
```

2. Создайте venv и установите зависимости:
```bash
python -m venv venv
venv/Scripts/activate
pip install -r requirements.txt
```

4. Запустите сервис (модель по умолчанию берётся из `MODEL_NAME` в `.env`)
```sh
python main.py
# или с явным указанием модели из service/predict.py
python main.py -m baseline_const
```
Веб приложение доступно по ссылке `http://127.0.0.1:5001`
API endpoint доступен  по ссылке `http://127.0.0.1:5001/api/numbers`

Чтобы добавить новую модель, объявите функцию `def my_model(X): ...` в `service/predict.py`
и зарегистрируйте её в словаре `MODELS` — после этого её можно выбрать через `-m` / `MODEL_NAME`.

### Запуск в Docker: app, Ollama и PostgreSQL

Если `.env` ещё нет, скопируйте `.env.example` в `.env` и задайте `APP_TOKEN`
и `POSTGRES_PASSWORD`.
Переменные окружения имеют приоритет над значениями из `.env` и `.env.example`.

```sh
docker compose up --build -d --wait
docker compose ps
```

Приложение доступно на `http://localhost:5001`, Ollama API — на
`http://localhost:11434`. Порты меняются через `APP_PORT` и `OLLAMA_PORT` в `.env`;
для другого адреса фронтенда также настройте `ORIGIN`.
Внутри сети Compose адрес Ollama — `http://ollama:11434`, он передаётся
в контейнер `app` через `OLLAMA_BASE_URL` для подключения LLM-клиента.

Dockerfile запускает приложение через Gunicorn от непривилегированного пользователя
и устанавливает зависимости из `uv.lock`. Каталог `models` подключён только
для чтения. Чтобы использовать обученную через DVC модель, получите её через
`uv run dvc pull` при настроенном remote или [обучите локально](#данные-и-обучение-модели), задайте
`MODEL_NAME=models/model.pkl` в `.env` и пересоздайте `app`:

```sh
docker compose up -d --force-recreate app
```

При `MODEL_NAME=baseline_const` обученный файл не требуется. Исходные данные,
кэш DVC, локальные виртуальные окружения и `.env` исключены из контекста сборки.

Ollama запускается с CPU и хранит скачанные модели в постоянном томе
`ollama_data`. Модель загружается отдельно командой
`docker compose exec ollama ollama pull <имя_модели>`.

```sh
docker compose exec ollama ollama list
docker compose logs -f app ollama
docker compose down
```

`docker compose down` сохраняет тома с моделями и базой данных. Версия образа Ollama закреплена
в `docker-compose.yml`; её можно переопределить через `OLLAMA_VERSION`.
Описание запуска Ollama: [официальная документация](https://docs.ollama.com/docker).

### PostgreSQL

Сервис `postgres` использует PostgreSQL 16 и постоянный том `postgres_data`.
На хосте база доступна по `localhost:5432`, внутри Compose — по `postgres:5432`.
Настройки задаются в `.env`: `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`
и `POSTGRES_PORT`. По умолчанию имя базы и пользователь — `mlops`.
Контейнер `app` получает параметры подключения через стандартные переменные
`PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` и ожидает готовности базы.

```sh
docker compose up -d --wait postgres
docker compose ps postgres
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

### CI/CD

GitHub Actions настроен в `.github/workflows/ci-cd.yml`:

| Этап | Когда запускается | Результат |
|---|---|---|
| CI | Pull request, push в `main` или `feat/cicd`, ручной запуск | Проверка Compose и сборка образа `app` |
| CD | После успешного CI при push или ручном запуске | Загрузка XLSX с Google Диска, обучение через DVC и проверка результатов |

CD устанавливает зависимости из `uv.lock` и скачивает выгрузки Домклик
в `datasets/` через `gdown`. Для папки и файлов нужен доступ на чтение
по ссылке без входа в Google. DVC собирает CSV, удаляет повторы и обучает
модель. Перед публикацией workflow проверяет наличие непустых CSV и модели,
размер выборки и MAE выбранной модели.

После CD в разделе **Actions → запуск workflow → Artifacts** доступен архив
`trained-model-<commit SHA>` со сроком хранения 30 дней. Он содержит модель,
метрики, параметры, `dvc.yaml`, `dvc.lock`, сведения о зависимостях и SHA
исходного коммита. Исходные таблицы и CSV в архив не входят.
Распакуйте архив в корень проекта, задайте `MODEL_NAME=models/model.pkl` в `.env`
и пересоздайте приложение:

```sh
docker compose up -d --force-recreate app
```

Для ручного запуска выберите **Actions → CI and model delivery → Run workflow**
и укажите ветку.

### Отладка в VS Code

Установите расширения Python и Python Debugger от Microsoft. Для конфигурации
отладки зависимости должны быть установлены в `.venv` (например, через `uv sync`).
Откройте корень проекта, в панели **Run and Debug** выберите **Flask: Debug API**
и нажмите **F5**. Откройте `http://127.0.0.1:5001/`.

Конфигурация запускает Flask через `.venv/bin/python` с рабочим каталогом проекта,
без встроенного отладчика Werkzeug и автоматического перезапуска процесса.
После изменения кода перезапустите отладку. Модель выбирается через `MODEL_NAME` в `.env`.
Остановите ранее запущенный сервер на порту 5001 перед запуском отладки.

Для `/` поставьте breakpoint на строку `current_app.logger.info(...)` в `index()`.
Для `/api/numbers` — на строку `data = parse_data(...)` в `process_numbers()`.
Этот обработчик вызывается только при **POST** с заголовком
`Authorization: Bearer <APP_TOKEN из .env>`; можно отправить форму на главной странице.
GET возвращает 405, отсутствующий или неверный токен — 401, поэтому breakpoint
в теле обработчика в этих случаях не сработает. `parse_data()` обращается к внешнему
сайту: breakpoint после этого вызова сработает только после его завершения.

### Данные и обучение модели

```sh
uv sync --locked
uv run --locked gdown --no-cookies --timeout 60 --retries 3 --output datasets \
  https://drive.google.com/drive/folders/1b89ehS-koV4PfqvrzQjsn67-dssi-3CM
uv run dvc repro          # Excel -> CSV -> подготовка -> признаки -> обучение
uv run dvc metrics show   # MAE, MAPE и результаты CV
uv run python main.py -m models/model.pkl
```

Если используется обычный venv, активируйте его, установите `requirements.txt`
и выполняйте команды `gdown`, `dvc` и `python` напрямую.

Источник данных — Excel-выгрузки Домклик на Google Диске. Скачивайте их в пустой
каталог `datasets`, чтобы исключить старые выгрузки. DVC читает `datasets/*.xlsx`
в порядке имён.
Сейчас пять файлов содержат 120 строк. После нормализации и удаления повторов
по ссылке и характеристикам квартиры остаётся 79 записей, после фильтрации —
67 объектов из 42 групп домов. Для обучения выбираются Москва и 1–3 комнаты.

Подготовка разделена между классами:

| Класс | Ответственность |
|---|---|
| `ExcelDatasetConverter` | Чтение всех листов `.xlsx`, объединение в `data/external/domclick.csv`, сохранение имени файла и листа для каждой строки |
| `CsvDatasetWriter` | Атомарная запись CSV в UTF-8 |
| `DomclickNormalizer` | Преобразование строк `17 900 000 ₽`, `50,1 м²`, `8/9 эт.` в числовые признаки и разбор адреса |
| `DatasetPreparer` | Фильтрация города и удаление повторяющихся объявлений |
| `DataPreprocessor` | Проверка диапазонов, отсечение выбросов, признаки модели и группы домов |
| `ModelTrainer` | Разбиение по домам, сравнение моделей и обучение выбранного кандидата |

Отдельные этапы также можно запускать напрямую:

```sh
uv run python -m src.convert_data --input datasets --output data/external/domclick.csv
uv run python -m src.prepare_data
uv run python -m src.preprocess
uv run python -m src.train --data data/processed/train.csv --prepared
```

`DomclickColumns` задаёт соответствие колонок выгрузки полям квартиры.
При изменении структуры экспорта обновите это соответствие.

`src/collect_data.py` собирает свежие объявления через cianparser: запросы идут параллельно,
без `with_extra_data` и без поштучного сохранения CSV. Сейчас Циан закрыт JS-проверкой
антибота, и cianparser получает страницы без объявлений, поэтому для обучения
используются локальные выгрузки Домклик.

Валидация: holdout 20% и 5-fold CV. Разбиение идёт по домам (адрес + этажность),
чтобы квартиры из одного дома не попали одновременно в train и test.

| Модель | MAE test, ₽ | MAPE test |
|---|---|---|
| baseline_const (медиана) | 3 429 266 | 20.81% |
| lin_reg | 2 065 468 | 10.75% |
| **lin_reg_log** | **1 719 215** | **9.41%** |
| gbm_log (HistGradientBoosting, log-цена) | 2 901 915 | 14.73% |

Это результаты на небольшой локальной выборке: в holdout попало 14 объектов.
Они характеризуют текущий набор данных и не гарантируют такую же ошибку на рынке.

### Контроль обучения через DVC

Пайплайн описан в `dvc.yaml`. Каждый этап объявляет свои входы, код, параметры
и выходы. `dvc repro` повторяет только этапы, затронутые изменениями.

| Этап | Вход | Результат |
|---|---|---|
| `convert` | `datasets/*.xlsx` | `data/external/domclick.csv` |
| `prepare` | CSV с исходными колонками выгрузок | `data/raw/flats.csv` без повторов |
| `preprocess` | Объявления | `data/processed/train.csv` с признаками и группами домов |
| `train` | Признаки | `models/model.pkl`, `models/metrics.json` |

В `params.yaml` находятся город (`prepare.city`), правила очистки, доля holdout,
число CV-фолдов, seed и параметры градиентного бустинга. Значения по умолчанию
сохраняют прежние настройки обучения. Прямые запуски `python -m src.prepare_data`
и `python -m src.train` также читают этот файл.

Каталог `datasets/` исключён из Git. DVC учитывает выгрузки Excel и игнорирует
локальные копии CSV в этом каталоге.
Полученные CSV и модель хранятся в кэше `.dvc/cache`, а хеши входов, выходов
и использованные параметры — в `dvc.lock`.
Метрики сохраняются в Git, чтобы изменения были видны при ревью.
После запуска фиксируйте в Git код, `pyproject.toml`, `uv.lock`, `requirements.txt`,
`params.yaml`, `dvc.yaml`, `dvc.lock`, `.gitignore`, `.dvc/config`, `.dvc/.gitignore`, `.dvcignore`
и `models/metrics.json`.

Перед первым экспериментом сохраните исходный код и конфигурацию пайплайна
в Git: DVC использует текущий коммит как основу экспериментов.

```sh
uv run dvc exp run --name gbm-lr-003 -S train.learning_rate=0.03
uv run dvc exp show --only-changed
uv run dvc exp diff HEAD gbm-lr-003
uv run dvc exp apply gbm-lr-003  # восстановить параметры и модель эксперимента
```

`-S` изменяет `params.yaml` и сохраняет результат как эксперимент. Для обычного
переобучения отредактируйте параметры и выполните `uv run dvc repro`.
`uv run dvc status` показывает изменившиеся зависимости,
`uv run dvc dag` — связи этапов, `uv run dvc checkout` восстанавливает
артефакты из локального кэша. Для обновления данных замените выгрузки на
Google Диске, повторите загрузку и обучение, затем сохраните обновлённые
`dvc.lock` и `models/metrics.json` в Git.

Сейчас используется локальный кэш. Для обмена данными и моделями между машинами
настройте DVC remote. Пример для отдельного каталога или сетевого диска:

```sh
uv run dvc remote add --local -d storage /absolute/path/to/dvc-storage
uv run dvc push
# На другой машине настройте тот же remote и загрузите нужную версию:
uv run dvc pull
```

Локальная конфигурация remote записывается в игнорируемый `.dvc/config.local`.
`dvc pull` восстанавливает производные данные и модель из remote.
Если remote ещё не настроен, все выходы воспроизводятся из локального
каталога `datasets` командой `uv run dvc repro`.

Описание команд: [DVC Pipelines](https://doc.dvc.org/user-guide/pipelines/defining-pipelines),
[DVC Experiments](https://doc.dvc.org/user-guide/experiment-management/running-experiments).

### Признаки
Используемые данные включают следующие характеристики:
* Площадь жилья
* Количество комнат
* Этаж квартиры
* Этажей в доме


## Содержание курса

### Тема 1. Введение в MLOps
* Введение в MLOps
* Бизнес анализ
* Дизайн документ

### Тема 2 Data Ops
* Форматы и модели данных
* Настройка конвеера сбора данных
* Отбор и разметка данных. Несбалансированные выборки
* Аугментация данных
* Предварительная обработка  признаков

### Тема 3 Model Ops

* Разделение выборки и утечка данных
* Постановка задачи ML
* Виды моделей ML и рекомендации по выбору
* Выбор функции потерь
* Ансамбли моделей
* Разработка, трекинг и логирование
* Mlflow: сценарии, архитектура, альтернативы
* Auto ML
* Распределенное обучение
* Офлайн оценка
* Оценка подмножеств (срезов) данных

### Тема 4 Dev Ops
* Разработка моделей предиктивной аналитики и оценка метрик
* Внедрение моделей в бизнес
* Инфраструктура инференса моделей


### Тема 5 LLM Ops

* Модель, промпты и данные
* RAG и оценка качества
* Развертывание и мониторинг

## Лицензирование
Этот проект распространяется под лицензией MIT. 
Смотрите файл LICENSE для деталей.

## Контакты
Для вопросов и предложений обращайтесь:
* Email: ailabintsev@fa.ru
