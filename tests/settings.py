SECRET_KEY = "test"
DEBUG = True
USE_TZ = True
ALLOWED_HOSTS = ["*"]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "rest_framework",
    "tests.testapp",
]
MIDDLEWARE = [
    "django.middleware.common.CommonMiddleware",
    "django_precognition.middleware.PrecognitionMiddleware",
]
ROOT_URLCONF = "tests.testapp.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}]
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
REST_FRAMEWORK = {"UNAUTHENTICATED_USER": None}
STATIC_URL = "/static/"
