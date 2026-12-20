import pytest

from weather_app.config import ConfigError, load_settings


def test_defaults_work_with_empty_environment():
    s = load_settings({})
    assert (s.lat, s.lon) == (12.97, 77.59) and s.smtp.host == "mailpit" and s.smtp.port == 1025
    assert s.openweather_api_key is None and not s.smtp.starttls
    assert s.daily_to is None  # no recipient is ever assumed


def test_empty_values_count_as_unset():
    assert load_settings({"SMTP_HOST": "", "SEND_TIME": ""}).smtp.host == "mailpit"


@pytest.mark.parametrize("env", [
    {"WEATHER_LAT": "95"}, {"WEATHER_LON": "-181"}, {"WEATHER_LAT": "abc"},
    {"SMTP_PORT": "99999"}, {"SEND_TIME": "7pm"}, {"TIMEZONE": "Mars/Olympus"},
    {"SMTP_USER": "me"}, {"SMTP_STARTTLS": "maybe"}, {"DAILY_TO": "nope"}, {"CATCHUP_HOURS": "0"},
])
def test_invalid_settings_are_rejected(env):
    with pytest.raises(ConfigError):
        load_settings(env)


def test_password_is_not_in_repr():
    s = load_settings({"SMTP_USER": "me@gmail.com", "SMTP_PASSWORD": "s3cret-value", "OPENWEATHER_API_KEY": "k3y-value"})
    assert "s3cret-value" not in repr(s) and "k3y-value" not in repr(s)


def test_default_place_name_only_for_the_default_coordinates():
    assert load_settings({}).location_name == "Bengaluru"
    assert load_settings({"WEATHER_LAT": "51.5", "WEATHER_LON": "-0.12"}).location_name is None
    assert load_settings({"WEATHER_LAT": "51.5", "WEATHER_LON": "-0.12", "LOCATION_NAME": "London"}).location_name == "London"
