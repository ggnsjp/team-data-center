"""Start the app inside the container: write Streamlit's settings from the environment, then run Streamlit.

The settings go to $HOME/.streamlit/config.toml ($HOME is /tmp in the image, a small in-memory disk), so
the image itself stays read-only. What can be set:

  HEATX_PUBLIC_HOSTS   host names a tunnel or proxy serves the app under, comma-separated
                       (for example "heatx.example.org"). Streamlit then accepts its WebSocket only
                       from these names and from localhost; without the name a page opened through the
                       tunnel stays on its loading screen (the WebSocket is refused with 403).
  HEATX_PORT_INSIDE    the port inside the container (default 8501).

Everything else is fixed here for hosting: no file watcher, no developer menu, no error details or
tracebacks in the browser (they go to the container's log), XSRF and CORS protection on, no uploads.
How the container is run and kept safe: docs/docker.md.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP = "app/streamlit_app.py"


def hosts(value: str | None) -> list[str]:
    """The public host names, cleaned: no scheme, no path, no port, no blanks, no repeats."""
    out: list[str] = []
    for item in (value or "").split(","):
        h = item.strip().lower()
        for prefix in ("https://", "http://"):
            h = h.removeprefix(prefix)
        h = h.split("/")[0].split(":")[0]
        if h and h not in out:
            out.append(h)
    return out


def config(public_hosts: list[str], port: int = 8501) -> str:
    """Streamlit's config.toml for a hosted app."""
    allowed = ["localhost", "127.0.0.1", *public_hosts]
    origins = [f"https://{h}" for h in public_hosts]

    def toml_list(items: list[str]) -> str:
        return "[" + ", ".join(f'"{i}"' for i in items) + "]"

    return "\n".join([
        "[server]",
        "headless = true",
        'address = "0.0.0.0"',
        f"port = {int(port)}",
        'fileWatcherType = "none"',
        "runOnSave = false",
        "enableCORS = true",
        "enableXsrfProtection = true",
        f"allowedHosts = {toml_list(allowed)}",
        f"corsAllowedOrigins = {toml_list(origins)}",
        "maxUploadSize = 1",
        "",
        "[browser]",
        "gatherUsageStats = false",
        "",
        "[client]",
        'toolbarMode = "viewer"',
        'showErrorDetails = "none"',
        "",
    ])


def main() -> None:
    port = int(os.environ.get("HEATX_PORT_INSIDE", "8501"))
    path = Path.home() / ".streamlit" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config(hosts(os.environ.get("HEATX_PUBLIC_HOSTS")), port), encoding="utf-8")
    streamlit = Path(sys.executable).with_name("streamlit")
    os.execv(str(streamlit), [str(streamlit), "run", APP])


if __name__ == "__main__":
    main()
