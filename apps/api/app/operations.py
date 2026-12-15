"""Operator-owned local opt-ins. No credentials or user-supplied commands in the database."""
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")]
Platform = Literal["slack", "feishu", "dingtalk"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Rule(Strict):
    session: Name
    trigger: Literal["daily", "issue", "pr", "ci", "webhook", "slack", "feishu", "dingtalk"]
    at: str = Field(default="09:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    notify: Platform | None = None
    analyst: Name | None = None
    account: Name | None = None


class Account(Strict):
    daily: int = Field(default=5, ge=1, le=10000)
    variable: Literal["GEMINI_API_KEY", "CURSOR_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANALYSIS_KEY"] | None = None


class Host(Strict):
    platform: Literal["linux", "windows", "wsl"]
    alias: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}$")
    executable: str


class Worker(Strict):
    session: Name
    profile: Name
    allowTasks: bool = False


class Analyst(Strict):
    allowCode: bool = False
    model: str = Field(default="", pattern=r"^([a-zA-Z0-9][a-zA-Z0-9._:/-]{0,79})?$")
    codeFormat: Literal["text", "json"] = "text"
    host: Name | None = None
    provider: Literal["opencode", "gemini", "cursor", "custom"]
    executable: str = ""
    args: list[str] | None = Field(default=None, max_length=32)
    accounts: list[Name] = Field(min_length=1, max_length=16)
    timeout: int = Field(default=60, ge=1, le=180)


class Server(Strict):
    port: int = Field(ge=1024, le=65535)
    tools: list[Name] = Field(min_length=1, max_length=16)


class Options(Strict):
    hosts: dict[Name, Host] = Field(default_factory=dict, max_length=32)
    peers: dict[Name, Name] = Field(default_factory=dict, max_length=32)
    workers: dict[Name, Worker] = Field(default_factory=dict, max_length=32)
    mobile: list[Name] = Field(default_factory=list, max_length=32)
    analysts: dict[Name, Analyst] = Field(default_factory=dict, max_length=32)
    accounts: dict[Name, Account] = Field(default_factory=dict, max_length=32)
    servers: dict[Name, Server] = Field(default_factory=dict, max_length=32)
    rules: dict[Name, Rule] = Field(default_factory=dict, max_length=64)


def config_path():
    path = Path(os.environ["AGENTHUB_OPERATIONS_CONFIG"])
    if (not path.is_absolute() or path.suffix.lower() != ".json"
            or path.resolve().is_relative_to(Path(__file__).resolve().parents[3])):
        raise ValueError("Use an external operator configuration")
    return path.resolve()


def options():
    if not os.getenv("AGENTHUB_OPERATIONS_CONFIG"):
        return Options()
    try:
        with config_path().open("rb") as source:
            data = source.read(65537)
            if len(data) > 65536:
                raise ValueError()
            return Options.model_validate(json.loads(data))
    except Exception:
        raise HTTPException(503, "请检查仓库外的本机扩展配置") from None


@contextmanager
def ledger():
    path = config_path().with_suffix(".operations.sqlite3")
    if path.is_symlink():
        raise HTTPException(503, "扩展记录不可用")
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS usage(day TEXT, account TEXT, calls INT, PRIMARY KEY(day,account));
            CREATE TABLE IF NOT EXISTS code_usage(day TEXT, account TEXT, samples INT, inputs INT, outputs INT,
                                                  PRIMARY KEY(day,account));
            CREATE TABLE IF NOT EXISTS paused(rule TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS runs(
                id TEXT PRIMARY KEY, rule TEXT, scope TEXT, day TEXT, report TEXT,
                status TEXT, attempts INTEGER, updated INT
            );
            CREATE INDEX IF NOT EXISTS runs_recent ON runs(updated DESC);
        """)
        conn.execute("BEGIN IMMEDIATE")
        yield conn
