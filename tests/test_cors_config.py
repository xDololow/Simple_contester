import re

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app.config import parse_cors_rules


def test_parse_cors_rules_keeps_exact_origins_and_globs() -> None:
    origins, pattern = parse_cors_rules(
        " http://localhost:5173, http://127.0.0.1:5173, https://*.example.com ",
        r"https://contest\.[a-z]+\.test",
    )

    assert origins == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert pattern is not None
    compiled = re.compile(pattern)
    assert compiled.fullmatch("https://open.example.com")
    assert compiled.fullmatch("https://contest.school.test")
    assert compiled.fullmatch("http://127.0.0.1:5173") is None


def test_star_allows_any_origin() -> None:
    origins, pattern = parse_cors_rules("*,http://localhost:5173")

    assert origins == []
    assert pattern == ".*"
    assert parse_cors_rules("http://localhost:5173", "*") == ([], ".*")


def test_invalid_origin_regex_is_rejected() -> None:
    with pytest.raises(re.error):
        parse_cors_rules("http://localhost:5173", "[")


def test_star_reflects_the_requesting_origin() -> None:
    origins, pattern = parse_cors_rules("*")
    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=pattern,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.post("/api/auth/login")
    def login() -> dict[str, str]:
        return {"access_token": "token"}

    client = TestClient(app)
    response = client.post(
        "/api/auth/login",
        headers={"Origin": "https://contest.example"},
        json={"username": "admin", "password": "admin"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://contest.example"
    assert response.headers["access-control-allow-origin"] != "*"


def test_configured_rules_allow_loopback_and_custom_domains() -> None:
    origins, pattern = parse_cors_rules("http://127.0.0.1:5173,https://*.contest.test")
    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=pattern,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/config")
    def config() -> dict[str, str]:
        return {"ok": "yes"}

    client = TestClient(app)
    allowed = client.get("/api/config", headers={"Origin": "https://open.contest.test"})
    denied = client.options(
        "/api/config",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert allowed.headers["access-control-allow-origin"] == "https://open.contest.test"
    assert denied.status_code == 400
