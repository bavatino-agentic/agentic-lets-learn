"""
Streamlit entry point.
Run with: streamlit run src/frontend/index.py
"""

from src.frontend.components.chat import render_chat
from src.frontend.components.sidebar import render_sidebar
from src.frontend.components.state import initialize_state
from src.frontend.components.ui import configure_page, render_browser_bridge
from src.frontend.components.upload import render_upload_surfaces


configure_page()
initialize_state()
render_sidebar()
render_upload_surfaces()
render_chat()
render_browser_bridge()
