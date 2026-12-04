"""Loopback connection to the configured data-only QMT service."""
from dotenv import dotenv_values


def settings(runtime):
    return dotenv_values(runtime.data_config)


def connect(runtime, values=None):
    from .provider import ResearchQmtProvider
    values = settings(runtime) if values is None else values
    if not values.get("QMT_SERVER_TOKEN"):
        raise ValueError("Data service is not configured")
    return ResearchQmtProvider({"host": "127.0.0.1", "port": int(values.get("QMT_SERVER_PORT", 58621)),
                                "token": values["QMT_SERVER_TOKEN"]})
