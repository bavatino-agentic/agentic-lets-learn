"""Tests for the Streamlit pre-CSS boot shell server wrapper."""

from pathlib import Path
import unittest

from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.testclient import TestClient
from streamlit import file_util
from streamlit.web.server.starlette import starlette_static_routes

from src.frontend.server import inject_boot_shell, install_preload_html_patch


class FrontendServerTests(unittest.TestCase):
    def test_inject_boot_shell_patches_streamlit_index_html(self):
        static_dir = Path(file_util.get_static_dir())
        raw_html = (static_dir / "index.html").read_text(encoding="utf-8")

        patched = inject_boot_shell(raw_html)
        patched_twice = inject_boot_shell(patched)

        self.assertEqual(patched, patched_twice)
        self.assertIn("<title>Bavatini - Let's Learn</title>", patched)
        self.assertNotIn("<title>Streamlit</title>", patched)
        self.assertIn('id="bavatini-boot-style"', patched)
        self.assertIn('[data-testid="stSkeleton"]', patched)
        self.assertIn('[data-testid="stAppSkeleton"]', patched)
        self.assertIn('[data-testid="stAppDeployButton"]', patched)
        self.assertIn("bavatini-theme", patched)
        self.assertNotIn("style.backgroundColor", patched)

    def test_static_handler_serves_patched_index_and_preserves_assets(self):
        self.assertTrue(install_preload_html_patch())
        # Calling again should remain idempotent.
        self.assertTrue(install_preload_html_patch())

        handler = starlette_static_routes.create_streamlit_static_handler(
            file_util.get_static_dir(), None
        )
        app = Starlette(routes=[Mount("/", app=handler)])
        client = TestClient(app)

        root_resp = client.get("/")
        self.assertEqual(root_resp.status_code, 200)
        self.assertEqual(root_resp.headers.get("cache-control"), "no-cache")
        self.assertIn("bavatini-boot-style", root_resp.text)
        self.assertIn("<title>Bavatini - Let's Learn</title>", root_resp.text)

        head_resp = client.head("/")
        self.assertEqual(head_resp.status_code, 200)
        self.assertEqual(head_resp.headers.get("cache-control"), "no-cache")

        etag_resp = client.get("/", headers={"If-None-Match": '"anything"'})
        self.assertEqual(etag_resp.status_code, 200)
        self.assertIn("bavatini-boot-style", etag_resp.text)

        spa_resp = client.get("/some-spa-route")
        self.assertEqual(spa_resp.status_code, 200)
        self.assertEqual(spa_resp.headers.get("cache-control"), "no-cache")
        self.assertIn("bavatini-boot-style", spa_resp.text)

        health_resp = client.get("/_stcore/health")
        self.assertEqual(health_resp.status_code, 404)

        favicon_resp = client.get("/favicon.png")
        self.assertEqual(favicon_resp.status_code, 200)
        self.assertTrue(favicon_resp.content.startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
