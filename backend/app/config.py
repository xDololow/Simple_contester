import re

from pydantic_settings import BaseSettings


def parse_cors_rules(origins: str, origin_regex: str = "") -> tuple[list[str], str | None]:
    exact: list[str] = []
    patterns: list[str] = []
    allow_any = False
    for item in origins.split(","):
        origin = item.strip()
        if not origin:
            continue
        if origin == "*":
            allow_any = True
            continue
        if "*" in origin:
            patterns.append("".join(".*" if char == "*" else re.escape(char) for char in origin))
            continue
        exact.append(origin)
    extra = origin_regex.strip()
    if extra in {"*", ".*"}:
        allow_any = True
    elif extra:
        re.compile(extra)
        patterns.append(f"(?:{extra})")
    if allow_any:
        return [], ".*"
    if not patterns:
        return exact, None
    combined = "|".join(f"(?:{pattern})" for pattern in patterns)
    re.compile(combined)
    return exact, combined


class Settings(BaseSettings):
    database_url: str = "sqlite:///./simple_contester.db"
    jwt_secret: str = "dev-secret"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 24
    login_rate_limit_enabled: bool = True
    login_rate_limit_attempts: int = 8
    login_rate_limit_window_seconds: int = 60
    login_rate_limit_lockout_seconds: int = 300
    admin_username: str = "admin"
    admin_password: str = "admin"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    cors_origin_regex: str = ""
    site_timezone: str = "Asia/Krasnoyarsk"
    media_dir: str = "data/media"
    media_max_bytes: int = 2 * 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def cors_allow_origins(self) -> list[str]:
        origins, _ = parse_cors_rules(self.cors_origins, self.cors_origin_regex)
        return origins

    @property
    def cors_allow_origin_regex(self) -> str | None:
        _, origin_regex = parse_cors_rules(self.cors_origins, self.cors_origin_regex)
        return origin_regex


settings = Settings()
