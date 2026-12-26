"""Streamlit server wrapper that injects a pre-CSS boot shell into index.html."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any

APP_TITLE = "Bavatino - Let's Learn"

BOOT_HEAD_SNIPPET = """<script>
(function () {
  var theme = "light";
  try {
    var stored = window.localStorage.getItem("bavatino-theme");
    if (stored === "dark" || stored === "light") {
      theme = stored;
    } else if (/(?:^|;\\s*)bavatino-theme=dark(?:;|$)/.test(document.cookie || "")) {
      theme = "dark";
    }
  } catch (_err) {}
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
})();
</script>
<style id="bavatino-boot-style">
html,
body,
#root {
  background-color: #F4F2F8;
  color: #22143D;
}

html[data-theme="dark"],
html[data-theme="dark"] body,
html[data-theme="dark"] #root {
  background-color: #120E1B;
  color: #F5F0FF;
}

html:not([data-bavatino-ready="true"]) [data-testid="stApp"],
html:not([data-bavatino-ready="true"]) [data-testid="stAppViewContainer"],
html:not([data-bavatino-ready="true"]) .stMain,
html:not([data-bavatino-ready="true"]) [data-testid="stMainBlockContainer"],
html:not([data-bavatino-ready="true"]) [data-testid="stBottom"],
html:not([data-bavatino-ready="true"]) [data-testid="stBottom"] > div {
  background-color: #F4F2F8 !important;
  color: #22143D !important;
}

html[data-theme="dark"]:not([data-bavatino-ready="true"]) [data-testid="stApp"],
html[data-theme="dark"]:not([data-bavatino-ready="true"]) [data-testid="stAppViewContainer"],
html[data-theme="dark"]:not([data-bavatino-ready="true"]) .stMain,
html[data-theme="dark"]:not([data-bavatino-ready="true"]) [data-testid="stMainBlockContainer"],
html[data-theme="dark"]:not([data-bavatino-ready="true"]) [data-testid="stBottom"],
html[data-theme="dark"]:not([data-bavatino-ready="true"]) [data-testid="stBottom"] > div {
  background-color: #120E1B !important;
  color: #F5F0FF !important;
}

#MainMenu,
footer,
[data-testid="stAppDeployButton"],
.stAppDeployButton,
.stDeployButton,
[data-testid="stToolbarActionButton"],
[data-testid="stSkeleton"],
[data-testid="stAppSkeleton"] {
  display: none !important;
}

html:not([data-bavatino-ready="true"]) [data-testid="stHeader"],
html:not([data-bavatino-ready="true"]) [data-testid="stToolbar"],
html:not([data-bavatino-ready="true"]) [data-testid="stStatusWidget"],
html:not([data-bavatino-ready="true"]) [data-testid="stBottom"],
html:not([data-bavatino-ready="true"]) [data-testid="stSidebar"],
html:not([data-bavatino-ready="true"]) [data-testid="stSidebarCollapsedControl"],
html:not([data-bavatino-ready="true"]) [data-testid="stExpandSidebarButton"] {
  opacity: 0 !important;
  visibility: hidden !important;
  pointer-events: none !important;
  animation: bavatino-boot-reveal 1ms linear 2.5s forwards;
}

@keyframes bavatino-boot-reveal {
  to {
    opacity: 1;
    visibility: visible;
    pointer-events: auto;
  }
}
</style>
"""


def inject_boot_shell(html: str) -> str:
    """Inject the pre-CSS boot script/style and app title into Streamlit's index.html."""
    updated = html.replace("<title>Streamlit</title>", f"<title>{APP_TITLE}</title>")
    if "bavatino-boot-style" in updated:
        return updated
    head_close = updated.lower().find("</head>")
    if head_close != -1:
        return f"{updated[:head_close]}{BOOT_HEAD_SNIPPET}{updated[head_close:]}"
    return f"{BOOT_HEAD_SNIPPET}{updated}"


def install_preload_html_patch() -> bool:
    """Patch Streamlit's Starlette static handler to serve the patched index.html."""
    try:
        from starlette.responses import FileResponse, HTMLResponse
        from streamlit.web.server.starlette import starlette_static_routes
    except (ImportError, AttributeError):
        return False

    if getattr(starlette_static_routes, "_bavatino_preload_patched", False):
        return True

    original_factory = getattr(
        starlette_static_routes, "create_streamlit_static_handler", None
    )
    if original_factory is None:
        return False

    def _wrapped_factory(directory: str, base_url: str | None) -> Any:
        handler = original_factory(directory, base_url)
        index_path = os.path.join(directory, "index.html")
        if not os.path.isfile(index_path):
            return handler

        index_norm = os.path.normcase(os.path.abspath(index_path))
        raw_html = Path(index_path).read_text(encoding="utf-8")
        patched_html = inject_boot_shell(raw_html)
        original_get_response = handler.get_response

        async def _get_response(path: str, scope: Any) -> Any:
            normalized = path.replace("\\", "/").lstrip("./")
            if normalized in {"", "index.html"} and scope.get("method") in (
                "GET",
                "HEAD",
            ):
                return HTMLResponse(
                    content=patched_html,
                    headers={"Cache-Control": "no-cache"},
                )
            response = await original_get_response(path, scope)
            if isinstance(response, FileResponse) and (
                os.path.normcase(os.path.abspath(str(response.path))) == index_norm
            ):
                return HTMLResponse(
                    content=patched_html,
                    headers={"Cache-Control": "no-cache"},
                )
            return response

        handler.get_response = _get_response
        return handler

    starlette_static_routes.create_streamlit_static_handler = _wrapped_factory
    starlette_static_routes._bavatino_preload_patched = True
    return True


def main(argv: list[str] | None = None) -> None:
    """Install the boot-shell patch and delegate to `streamlit run`."""
    install_preload_html_patch()
    args = list(sys.argv[1:] if argv is None else argv)
    default_script = str(Path(__file__).resolve().parent / "index.py")
    if not args or args[0].startswith("-"):
        script_path = default_script
        extra_args = args
    else:
        script_path = args[0]
        extra_args = args[1:]

    from streamlit.web import cli as st_cli

    sys.argv = ["streamlit", "run", script_path, *extra_args]
    st_cli.main()


if __name__ == "__main__":
    main()
